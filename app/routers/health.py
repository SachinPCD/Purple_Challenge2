import time
from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field
from typing import Dict, Optional
from app.core.database import check_db_health
from app.core.redis_client import check_redis_health

router = APIRouter(tags=["Health"])

# Record app startup time
APP_START_TIME = time.time()

class StoreStatus(BaseModel):
    last_event_timestamp: Optional[str] = Field(default=None, description="ISO-8601 UTC timestamp")
    feed_status: str = Field(default="NO_DATA", description="LIVE | STALE | NO_DATA")
    events_last_hour: int = Field(default=0)

class HealthResponse(BaseModel):
    status: str
    version: str = "1.0.0"
    uptime_seconds: int
    database: str
    redis: str
    stores: Dict[str, StoreStatus] = {}

@router.get("/health", response_model=HealthResponse)
async def health_check(response: Response):
    """Highly detailed production health-check assessing DB and Redis connectivity."""
    db_ok = await check_db_health()
    redis_ok = await check_redis_health()
    
    uptime = int(time.time() - APP_START_TIME)
    
    db_status = "connected" if db_ok else "disconnected"
    redis_status = "connected" if redis_ok else "disconnected"
    
    # Establish overall system health status
    if db_ok and redis_ok:
        sys_status = "healthy"
    elif db_ok or redis_ok:
        sys_status = "degraded"
        response.status_code = status.HTTP_200_OK
    else:
        sys_status = "unhealthy"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        
    return HealthResponse(
        status=sys_status,
        uptime_seconds=uptime,
        database=db_status,
        redis=redis_status,
        stores={} # In Phase 0, stores details start empty
    )
