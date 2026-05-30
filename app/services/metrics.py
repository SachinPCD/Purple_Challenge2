from datetime import datetime, timezone, date
from typing import Dict, Any, Optional
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession
from app.db_models import DBSession, DBEvent
from app.core.redis_client import redis_client
from app.core.logging import logger

async def compute_store_metrics(db: AsyncSession, store_id: str) -> Dict[str, Any]:
    """
    Computes real-time analytical metrics for a store including:
      - Unique visitors (excluding staff & reentry sessions)
      - Conversion rate (purchased visitor counts / unique visitors)
      - Average dwell time in milliseconds per zone (excluding staff)
      - Checkout queue depth and abandonment rate
      - Data freshness index (time since last event)
    """
    today_date = date.today()
    
    # 1. Unique Visitors and Conversion Rate
    # Query distinct visitor sessions (where is_staff=False)
    visitor_stmt = select(
        func.count(DBSession.visitor_id.distinct()).label("unique_visitors"),
        func.count(DBSession.visitor_id.distinct()).filter(DBSession.purchased == True).label("converted_visitors")
    ).where(
        DBSession.store_id == store_id,
        DBSession.is_staff == False,
        func.date(DBSession.entry_time) == today_date
    )
    
    visitor_res = await db.execute(visitor_stmt)
    visitor_row = visitor_res.first()
    
    unique_visitors = 0
    converted_visitors = 0
    if visitor_row:
        unique_visitors = visitor_row.unique_visitors or 0
        converted_visitors = visitor_row.converted_visitors or 0
        
    conversion_rate = 0.0
    if unique_visitors > 0:
        conversion_rate = float(converted_visitors / unique_visitors)

    # 2. Average Dwell Time Per Zone (staff excluded)
    # We query the average of dwell_ms from ZONE_EXIT events which store full dwell times
    dwell_stmt = select(
        DBEvent.zone_id,
        func.avg(DBEvent.dwell_ms).label("avg_dwell")
    ).where(
        DBEvent.store_id == store_id,
        DBEvent.event_type == "ZONE_EXIT",
        DBEvent.is_staff == False,
        func.date(DBEvent.timestamp) == today_date
    ).group_by(DBEvent.zone_id)
    
    dwell_res = await db.execute(dwell_stmt)
    avg_dwell_per_zone = {}
    for row in dwell_res.all():
        if row.zone_id:
            avg_dwell_per_zone[row.zone_id] = float(row.avg_dwell or 0.0)

    # 3. Current Queue Depth
    # Attempt to read from Redis cache first
    q_depth = 0
    try:
        q_val = await redis_client.get(f"store:{store_id}:queue_depth")
        if q_val is not None:
            q_depth = int(q_val)
        else:
            # Fallback to querying PostgreSQL for latest queue_depth
            q_stmt = select(DBEvent.queue_depth).where(
                DBEvent.store_id == store_id,
                DBEvent.event_type == "BILLING_QUEUE_JOIN",
                func.date(DBEvent.timestamp) == today_date
            ).order_by(DBEvent.timestamp.desc()).limit(1)
            q_res = await db.execute(q_stmt)
            latest_depth = q_res.scalar_one_or_none()
            q_depth = latest_depth if latest_depth is not None else 0
    except Exception as e:
        logger.error("failed_to_retrieve_queue_depth", store_id=store_id, error=str(e))

    # 4. Abandonment Rate
    # Rate = BILLING_QUEUE_ABANDON / BILLING_QUEUE_JOIN events
    abandon_stmt = select(
        func.count(DBEvent.event_id).filter(DBEvent.event_type == "BILLING_QUEUE_JOIN").label("joins"),
        func.count(DBEvent.event_id).filter(DBEvent.event_type == "BILLING_QUEUE_ABANDON").label("abandons")
    ).where(
        DBEvent.store_id == store_id,
        DBEvent.is_staff == False,
        func.date(DBEvent.timestamp) == today_date
    )
    
    abandon_res = await db.execute(abandon_stmt)
    abandon_row = abandon_res.first()
    
    joins = 0
    abandons = 0
    if abandon_row:
        joins = abandon_row.joins or 0
        abandons = abandon_row.abandons or 0
        
    abandonment_rate = 0.0
    if joins > 0:
        abandonment_rate = float(abandons / joins)

    # 5. Data Freshness index
    data_freshness_ms = 0
    try:
        last_ts_str = await redis_client.get(f"store:{store_id}:last_event_ts")
        if last_ts_str:
            last_ts = datetime.fromisoformat(last_ts_str.replace("Z", "+00:00"))
        else:
            # Fallback to database
            last_stmt = select(DBEvent.timestamp).where(
                DBEvent.store_id == store_id
            ).order_by(DBEvent.timestamp.desc()).limit(1)
            last_res = await db.execute(last_stmt)
            last_ts = last_res.scalar_one_or_none()
            
        if last_ts:
            # Calculate difference against current UTC time
            now = datetime.now(timezone.utc)
            delta = (now - last_ts).total_seconds()
            data_freshness_ms = int(max(0.0, delta * 1000.0))
    except Exception as e:
        logger.error("failed_to_compute_freshness", store_id=store_id, error=str(e))

    return {
        "store_id": store_id,
        "as_of": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "window": "today",
        "unique_visitors": unique_visitors,
        "conversion_rate": conversion_rate,
        "avg_dwell_per_zone": avg_dwell_per_zone,
        "current_queue_depth": q_depth,
        "abandonment_rate": abandonment_rate,
        "data_freshness_ms": data_freshness_ms
    }
