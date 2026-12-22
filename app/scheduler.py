import asyncio
import logging
import signal

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from pymongo.errors import PyMongoError

from app.BlogService import BlogDatabaseError, initialize_blog_collection
from app.scheduled_runs import process_due
from app.database.mongodb import close_database
from app.settings import (
    close_gemini_client,
    get_schedule_settings,
    validate_application_settings,
)


logger = logging.getLogger(__name__)


async def run_scheduler(stop: asyncio.Event | None = None, *, embedded: bool = False) -> None:
    schedule_settings = get_schedule_settings()
    stop = stop or asyncio.Event()
    wake = asyncio.Event()
    scheduler = AsyncIOScheduler(timezone=schedule_settings.timezone)
    active = None
    ready = embedded  # FastAPI already initialized the shared database.

    async def wake_on_stop():
        await stop.wait()
        wake.set()

    async def wake_at_schedule():
        wake.set()

    watcher = asyncio.create_task(wake_on_stop())

    try:
        validate_application_settings()
        scheduler.add_job(
            wake_at_schedule,
            trigger="cron",
            hour=schedule_settings.hour,
            minute=schedule_settings.minute,
            id="daily_blog_pipeline",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.start()

        logger.info(
            "Blog pipeline scheduled daily at %02d:%02d (%s).",
            schedule_settings.hour,
            schedule_settings.minute,
            schedule_settings.timezone,
        )
        # Check immediately on startup and poll for retries and expired leases.
        while not stop.is_set():
            wake.clear()
            try:
                if not ready:
                    await initialize_blog_collection()
                    ready = True
                if stop.is_set():
                    break
                active = asyncio.create_task(process_due(schedule_settings))
                await asyncio.shield(active)
            except (BlogDatabaseError, PyMongoError):
                logger.warning("Scheduler database unavailable. Retrying in one minute.")
            if not stop.is_set():
                try:
                    await asyncio.wait_for(wake.wait(), timeout=60)
                except asyncio.TimeoutError:
                    pass
    finally:
        watcher.cancel()
        if scheduler.running:
            scheduler.shutdown(wait=False)
        # APScheduler only signals the loop. The generation task belongs to us.
        if active is not None and not active.done():
            logger.info("Waiting for the current generation to finish.")
            await asyncio.gather(active, return_exceptions=True)
        await asyncio.gather(watcher, return_exceptions=True)
        if not embedded:
            try:
                await close_database()
            finally:
                close_gemini_client()


async def main():
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    previous = signal.signal(signal.SIGTERM, lambda *_: loop.call_soon_threadsafe(stop.set))
    try:
        await run_scheduler(stop)
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Blog scheduler stopped.")
