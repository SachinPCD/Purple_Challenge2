from datetime import datetime, timezone, date
from typing import Dict, Any, List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db_models import DBSession, DBEvent
from app.core.logging import logger

async def compute_store_funnel(db: AsyncSession, store_id: str) -> Dict[str, Any]:
    """
    Computes a conversion funnel based on shopper session sequences for today:
      - Stage 1: ENTRY (First visits, reentry sessions excluded to prevent double counts)
      - Stage 2: ZONE_VISIT (Shoppers who browsed at least 1 zone)
      - Stage 3: BILLING_QUEUE (Shoppers who entered checkout queue)
      - Stage 4: PURCHASE (Shoppers with verified POS checkout conversion)
    """
    today_date = date.today()
    
    # 1. Fetch all today's non-staff sessions
    stmt = select(DBSession).where(
        DBSession.store_id == store_id,
        DBSession.is_staff == False,
        func_date_only := func.date(DBSession.entry_time) == today_date
    )
    
    res = await db.execute(stmt)
    sessions: List[DBSession] = res.scalars().all()
    
    total_sessions_count = len(sessions)
    reentry_excluded = 0
    
    entry_count = 0
    zone_visit_count = 0
    billing_queue_count = 0
    purchase_count = 0
    
    # 2. Iterate and evaluate each session sequence in Python
    for s in sessions:
        # Exclude reentry from base Entry count
        if s.reentry_count > 0:
            reentry_excluded += 1
        else:
            entry_count += 1
            
        # Zone Visit: browsed any zone
        zones = s.zone_sequence or []
        if len(zones) > 0:
            zone_visit_count += 1
            
        # Billing Queue: entered Checkout polygon
        if "BILLING" in zones:
            billing_queue_count += 1
            
        # Purchase Conversion
        if s.purchased:
            purchase_count += 1

    # Ensure counts are internally consistent (e.g. a purchase implies a visit)
    # The funnel must degrade monotonically
    zone_visit_count = min(entry_count, zone_visit_count)
    billing_queue_count = min(zone_visit_count, billing_queue_count)
    purchase_count = min(billing_queue_count, purchase_count)

    # 3. Calculate percentage of previous stage (handle zero division gracefully)
    pct_entry = 100.0
    
    pct_zone = 0.0
    if entry_count > 0:
        pct_zone = float((zone_visit_count / entry_count) * 100.0)
        
    pct_queue = 0.0
    if zone_visit_count > 0:
        pct_queue = float((billing_queue_count / zone_visit_count) * 100.0)
        
    pct_purchase = 0.0
    if billing_queue_count > 0:
        pct_purchase = float((purchase_count / billing_queue_count) * 100.0)

    return {
        "store_id": store_id,
        "as_of": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "funnel_stages": [
            { "stage": "ENTRY", "count": entry_count, "pct_of_prev": round(pct_entry, 1) },
            { "stage": "ZONE_VISIT", "count": zone_visit_count, "pct_of_prev": round(pct_zone, 1) },
            { "stage": "BILLING_QUEUE", "count": billing_queue_count, "pct_of_prev": round(pct_queue, 1) },
            { "stage": "PURCHASE", "count": purchase_count, "pct_of_prev": round(pct_purchase, 1) }
        ],
        "session_count": total_sessions_count,
        "reentry_sessions_excluded": reentry_excluded
    }
