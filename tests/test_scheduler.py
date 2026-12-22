import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from bson import ObjectId
import main
from fastapi.testclient import TestClient

from app import BlogService, scheduled_runs as jobs, scheduler
from app.settings import ScheduleSettings


SETTINGS = ScheduleSettings(ZoneInfo("Asia/Kolkata"), 6, 0)
NOW = datetime(2026, 1, 2, 0, 30, tzinfo=timezone.utc)


class EmbeddedTests(unittest.TestCase):
    def test_background_check_and_frontend_read(self):
        for module in (main, scheduler):
            self.enterContext(patch.object(module, "validate_application_settings"))
            self.enterContext(patch.object(module, "get_schedule_settings", return_value=SETTINGS))
        self.enterContext(patch.object(main.app.state, "start_scheduler", True))
        self.enterContext(patch.object(main, "initialize_blog_collection"))
        close = self.enterContext(patch.object(main, "close_database"))
        self.enterContext(patch.object(main, "close_gemini_client"))
        due = self.enterContext(patch.object(scheduler, "process_due"))
        self.enterContext(patch("app.blog_api.list_blogs", return_value=dict(
            items=[], total=0, page=1, page_size=20, pages=0)))
        origin = "http://localhost:5173"
        with TestClient(main.app) as client:
            result = client.get("/blogs", headers={"Origin": origin})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.headers["access-control-allow-origin"], origin)
            close.assert_not_awaited()
        due.assert_awaited_once_with(SETTINGS)
        close.assert_awaited_once()


class RunsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.runs = AsyncMock()
        self.state = AsyncMock()
        self.blogs = AsyncMock()
        self.db = {"blog_runs": self.runs, "scheduler_state": self.state, "blogs": self.blogs}
        self.blogs.find_one.return_value = None
        self.runs.update_one.return_value = SimpleNamespace(matched_count=1)
        self.run_doc = dict(_id="2026-01-02", owner=ObjectId(), attempts=0, blog_id=ObjectId())
        self.pipeline = self.enterContext(patch.object(jobs, "blog_pipeline"))
        self.enterContext(patch.object(jobs, "utcnow", return_value=NOW))

    def last_update(self):
        return self.runs.update_one.await_args.args[1]["$set"]

    async def test_before_and_at_six_ist(self):
        self.state.find_one_and_update.return_value = {"next_day": "2026-01-02"}
        await jobs.enqueue_due(self.db, SETTINGS, NOW - timedelta(seconds=1))
        self.runs.update_one.assert_not_awaited()
        await jobs.enqueue_due(self.db, SETTINGS, NOW)
        key, change = self.runs.update_one.await_args.args
        self.assertEqual(key, {"_id": "2026-01-02"})
        self.assertEqual(change["$setOnInsert"]["status"], "pending")
        self.assertTrue(self.runs.update_one.await_args.kwargs["upsert"])

    async def test_missed_dates_are_queued_in_order(self):
        self.state.find_one_and_update.return_value = {"next_day": "2025-12-31"}
        await jobs.enqueue_due(self.db, SETTINGS, NOW)
        self.assertEqual([c.args[0]["_id"] for c in self.runs.update_one.await_args_list],
                         ["2025-12-31", "2026-01-01", "2026-01-02"])
        self.assertEqual(self.state.update_one.await_args.args[1]["$max"]["next_day"], "2026-01-03")

    async def test_two_workers_one_atomic_claim_and_lease_expiry(self):
        doc = dict(self.run_doc, status="pending", available_at=NOW)

        async def claim(query, update, **kwargs):
            if (doc["status"] in query["status"]["$in"]
                    and doc["available_at"] <= query["available_at"]["$lte"]):
                doc.update(update["$set"])
                return doc.copy()

        self.runs.find_one_and_update.side_effect = claim
        first, second = await asyncio.gather(*(jobs.claim_run(self.runs, NOW) for _ in range(2)))
        self.assertIsNone(second)
        recovered = await jobs.claim_run(self.runs, NOW + jobs.LEASE)
        self.assertNotEqual(first["owner"], recovered["owner"])
        self.assertEqual(first["blog_id"], recovered["blog_id"])
        self.runs.update_one.return_value = SimpleNamespace(matched_count=0)
        await jobs.execute_run(self.db, first)
        self.pipeline.assert_not_awaited()

    async def test_heartbeat_extends_only_current_owners_lease(self):
        owner = {"_id": self.run_doc["_id"], "owner": self.run_doc["owner"], "status": "running"}
        done = asyncio.Event()

        async def extend(query, update):
            done.set()
            return SimpleNamespace(matched_count=1)

        async def timeout(waiter, timeout):
            waiter.close()
            self.assertLess(timeout, jobs.LEASE.total_seconds())
            raise asyncio.TimeoutError()

        self.runs.update_one.side_effect = extend
        with patch.object(jobs.asyncio, "wait_for", new=timeout):
            await jobs.renew_lease(self.runs, owner, done)
        self.runs.update_one.assert_awaited_once_with(
            owner, {"$set": {"available_at": NOW + jobs.LEASE}})

    async def test_lost_insert_acknowledgement_is_reconciled(self):
        self.blogs.find_one.side_effect = [None, {"_id": self.run_doc["blog_id"]}]
        self.pipeline.side_effect = TimeoutError("lost acknowledgement")
        await jobs.execute_run(self.db, self.run_doc)
        self.assertEqual(self.last_update()["status"], "succeeded")
        self.pipeline.assert_awaited_once()
        for lookup in self.blogs.find_one.await_args_list:
            self.assertEqual(lookup.args[0], {"_id": self.run_doc["blog_id"]})

    async def test_enqueue_failure_preserves_recovery_cursor(self):
        self.state.find_one_and_update.return_value = {"next_day": "2026-01-02"}
        self.runs.update_one.side_effect = jobs.PyMongoError("unavailable")
        with self.assertRaises(jobs.PyMongoError):
            await jobs.enqueue_due(self.db, SETTINGS, NOW)
        self.state.update_one.assert_not_awaited()

    async def test_success_uses_reserved_id(self):
        await jobs.execute_run(self.db, self.run_doc)
        self.pipeline.assert_awaited_once_with(scheduled_id=self.run_doc["blog_id"])
        self.assertEqual(self.last_update()["status"], "succeeded")
        self.assertEqual(self.runs.update_one.await_args.args[0]["owner"], self.run_doc["owner"])

    async def test_restart_after_insert_does_not_regenerate(self):
        self.blogs.find_one.return_value = {"_id": self.run_doc["blog_id"]}
        await jobs.execute_run(self.db, self.run_doc)
        self.pipeline.assert_not_awaited()
        self.assertEqual(self.last_update()["status"], "succeeded")

    async def test_service_inserts_reserved_id(self):
        model = SimpleNamespace(model_dump=lambda **kwargs: {})
        reserved = self.run_doc["blog_id"]
        self.blogs.insert_one.return_value = SimpleNamespace(inserted_id=reserved)
        with patch.object(BlogService, "get_database", return_value=self.db):
            result = await BlogService.create_blog(model, scheduled_id=reserved)
        self.assertEqual(self.blogs.insert_one.await_args.args[0]["_id"], reserved)
        self.assertEqual(result["_id"], str(reserved))

    async def test_failed_attempts_back_off_then_stop(self):
        self.pipeline.side_effect = RuntimeError("private error")
        with self.assertLogs(jobs.logger, level="ERROR"):
            for previous, delay in enumerate([5, 10, None]):
                await jobs.execute_run(self.db, dict(self.run_doc, attempts=previous))
                fields = self.last_update()
                self.assertEqual(fields["last_error"], "RuntimeError")
                self.assertEqual(fields["attempts"], previous + 1)
                if delay:
                    self.assertEqual(fields["available_at"], NOW + timedelta(minutes=delay))
                else:
                    self.assertEqual(fields["status"], "failed")
        await jobs.execute_run(self.db, dict(self.run_doc, attempts=3))
        self.assertEqual(self.pipeline.await_count, 3)

    async def test_shutdown_drains_generation_before_cleanup(self):
        await self.check_shutdown(cancel=False)

    async def test_cancellation_drains_generation_before_cleanup(self):
        await self.check_shutdown(cancel=True)

    async def check_shutdown(self, cancel):
        started, release, stop = asyncio.Event(), asyncio.Event(), asyncio.Event()
        completed = asyncio.Event()

        async def work(settings):
            started.set()
            await release.wait()
            completed.set()

        for name in ("initialize_blog_collection", "validate_application_settings"):
            self.enterContext(patch.object(scheduler, name))
        self.enterContext(patch.object(scheduler, "get_schedule_settings", return_value=SETTINGS))
        self.enterContext(patch.object(scheduler, "process_due", side_effect=work))
        close = self.enterContext(patch.object(scheduler, "close_database"))
        gemini = self.enterContext(patch.object(scheduler, "close_gemini_client"))
        task = asyncio.create_task(scheduler.run_scheduler(stop))
        await asyncio.wait_for(started.wait(), 2)
        if cancel:
            task.cancel()
        else:
            stop.set()
        await asyncio.sleep(0)
        close.assert_not_awaited()
        gemini.assert_not_called()
        release.set()
        if cancel:
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        else:
            await asyncio.wait_for(task, 2)
        self.assertTrue(completed.is_set())
        close.assert_awaited_once()
        gemini.assert_called_once()
