# PROMPT: Create an integration test to verify the contract correctness of the FastAPI health check endpoint under healthy, degraded, and offline database/Redis conditions.
# CHANGES MADE: Expanded tests/test_health.py to cover mock connections states.

import pytest
from unittest.mock import AsyncMock, patch
from httpx import AsyncClient

@pytest.mark.asyncio
@patch("app.routers.health.check_redis_health", new_callable=AsyncMock)
@patch("app.routers.health.check_db_health", new_callable=AsyncMock)
async def test_health_all_services_up(mock_db, mock_redis, test_client: AsyncClient):
    """Verifies overall status is 'healthy' when both DB and Redis connections are active."""
    mock_db.return_value = True
    mock_redis.return_value = True
    
    response = await test_client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["database"] == "connected"
    assert data["redis"] == "connected"

@pytest.mark.asyncio
@patch("app.routers.health.check_redis_health", new_callable=AsyncMock)
@patch("app.routers.health.check_db_health", new_callable=AsyncMock)
async def test_health_degraded_state(mock_db, mock_redis, test_client: AsyncClient):
    """Verifies overall status is 'degraded' when only one primary service is down."""
    mock_db.return_value = True
    mock_redis.return_value = False
    
    response = await test_client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    assert data["database"] == "connected"
    assert data["redis"] == "disconnected"

@pytest.mark.asyncio
@patch("app.routers.health.check_redis_health", new_callable=AsyncMock)
@patch("app.routers.health.check_db_health", new_callable=AsyncMock)
async def test_health_all_services_down(mock_db, mock_redis, test_client: AsyncClient):
    """Verifies status is 'unhealthy' and 503 is returned when both DB and Redis are down."""
    mock_db.return_value = False
    mock_redis.return_value = False
    
    response = await test_client.get("/health")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "unhealthy"
    assert data["database"] == "disconnected"
    assert data["redis"] == "disconnected"
