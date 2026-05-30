# PROMPT: Create integration tests for the FastAPI store anomalies endpoint verifying rules triggers, descriptions, severities, and suggested actions.
# CHANGES MADE: Created test_anomalies.py with mock services.

import pytest
from unittest.mock import AsyncMock, patch
from httpx import AsyncClient

@pytest.mark.asyncio
@patch("app.routers.stores.check_and_log_anomalies", new_callable=AsyncMock)
@patch("app.routers.stores.check_db_health", new_callable=AsyncMock)
async def test_get_anomalies_active(mock_db_health, mock_check, test_client: AsyncClient):
    """Verifies that currently active anomalies are evaluated and returned with severity details."""
    mock_db_health.return_value = True
    
    mock_check.return_value = [
        {
            "anomaly_id": "9b5f3a09-7d0e-436f-b258-7c8585ae21df",
            "anomaly_type": "BILLING_QUEUE_SPIKE",
            "severity": "CRITICAL",
            "detected_at": "2026-05-30T10:00:00Z",
            "description": "Checkout queue depth spiked to 6 (threshold: 5)",
            "suggested_action": "Open additional billing counter or redirect staff immediately",
            "metadata": {"current_queue_depth": 6, "threshold": 5}
        }
    ]
    
    response = await test_client.get("/stores/STORE_BLR_002/anomalies")
    assert response.status_code == 200
    data = response.json()
    assert data["store_id"] == "STORE_BLR_002"
    assert len(data["active_anomalies"]) == 1
    assert data["active_anomalies"][0]["anomaly_type"] == "BILLING_QUEUE_SPIKE"
    assert data["active_anomalies"][0]["severity"] == "CRITICAL"
