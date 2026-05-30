import json
import os
import uuid
from datetime import datetime
from typing import Dict, Any, Optional
from app.models import EventSchema, EventMetadataSchema
from app.core.logging import logger

class EventEmitter:
    def __init__(self, output_dir: str):
        self.output_dir = output_dir
        # Tracks current session sequence per active visitor_id: { visitor_id: seq_counter }
        self.session_sequences: Dict[str, int] = {}
        os.makedirs(self.output_dir, exist_ok=True)

    def get_next_sequence(self, visitor_id: str) -> int:
        """Increments and returns the session sequence counter for a visitor."""
        seq = self.session_sequences.get(visitor_id, 0) + 1
        self.session_sequences[visitor_id] = seq
        return seq

    def reset_visitor_session(self, visitor_id: str) -> None:
        """Resets the visitor session sequence counter (e.g. on exit)."""
        if visitor_id in self.session_sequences:
            del self.session_sequences[visitor_id]

    def emit_event(
        self,
        store_id: str,
        camera_id: str,
        visitor_id: str,
        event_type: str,
        timestamp: datetime,
        zone_id: Optional[str] = None,
        dwell_ms: int = 0,
        is_staff: bool = False,
        confidence: float = 1.0,
        queue_depth: Optional[int] = None,
        sku_zone: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Constructs, validates, and logs a canonical retail event, appending it to JSONL."""
        
        # Calculate session sequence
        session_seq = self.get_next_sequence(visitor_id)
        
        # Format timestamp to ISO-8601 UTC string format
        timestamp_str = timestamp.isoformat()
        if timestamp_str.endswith("+00:00"):
            timestamp_str = timestamp_str.replace("+00:00", "Z")
            
        # Build raw event object
        event_payload = {
            "event_id": str(uuid.uuid4()),
            "store_id": store_id,
            "camera_id": camera_id,
            "visitor_id": visitor_id,
            "event_type": event_type,
            "timestamp": timestamp_str,
            "zone_id": zone_id,
            "dwell_ms": int(dwell_ms),
            "is_staff": is_staff,
            "confidence": float(confidence),
            "metadata": {
                "queue_depth": queue_depth,
                "sku_zone": sku_zone,
                "session_seq": session_seq
            }
        }
        
        # Validate using Pydantic schema to guarantee compliance
        try:
            validated_event = EventSchema(**event_payload)
            event_dict = validated_event.model_dump(mode="json")
            
            # Append to store-specific JSONL file
            output_filepath = os.path.join(self.output_dir, f"{store_id}_events.jsonl")
            with open(output_filepath, "a", encoding="utf-8") as f:
                f.write(json.dumps(event_dict) + "\n")
                
            # If visitor exits, reset their sequence
            if event_type == "EXIT":
                self.reset_visitor_session(visitor_id)
                
            return event_dict
        except Exception as e:
            logger.error("failed_to_emit_event", payload=event_payload, error=str(e))
            return None
        
    def close_all_sessions(self) -> None:
        """Clears active session cache."""
        self.session_sequences.clear()
        logger.info("event_emitter_sessions_flushed")
 Windy
