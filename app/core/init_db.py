import asyncio
from app.core.database import engine
from app.db_models import Base
from app.core.logging import logger

async def init_db() -> None:
    """Creates all database tables defined in DB schemas using async connection."""
    logger.info("database_initialization_triggered")
    try:
        async with engine.begin() as conn:
            # Recreate all tables
            await conn.run_sync(Base.metadata.create_all)
        logger.info("database_initialization_successful")
    except Exception as e:
        logger.error("database_initialization_failed", error=str(e))
        raise

if __name__ == "__main__":
    asyncio.run(init_db())
