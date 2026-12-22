
from pymongo import AsyncMongoClient

from app.settings import required_setting


_client: AsyncMongoClient | None = None
_database = None


def get_database():
    global _client, _database
    if _database is None:
        mongo_uri = required_setting("MONGO_URI")
        database_name = required_setting("DATABASE_NAME")
        _client = AsyncMongoClient(mongo_uri)
        _database = _client[database_name]
    return _database


async def connect_database() -> None:
    await get_database().command("ping")


async def close_database():
    global _client, _database
    if _client is not None:
        await _client.close()
        _client = None
        _database = None
