import json
import os
from datetime import datetime, timezone, date
from typing import Dict, Any, List
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.db_models import DBEvent, DBSession
from app.core.logging import logger

async def compute_store_heatmap(db: AsyncSession, store_id: str) -> Dict[str, Any]:
    """
    Computes a thermal zone heatmap based on frequency and dwell times:
      - Reads zones directly from store_layout.json to verify 0-visit zones are included.
      - Calculates visit frequency (ZONE_ENTER counts) and average dwell times (ZONE_EXIT times).
      - Applies normalized scoring: score = Freq * 0.4 + (Dwell / MaxDwell) * 0.6.
      - Normalizes scores on a 0 - 100 sliding scale.
      - Flags data confidence based on session counts (LOW if <20 sessions).
    """
    today_date = date.today()
    
    # 1. Fetch zone definitions from store_layout.json
    layout_path = os.getenv("STORE_LAYOUT_PATH", "./data/store_layout.json")
    zones_list = []
    if os.path.exists(layout_path):
        try:
            with open(layout_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            store_data = data.get("stores", {}).get(store_id, {})
            zones_list = store_data.get("zones", [])
        except Exception as e:
            logger.error("heatmap_failed_to_parse_layout", path=layout_path, error=str(e))

    # If layout empty, default to skincare and billing
    if not zones_list:
        zones_list = [
            {"zone_id": "SKINCARE", "zone_name": "Skincare Zone"},
            {"zone_id": "BILLING", "zone_name": "Checkout Counter"}
        ]

    # 2. Get total store sessions today for confidence check
    sess_stmt = select(func.count(DBSession.session_id)).where(
        DBSession.store_id == store_id,
        DBSession.is_staff == False,
        func.date(DBSession.entry_time) == today_date
    )
    sess_res = await db.execute(sess_stmt)
    total_sessions = sess_res.scalar() or 0
    confidence = "HIGH" if total_sessions >= 20 else "LOW"
    confidence_note = "LOW if fewer than 20 sessions in window" if total_sessions < 20 else ""

    # 3. Query frequency (ZONE_ENTER) and average dwell (ZONE_EXIT) per zone today
    stats_stmt = select(
        DBEvent.zone_id,
        func.count(DBEvent.event_id).filter(DBEvent.event_type == "ZONE_ENTER").label("frequency"),
        func.avg(DBEvent.dwell_ms).filter(DBEvent.event_type == "ZONE_EXIT").label("avg_dwell")
    ).where(
        DBEvent.store_id == store_id,
        DBEvent.is_staff == False,
        func.date(DBEvent.timestamp) == today_date
    ).group_by(DBEvent.zone_id)
    
    stats_res = await db.execute(stats_stmt)
    stats_map = {row.zone_id: row for row in stats_res.all() if row.zone_id}

    # 4. First pass: Compute raw zone scores and track max values
    raw_zones = []
    max_avg_dwell = 0.0
    
    for zone in zones_list:
        zid = zone["zone_id"]
        zname = zone["zone_name"]
        
        freq = 0
        avg_dwell = 0.0
        
        if zid in stats_map:
            freq = stats_map[zid].frequency or 0
            avg_dwell = float(stats_map[zid].avg_dwell or 0.0)
            
        max_avg_dwell = max(max_avg_dwell, avg_dwell)
        raw_zones.append({
            "zone_id": zid,
            "zone_name": zname,
            "visit_frequency": freq,
            "avg_dwell_ms": avg_dwell
        })
        
    # 5. Second pass: Calculate raw zone_score
    scored_zones = []
    min_score = 999999999.0
    max_score = -1.0
    
    for rz in raw_zones:
        freq = rz["visit_frequency"]
        dwell = rz["avg_dwell_ms"]
        
        # Calculate raw score
        dwell_ratio = (dwell / max_avg_dwell) if max_avg_dwell > 0 else 0.0
        score = freq * 0.4 + (dwell_ratio * 0.6)
        
        min_score = min(min_score, score)
        max_score = max(max_score, score)
        
        rz["raw_score"] = score
        scored_zones.append(rz)

    # 6. Third pass: Normalize score to scale 0 - 100
    final_zones = []
    score_range = max_score - min_score
    
    for sz in scored_zones:
        raw_score = sz.pop("raw_score")
        
        normalized_score = 0.0
        if score_range > 0:
            normalized_score = float((raw_score - min_score) / score_range * 100.0)
        elif max_score > 0:
            # If all zones have same non-zero score, set to 100
            normalized_score = 100.0

        final_zones.append({
            "zone_id": sz["zone_id"],
            "zone_name": sz["zone_name"],
            "visit_frequency": sz["visit_frequency"],
            "avg_dwell_ms": sz["avg_dwell_ms"],
            "normalized_score": round(normalized_score, 1),
            "data_confidence": confidence,
            "data_confidence_note": confidence_note
        })
        
    return {
        "store_id": store_id,
        "zones": final_zones
    }
