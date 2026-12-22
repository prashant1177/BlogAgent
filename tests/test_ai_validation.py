import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from bson import BSON, ObjectId
from fastapi.testclient import TestClient
from google.genai.errors import ClientError, ServerError
from pydantic import ValidationError
from pymongo.errors import DuplicateKeyError

import main
from app import BlogService, Blogpipeline, BlogWriter, StructureMaker, TopicFinder


TITLE = "Building reliable Python queues"
BRIEF = dict(
    topic="Python queue reliability", suggested_title=TITLE, category="Python",
    topic_description="Avoid lost work", why_write=["Reliability"], what_to_cover=["Retries"],
    how_to_write=dict(target_audience="Developers", writing_style="Direct", tone="Friendly",
                      suggested_headings=["Retries"], key_points=["Backoff"]),
    target_keywords=["Python queues"], difficulty="Intermediate",
)
PLAN = dict(
    title=TITLE, introduction=dict(purpose="Introduce", key_points=["Failures"]),
    sections=[dict(heading="Retries", purpose="Recover", key_points=["Backoff"],
                   subsections=[dict(heading="Limits", key_points=["Bound attempts"])])],
    conclusion=dict(purpose="Summarize", key_points=["Recovery"]),
    writing_guidelines=dict(tone="Friendly", style="Direct", target_audience="Developers", avoid=[]),
)
BODY = "A bounded retry policy protects your queue from repeated failures. " * 3
ARTICLE = dict(
    title=TITLE, slug="Reliable Queues!", summary="Recover from failures", category="Python",
    content=f"{BODY}\n## Retries\n{BODY}\n### Limits\n{BODY}\n## Conclusion\n{BODY}",
    tags=["Queues"], meta_title=TITLE, meta_description="Learn how to bound retries.",
)


def response(data):
    return SimpleNamespace(text=json.dumps(data))


class ValidationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls = {}
        for agent in (TopicFinder, StructureMaker, BlogWriter):
            client = self.enterContext(patch.object(agent, "get_gemini_client")).return_value
            self.enterContext(patch.object(agent, "get_gemini_model", return_value="test"))
            self.calls[agent] = client.models.generate_content

    def test_topic_finder_uses_history_and_audience(self):
        call = self.calls[TopicFinder]
        call.return_value = response(BRIEF)
        result = TopicFinder.find_topic("Tech", "New developers", [{"title": "Earlier post"}], "Teach")
        self.assertEqual(result, TopicFinder.TopicBrief(**BRIEF))
        for value in ("New developers", "Earlier post", "Teach"):
            self.assertIn(value, call.call_args.kwargs["contents"])

    def test_structure_maker_rejects_duplicate_title(self):
        call = self.calls[StructureMaker]
        call.side_effect = [response(dict(PLAN, title="Earlier post!")), response(PLAN)]
        result = StructureMaker.create_structure(TopicFinder.TopicBrief(**BRIEF),
                                                 history=[{"title": "EARLIER POST"}])
        self.assertEqual(result, StructureMaker.BlogStructure(**PLAN))
        self.assertEqual(call.call_count, 2)
        self.assertIn(BRIEF["topic_description"], call.call_args.kwargs["contents"])

    def test_writer_recovers_from_empty_response(self):
        call = self.calls[BlogWriter]
        call.side_effect = [SimpleNamespace(text=None), response(ARTICLE)]
        result = BlogWriter.write_blog(StructureMaker.BlogStructure(**PLAN))
        self.assertEqual(result.slug, "reliable-queues")
        self.assertEqual(result.content, ARTICLE["content"].strip())
        self.assertEqual(call.call_count, 2)

    def test_blank_or_missing_details(self):
        for schema, data in [
            (TopicFinder.TopicBrief, dict(BRIEF, topic="  ")),
            (TopicFinder.TopicBrief, dict(BRIEF, why_write=[" "])),
            (TopicFinder.TopicBrief, dict(BRIEF, target_keywords=[])),
            (StructureMaker.BlogStructure, dict(PLAN, sections=[])),
            (StructureMaker.BlogStructure, dict(PLAN, sections=[dict(PLAN["sections"][0], key_points=[])])),
            (BlogWriter.GeneratedBlog, dict(ARTICLE, tags=[" "])),
            (BlogWriter.GeneratedBlog, dict(ARTICLE, meta_title=" ")),
            (BlogWriter.GeneratedBlog, dict(ARTICLE, meta_description="x" * 171)),
            (BlogWriter.GeneratedBlog, dict(ARTICLE, slug="!!!")),
        ]:
            with self.subTest(data=data), self.assertRaises(ValidationError):
                schema.model_validate(data)

    def test_duplicate_then_recovery(self):
        call = self.calls[TopicFinder]
        call.side_effect = [response(dict(BRIEF, topic="Queue, setup in Python!")), response(BRIEF)]
        result = TopicFinder.find_topic("Tech", "Developers", [], "Teach",
                                        older_topics=[{"title": "Python queue setup in"}])
        self.assertEqual(result.topic, BRIEF["topic"])
        self.assertIn("Already covered", call.call_args.kwargs["contents"])

    def test_article_completeness(self):
        plan = StructureMaker.BlogStructure(**PLAN)
        for content in (ARTICLE["content"].replace("### Limits", "### Wrong"),
                        ARTICLE["content"].split("## Conclusion")[0],
                        ARTICLE["content"].replace(BODY, "Too short"),
                        ARTICLE["content"].replace(BODY, "", 1)):
            with self.assertRaises(ValueError):
                BlogWriter.validate_article(BlogWriter.GeneratedBlog(**dict(ARTICLE, content=content)), plan)

    def test_transport_error_not_regenerated(self):
        call = self.calls[TopicFinder]
        call.side_effect = TimeoutError()
        with self.assertRaises(RuntimeError):
            TopicFinder.find_topic("Tech", "Developers", [], "Teach")
        self.assertEqual(call.call_count, 1)

    def pipeline_mocks(self):
        self.enterContext(patch.object(Blogpipeline, "required_setting", return_value="test"))
        self.enterContext(patch.object(Blogpipeline, "get_gemini_model", return_value="test"))
        self.enterContext(patch.object(Blogpipeline, "get_blog_history", return_value=[]))
        self.calls[TopicFinder].return_value = response(BRIEF)
        self.calls[StructureMaker].return_value = response(PLAN)
        return self.enterContext(patch.object(Blogpipeline, "create_blog", return_value={"_id": "saved"}))

    async def test_stage_local_recovery(self):
        save = self.pipeline_mocks()
        self.calls[StructureMaker].side_effect = [response(dict(PLAN, sections=[])), response(PLAN)]
        self.calls[BlogWriter].side_effect = [
            SimpleNamespace(text="{"), response(dict(ARTICLE, meta_title="")), response(ARTICLE)]
        await Blogpipeline.blog_pipeline()
        self.assertEqual([call.call_count for call in self.calls.values()], [1, 2, 3])
        save.assert_awaited_once()
        self.assertEqual(save.call_args.kwargs["blog_data"].slug, "reliable-queues")

    async def test_gemini_errors_stop_pipeline_and_release_guard(self):
        save = self.pipeline_mocks()
        for agent, error in [(TopicFinder, ClientError(429, {})), (StructureMaker, ServerError(503, {}))]:
            with self.subTest(agent=agent.__name__), self.assertLogs(Blogpipeline.logger):
                self.calls[agent].side_effect = error
                with self.assertRaises(RuntimeError) as raised:
                    await Blogpipeline.blog_pipeline()
                self.assertIs(raised.exception.__cause__, error)
                self.calls[agent].side_effect = None
                self.calls[BlogWriter].assert_not_called()
                save.assert_not_awaited()
        self.calls[BlogWriter].return_value = response(ARTICLE)
        await Blogpipeline.blog_pipeline()
        save.assert_awaited_once()

    async def test_concurrent_generation_only_saves_once(self):
        save = self.pipeline_mocks()
        self.calls[BlogWriter].return_value = response(ARTICLE)
        started, release = asyncio.Event(), asyncio.Event()

        async def history():
            started.set()
            await release.wait()
            return []

        Blogpipeline.get_blog_history.side_effect = history
        first = asyncio.create_task(Blogpipeline.blog_pipeline())
        try:
            await asyncio.wait_for(started.wait(), 2)
            with self.assertRaises(Blogpipeline.PipelineAlreadyRunning):
                await asyncio.wait_for(Blogpipeline.blog_pipeline(), 2)
        finally:
            release.set()
            await first
        save.assert_awaited_once()

    def test_generation_endpoint_through_agents_and_storage(self):
        self.enterContext(patch.object(Blogpipeline, "required_setting", return_value="test"))
        self.enterContext(patch.object(Blogpipeline, "get_gemini_model", return_value="test"))
        collection = MagicMock()
        collection.find.return_value.sort.return_value.limit.return_value.to_list = AsyncMock(
            return_value=[{"title": "Existing draft"}])
        stored = {}

        async def insert(document):
            if stored and document["slug"] == stored["slug"]:
                raise DuplicateKeyError("slug")
            stored.update(BSON.encode(document).decode())
            stored["_id"] = ObjectId()
            return SimpleNamespace(inserted_id=stored["_id"])

        collection.insert_one = AsyncMock(side_effect=insert)
        collection.find_one = AsyncMock(side_effect=lambda query: stored.copy() if query["_id"] == stored["_id"] else None)
        self.enterContext(patch.object(BlogService, "get_database", return_value={"blogs": collection}))
        for agent, data in [(TopicFinder, BRIEF), (StructureMaker, PLAN), (BlogWriter, ARTICLE)]:
            self.calls[agent].return_value = response(data)
        # No external startup connections. Exercise real route and service functions.
        with patch.object(main, "initialize_blog_collection"), patch.object(main, "close_database"), \
                patch.object(main, "close_gemini_client"), TestClient(main.app) as client:
            created = client.post("/blogs/generate")
            self.assertEqual(created.status_code, 201, created.text)
            self.assertEqual(created.json()["id"], str(stored["_id"]))
            self.assertEqual(set(stored), set(ARTICLE) | {"_id", "source", "status", "created_at", "updated_at"})
            self.assertNotIn("topic_brief", created.json())
            self.assertNotIn("structure", created.json())
            self.assertEqual(stored["source"], "ai_generated")
            self.assertEqual(stored["status"], "draft")
            self.assertEqual(stored["content"], ARTICLE["content"].strip())
            self.assertIn("Existing draft", self.calls[TopicFinder].call_args.kwargs["contents"])
            # Older records must also omit intermediate agent data in responses.
            stored.update(topic_brief=BRIEF, structure=PLAN)
            fetched = client.get("/blogs/" + created.json()["id"])
            self.assertEqual(fetched.status_code, 200)
            self.assertEqual(fetched.json()["slug"], "reliable-queues")
            self.assertNotIn("topic_brief", fetched.json())
            self.assertNotIn("structure", fetched.json())
            self.assertNotIn("_id", fetched.json())
            with self.assertLogs(Blogpipeline.logger):
                self.assertEqual(client.post("/blogs/generate").status_code, 409)

    async def test_exhaustion_prevents_save(self):
        save = self.pipeline_mocks()
        self.calls[BlogWriter].return_value = response(dict(ARTICLE, content="Incomplete"))
        with self.assertLogs(Blogpipeline.logger), self.assertRaisesRegex(RuntimeError, "3 attempts"):
            await Blogpipeline.blog_pipeline()
        self.assertEqual(self.calls[BlogWriter].call_count, 3)
        save.assert_not_awaited()
