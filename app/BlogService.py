from datetime import datetime, timezone
from math import ceil
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.BlogWriter import GeneratedBlog
from app.database.mongodb import connect_database, get_database


COLLECTION_NAME = "blogs"
BLOG_HISTORY_LIMIT = 100


class BlogAlreadyExistsError(ValueError):
    pass


class BlogDatabaseError(RuntimeError):
    pass


def _serialize_document(document: dict[str, Any] | None) -> dict[str, Any] | None:
    if document is not None and "_id" in document:
        document["_id"] = str(document["_id"])
    return document


async def _insert_blog(blog_document: dict[str, Any]) -> dict[str, Any]:
    try:
        result = await get_database()[COLLECTION_NAME].insert_one(blog_document)
    except DuplicateKeyError as error:
        raise BlogAlreadyExistsError("A blog with this slug already exists.") from error
    except PyMongoError as error:
        raise BlogDatabaseError("Failed to save blog to MongoDB.") from error

    return {**blog_document, "_id": str(result.inserted_id)}


async def get_blog_history(limit: int = BLOG_HISTORY_LIMIT) -> list[dict]:
    if limit < 1:
        raise ValueError("Blog history limit must be greater than zero.")

    try:
        collection = get_database()[COLLECTION_NAME]
        cursor = (
            collection.find(
                {},
                {
                    "_id": 0,
                    "title": 1,
                    "summary": 1,
                    "category": 1,
                },
            )
            .sort([("created_at", DESCENDING), ("_id", DESCENDING)])
            .limit(limit)
        )
        return await cursor.to_list(length=limit)
    except PyMongoError as error:
        raise BlogDatabaseError("Failed to retrieve blog history from MongoDB.") from error


async def get_older_topics() -> list[dict]:
    """Keep older titles available locally without expanding Gemini prompts."""
    try:
        projection = {"_id": 0, "title": 1}
        cursor = get_database()[COLLECTION_NAME].find({}, projection)
        cursor = cursor.sort([("created_at", DESCENDING), ("_id", DESCENDING)])
        return await cursor.skip(BLOG_HISTORY_LIMIT).to_list(length=None)
    except PyMongoError as error:
        raise BlogDatabaseError("Failed to retrieve older topics.") from error


async def list_blogs(
    *,
    page: int,
    page_size: int,
    sort_by: str,
    sort_order: str,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    collection = get_database()[COLLECTION_NAME]
    query = filters or {}
    direction = ASCENDING if sort_order == "asc" else DESCENDING

    try:
        total = await collection.count_documents(query)
        cursor = (
            collection.find(query)
            .sort(sort_by, direction)
            .skip((page - 1) * page_size)
            .limit(page_size)
        )
        blogs = await cursor.to_list(length=page_size)
    except PyMongoError as error:
        raise BlogDatabaseError("Failed to retrieve blogs from MongoDB.") from error

    return {
        "items": [_serialize_document(blog) for blog in blogs],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": ceil(total / page_size) if total else 0,
    }


async def get_blog(blog_id: ObjectId) -> dict[str, Any] | None:
    try:
        document = await get_database()[COLLECTION_NAME].find_one({"_id": blog_id})
    except PyMongoError as error:
        raise BlogDatabaseError("Failed to retrieve blog from MongoDB.") from error
    return _serialize_document(document)


async def create_manual_blog(blog_data: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    blog_document = {
        **blog_data,
        "status": blog_data.get("status", "draft"),
        "source": "manual",
        "created_at": now,
        "updated_at": now,
    }
    return await _insert_blog(blog_document)


async def create_blog(
    blog_data: GeneratedBlog,
    scheduled_id: ObjectId | None = None,
) -> dict:
    now = datetime.now(timezone.utc)
    blog_document = blog_data.model_dump(mode="json")
    if scheduled_id is not None:
        # MongoDB's unique _id protects retries even if the first insert timed out.
        blog_document["_id"] = scheduled_id
    blog_document.update(
        {
            "status": "draft",
            "source": "ai_generated",
            "created_at": now,
            "updated_at": now,
        }
    )

    return await _insert_blog(blog_document)


async def update_blog(
    blog_id: ObjectId,
    changes: dict[str, Any],
) -> dict[str, Any] | None:
    changes = {**changes, "updated_at": datetime.now(timezone.utc)}
    try:
        collection = get_database()[COLLECTION_NAME]
        result = await collection.update_one({"_id": blog_id}, {"$set": changes})
        if result.matched_count == 0:
            return None
        document = await collection.find_one({"_id": blog_id})
    except DuplicateKeyError as error:
        raise BlogAlreadyExistsError("A blog with this slug already exists.") from error
    except PyMongoError as error:
        raise BlogDatabaseError("Failed to update blog in MongoDB.") from error
    return _serialize_document(document)


async def delete_blog(blog_id: ObjectId) -> bool:
    try:
        result = await get_database()[COLLECTION_NAME].delete_one({"_id": blog_id})
    except PyMongoError as error:
        raise BlogDatabaseError("Failed to delete blog from MongoDB.") from error
    return result.deleted_count == 1


async def initialize_blog_collection() -> None:
    collection = get_database()[COLLECTION_NAME]
    try:
        await connect_database()
        await collection.create_index(
            "slug",
            unique=True,
            name="unique_blog_slug",
        )
        await collection.create_index(
            [("created_at", DESCENDING)],
            name="blogs_created_at",
        )
        await collection.create_index(
            [("status", ASCENDING), ("created_at", DESCENDING)],
            name="blogs_status_created_at",
        )
        await collection.create_index("category", name="blogs_category")
        await collection.create_index("tags", name="blogs_tags")
    except PyMongoError as error:
        raise BlogDatabaseError("Failed to initialize the MongoDB blog collection.") from error
