# PROMPT: Create integration tests for the FastAPI store metrics endpoint verifying happy path, invalid store handling, and service degradation.
# CHANGES MADE: Created test_metrics.py with mock services.

import pytest
from unittest.mock import AsyncMock, patch
from httpx import AsyncClient

@pytest.mark.asyncio
@patch("app.routers.stores.compute_store_metrics", new_callable=AsyncMock)
@patch("app.routers.stores.check_db_health", new_callable=AsyncMock)
async def test_get_metrics_happy_path(mock_db_health, mock_compute, test_client: AsyncClient):
    """Verifies that store metrics are calculated and returned correctly on valid store request."""
    mock_db_health.return_value = True
    
    mock_compute.return_value = {
        "store_id": "STORE_BLR_002",
        "as_of": "2026-05-30T10:00:00Z",
        "window": "today",
        "unique_visitors": 45,
        "conversion_rate": 0.4,
        "avg_dwell_per_zone": {"SKINCARE": 65000.0, "BILLING": 120000.0},
        "current_queue_depth": 2,
        "abandonment_rate": 0.1,
        "data_freshness_ms": 3500
    }
    
    response = await test_client.get("/stores/STORE_BLR_002/metrics")
    assert response.status_code == 200
    data = response.json()
    assert data["store_id"] == "STORE_BLR_002"
    assert data["unique_visitors"] == 45
    assert data["conversion_rate"] == 0.4
    assert data["current_queue_depth"] == 2
    assert "SKINCARE" in data["avg_dwell_per_zone"]

@pytest.mark.asyncio
async def test_get_metrics_invalid_store(test_client: AsyncClient):
    """Verifies that querying a non-configured store ID returns a 404 error response."""
    response = await test_client.get("/stores/STORE_NONEXISTENT/metrics")
    assert response.status_code == 404
    data = response.json()
    assert data["detail"]["error"] == "store_not_found"

@pytest.mark.asyncio
@patch("app.routers.stores.check_db_health", new_callable=AsyncMock)
async def test_get_metrics_db_unavailable(mock_db_health, test_client: AsyncClient):
    """Verifies 503 Service Unavailable when the Postgres database is offline."""
    mock_db_health.return_value = False
    
    response = await test_client.get("/stores/STORE_BLR_002/metrics")
    assert response.status_code == 503
    data = response.json()
    assert data["detail"]["error"] == "database_unavailable"
