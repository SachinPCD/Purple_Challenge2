from typing import List, Dict, Any, Tuple
from datetime import datetime, timezone
import json
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db_models import DBEvent
from app.models import EventSchema, IngestResponseSchema, IngestErrorDetailSchema
from app.services.sessions import upsert_session_from_event
from app.core.redis_client import redis_client
from app.core.logging import logger

async def ingest_batch_events(db: AsyncSession, raw_events: List[Dict[str, Any]]) -> IngestResponseSchema:
    """
    Ingests and processes a batch of events with strict schema validation and partial success.
    Performs fast deduplication against existing database event IDs.
    Updates real-time hot metrics in Redis and publishes to the SSE stream.
    """
    accepted = 0
    rejected = 0
    duplicates = 0
    errors: List[IngestErrorDetailSchema] = []
    
    validated_events: List[EventSchema] = []
    
    # 1. Parse and validate each raw event payload with Pydantic
    for index, raw in enumerate(raw_events):
        try:
            event = EventSchema(**raw)
            validated_events.append(event)
        except Exception as e:
            rejected += 1
            # Retrieve event_id if present, else use index indicator
            eid = str(raw.get("event_id", f"index_{index}"))
            errors.append(IngestErrorDetailSchema(
                event_id=eid,
                reason=f"Validation failed: {str(e)}"
            ))
            
    if not validated_events:
        return IngestResponseSchema(
            accepted=accepted,
            rejected=rejected,
            duplicates=duplicates,
            errors=errors
        )
        
    # 2. Query database to find which validated event IDs are already registered (Fast Deduplication)
    validated_ids = [e.event_id for e in validated_events]
    stmt = select(DBEvent.event_id).where(DBEvent.event_id.in_(validated_ids))
    res = await db.execute(stmt)
    existing_ids = {row[0] for row in res.all()}
    
    # 3. Process non-duplicate events
    for event in validated_events:
        if event.event_id in existing_ids:
            duplicates += 1
            errors.append(IngestErrorDetailSchema(
                event_id=str(event.event_id),
                reason="Duplicate event_id detected"
            ))
            continue
            
        # Convert Pydantic event to SQLAlchemy DBEvent model
        db_event = DBEvent(
            event_id=event.event_id,
            store_id=event.store_id,
            camera_id=event.camera_id,
            visitor_id=event.visitor_id,
            event_type=event.event_type.value,
            timestamp=datetime.fromisoformat(event.timestamp.replace("Z", "+00:00")),
            zone_id=event.zone_id,
            dwell_ms=event.dwell_ms,
            is_staff=event.is_staff,
            confidence=event.confidence,
            queue_depth=event.metadata.queue_depth,
            sku_zone=event.metadata.sku_zone,
            session_seq=event.metadata.session_seq
        )
        
        try:
            # Insert into database
            db.add(db_event)
            await db.commit()
            
            # Upsert corresponding session metrics
            await upsert_session_from_event(db, event)
            
            # Update Redis counters (hot metrics)
            await update_redis_hot_metrics(event)
            
            accepted += 1
        except Exception as e:
            await db.rollback()
            rejected += 1
            errors.append(IngestErrorDetailSchema(
                event_id=str(event.event_id),
                reason=f"Database write failure: {str(e)}"
            ))
            
    return IngestResponseSchema(
        accepted=accepted,
        rejected=rejected,
        duplicates=duplicates,
        errors=errors
    )

async def update_redis_hot_metrics(event: EventSchema) -> None:
    """Updates active counts in Redis cache and publishes events to pub/sub channels."""
    store_id = event.store_id
    event_type = event.event_type.value
    
    # 1. Update last event timestamp for feed health
    await redis_client.set(f"store:{store_id}:last_event_ts", event.timestamp)
    
    # 2. Increment active visitors today (if entry and not staff)
    if event_type == "ENTRY" and not event.is_staff:
        # Save in a Set to prevent session double counting
        await redis_client.sadd(f"store:{store_id}:visitors_today", event.visitor_id)
        
    # 3. Live queue depth tracking
    if event_type == "BILLING_QUEUE_JOIN" and event.metadata.queue_depth is not None:
        await redis_client.set(f"store:{store_id}:queue_depth", event.metadata.queue_depth)
    elif event_type == "BILLING_QUEUE_ABANDON" or (event_type == "ZONE_EXIT" and event.zone_id == "BILLING"):
        # Decrement queue depth safely
        current = await redis_client.get(f"store:{store_id}:queue_depth")
        if current and int(current) > 0:
            await redis_client.decr(f"store:{store_id}:queue_depth")

    # 4. Publish to pubsub stream channel for dashboard SSE updates
    event_payload = event.model_dump_json()
    await redis_client.publish(f"store:{store_id}:events", event_payload)
