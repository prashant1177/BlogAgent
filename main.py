import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from app.BlogService import initialize_blog_collection
from app.blog_api import router as blog_router
from app.database.mongodb import close_database
from app.scheduler import run_scheduler
from app.settings import close_gemini_client, get_schedule_settings, validate_application_settings


@asynccontextmanager
async def lifespan(application: FastAPI):
    try:
        await initialize_blog_collection()
        if application.state.start_scheduler:
            validate_application_settings()
            get_schedule_settings()
            stop = asyncio.Event()
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(run_scheduler(stop, embedded=True))
                try:
                    yield
                finally:
                    stop.set()
        else:
            yield
    finally:
        try:
            await close_database()
        finally:
            close_gemini_client()


app = FastAPI(lifespan=lifespan)
app.state.start_scheduler = False
app.add_middleware(
    CORSMiddleware,
    allow_origins=[f"http://{host}:{port}" for host in ("localhost", "127.0.0.1")
                   for port in (3000, 5173)],
    allow_methods=["GET"],
)
app.include_router(blog_router)


@app.get("/")
async def read_root():
    return {"message": "API is running"}


if __name__ == "__main__":
    app.state.start_scheduler = True
    uvicorn.run(app, host="127.0.0.1", port=8000)
