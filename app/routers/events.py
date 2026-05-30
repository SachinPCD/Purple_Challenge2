from typing import Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db, check_db_health
from app.models import IngestRequestPayload, IngestResponseSchema
from app.services.ingestion import ingest_batch_events
from app.core.logging import logger

router = APIRouter(prefix="/events", tags=["Events"])

@router.post("/ingest", response_model=IngestResponseSchema, status_code=status.HTTP_200_OK)
async def ingest_events(
    payload: IngestRequestPayload,
    db: AsyncSession = Depends(get_db)
):
    """
    Accepts batches of up to 500 visitor behavioral events.
    Performs schema validation, duplicate filtering, updates cached counters, and persists in PostgreSQL.
    Returns details of accepted, rejected, and duplicate events.
    """
    # 1. Graceful degradation: Check database health
    db_ok = await check_db_health()
    if not db_ok:
        logger.error("database_unavailable_during_ingestion")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "database_unavailable",
                "message": "The analytics datastore is temporarily offline."
            }
        )

    event_list = [evt.model_dump(mode="json") for evt in payload.events]
    
    if len(event_list) > 500:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Batch size exceeds maximum limit of 500 events."
        )
        
    try:
        # Ingest events batch
        response_data = await ingest_batch_events(db, event_list)
        
        logger.info(
            "events_batch_ingestion_completed",
            total=len(event_list),
            accepted=response_data.accepted,
            rejected=response_data.rejected,
            duplicates=response_data.duplicates
        )
        return response_data
    except Exception as e:
        logger.error("ingestion_batch_failed", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "ingestion_failure",
                "message": f"In-flight batch processing failed: {str(e)}"
            }
        )
