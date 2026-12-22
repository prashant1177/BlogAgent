"""Durable daily work queue. Calendar dates are local, timestamps are UTC."""

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.Blogpipeline import blog_pipeline
from app.database.mongodb import get_database
from app.settings import ScheduleSettings


logger = logging.getLogger(__name__)
LEASE = timedelta(minutes=5)
MAX_ATTEMPTS = 3
DAY = timedelta(days=1)


def utcnow():
    return datetime.now(timezone.utc)


async def enqueue_due(db, settings: ScheduleSettings, now: datetime):
    local = now.astimezone(settings.timezone)
    today = local.date()
    due = today if (local.hour, local.minute) >= (settings.hour, settings.minute) else today - DAY
    state = db["scheduler_state"]
    key = {"_id": "daily_blog_pipeline"}
    # First deployment starts today. Subsequent restarts resume the saved cursor.
    cursor = await state.find_one_and_update(
        key, {"$setOnInsert": {"next_day": today.isoformat()}},
        upsert=True, return_document=ReturnDocument.AFTER,
    )
    day = date.fromisoformat(cursor["next_day"])
    # Limit work per tick after long outages. Advance only after durable enqueue.
    for _ in range(31):
        if day > due:
            break
        await db["blog_runs"].update_one(
            {"_id": day.isoformat()},
            {"$setOnInsert": {
                "blog_id": ObjectId(), "status": "pending", "attempts": 0,
                "created_at": now, "available_at": now,
            }},
            upsert=True,
        )
        day += DAY
        await state.update_one(key, {"$max": {"next_day": day.isoformat()}})


async def claim_run(runs, now):
    # A running record becomes claimable again only when its lease expires.
    return await runs.find_one_and_update(
        {"status": {"$in": ["pending", "retrying", "running"]},
         "available_at": {"$lte": now}},
        {"$set": {"status": "running", "owner": ObjectId(),
                  "available_at": now + LEASE, "claimed_at": now}},
        sort=[("_id", 1)], return_document=ReturnDocument.AFTER,
    )


async def renew_lease(runs, owner, done):
    while not done.is_set():
        try:
            await asyncio.wait_for(done.wait(), timeout=60)
        except asyncio.TimeoutError:
            try:
                result = await runs.update_one(owner, {"$set": {"available_at": utcnow() + LEASE}})
                if not result.matched_count:
                    logger.warning("Scheduler ownership changed for %s", owner["_id"])
                    return
            except PyMongoError:
                logger.warning("Could not renew scheduler lease for %s", owner["_id"])


async def finish(runs, owner, status, **fields):
    now = utcnow()
    unset = {"owner": ""}
    if status == "retrying":
        fields["available_at"] = now + timedelta(minutes=5 * 2 ** (fields["attempts"] - 1))
    else:
        fields["finished_at"] = now
        unset["available_at"] = ""
    if status == "succeeded":
        unset["last_error"] = ""
    await runs.update_one(owner, {"$set": {"status": status, **fields}, "$unset": unset})


async def execute_run(db, run):
    runs = db["blog_runs"]
    owner = {"_id": run["_id"], "owner": run["owner"], "status": "running"}
    blog_key = {"_id": run["blog_id"]}
    done = asyncio.Event()
    heartbeat = asyncio.create_task(renew_lease(runs, owner, done))
    try:
        # A process can die between inserting the draft and recording success.
        if await db["blogs"].find_one(blog_key, {"_id": 1}):
            await finish(runs, owner, "succeeded")
            return
        if run["attempts"] >= MAX_ATTEMPTS:
            await finish(runs, owner, "failed", last_error="Interrupted final attempt")
            return
        attempt = run["attempts"] + 1
        started = await runs.update_one(
            owner, {"$set": {"started_at": utcnow(), "attempts": attempt}}
        )
        if not started.matched_count:
            return
        try:
            await blog_pipeline(scheduled_id=run["blog_id"])
        except Exception as error:
            if not await db["blogs"].find_one(blog_key, {"_id": 1}):
                status = "failed" if attempt >= MAX_ATTEMPTS else "retrying"
                await finish(runs, owner, status, attempts=attempt, last_error=type(error).__name__)
                logger.error("Scheduled blog %s attempt %d: %s", run["_id"], attempt, status)
                return
        await finish(runs, owner, "succeeded")
        logger.info("Completed scheduled blog for %s", run["_id"])
    finally:
        done.set()
        await heartbeat


async def process_due(settings: ScheduleSettings):
    db = get_database()
    try:
        await enqueue_due(db, settings, utcnow())
    except DuplicateKeyError:
        # Another scheduler won a concurrent upsert. The next tick resumes it.
        pass
    run = await claim_run(db["blog_runs"], utcnow())
    if run:
        await execute_run(db, run)
