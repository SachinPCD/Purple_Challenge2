import redis.asyncio as redis
from app.core.config import settings
from app.core.logging import logger

# Initialize async Redis client decoding strings automatically
redis_client = redis.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    socket_timeout=5.0
)

async def check_redis_health() -> bool:
    """Sends a ping message to Redis to verify connectivity status."""
    try:
        await redis_client.ping()
        return True
    except Exception as e:
        logger.error("redis_health_check_failed", error=str(e))
        return False
