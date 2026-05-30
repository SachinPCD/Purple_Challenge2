import uuid
from datetime import datetime, timezone, timedelta, date
from typing import Dict, Any, List, Optional
from sqlalchemy import select, update, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.db_models import DBAnomaly, DBEvent, DBSession
from app.core.config import settings
from app.core.redis_client import redis_client
from app.core.logging import logger
from app.services.metrics import compute_store_metrics

async def check_and_log_anomalies(db: AsyncSession, store_id: str) -> List[Dict[str, Any]]:
    """
    Runs the core anomaly detection rules engine for a store:
      - BILLING_QUEUE_SPIKE: queue depth > THRESHOLD (default 5).
      - CONVERSION_DROP: today's conversion < 70% of 7-day average.
      - DEAD_ZONE: no visitor enters a zone in the last 30 minutes.
      - STALE_FEED: last ingested event was >10 minutes ago.
    Persists newly discovered anomalies in PostgreSQL and updates resolved ones.
    Returns list of active anomalies.
    """
    now = datetime.now(timezone.utc)
    today_date = date.today()
    active_anomalies: List[Dict[str, Any]] = []

    # Helper to check if anomaly exists and is active
    async def get_active_db_anomaly(anomaly_type: str) -> Optional[DBAnomaly]:
        stmt = select(DBAnomaly).where(
            DBAnomaly.store_id == store_id,
            DBAnomaly.anomaly_type == anomaly_type,
            DBAnomaly.resolved_at == None
        ).limit(1)
        res = await db.execute(stmt)
        return res.scalar_one_or_none()

    # 1. BILLING_QUEUE_SPIKE CHECK
    q_depth = 0
    q_val = await redis_client.get(f"store:{store_id}:queue_depth")
    if q_val is not None:
        q_depth = int(q_val)
    else:
        # Fallback database query
        q_stmt = select(DBEvent.queue_depth).where(
            DBEvent.store_id == store_id,
            DBEvent.event_type == "BILLING_QUEUE_JOIN",
            func.date(DBEvent.timestamp) == today_date
        ).order_by(DBEvent.timestamp.desc()).limit(1)
        q_res = await db.execute(q_stmt)
        q_depth = q_res.scalar_one_or_none() or 0
        
    spike_active = q_depth > settings.ANOMALY_QUEUE_SPIKE_THRESHOLD
    db_spike = await get_active_db_anomaly("BILLING_QUEUE_SPIKE")
    
    if spike_active:
        if not db_spike:
            # Create new critical anomaly
            db_spike = DBAnomaly(
                anomaly_id=uuid.uuid4(),
                store_id=store_id,
                anomaly_type="BILLING_QUEUE_SPIKE",
                severity="CRITICAL",
                detected_at=now,
                suggested_action="Open additional billing counter or redirect staff immediately",
                anomaly_metadata={"current_queue_depth": q_depth, "threshold": settings.ANOMALY_QUEUE_SPIKE_THRESHOLD}
            )
            db.add(db_spike)
            await db.commit()
            
        active_anomalies.append({
            "anomaly_id": str(db_spike.anomaly_id),
            "anomaly_type": "BILLING_QUEUE_SPIKE",
            "severity": "CRITICAL",
            "detected_at": db_spike.detected_at.isoformat().replace("+00:00", "Z"),
            "description": f"Checkout queue depth spiked to {q_depth} (threshold: {settings.ANOMALY_QUEUE_SPIKE_THRESHOLD})",
            "suggested_action": db_spike.suggested_action,
            "metadata": db_spike.anomaly_metadata
        })
    elif db_spike:
        # Resolve it
        db_spike.resolved_at = now
        await db.commit()

    # 2. STALE_FEED CHECK
    last_event_ts = None
    last_ts_str = await redis_client.get(f"store:{store_id}:last_event_ts")
    if last_ts_str:
        last_event_ts = datetime.fromisoformat(last_ts_str.replace("Z", "+00:00"))
    else:
        # Fallback database query
        last_stmt = select(DBEvent.timestamp).where(
            DBEvent.store_id == store_id
        ).order_by(DBEvent.timestamp.desc()).limit(1)
        last_res = await db.execute(last_stmt)
        last_event_ts = last_res.scalar_one_or_none()

    stale_active = False
    stale_desc = ""
    if last_event_ts:
        delta_min = (now - last_event_ts).total_seconds() / 60.0
        if delta_min > settings.STALE_FEED_THRESHOLD_MINUTES:
            stale_active = True
            stale_desc = f"Last ingested event for store was received {round(delta_min, 1)} minutes ago"
    else:
        # If store has absolutely zero events, we don't mark as stale feed yet (it is "NO_DATA" in health)
        pass

    db_stale = await get_active_db_anomaly("STALE_FEED")
    if stale_active:
        if not db_stale:
            db_stale = DBAnomaly(
                anomaly_id=uuid.uuid4(),
                store_id=store_id,
                anomaly_type="STALE_FEED",
                severity="CRITICAL",
                detected_at=now,
                suggested_action="Check camera connectivity and pipeline health",
                anomaly_metadata={"last_event_timestamp": last_event_ts.isoformat() if last_event_ts else None}
            )
            db.add(db_stale)
            await db.commit()
            
        active_anomalies.append({
            "anomaly_id": str(db_stale.anomaly_id),
            "anomaly_type": "STALE_FEED",
            "severity": "CRITICAL",
            "detected_at": db_stale.detected_at.isoformat().replace("+00:00", "Z"),
            "description": stale_desc,
            "suggested_action": db_stale.suggested_action,
            "metadata": db_stale.anomaly_metadata
        })
    elif db_stale:
        db_stale.resolved_at = now
        await db.commit()

    # 3. DEAD_ZONE CHECK
    # Check all zones for events in the last ANOMALY_DEAD_ZONE_MINUTES
    dead_zone_limit = now - timedelta(minutes=settings.ANOMALY_DEAD_ZONE_MINUTES)
    
    # We query the latest ZONE_ENTER event per zone today
    zone_stmt = select(
        DBEvent.zone_id,
        func.max(DBEvent.timestamp).label("last_enter")
    ).where(
        DBEvent.store_id == store_id,
        DBEvent.event_type == "ZONE_ENTER",
        DBEvent.is_staff == False,
        func.date(DBEvent.timestamp) == today_date
    ).group_by(DBEvent.zone_id)
    
    zone_res = await db.execute(zone_stmt)
    zone_map = {row.zone_id: row.last_enter for row in zone_res.all() if row.zone_id}

    # Standard retail store zones to evaluate
    zones_to_check = ["SKINCARE", "BILLING"]
    
    for zid in zones_to_check:
        last_enter_t = zone_map.get(zid)
        is_dead = False
        
        # If the zone has never been visited today or wasn't visited in the last 30 minutes
        if not last_enter_t:
            is_dead = True
            desc = f"No visitor entered zone {zid} today"
        elif last_enter_t < dead_zone_limit:
            is_dead = True
            delta_min = (now - last_enter_t).total_seconds() / 60.0
            desc = f"No visitor has entered zone {zid} in the last {round(delta_min, 1)} minutes"
            
        db_dead = await get_active_db_anomaly(f"DEAD_ZONE_{zid}")
        
        if is_dead:
            if not db_dead:
                db_dead = DBAnomaly(
                    anomaly_id=uuid.uuid4(),
                    store_id=store_id,
                    anomaly_type=f"DEAD_ZONE_{zid}",
                    severity="INFO",
                    detected_at=now,
                    suggested_action="Check zone display/signage — possible customer navigation issue",
                    anomaly_metadata={"zone_id": zid, "last_enter": last_enter_t.isoformat() if last_enter_t else None}
                )
                db.add(db_dead)
                await db.commit()
                
            active_anomalies.append({
                "anomaly_id": str(db_dead.anomaly_id),
                "anomaly_type": "DEAD_ZONE",
                "severity": "INFO",
                "detected_at": db_dead.detected_at.isoformat().replace("+00:00", "Z"),
                "description": desc,
                "suggested_action": db_dead.suggested_action,
                "metadata": db_dead.anomaly_metadata
            })
        elif db_dead:
            db_dead.resolved_at = now
            await db.commit()

    # 4. CONVERSION_DROP CHECK
    # Requires 7 days of historical average data (sessions where entry_time is older than today)
    metrics = await compute_store_metrics(db, store_id)
    today_conv_rate = metrics["conversion_rate"]
    
    past_start = today_date - timedelta(days=7)
    past_end = today_date - timedelta(days=1)
    
    # Query conversion rates from historical sessions
    hist_stmt = select(
        func.count(DBSession.session_id.distinct()).label("total"),
        func.count(DBSession.session_id.distinct()).filter(DBSession.purchased == True).label("converted"),
        func.date(DBSession.entry_time).label("entry_day")
    ).where(
        DBSession.store_id == store_id,
        DBSession.is_staff == False,
        func.date(DBSession.entry_time) >= past_start,
        func.date(DBSession.entry_time) <= past_end
    ).group_by(func.date(DBSession.entry_time))
    
    hist_res = await db.execute(hist_stmt)
    hist_rows = hist_res.all()
    
    db_conv = await get_active_db_anomaly("CONVERSION_DROP")
    
    # We require historical data (at least 1 record in history to calculate average)
    if len(hist_rows) >= 3: # Typically require 3+ active historical days to prevent noise
        conv_rates = []
        for r in hist_rows:
            tot = r.total or 0
            conv = r.converted or 0
            if tot > 0:
                conv_rates.append(conv / tot)
                
        if conv_rates:
            avg_hist_rate = sum(conv_rates) / len(conv_rates)
            
            # Trigger if today's rate is less than 70% of historical average
            drop_active = today_conv_rate < (avg_hist_rate * 0.7)
            
            if drop_active:
                if not db_conv:
                    db_conv = DBAnomaly(
                        anomaly_id=uuid.uuid4(),
                        store_id=store_id,
                        anomaly_type="CONVERSION_DROP",
                        severity="WARN",
                        detected_at=now,
                        suggested_action="Review floor layout and billing queue — possible checkout friction",
                        anomaly_metadata={"today_rate": today_conv_rate, "historical_average": avg_hist_rate}
                    )
                    db.add(db_conv)
                    await db.commit()
                    
                active_anomalies.append({
                    "anomaly_id": str(db_conv.anomaly_id),
                    "anomaly_type": "CONVERSION_DROP",
                    "severity": "WARN",
                    "detected_at": db_conv.detected_at.isoformat().replace("+00:00", "Z"),
                    "description": f"Today's conversion rate ({round(today_conv_rate*100, 1)}%) dropped below 70% of 7-day average ({round(avg_hist_rate*100, 1)}%)",
                    "suggested_action": db_conv.suggested_action,
                    "metadata": db_conv.anomaly_metadata
                })
            elif db_conv:
                db_conv.resolved_at = now
                await db.commit()
                
    return active_anomalies
