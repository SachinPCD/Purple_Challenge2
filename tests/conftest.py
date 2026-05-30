# PROMPT: Create pytest fixtures for async test suite supporting FastAPI, including an async test client and event loop setup.
# CHANGES MADE: None (Initial scaffold creation).

import asyncio
import pytest
from typing import AsyncGenerator, Generator
from httpx import AsyncClient, ASGITransport
from app.main import app

@pytest.fixture(scope="session")
def event_loop() -> Generator[asyncio.AbstractEventLoop, None, None]:
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()

@pytest.fixture(scope="session")
async def test_client() -> AsyncGenerator[AsyncClient, None]:
    """Provides an asynchronous httpx client for testing endpoints."""
    # In httpx v0.27+, the app parameter is wrapped in ASGITransport
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
