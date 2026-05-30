import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Integer, Float, Boolean, DateTime, UniqueConstraint, Index, JSON
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import DeclarativeBase

class Base(DeclarativeBase):
    pass

class DBEvent(Base):
    __tablename__ = "events"
    
    event_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id = Column(String(50), nullable=False)
    camera_id = Column(String(50), nullable=False)
    visitor_id = Column(String(50), nullable=False)
    event_type = Column(String(50), nullable=False)
    timestamp = Column(DateTime(timezone=True), nullable=False)
    zone_id = Column(String(50), nullable=True)
    dwell_ms = Column(Integer, default=0)
    is_staff = Column(Boolean, default=False)
    confidence = Column(Float, default=1.0)
    queue_depth = Column(Integer, nullable=True)
    sku_zone = Column(String(50), nullable=True)
    session_seq = Column(Integer, default=1)
    ingested_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("event_id", name="uq_event_id"),
        Index("idx_store_timestamp", "store_id", "timestamp"),
        Index("idx_visitor", "visitor_id"),
        Index("idx_event_type", "event_type"),
        Index("idx_store_type_timestamp", "store_id", "event_type", "timestamp"),
    )

class DBSession(Base):
    __tablename__ = "sessions"
    
    session_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id = Column(String(50), nullable=False)
    visitor_id = Column(String(50), nullable=False)
    entry_time = Column(DateTime(timezone=True), nullable=False)
    exit_time = Column(DateTime(timezone=True), nullable=True)
    is_staff = Column(Boolean, default=False)
    purchased = Column(Boolean, default=False)
    basket_value_inr = Column(Float, default=0.0)
    zone_sequence = Column(JSON, default=list) # JSONB or standard JSON
    reentry_count = Column(Integer, default=0)

    __table_args__ = (
        Index("idx_sess_store_entry", "store_id", "entry_time"),
        Index("idx_sess_visitor", "visitor_id"),
    )

class DBPosTransaction(Base):
    __tablename__ = "pos_transactions"
    
    transaction_id = Column(String(100), primary_key=True)
    store_id = Column(String(50), nullable=False)
    timestamp = Column(DateTime(timezone=True), nullable=False)
    basket_value_inr = Column(Float, nullable=False)

    __table_args__ = (
        Index("idx_pos_store_time", "store_id", "timestamp"),
    )

class DBAnomaly(Base):
    __tablename__ = "anomalies"
    
    anomaly_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    store_id = Column(String(50), nullable=False)
    anomaly_type = Column(String(50), nullable=False) # BILLING_QUEUE_SPIKE, etc.
    severity = Column(String(20), nullable=False) # INFO, WARN, CRITICAL
    detected_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    suggested_action = Column(String(255), nullable=True)
    anomaly_metadata = Column("metadata", JSON, default=dict)

    __table_args__ = (
        Index("idx_anomaly_store_detected", "store_id", "detected_at"),
    )
