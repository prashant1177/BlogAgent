import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bson import ObjectId
from pymongo.errors import ConnectionFailure, DuplicateKeyError

from app import BlogService


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents
        self.sort_args = None
        self.skip_value = None
        self.limit_value = None

    def sort(self, key, direction=None):
        self.sort_args = (key, direction)
        return self

    def skip(self, value):
        self.skip_value = value
        return self

    def limit(self, value):
        self.limit_value = value
        return self

    async def to_list(self, length):
        return self.documents[:length]


class FakeCollection:
    def __init__(self):
        self.document_id = ObjectId("507f1f77bcf86cd799439011")
        self.cursor = FakeCursor(
            [{"_id": self.document_id, "title": "Test blog"}],
        )
        self.indexes = []
        self.inserted_document = None
        self.updated_document = None

    async def count_documents(self, _query):
        return 21

    def find(self, _query, _projection=None):
        return self.cursor

    async def insert_one(self, document):
        self.inserted_document = document.copy()
        return SimpleNamespace(inserted_id=self.document_id)

    async def update_one(self, _query, update):
        self.updated_document = update["$set"]
        return SimpleNamespace(matched_count=1)

    async def find_one(self, _query):
        return {"_id": self.document_id, "title": "Updated"}

    async def delete_one(self, _query):
        return SimpleNamespace(deleted_count=1)

    async def create_index(self, keys, **options):
        self.indexes.append((keys, options))


class FakeDatabase:
    def __init__(self, collection):
        self.collection = collection

    def __getitem__(self, _name):
        return self.collection


class BlogServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.collection = FakeCollection()
        self.database = FakeDatabase(self.collection)
        self.database_patch = patch.object(
            BlogService,
            "get_database",
            return_value=self.database,
        )
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)

    async def test_list_blogs_applies_pagination_and_serializes_object_id(self):
        result = await BlogService.list_blogs(
            page=2,
            page_size=10,
            sort_by="title",
            sort_order="asc",
            filters={"status": "draft"},
        )

        self.assertEqual(self.collection.cursor.skip_value, 10)
        self.assertEqual(self.collection.cursor.limit_value, 10)
        self.assertEqual(self.collection.cursor.sort_args, ("title", 1))
        self.assertEqual(result["items"][0]["_id"], str(self.collection.document_id))
        self.assertEqual(result["pages"], 3)

    async def test_manual_create_controls_metadata_and_update_and_delete_work(self):
        created = await BlogService.create_manual_blog(
            {"title": "Manual", "slug": "manual"},
        )
        updated = await BlogService.update_blog(
            self.collection.document_id,
            {"title": "Updated"},
        )
        deleted = await BlogService.delete_blog(self.collection.document_id)

        self.assertEqual(self.collection.inserted_document["source"], "manual")
        self.assertEqual(self.collection.inserted_document["status"], "draft")
        self.assertIsNotNone(self.collection.inserted_document["created_at"])
        self.assertEqual(created["_id"], str(self.collection.document_id))
        self.assertIn("updated_at", self.collection.updated_document)
        self.assertEqual(updated["_id"], str(self.collection.document_id))
        self.assertTrue(deleted)

    async def test_recent_and_older_history_boundaries(self):
        await BlogService.get_blog_history()
        cursor = self.collection.cursor
        self.assertEqual(cursor.limit_value, BlogService.BLOG_HISTORY_LIMIT)
        self.assertEqual(cursor.sort_args[0], [("created_at", -1), ("_id", -1)])
        self.collection.cursor = FakeCursor([])
        await BlogService.get_older_topics()
        self.assertEqual(self.collection.cursor.skip_value, cursor.limit_value)
        self.assertEqual(self.collection.cursor.sort_args, cursor.sort_args)
        with self.assertRaises(ValueError):
            await BlogService.get_blog_history(0)

    async def test_missing_records(self):
        key = self.collection.document_id
        self.collection.find_one = AsyncMock(return_value=None)
        self.collection.update_one = AsyncMock(return_value=SimpleNamespace(matched_count=0))
        self.collection.delete_one = AsyncMock(return_value=SimpleNamespace(deleted_count=0))
        self.assertIsNone(await BlogService.get_blog(key))
        self.assertIsNone(await BlogService.update_blog(key, {"title": "Missing"}))
        self.assertFalse(await BlogService.delete_blog(key))
        self.collection.find_one.assert_awaited_once_with({"_id": key})

    async def test_insert_and_update_duplicate_slugs(self):
        self.collection.insert_one = AsyncMock(side_effect=DuplicateKeyError("slug"))
        self.collection.update_one = AsyncMock(side_effect=DuplicateKeyError("slug"))
        with self.assertRaises(BlogService.BlogAlreadyExistsError):
            await BlogService.create_manual_blog({"slug": "existing"})
        with self.assertRaises(BlogService.BlogAlreadyExistsError):
            await BlogService.update_blog(self.collection.document_id, {"slug": "existing"})

    async def test_database_failures_are_translated(self):
        key = self.collection.document_id
        for method, operation, args in [
            ("insert_one", BlogService.create_manual_blog, ({"slug": "test"},)),
            ("find_one", BlogService.get_blog, (key,)),
            ("update_one", BlogService.update_blog, (key, {"title": "Test"})),
            ("delete_one", BlogService.delete_blog, (key,)),
        ]:
            with self.subTest(method=method), patch.object(
                self.collection, method, side_effect=ConnectionFailure("offline")
            ), self.assertRaises(BlogService.BlogDatabaseError):
                await operation(*args)

    async def test_collection_initialization_creates_expected_indexes(self):
        with patch.object(
            BlogService,
            "connect_database",
            new=AsyncMock(),
        ):
            await BlogService.initialize_blog_collection()

        index_names = {options["name"] for _, options in self.collection.indexes}
        self.assertEqual(
            index_names,
            {
                "unique_blog_slug",
                "blogs_created_at",
                "blogs_status_created_at",
                "blogs_category",
                "blogs_tags",
            },
        )
        slug_index = next(
            options
            for keys, options in self.collection.indexes
            if keys == "slug"
        )
        self.assertTrue(slug_index["unique"])


if __name__ == "__main__":
    unittest.main()
