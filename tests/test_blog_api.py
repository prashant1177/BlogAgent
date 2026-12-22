import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import main
from app import blog_api
from app.Blogpipeline import PipelineAlreadyRunning


BLOG_ID = "507f1f77bcf86cd799439011"
SAMPLE_BLOG = {
    "_id": BLOG_ID,
    "title": "Test title",
    "slug": "test-title",
    "summary": "Summary",
    "content": "Content",
    "category": "Technology",
    "tags": ["python"],
    "meta_title": "",
    "meta_description": "",
    "status": "draft",
    "source": "manual",
    "created_at": "2026-01-01T00:00:00+00:00",
    "updated_at": "2026-01-01T00:00:00+00:00",
}


@asynccontextmanager
async def no_lifespan(_app):
    yield


class BlogApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lifespan_patch = patch.object(
            main.app.router,
            "lifespan_context",
            no_lifespan,
        )
        cls.lifespan_patch.start()
        cls.client = TestClient(main.app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.lifespan_patch.stop()

    def test_root(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"message": "API is running"})

    def test_unknown_blog_returns_404(self):
        for method, service, result in [
            ("GET", "get_blog", None), ("PATCH", "update_blog", None), ("DELETE", "delete_blog", False)
        ]:
            with self.subTest(method=method), patch.object(blog_api, service, return_value=result):
                options = {"json": {"title": "Updated"}} if method == "PATCH" else {}
                response = self.client.request(method, f"/blogs/{BLOG_ID}", **options)
                self.assertEqual(response.status_code, 404)

    def test_invalid_filters_and_pagination_do_not_query_database(self):
        with patch.object(blog_api, "list_blogs") as listing:
            for path in ["/blogs?page=0", "/blogs?page_size=101", "/blogs?sort_by=unknown",
                         "/blogs/search?start_date=2026-02-01&end_date=2026-01-31",
                         "/blogs/search?status=unknown"]:
                with self.subTest(path=path):
                    self.assertEqual(self.client.get(path).status_code, 422)
            listing.assert_not_awaited()

    def test_provider_and_storage_failures_have_public_messages(self):
        for service, error, expected in [
            ("blog_pipeline", RuntimeError("internal details"), 502),
            ("list_blogs", blog_api.BlogDatabaseError("internal details"), 503),
        ]:
            with self.subTest(service=service), patch.object(blog_api, service, side_effect=error), \
                    self.assertLogs(blog_api.logger):
                result = (self.client.get("/blogs") if service == "list_blogs"
                          else self.client.post("/blogs/generate"))
                self.assertEqual(result.status_code, expected)
                self.assertNotIn("internal details", result.text)

    def test_list_response_uses_public_id_and_paginates(self):
        page = {
            "items": [SAMPLE_BLOG.copy()],
            "total": 1,
            "page": 2,
            "page_size": 5,
            "pages": 1,
        }
        with patch.object(
            blog_api,
            "list_blogs",
            new=AsyncMock(return_value=page),
        ) as list_mock:
            response = self.client.get(
                "/blogs?page=2&page_size=5&sort_by=title&sort_order=asc"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["id"], BLOG_ID)
        self.assertNotIn("_id", response.json()["items"][0])
        self.assertEqual(list_mock.await_args.kwargs["page"], 2)
        self.assertEqual(list_mock.await_args.kwargs["sort_by"], "title")

    def test_search_builds_filters_for_tags_status_and_dates(self):
        empty_page = {
            "items": [],
            "total": 0,
            "page": 1,
            "page_size": 20,
            "pages": 0,
        }
        with patch.object(
            blog_api,
            "list_blogs",
            new=AsyncMock(return_value=empty_page),
        ) as list_mock:
            response = self.client.get(
                "/blogs/search?tag=python&status=draft"
                "&start_date=2026-01-01&end_date=2026-01-31"
            )

        self.assertEqual(response.status_code, 200)
        filters = list_mock.await_args.kwargs["filters"]
        self.assertEqual(filters["tags"], "python")
        self.assertEqual(filters["status"], "draft")
        self.assertEqual(
            filters["created_at"]["$gte"].isoformat(),
            "2026-01-01T00:00:00+00:00",
        )
        self.assertEqual(
            filters["created_at"]["$lte"].isoformat(),
            "2026-01-31T23:59:59.999999+00:00",
        )

    def test_manual_create_rejects_extra_fields_and_returns_created_blog(self):
        invalid = self.client.post(
            "/blogs",
            json={"title": "Unexpected", "source": "ai_generated"},
        )
        self.assertEqual(invalid.status_code, 422)

        created = {**SAMPLE_BLOG, "_id": BLOG_ID}
        with patch.object(
            blog_api,
            "create_manual_blog",
            new=AsyncMock(return_value=created),
        ) as create_mock:
            response = self.client.post(
                "/blogs",
                json={
                    "title": "Test title",
                    "slug": "test-title",
                    "summary": "Summary",
                    "content": "Content",
                    "category": "Technology",
                    "tags": ["python"],
                },
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["id"], BLOG_ID)
        self.assertEqual(create_mock.await_args.args[0]["status"], "draft")
        self.assertNotIn("source", create_mock.await_args.args[0])

    def test_get_and_patch_blog(self):
        stored = SAMPLE_BLOG.copy()
        with patch.object(
            blog_api,
            "get_blog",
            new=AsyncMock(return_value=stored),
        ):
            retrieved = self.client.get(f"/blogs/{BLOG_ID}")
        updated_blog = {**SAMPLE_BLOG, "title": "Updated"}
        with patch.object(
            blog_api,
            "update_blog",
            new=AsyncMock(return_value=updated_blog),
        ) as update_mock:
            updated = self.client.patch(
                f"/blogs/{BLOG_ID}",
                json={"title": "Updated"},
            )

        self.assertEqual(retrieved.status_code, 200)
        self.assertEqual(retrieved.json()["id"], BLOG_ID)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["title"], "Updated")
        self.assertEqual(update_mock.await_args.args[1], {"title": "Updated"})

    def test_invalid_id_and_empty_patch_are_rejected(self):
        invalid_id = self.client.get("/blogs/not-an-object-id")
        empty_patch = self.client.patch(f"/blogs/{BLOG_ID}", json={})
        blank_title = self.client.post(
            "/blogs",
            json={
                "title": "   ",
                "slug": "test-title",
                "summary": "Summary",
                "content": "Content",
                "category": "Technology",
            },
        )
        blank_patch = self.client.patch(
            f"/blogs/{BLOG_ID}",
            json={"summary": "   "},
        )
        blank_search = self.client.get("/blogs/search?q=%20")

        self.assertEqual(invalid_id.status_code, 400)
        self.assertEqual(empty_patch.status_code, 422)
        self.assertEqual(blank_title.status_code, 422)
        self.assertEqual(blank_patch.status_code, 422)
        self.assertEqual(blank_search.status_code, 422)

    def test_delete_and_manual_generation_conflict(self):
        with patch.object(
            blog_api,
            "delete_blog",
            new=AsyncMock(return_value=True),
        ):
            deleted = self.client.delete(f"/blogs/{BLOG_ID}")
        with patch.object(
            blog_api,
            "blog_pipeline",
            new=AsyncMock(
                side_effect=PipelineAlreadyRunning("already running"),
            ),
        ):
            generation = self.client.post("/blogs/generate")

        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(generation.status_code, 409)


if __name__ == "__main__":
    unittest.main()
