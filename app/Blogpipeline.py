import asyncio
import logging

from bson import ObjectId

from app.BlogService import BLOG_HISTORY_LIMIT, create_blog, get_blog_history, get_older_topics
from app.BlogWriter import write_blog
from app.StructureMaker import create_structure
from app.TopicFinder import find_topic
from app.settings import get_gemini_model, required_setting


logger = logging.getLogger(__name__)
_pipeline_running = False


class PipelineAlreadyRunning(RuntimeError):
    pass


async def blog_pipeline(*, scheduled_id: ObjectId | None = None) -> dict:
    global _pipeline_running
    if _pipeline_running:
        raise PipelineAlreadyRunning("A blog generation run is already in progress.")

    _pipeline_running = True
    try:
        niche = required_setting("BLOG_NICHE")
        target_audience = required_setting("BLOG_TARGET_AUDIENCE")
        content_goals = required_setting("BLOG_CONTENT_GOALS")
        required_setting("GEMINI_API_KEY")
        get_gemini_model()

        logger.info("Starting blog generation pipeline.")
        blog_history = await get_blog_history()
        older_topics = await get_older_topics() if len(blog_history) >= BLOG_HISTORY_LIMIT else []
        logger.info("Loaded %d previous blog records.", len(blog_history))

        topic_brief = await asyncio.to_thread(
            find_topic,
            niche=niche,
            target_audience=target_audience,
            blog_history=blog_history,
            older_topics=older_topics,
            content_goals=content_goals,
        )
        logger.info("Topic research completed: %s", topic_brief.suggested_title)

        blog_structure = await asyncio.to_thread(
            create_structure,
            topic_brief=topic_brief,
            history=blog_history + older_topics,
        )
        logger.info("Blog structure created.")

        generated_blog = await asyncio.to_thread(
            write_blog,
            blog_structure=blog_structure,
        )
        logger.info("Blog content generated: %s", generated_blog.title)

        saved_blog = await create_blog(
            blog_data=generated_blog,
            scheduled_id=scheduled_id,
        )
        logger.info("Blog saved to MongoDB with ID %s.", saved_blog["_id"])
        return saved_blog
    except Exception:
        logger.exception("Blog generation pipeline failed.")
        raise
    finally:
        _pipeline_running = False
