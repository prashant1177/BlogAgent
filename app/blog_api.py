import logging
import re
from datetime import date, datetime, time, timezone
from typing import Any, Literal

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.BlogService import (
    BlogAlreadyExistsError,
    BlogDatabaseError,
    create_manual_blog,
    delete_blog,
    get_blog,
    list_blogs,
    update_blog,
)
from app.Blogpipeline import PipelineAlreadyRunning, blog_pipeline


logger = logging.getLogger(__name__)
router = APIRouter()

BlogStatus = Literal["draft", "published", "archived"]


class BlogCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    slug: str = Field(
        min_length=1,
        max_length=200,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    )
    summary: str = Field(min_length=1, max_length=2000)
    content: str = Field(min_length=1)
    category: str = Field(min_length=1, max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=30)
    meta_title: str = Field(default="", max_length=300)
    meta_description: str = Field(default="", max_length=1000)
    status: BlogStatus = "draft"

    @field_validator(
        "title",
        "summary",
        "content",
        "category",
    )
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field must not be empty.")
        return cleaned

    @field_validator("meta_title", "meta_description")
    @classmethod
    def strip_optional_metadata(cls, value: str) -> str:
        return value.strip()

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, values: list[str]) -> list[str]:
        cleaned = [tag.strip() for tag in values]
        if any(not tag for tag in cleaned):
            raise ValueError("Tags must not be empty.")
        return cleaned


class BlogUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    slug: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    )
    summary: str | None = Field(default=None, min_length=1, max_length=2000)
    content: str | None = Field(default=None, min_length=1)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    tags: list[str] | None = Field(default=None, max_length=30)
    meta_title: str | None = Field(default=None, max_length=300)
    meta_description: str | None = Field(default=None, max_length=1000)
    status: BlogStatus | None = None

    @field_validator("*", mode="before")
    @classmethod
    def reject_null_values(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Updated fields must not be null.")
        return value

    @field_validator(
        "title",
        "summary",
        "content",
        "category",
    )
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field must not be empty.")
        return cleaned

    @field_validator("meta_title", "meta_description")
    @classmethod
    def strip_optional_metadata(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else value

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return values
        cleaned = [tag.strip() for tag in values]
        if any(not tag for tag in cleaned):
            raise ValueError("Tags must not be empty.")
        return cleaned

    @model_validator(mode="after")
    def require_changes(self) -> "BlogUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        return self


class BlogResponse(BaseModel):
    id: str
    title: str
    slug: str
    summary: str
    content: str
    category: str
    tags: list[str]
    meta_title: str
    meta_description: str
    status: str
    source: str
    created_at: datetime
    updated_at: datetime


class BlogPage(BaseModel):
    items: list[BlogResponse]
    total: int
    page: int
    page_size: int
    pages: int


def _object_id(blog_id: str) -> ObjectId:
    if not ObjectId.is_valid(blog_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid blog ID.",
        )
    return ObjectId(blog_id)


def _database_unavailable(error: BlogDatabaseError) -> HTTPException:
    logger.error("%s", error)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="The blog database is currently unavailable.",
    )


def _public_blog(document: dict[str, Any]) -> dict[str, Any]:
    result = document.copy()
    result["id"] = result.pop("_id")
    return result


@router.get("/blogs", response_model=BlogPage)
async def read_blogs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort_by: Literal["created_at", "updated_at", "title"] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
) -> dict[str, Any]:
    try:
        result = await list_blogs(
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order,
        )
        result["items"] = [_public_blog(blog) for blog in result["items"]]
        return result
    except BlogDatabaseError as error:
        raise _database_unavailable(error) from error


@router.get("/blogs/search", response_model=BlogPage)
async def search_blogs(
    category: str | None = None,
    tag: str | None = None,
    status_filter: BlogStatus | None = Query(default=None, alias="status"),
    start_date: date | None = None,
    end_date: date | None = None,
    q: str | None = Query(default=None, min_length=1, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort_by: Literal["created_at", "updated_at", "title"] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
) -> dict[str, Any]:
    for field_name, value in (
        ("category", category),
        ("tag", tag),
        ("q", q),
    ):
        if value is not None and not value.strip():
            raise HTTPException(
                status_code=422,
                detail=f"{field_name} must not be blank.",
            )

    if start_date and end_date and end_date < start_date:
        raise HTTPException(
            status_code=422,
            detail="end_date must be on or after start_date.",
        )

    filters: dict[str, Any] = {}
    if category:
        filters["category"] = category.strip()
    if tag:
        filters["tags"] = tag.strip()
    if status_filter:
        filters["status"] = status_filter
    if start_date:
        filters.setdefault("created_at", {})["$gte"] = datetime.combine(
            start_date,
            time.min,
            tzinfo=timezone.utc,
        )
    if end_date:
        filters.setdefault("created_at", {})["$lte"] = datetime.combine(
            end_date,
            time.max,
            tzinfo=timezone.utc,
        )
    if q:
        search_pattern = re.escape(q.strip())
        filters["$or"] = [
            {"title": {"$regex": search_pattern, "$options": "i"}},
            {"summary": {"$regex": search_pattern, "$options": "i"}},
            {"content": {"$regex": search_pattern, "$options": "i"}},
        ]

    try:
        result = await list_blogs(
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_order=sort_order,
            filters=filters,
        )
        result["items"] = [_public_blog(blog) for blog in result["items"]]
        return result
    except BlogDatabaseError as error:
        raise _database_unavailable(error) from error


@router.get("/blogs/{blog_id}", response_model=BlogResponse)
async def read_blog(blog_id: str) -> dict[str, Any]:
    object_id = _object_id(blog_id)
    try:
        blog = await get_blog(object_id)
    except BlogDatabaseError as error:
        raise _database_unavailable(error) from error
    if blog is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Blog not found.",
        )
    return _public_blog(blog)


@router.post(
    "/blogs",
    response_model=BlogResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_manual_blog_endpoint(blog: BlogCreate) -> dict[str, Any]:
    try:
        created = await create_manual_blog(blog.model_dump())
    except BlogAlreadyExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except BlogDatabaseError as error:
        raise _database_unavailable(error) from error
    return _public_blog(created)


@router.patch("/blogs/{blog_id}", response_model=BlogResponse)
async def patch_blog(blog_id: str, changes: BlogUpdate) -> dict[str, Any]:
    object_id = _object_id(blog_id)
    try:
        updated = await update_blog(
            object_id,
            changes.model_dump(exclude_unset=True),
        )
    except BlogAlreadyExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except BlogDatabaseError as error:
        raise _database_unavailable(error) from error
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Blog not found.",
        )
    return _public_blog(updated)


@router.delete("/blogs/{blog_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_blog(blog_id: str) -> Response:
    object_id = _object_id(blog_id)
    try:
        deleted = await delete_blog(object_id)
    except BlogDatabaseError as error:
        raise _database_unavailable(error) from error
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Blog not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/blogs/generate",
    response_model=BlogResponse,
    status_code=status.HTTP_201_CREATED,
)
async def generate_blog_manually() -> dict[str, Any]:
    try:
        generated = await blog_pipeline()
    except PipelineAlreadyRunning as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A blog generation run is already in progress.",
        ) from error
    except BlogDatabaseError as error:
        raise _database_unavailable(error) from error
    except BlogAlreadyExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except Exception as error:
        logger.exception("Manual blog generation failed.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Blog generation failed.",
        ) from error
    return _public_blog(generated)