# PROMPT: Create a thorough pytest suite to validate all modular components of the CV detection pipeline, including PosLoader, ReentryBuffer, ZoneClassifier, StaffDetector, and EventEmitter.
# CHANGES MADE: Created test suite covering pipeline business logic and edge cases.

import os
import json
import pytest
import numpy as np
from datetime import datetime, timezone, timedelta
from pipeline.pos_loader import PosLoader
from pipeline.reentry_buffer import ReentryBuffer
from pipeline.zone_classifier import ZoneClassifier
from pipeline.staff_detector import StaffDetector
from pipeline.emit import EventEmitter

# 1. Test POS Loader
def test_pos_loader(tmp_path):
    csv_file = tmp_path / "pos_transactions.csv"
    csv_file.write_text(
        "store_id,transaction_id,timestamp,basket_value_inr\n"
        "STORE_BLR_002,TXN_00441,2026-03-03T14:38:12Z,1240.00\n"
        "STORE_BLR_002,TXN_00442,2026-03-03T14:41:55Z,680.00\n"
    )
    
    loader = PosLoader(str(csv_file))
    txns = loader.get_transactions_for_store("STORE_BLR_002")
    assert len(txns) == 2
    assert txns[0]["transaction_id"] == "TXN_00441"
    assert txns[0]["basket_value_inr"] == 1240.0
    
    # Test correlation checks
    leave_t = datetime.fromisoformat("2026-03-03T14:35:00+00:00")
    assert loader.has_subsequent_pos("STORE_BLR_002", leave_t, window_seconds=300.0) is True
    
    leave_t_late = datetime.fromisoformat("2026-03-03T14:50:00+00:00")
    assert loader.has_subsequent_pos("STORE_BLR_002", leave_t_late, window_seconds=300.0) is False

# 2. Test Re-entry Buffer
def test_reentry_buffer():
    buffer = ReentryBuffer(ttl_seconds=5.0)
    
    # 512-dim mock embeddings
    emb1 = np.ones(512, dtype=np.float32)
    emb1[0] = 5.0 # Distinctive
    
    emb2 = np.ones(512, dtype=np.float32)
    emb2[0] = 5.1 # Extremely close
    
    emb3 = np.zeros(512, dtype=np.float32)
    emb3[10] = 1.0 # Completely different
    
    now = datetime.now(timezone.utc)
    
    buffer.add_exited_visitor("VIS_111", emb1, now)
    
    # Verify close match is recognized
    match = buffer.find_reentry_match(emb2, now, threshold=0.82)
    assert match == "VIS_111"
    
    # Verify completely different match is rejected
    buffer.add_exited_visitor("VIS_222", emb1, now)
    match_diff = buffer.find_reentry_match(emb3, now, threshold=0.82)
    assert match_diff is None
    
    # Test TTL eviction
    future = now + timedelta(seconds=10)
    buffer.clean_expired(future)
    assert len(buffer.buffer) == 0

# 3. Test Zone Classifier
def test_zone_classifier(tmp_path):
    layout_file = tmp_path / "store_layout.json"
    layout_data = {
      "stores": {
        "STORE_BLR_002": {
          "store_id": "STORE_BLR_002",
          "zones": [
            {
              "zone_id": "SKINCARE",
              "zone_name": "Skincare",
              "coordinates": [[10, 10], [50, 10], [50, 50], [10, 50]]
            },
            {
              "zone_id": "BILLING",
              "zone_name": "Billing",
              "coordinates": [[60, 60], [90, 60], [90, 90], [60, 90]],
              "queue_polygon": [[60, 60], [75, 60], [75, 90], [60, 90]]
            }
          ]
        }
      }
    }
    layout_file.write_text(json.dumps(layout_data))
    
    classifier = ZoneClassifier(str(layout_file))
    
    # Centroid (30, 30) is inside SKINCARE zone in 100x100 layout coordinates
    # Frame size 1000x1000 pixels. Centroid (300, 300) -> Normalized to (30, 30)
    res = classifier.classify_centroid("STORE_BLR_002", 300, 300, frame_width=1000, frame_height=1000)
    assert res is not None
    assert res[0] == "SKINCARE"
    
    # Outside zones
    res_out = classifier.classify_centroid("STORE_BLR_002", 990, 10, frame_width=1000, frame_height=1000)
    assert res_out is None
    
    # In billing queue: centroid (650, 750) -> normalized (65, 75) is inside queue_polygon
    assert classifier.is_in_billing_queue("STORE_BLR_002", 650, 750, 1000, 1000) is True
    assert classifier.is_in_billing_queue("STORE_BLR_002", 850, 850, 1000, 1000) is False

# 4. Test Staff Detector
def test_staff_detector():
    detector = StaffDetector()
    
    # Build uniform solid BGR frame
    # Purple/magenta color: R ~ 180, G ~ 30, B ~ 180 (BGR: 180, 30, 180)
    purple_frame = np.full((100, 100, 3), (180, 30, 180), dtype=np.uint8)
    bbox = (0, 0, 100, 100)
    
    is_staff, conf = detector.classify_torso(purple_frame, bbox, "STORE_BLR_002")
    assert is_staff is True
    assert conf > 0.5
    
    # White frame (clearly not purple uniform)
    white_frame = np.full((100, 100, 3), (255, 255, 255), dtype=np.uint8)
    is_staff_w, conf_w = detector.classify_torso(white_frame, bbox, "STORE_BLR_002")
    assert is_staff_w is False

# 5. Test Event Emitter
def test_event_emitter(tmp_path):
    output_dir = tmp_path / "events"
    emitter = EventEmitter(str(output_dir))
    
    now = datetime.now(timezone.utc)
    
    # Emit Entry
    event1 = emitter.emit_event(
        store_id="STORE_BLR_002",
        camera_id="CAM_ENTRY_01",
        visitor_id="VIS_123456",
        event_type="ENTRY",
        timestamp=now
    )
    
    assert event1 is not None
    assert event1["event_type"] == "ENTRY"
    assert event1["metadata"]["session_seq"] == 1
    
    # Emit Dwell (seq increments to 2)
    event2 = emitter.emit_event(
        store_id="STORE_BLR_002",
        camera_id="CAM_ENTRY_01",
        visitor_id="VIS_123456",
        event_type="ZONE_DWELL",
        timestamp=now,
        zone_id="SKINCARE",
        dwell_ms=30000
    )
    assert event2["metadata"]["session_seq"] == 2
    
    # Check that events list file exists and is populated
    jsonl_file = output_dir / "STORE_BLR_002_events.jsonl"
    assert jsonl_file.exists()
    
    lines = jsonl_file.read_text().splitlines()
    assert len(lines) == 2
    parsed_evt = json.loads(lines[0])
    assert parsed_evt["visitor_id"] == "VIS_123456"
    assert parsed_evt["event_type"] == "ENTRY"
