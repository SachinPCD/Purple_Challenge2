import cv2
import numpy as np
from typing import Dict, Any, List, Tuple

class StaffDetector:
    def __init__(self, staff_colors_config: Dict[str, Any] = None):
        """
        Initializes the staff detector.
        staff_colors_config maps store_id to a list of HSV range dicts:
        {
          "STORE_BLR_002": [
             {"low": [120, 40, 40], "high": [160, 255, 255]} # Typical Purple range in OpenCV
          ]
        }
        """
        self.config = staff_colors_config or {}
        # Set default Purple HSV range (OpenCV H is 0-180, S is 0-255, V is 0-255)
        # Purplle brand color is bright purple/magenta. H ~ 130-165.
        self.default_ranges = [
            {"low": np.array([125, 40, 40]), "high": np.array([165, 255, 255])}
        ]

    def classify_torso(self, frame: np.ndarray, bbox: Tuple[int, int, int, int], store_id: str) -> Tuple[bool, float]:
        """
        Analyzes the torso region of a cropped person box to check for staff uniform matches.
        Returns:
            (is_staff: bool, confidence: float)
        """
        x1, y1, x2, y2 = [int(coord) for coord in bbox]
        h = y2 - y1
        w = x2 - x1

        if h <= 0 or w <= 0:
            return False, 0.0

        # Crop the torso region: upper 15% to 55% of the bounding box height
        torso_y1 = y1 + int(h * 0.15)
        torso_y2 = y1 + int(h * 0.55)
        torso_x1 = x1 + int(w * 0.1)
        torso_x2 = x1 + int(w * 0.9)

        # Handle boundaries
        fh, fw = frame.shape[:2]
        torso_y1 = max(0, min(torso_y1, fh - 1))
        torso_y2 = max(0, min(torso_y2, fh - 1))
        torso_x1 = max(0, min(torso_x1, fw - 1))
        torso_x2 = max(0, min(torso_x2, fw - 1))

        if (torso_y2 - torso_y1) <= 0 or (torso_x2 - torso_x1) <= 0:
            return False, 0.0

        torso_crop = frame[torso_y1:torso_y2, torso_x1:torso_x2]
        hsv_torso = cv2.cvtColor(torso_crop, cv2.COLOR_BGR2HSV)

        # Get HSV ranges for this store or fallback to default
        ranges = []
        if store_id in self.config:
            for r in self.config[store_id]:
                ranges.append({
                    "low": np.array(r["low"]),
                    "high": np.array(r["high"])
                })
        else:
            ranges = self.default_ranges

        # Count matching pixels for any configured color range
        total_pixels = hsv_torso.shape[0] * hsv_torso.shape[1]
        matching_pixels = 0

        for r in ranges:
            mask = cv2.inRange(hsv_torso, r["low"], r["high"])
            matching_pixels += cv2.countNonZero(mask)

        # Calculate ratio of uniform-colored pixels in torso region
        uniform_ratio = matching_pixels / total_pixels

        # If > 35% of the torso matches the uniform range, classify as staff
        is_staff = uniform_ratio > 0.35
        
        # Scale confidence based on closeness to thresholds
        if is_staff:
            confidence = min(1.0, 0.5 + (uniform_ratio - 0.35) * 0.77)
        else:
            confidence = min(1.0, 1.0 - uniform_ratio)

        return is_staff, float(confidence)
