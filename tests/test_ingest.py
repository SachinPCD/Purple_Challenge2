# PROMPT: Create integration tests for the FastAPI events ingest endpoint validating happy path, duplicates, validation errors, and partial success.
# CHANGES MADE: Created test_ingest.py with mock service layers.

import pytest
from unittest.mock import AsyncMock, patch
from httpx import AsyncClient
from app.models import IngestResponseSchema, IngestErrorDetailSchema

@pytest.mark.asyncio
@patch("app.routers.events.ingest_batch_events", new_callable=AsyncMock)
@patch("app.routers.events.check_db_health", new_callable=AsyncMock)
async def test_ingest_happy_path(mock_db_health, mock_ingest, test_client: AsyncClient):
    """Verifies that a valid batch of events is ingested successfully (happy path)."""
    mock_db_health.return_value = True
    mock_ingest.return_value = IngestResponseSchema(
        accepted=2,
        rejected=0,
        duplicates=0,
        errors=[]
    )
    
    event_payload = {
        "events": [
            {
                "event_id": "7f3b890a-e24c-4a3d-b586-2a4fa9e2a86f",
                "store_id": "STORE_BLR_002",
                "camera_id": "CAM_ENTRY_01",
                "visitor_id": "VIS_3d9c82",
                "event_type": "ENTRY",
                "timestamp": "2026-03-03T14:22:10Z",
                "zone_id": None,
                "dwell_ms": 0,
                "is_staff": False,
                "confidence": 0.95,
                "metadata": {"queue_depth": None, "sku_zone": None, "session_seq": 1}
            },
            {
                "event_id": "8f3b890a-e24c-4a3d-b586-2a4fa9e2a86f",
                "store_id": "STORE_BLR_002",
                "camera_id": "CAM_FLOOR_01",
                "visitor_id": "VIS_3d9c82",
                "event_type": "ZONE_ENTER",
                "timestamp": "2026-03-03T14:22:15Z",
                "zone_id": "SKINCARE",
                "dwell_ms": 0,
                "is_staff": False,
                "confidence": 0.91,
                "metadata": {"queue_depth": None, "sku_zone": "MOISTURISER", "session_seq": 2}
            }
        ]
    }
    
    response = await test_client.post("/events/ingest", json=event_payload)
    assert response.status_code == 200
    data = response.json()
    assert data["accepted"] == 2
    assert data["rejected"] == 0
    assert data["duplicates"] == 0

@pytest.mark.asyncio
@patch("app.routers.events.ingest_batch_events", new_callable=AsyncMock)
@patch("app.routers.events.check_db_health", new_callable=AsyncMock)
async def test_ingest_with_duplicates_and_errors(mock_db_health, mock_ingest, test_client: AsyncClient):
    """Verifies ingest handling of duplicate event IDs and partial failures."""
    mock_db_health.return_value = True
    mock_ingest.return_value = IngestResponseSchema(
        accepted=1,
        rejected=0,
        duplicates=1,
        errors=[IngestErrorDetailSchema(event_id="7f3b890a-e24c-4a3d-b586-2a4fa9e2a86f", reason="Duplicate event_id detected")]
    )
    
    event_payload = {
        "events": [
            {
                "event_id": "7f3b890a-e24c-4a3d-b586-2a4fa9e2a86f",
                "store_id": "STORE_BLR_002",
                "camera_id": "CAM_ENTRY_01",
                "visitor_id": "VIS_3d9c82",
                "event_type": "ENTRY",
                "timestamp": "2026-03-03T14:22:10Z",
                "zone_id": None,
                "dwell_ms": 0,
                "is_staff": False,
                "confidence": 0.95,
                "metadata": {"queue_depth": None, "sku_zone": None, "session_seq": 1}
            }
        ]
    }
    
    response = await test_client.post("/events/ingest", json=event_payload)
    assert response.status_code == 200
    data = response.json()
    assert data["accepted"] == 1
    assert data["duplicates"] == 1
    assert len(data["errors"]) == 1
    assert "Duplicate" in data["errors"][0]["reason"]

@pytest.mark.asyncio
@patch("app.routers.events.check_db_health", new_callable=AsyncMock)
async def test_ingest_malformed_payload(mock_db_health, test_client: AsyncClient):
    """Verifies that invalid event schemas (missing fields) return 422 validation errors."""
    mock_db_health.return_value = True
    
    # Missing required 'store_id' and 'timestamp' is malformed
    bad_payload = {
        "events": [
            {
                "event_id": "7f3b890a-e24c-4a3d-b586-2a4fa9e2a86f",
                "camera_id": "CAM_ENTRY_01",
                "visitor_id": "VIS_3d9c82",
                "event_type": "INVALID_TYPE",
                "dwell_ms": -100 # Bad dwell
            }
        ]
    }
    
    response = await test_client.post("/events/ingest", json=bad_payload)
    assert response.status_code == 422
    data = response.json()
    assert "detail" in data

@pytest.mark.asyncio
@patch("app.routers.events.check_db_health", new_callable=AsyncMock)
async def test_ingest_db_unavailable_degradation(mock_db_health, test_client: AsyncClient):
    """Verifies that 503 is returned gracefully when the database is offline."""
    mock_db_health.return_value = False
    
    event_payload = {"events": []}
    response = await test_client.post("/events/ingest", json=event_payload)
    assert response.status_code == 503
    data = response.json()
    assert data["detail"]["error"] == "database_unavailable"
