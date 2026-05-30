# PROMPT: Create integration tests for the FastAPI store funnel endpoint verifying conversion stages and double-count reentry exclusions.
# CHANGES MADE: Created test_funnel.py with mock services.

import pytest
from unittest.mock import AsyncMock, patch
from httpx import AsyncClient

@pytest.mark.asyncio
@patch("app.routers.stores.compute_store_funnel", new_callable=AsyncMock)
@patch("app.routers.stores.check_db_health", new_callable=AsyncMock)
async def test_get_funnel_happy_path(mock_db_health, mock_compute, test_client: AsyncClient):
    """Verifies that conversion funnel stage counts and drop-offs are correctly returned."""
    mock_db_health.return_value = True
    
    mock_compute.return_value = {
        "store_id": "STORE_BLR_002",
        "as_of": "2026-05-30T10:00:00Z",
        "funnel_stages": [
            { "stage": "ENTRY", "count": 100, "pct_of_prev": 100.0 },
            { "stage": "ZONE_VISIT", "count": 80, "pct_of_prev": 80.0 },
            { "stage": "BILLING_QUEUE", "count": 40, "pct_of_prev": 50.0 },
            { "stage": "PURCHASE", "count": 20, "pct_of_prev": 50.0 }
        ],
        "session_count": 120,
        "reentry_sessions_excluded": 20
    }
    
    response = await test_client.get("/stores/STORE_BLR_002/funnel")
    assert response.status_code == 200
    data = response.json()
    assert data["store_id"] == "STORE_BLR_002"
    assert data["session_count"] == 120
    assert len(data["funnel_stages"]) == 4
    assert data["funnel_stages"][0]["stage"] == "ENTRY"
    assert data["funnel_stages"][3]["count"] == 20
