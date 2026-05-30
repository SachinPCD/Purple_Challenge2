import json
import os
from typing import Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db, check_db_health
from app.services.metrics import compute_store_metrics
from app.services.funnel import compute_store_funnel
from app.services.heatmap import compute_store_heatmap
from app.services.anomalies import check_and_log_anomalies
from app.core.logging import logger

router = APIRouter(prefix="/stores", tags=["Stores"])

def validate_store_id(store_id: str) -> str:
    """Verifies that the store ID is valid and configured in store_layout.json."""
    layout_path = os.getenv("STORE_LAYOUT_PATH", "./data/store_layout.json")
    if os.path.exists(layout_path):
        try:
            with open(layout_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if store_id not in data.get("stores", {}):
                logger.warn("store_id_not_found_in_layout", store_id=store_id)
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={
                        "error": "store_not_found",
                        "message": f"Store with ID '{store_id}' is not configured in layout.",
                        "store_id": store_id
                    }
                )
        except HTTPException:
            raise
        except Exception as e:
            logger.error("failed_to_validate_store_id", store_id=store_id, error=str(e))
    return store_id

async def check_db_availability():
    """Checks database availability and raises 503 if unavailable."""
    db_ok = await check_db_health()
    if not db_ok:
        logger.error("database_unavailable_during_store_query")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "database_unavailable",
                "message": "The analytics datastore is temporarily offline."
            }
        )

@router.get("/{store_id}/metrics", status_code=status.HTTP_200_OK)
async def get_store_metrics(
    store_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    Computes real-time analytical metrics for today including visitors, conversion rates, dwells, and queue depths.
    """
    validate_store_id(store_id)
    await check_db_availability()
    
    try:
        metrics = await compute_store_metrics(db, store_id)
        return metrics
    except Exception as e:
        logger.error("metrics_retrieval_failed", store_id=store_id, error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch store metrics: {str(e)}"
        )

@router.get("/{store_id}/funnel", status_code=status.HTTP_200_OK)
async def get_store_funnel(
    store_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    Computes shoppers conversion funnel stages (Entry -> Zone Visit -> Billing Queue -> Purchase) today.
    """
    validate_store_id(store_id)
    await check_db_availability()
    
    try:
        funnel = await compute_store_funnel(db, store_id)
        return funnel
    except Exception as e:
        logger.error("funnel_retrieval_failed", store_id=store_id, error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch store conversion funnel: {str(e)}"
        )

@router.get("/{store_id}/heatmap", status_code=status.HTTP_200_OK)
async def get_store_heatmap(
    store_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    Computes real-time zone traffic heatmaps (visit frequency and normalized average dwell scores).
    """
    validate_store_id(store_id)
    await check_db_availability()
    
    try:
        heatmap = await compute_store_heatmap(db, store_id)
        return heatmap
    except Exception as e:
        logger.error("heatmap_retrieval_failed", store_id=store_id, error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch store zone heatmap: {str(e)}"
        )

@router.get("/{store_id}/anomalies", status_code=status.HTTP_200_OK)
async def get_store_anomalies(
    store_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    Triggers the active rules engine and returns active store anomalies (spikes, conversion drops, dead zones, stale feeds).
    """
    validate_store_id(store_id)
    await check_db_availability()
    
    try:
        anomalies = await check_and_log_anomalies(db, store_id)
        return {
            "store_id": store_id,
            "as_of": datetime.now().isoformat().replace("+00:00", "Z"),
            "active_anomalies": anomalies
        }
    except Exception as e:
        logger.error("anomalies_retrieval_failed", store_id=store_id, error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to check store anomalies: {str(e)}"
        )
