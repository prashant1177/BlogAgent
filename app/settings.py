import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from google import genai
from google.genai import types


load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def required_setting(name: str) -> str:
    value = os.getenv(name)
    if value is None or not value.strip():
        raise ValueError(f"{name} must be set in the environment.")
    return value.strip()


def get_gemini_model() -> str:
    return required_setting("GEMINI_MODEL")


def validate_application_settings() -> None:
    for name in (
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "MONGO_URI",
        "DATABASE_NAME",
        "BLOG_NICHE",
        "BLOG_TARGET_AUDIENCE",
        "BLOG_CONTENT_GOALS",
    ):
        required_setting(name)


@lru_cache(maxsize=1)
def get_gemini_client() -> genai.Client:
    return genai.Client(
        api_key=required_setting("GEMINI_API_KEY"),
        http_options=types.HttpOptions(
            timeout=120000,
            retry_options=types.HttpRetryOptions(
                attempts=5,
                initial_delay=2,
                exp_base=2,
                max_delay=30,
                jitter=1,
                http_status_codes=[408, 429, 500, 502, 503, 504],
            ),
        ),
    )


def close_gemini_client() -> None:
    if get_gemini_client.cache_info().currsize:
        get_gemini_client().close()
        get_gemini_client.cache_clear()


@dataclass(frozen=True)
class ScheduleSettings:
    timezone: ZoneInfo
    hour: int
    minute: int


def get_schedule_settings() -> ScheduleSettings:
    timezone_name = os.getenv("BLOG_SCHEDULE_TIMEZONE", "Asia/Kolkata")
    try:
        timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as error:
        raise ValueError(
            f"Invalid BLOG_SCHEDULE_TIMEZONE: {timezone_name}"
        ) from error

    try:
        hour = int(os.getenv("BLOG_SCHEDULE_HOUR", "6"))
        minute = int(os.getenv("BLOG_SCHEDULE_MINUTE", "0"))
    except ValueError as error:
        raise ValueError(
            "BLOG_SCHEDULE_HOUR and BLOG_SCHEDULE_MINUTE must be integers."
        ) from error

    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError(
            "BLOG_SCHEDULE_HOUR must be 0-23 and BLOG_SCHEDULE_MINUTE 0-59."
        )

    return ScheduleSettings(timezone=timezone, hour=hour, minute=minute)
