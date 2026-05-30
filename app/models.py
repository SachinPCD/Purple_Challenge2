from enum import Enum
from typing import Optional, List
from pydantic import BaseModel, Field, UUID4, field_validator

class EventType(str, Enum):
    ENTRY = "ENTRY"
    EXIT = "EXIT"
    ZONE_ENTER = "ZONE_ENTER"
    ZONE_EXIT = "ZONE_EXIT"
    ZONE_DWELL = "ZONE_DWELL"
    BILLING_QUEUE_JOIN = "BILLING_QUEUE_JOIN"
    BILLING_QUEUE_ABANDON = "BILLING_QUEUE_ABANDON"
    REENTRY = "REENTRY"

class EventMetadataSchema(BaseModel):
    queue_depth: Optional[int] = Field(default=None, description="Only populated for BILLING_QUEUE_JOIN events")
    sku_zone: Optional[str] = Field(default=None, description="Zone label from store_layout.json")
    session_seq: int = Field(default=1, description="Ordinal position of this event in the visitor's session")

class EventSchema(BaseModel):
    event_id: UUID4 = Field(description="UUID-v4 string globally unique")
    store_id: str = Field(description="Store ID, e.g. STORE_BLR_002")
    camera_id: str = Field(description="Camera ID, e.g. CAM_ENTRY_01")
    visitor_id: str = Field(description="Unique visitor visit session token, format VIS_xxxxxx")
    event_type: EventType = Field(description="One of the 8 canonical event types")
    timestamp: str = Field(description="ISO-8601 UTC string (clip_start_utc + frame_offset)")
    zone_id: Optional[str] = Field(default=None, description="Target zone, null for ENTRY and EXIT")
    dwell_ms: int = Field(default=0, description="Dwell duration, 0 for instantaneous events")
    is_staff: bool = Field(default=False, description="Must be set by detection model classification")
    confidence: float = Field(default=1.0, description="Float 0.0 - 1.0 confidence score")
    metadata: EventMetadataSchema = Field(default_factory=EventMetadataSchema)

    @field_validator("confidence")
    @classmethod
    def validate_confidence(cls, v: float) -> float:
        if not (0.0 <= v <= 1.0):
            raise ValueError("Confidence must be a float between 0.0 and 1.0 inclusive")
        return v

    @field_validator("dwell_ms")
    @classmethod
    def validate_dwell_ms(cls, v: int) -> int:
        if v < 0:
            raise ValueError("Dwell time in milliseconds must be a non-negative integer")
        return v

class IngestRequestPayload(BaseModel):
    events: List[EventSchema]

class IngestErrorDetailSchema(BaseModel):
    event_id: str
    reason: str

class IngestResponseSchema(BaseModel):
    accepted: int
    rejected: int
    duplicates: int
    errors: List[IngestErrorDetailSchema] = []
