import os
import argparse
import sys
import glob
from datetime import datetime, timedelta, timezone
import cv2
import numpy as np
from ultralytics import YOLO

from app.core.config import settings
from app.core.logging import logger
from pipeline.pos_loader import PosLoader
from pipeline.zone_classifier import ZoneClassifier
from pipeline.staff_detector import StaffDetector
from pipeline.reentry_buffer import ReentryBuffer
from pipeline.tracker import TrackerReID
from pipeline.emit import EventEmitter

def parse_clip_filename(filename: str) -> tuple[str, str, datetime]:
    """
    Parses clip filename to extract store_id, camera_id, and clip start timestamp.
    Pattern: STORE_XXX_CAM_YYY_YYYYMMDDTHHMMSSZ.mp4 or standard STORE_XXX_CAM_YYY.mp4
    """
    base = os.path.splitext(os.path.basename(filename))[0]
    parts = base.split("_")
    
    store_id = "STORE_BLR_002"
    camera_id = "CAM_ENTRY_01"
    clip_start = datetime.now(timezone.utc) - timedelta(hours=1) # Default to 1 hour ago
    
    # Simple search for patterns
    for i, part in enumerate(parts):
        if part.startswith("STORE"):
            if i + 1 < len(parts):
                store_id = f"{parts[i]}_{parts[i+1]}"
        elif part.startswith("CAM"):
            if i + 1 < len(parts):
                camera_id = f"{parts[i]}_{parts[i+1]}"
                
    # Look for ISO timestamp like 20260303T142000
    for part in parts:
        if "T" in part and len(part) >= 15:
            try:
                # Remove trailing 'Z' if present
                clean_part = part
                if clean_part.endswith("Z"):
                    clean_part = clean_part[:-1]
                dt = datetime.strptime(clean_part, "%Y%m%dT%H%M%S")
                clip_start = dt.replace(tzinfo=timezone.utc)
            except Exception:
                pass
                
    return store_id, camera_id, clip_start

def main():
    parser = argparse.ArgumentParser(description="Apex Retail Store CV Detection Pipeline")
    parser.add_argument("--clips", default=os.getenv("CLIPS_DIR", "./data/clips"), help="Directory containing CCTV clips")
    parser.add_argument("--output", default=os.getenv("EVENTS_OUTPUT_DIR", "./data/events"), help="Directory to save JSONL output events")
    args = parser.parse_args()

    logger.info("cv_pipeline_starting", clips_dir=args.clips, output_dir=args.output)
    
    # 1. Load store configuration layouts and POS transactions
    layout_path = os.getenv("STORE_LAYOUT_PATH", "./data/store_layout.json")
    pos_path = os.getenv("POS_CSV_PATH", "./data/pos_transactions.csv")
    
    classifier = ZoneClassifier(layout_path)
    pos_loader = PosLoader(pos_path)
    staff_detector = StaffDetector()
    reentry_buffer = ReentryBuffer(ttl_seconds=300)
    tracker = TrackerReID(use_gpu=False)
    emitter = EventEmitter(args.output)
    
    # Load YOLOv8m (downloads automatically on first load)
    try:
        model = YOLO("yolov8m.pt")
        logger.info("yolo_model_loaded_successfully")
    except Exception as e:
        logger.critical("failed_to_load_yolo_model", error=str(e))
        sys.exit(1)

    # Find all mp4 files in clips directory
    clip_pattern = os.path.join(args.clips, "*.mp4")
    clips = glob.glob(clip_pattern)
    
    if not clips:
        logger.warn("no_clips_found_in_directory", clips_dir=args.clips)
        # Verify scaffold doesn't crash on empty directories
        print("[Pipeline] No clips found to process. Standing by.")
        return

    logger.info("clips_discovered", count=len(clips), files=clips)

    for clip_path in clips:
        store_id, camera_id, clip_start = parse_clip_filename(clip_path)
        logger.info("processing_clip_started", path=clip_path, store_id=store_id, camera_id=camera_id)
        
        cap = cv2.VideoCapture(clip_path)
        if not cap.isOpened():
            logger.error("failed_to_open_video_file", path=clip_path)
            continue
            
        fps = cap.get(cv2.CAP_PROP_FPS) or 15.0
        frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1920
        frame_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 1080
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        
        # Track state variables
        # Map: visitor_id -> current_zone_id
        active_visitor_zones: dict[str, Optional[str]] = {}
        # Map: (visitor_id, zone_id) -> zone_entry_timestamp
        zone_entry_timestamps: dict[tuple[str, str], datetime] = {}
        # Map: (visitor_id, zone_id) -> last_dwell_emitted_timestamp
        last_dwell_emitted: dict[tuple[str, str], datetime] = {}
        # Map: track_id -> first_seen_y_coordinate
        track_initial_y: dict[int, float] = {}
        # Map: track_id -> last_seen_y_coordinate
        track_last_y: dict[int, float] = {}
        # Set of visitor ids that are classified as staff
        staff_ids: set[str] = set()
        
        # Queue state tracking
        visitors_in_queue: set[str] = set()
        
        frame_index = 0
        frame_skip = 3 # Process 1 out of 3 frames to hit target speed (3-5x realtime)

        while True:
            ret, frame = cap.read()
            if not ret:
                break
                
            if frame_index % frame_skip != 0:
                frame_index += 1
                continue
                
            # Compute current frame UTC timestamp
            elapsed_seconds = frame_index / fps
            frame_time = clip_start + timedelta(seconds=elapsed_seconds)
            
            # Run YOLOv8m detection & tracking via ByteTrack
            # class=0 is 'person' only
            results = model.track(
                frame,
                persist=True,
                classes=[0],
                conf=0.35,
                verbose=False
            )
            
            if len(results) == 0 or results[0].boxes is None or results[0].boxes.id is None:
                frame_index += 1
                continue
                
            boxes = results[0].boxes
            track_ids = boxes.id.int().cpu().tolist()
            coordinates = boxes.xyxy.cpu().tolist()
            confidences = boxes.conf.cpu().tolist()
            
            # Build current list of centroids in the queue polygon to calculate queue_depth
            current_queue_visitor_ids = set()
            
            for i, track_id in enumerate(track_ids):
                bbox = coordinates[i]
                conf = confidences[i]
                
                # Compute centroid
                cx = (bbox[0] + bbox[2]) / 2.0
                cy = (bbox[1] + bbox[3]) / 2.0
                
                # 1. Torso Color-based Staff Detection (HSV)
                # First check if track is already registered as staff
                # If new track: run classifier and persist decision
                temp_visitor_id = tracker.track_to_visitor.get((camera_id, track_id))
                is_staff = False
                staff_conf = 1.0
                if temp_visitor_id in staff_ids:
                    is_staff = True
                else:
                    is_staff, staff_conf = staff_detector.classify_torso(frame, bbox, store_id)
                
                # 2. Extract Re-ID Embedding (OSNet 512-dim)
                embedding = tracker.extract_embedding(frame, bbox)
                
                # 3. Retrieve global unique visitor token (handles re-entry sliding buffer query)
                visitor_id, is_new_entry, is_reentry = tracker.get_visitor_id(
                    camera_id=camera_id,
                    track_id=track_id,
                    embedding=embedding,
                    reentry_buffer_func=reentry_buffer.find_reentry_match,
                    current_time=frame_time
                )
                
                if is_staff:
                    staff_ids.add(visitor_id)
                
                # 4. Entry Threshold Crossing Logic (ENTRY and EXIT)
                # We define the threshold line at 50% of the frame height
                threshold_y = 0.5 * frame_height
                
                if track_id not in track_initial_y:
                    track_initial_y[track_id] = cy
                    track_last_y[track_id] = cy
                    
                    # Emit new entry if confirmed
                    if is_new_entry:
                        emitter.emit_event(
                            store_id=store_id,
                            camera_id=camera_id,
                            visitor_id=visitor_id,
                            event_type="ENTRY",
                            timestamp=frame_time,
                            is_staff=is_staff,
                            confidence=conf
                        )
                    elif is_reentry:
                        emitter.emit_event(
                            store_id=store_id,
                            camera_id=camera_id,
                            visitor_id=visitor_id,
                            event_type="REENTRY",
                            timestamp=frame_time,
                            is_staff=is_staff,
                            confidence=conf
                        )
                else:
                    # Check crossing direction
                    prev_y = track_last_y[track_id]
                    track_last_y[track_id] = cy
                    
                    if "CAM_ENTRY" in camera_id:
                        # Top-to-Bottom crossing -> Inbound door ENTRY
                        if prev_y < threshold_y and cy >= threshold_y:
                            # Verify if we haven't already emitted entry
                            # Emit ENTRY
                            emitter.emit_event(
                                store_id=store_id,
                                camera_id=camera_id,
                                visitor_id=visitor_id,
                                event_type="ENTRY",
                                timestamp=frame_time,
                                is_staff=is_staff,
                                confidence=conf
                            )
                        # Bottom-to-Top crossing -> Outbound door EXIT
                        elif prev_y > threshold_y and cy <= threshold_y:
                            # Emit EXIT
                            emitter.emit_event(
                                store_id=store_id,
                                camera_id=camera_id,
                                visitor_id=visitor_id,
                                event_type="EXIT",
                                timestamp=frame_time,
                                is_staff=is_staff,
                                confidence=conf
                            )
                            # Cache in Re-entry Embedding TTL buffer
                            last_emb = tracker.remove_active_visitor(visitor_id)
                            if last_emb is not None:
                                reentry_buffer.add_exited_visitor(visitor_id, last_emb, frame_time)
                
                # 5. Zone Classifier intersections (ZONE_ENTER / ZONE_EXIT / ZONE_DWELL)
                zone_res = classifier.classify_centroid(store_id, cx, cy, frame_width, frame_height)
                prev_zone = active_visitor_zones.get(visitor_id)
                
                if zone_res:
                    zone_id, sku_zone = zone_res
                    
                    if prev_zone != zone_id:
                        # If left previous zone, emit exit
                        if prev_zone:
                            # Calculate dwell in previous zone
                            entry_t = zone_entry_timestamps.get((visitor_id, prev_zone), frame_time)
                            dwell_ms = int((frame_time - entry_t).total_seconds() * 1000)
                            
                            emitter.emit_event(
                                store_id=store_id,
                                camera_id=camera_id,
                                visitor_id=visitor_id,
                                event_type="ZONE_EXIT",
                                timestamp=frame_time,
                                zone_id=prev_zone,
                                dwell_ms=dwell_ms,
                                is_staff=is_staff,
                                confidence=conf
                            )
                            
                        # Enter new zone
                        active_visitor_zones[visitor_id] = zone_id
                        zone_entry_timestamps[(visitor_id, zone_id)] = frame_time
                        last_dwell_emitted[(visitor_id, zone_id)] = frame_time
                        
                        emitter.emit_event(
                            store_id=store_id,
                            camera_id=camera_id,
                            visitor_id=visitor_id,
                            event_type="ZONE_ENTER",
                            timestamp=frame_time,
                            zone_id=zone_id,
                            is_staff=is_staff,
                            confidence=conf,
                            sku_zone=sku_zone
                        )
                    else:
                        # Dwell tracking in current zone (Emit every 30s)
                        entry_t = zone_entry_timestamps.get((visitor_id, zone_id), frame_time)
                        last_dwell_t = last_dwell_emitted.get((visitor_id, zone_id), frame_time)
                        
                        cumulative_dwell = int((frame_time - entry_t).total_seconds() * 1000)
                        since_last_dwell_emit = (frame_time - last_dwell_t).total_seconds()
                        
                        # Trigger dwell emission every 30 seconds
                        if since_last_dwell_emit >= 30.0:
                            emitter.emit_event(
                                store_id=store_id,
                                camera_id=camera_id,
                                visitor_id=visitor_id,
                                event_type="ZONE_DWELL",
                                timestamp=frame_time,
                                zone_id=zone_id,
                                dwell_ms=cumulative_dwell,
                                is_staff=is_staff,
                                confidence=conf,
                                sku_zone=sku_zone
                            )
                            last_dwell_emitted[(visitor_id, zone_id)] = frame_time
                else:
                    # Centroid left all zones
                    if prev_zone:
                        entry_t = zone_entry_timestamps.get((visitor_id, prev_zone), frame_time)
                        dwell_ms = int((frame_time - entry_t).total_seconds() * 1000)
                        
                        emitter.emit_event(
                            store_id=store_id,
                            camera_id=camera_id,
                            visitor_id=visitor_id,
                            event_type="ZONE_EXIT",
                            timestamp=frame_time,
                            zone_id=prev_zone,
                            dwell_ms=dwell_ms,
                            is_staff=is_staff,
                            confidence=conf
                        )
                        active_visitor_zones[visitor_id] = None
                
                # 6. Checkout Queue Dynamics (JOIN / ABANDON)
                if "CAM_BILLING" in camera_id:
                    in_queue = classifier.is_in_billing_queue(store_id, cx, cy, frame_width, frame_height)
                    if in_queue and not is_staff:
                        current_queue_visitor_ids.add(visitor_id)
                        
            # Queue Join / Abandon analysis
            if "CAM_BILLING" in camera_id:
                # current queue depth is len(current_queue_visitor_ids)
                current_depth = len(current_queue_visitor_ids)
                
                # Check for new joins
                for vid in current_queue_visitor_ids:
                    if vid not in visitors_in_queue:
                        # Joined queue!
                        visitors_in_queue.add(vid)
                        
                        # Populate queue depth only if queue depth > 0 (including themselves, so depth >= 1)
                        emitter.emit_event(
                            store_id=store_id,
                            camera_id=camera_id,
                            visitor_id=vid,
                            event_type="BILLING_QUEUE_JOIN",
                            timestamp=frame_time,
                            zone_id="BILLING",
                            is_staff=False,
                            queue_depth=current_depth
                        )
                        
                # Check for queue departures
                departed_visitors = visitors_in_queue - current_queue_visitor_ids
                for vid in departed_visitors:
                    visitors_in_queue.remove(vid)
                    
                    # Verify conversion with POS Loader
                    # If no POS transaction exists in the 5 minutes following queue leave, emit ABANDON
                    has_txn = pos_loader.has_subsequent_pos(store_id, frame_time, window_seconds=300.0)
                    if not has_txn:
                        emitter.emit_event(
                            store_id=store_id,
                            camera_id=camera_id,
                            visitor_id=vid,
                            event_type="BILLING_QUEUE_ABANDON",
                            timestamp=frame_time,
                            zone_id="BILLING",
                            is_staff=False
                        )

            frame_index += 1
            
        cap.release()
        logger.info("processing_clip_completed", path=clip_path, store_id=store_id, camera_id=camera_id)

    emitter.close_all_sessions()
    logger.info("cv_pipeline_fully_executed")

if __name__ == "__main__":
    main()
