import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any
from sqlalchemy import select, update, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.db_models import DBSession, DBEvent, DBPosTransaction
from app.models import EventSchema
from app.core.logging import logger

async def upsert_session_from_event(db: AsyncSession, event: EventSchema) -> None:
    """
    Asynchronously builds and aggregates sessions from incoming behavior events.
    Enforces the single-source-of-truth business rules:
      - On ENTRY / REENTRY: INSERT a new session row.
      - On EXIT: UPDATE the session's exit_time.
      - On ZONE_ENTER: Append zone_id to session zone_sequence JSON list.
      - On billing/POS match: Correlates transactions to set purchased=True.
    """
    store_id = event.store_id
    visitor_id = event.visitor_id
    event_type = event.event_type.value
    timestamp = datetime.fromisoformat(event.timestamp.replace("Z", "+00:00"))
    
    # 1. Handle ENTRY and REENTRY -> Create new session
    if event_type in ["ENTRY", "REENTRY"]:
        # Query total historical sessions to compute reentry_count
        stmt = select(func.count(DBSession.session_id)).where(
            DBSession.visitor_id == visitor_id,
            DBSession.store_id == store_id
        )
        res = await db.execute(stmt)
        reentry_count = res.scalar() or 0
        
        new_session = DBSession(
            session_id=uuid.uuid4(),
            store_id=store_id,
            visitor_id=visitor_id,
            entry_time=timestamp,
            exit_time=None,
            is_staff=event.is_staff,
            purchased=False,
            basket_value_inr=0.0,
            zone_sequence=[],
            reentry_count=reentry_count
        )
        db.add(new_session)
        await db.commit()
        logger.info("session_created", visitor_id=visitor_id, session_id=str(new_session.session_id), type=event_type)
        return

    # 2. For other events, we operate on the current active session
    # Active session is the one with the latest entry_time and exit_time is None (or latest entry_time if exited)
    stmt = select(DBSession).where(
        DBSession.visitor_id == visitor_id,
        DBSession.store_id == store_id
    ).order_by(DBSession.entry_time.desc()).limit(1)
    
    res = await db.execute(stmt)
    active_sess: Optional[DBSession] = res.scalar_one_or_none()
    
    if not active_sess:
        # Fallback if ENTRY event was missing/delayed: create session retroactively
        active_sess = DBSession(
            session_id=uuid.uuid4(),
            store_id=store_id,
            visitor_id=visitor_id,
            entry_time=timestamp,
            exit_time=None,
            is_staff=event.is_staff,
            purchased=False,
            basket_value_inr=0.0,
            zone_sequence=[],
            reentry_count=0
        )
        db.add(active_sess)
        await db.commit()
        
    # 3. Handle EXIT event -> Update exit_time
    if event_type == "EXIT":
        active_sess.exit_time = timestamp
        await db.commit()
        logger.info("session_closed", visitor_id=visitor_id, session_id=str(active_sess.session_id))
        return

    # 4. Handle ZONE_ENTER -> Append to zone sequence
    if event_type == "ZONE_ENTER" and event.zone_id:
        current_seq = list(active_sess.zone_sequence or [])
        # Avoid duplicate consecutive zones (e.g. entering SKINCARE twice sequentially)
        if not current_seq or current_seq[-1] != event.zone_id:
            current_seq.append(event.zone_id)
            active_sess.zone_sequence = current_seq
            await db.commit()
            
    # 5. Handle POS Correlation Check
    # "A visitor who was in the billing zone in the 5-minute window BEFORE a transaction timestamp counts..."
    # If the customer is currently in the BILLING zone, check if there is an unmatched POS transaction at this store
    # occurring in the window [timestamp, timestamp + 5 minutes]
    if event.zone_id == "BILLING" and not active_sess.purchased and not event.is_staff:
        # Query POS Transactions
        window_end = timestamp + timedelta(minutes=5)
        pos_stmt = select(DBPosTransaction).where(
            DBPosTransaction.store_id == store_id,
            DBPosTransaction.timestamp >= timestamp,
            DBPosTransaction.timestamp <= window_end
        ).order_by(DBPosTransaction.timestamp.asc()).limit(1)
        
        pos_res = await db.execute(pos_stmt)
        pos_txn: Optional[DBPosTransaction] = pos_res.scalar_one_or_none()
        
        if pos_txn:
            active_sess.purchased = True
            active_sess.basket_value_inr = pos_txn.basket_value_inr
            await db.commit()
            logger.info("pos_transaction_correlated", visitor_id=visitor_id, session_id=str(active_sess.session_id), tx_id=pos_txn.transaction_id, val=pos_txn.basket_value_inr)
