import json
import os
from typing import Dict, Any, List, Tuple, Optional
from shapely.geometry import Point, Polygon
from app.core.logging import logger

class ZoneClassifier:
    def __init__(self, layout_path: str):
        self.layout_path = layout_path
        # Dictionary structure: { store_id: { zone_id: { "polygon": Polygon, "sku_zone": str, "queue_polygon": Optional[Polygon] } } }
        self.stores_zones: Dict[str, Dict[str, Any]] = {}
        self.load_layout()

    def load_layout(self) -> None:
        """Loads store layout definitions and constructs Shapely polygons for zone intersections."""
        if not os.path.exists(self.layout_path):
            logger.warn("store_layout_file_missing", path=self.layout_path)
            return

        try:
            with open(self.layout_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                
            stores_data = data.get("stores", {})
            for store_id, store_info in stores_data.items():
                self.stores_zones[store_id] = {}
                zones = store_info.get("zones", [])
                
                for zone in zones:
                    zone_id = zone["zone_id"]
                    coords = zone.get("coordinates", [])
                    sku_zone = zone.get("sku_zone")
                    
                    if len(coords) < 3:
                        logger.error("invalid_zone_coordinates", store_id=store_id, zone_id=zone_id, coords=coords)
                        continue
                        
                    poly = Polygon(coords)
                    
                    # Optional queue polygon for billing zone
                    queue_poly = None
                    queue_coords = zone.get("queue_polygon")
                    if queue_coords and len(queue_coords) >= 3:
                        queue_poly = Polygon(queue_coords)

                    self.stores_zones[store_id][zone_id] = {
                        "polygon": poly,
                        "sku_zone": sku_zone,
                        "queue_polygon": queue_poly
                    }
            logger.info("store_layouts_loaded", stores=list(self.stores_zones.keys()))
        except Exception as e:
            logger.error("failed_to_load_store_layout", path=self.layout_path, error=str(e))

    def classify_centroid(self, store_id: str, cx: float, cy: float, frame_width: int = 1920, frame_height: int = 1080) -> Optional[Tuple[str, Optional[str]]]:
        """Maps frame pixel centroid to zone_id and its sku_zone from store_layout.json."""
        if store_id not in self.stores_zones:
            return None

        # Check if coordinates in layout look like percentage coordinates (0 to 100)
        # We can dynamically inspect the bounds of the first polygon in the store layout
        is_normalized_layout = True
        for zone_info in self.stores_zones[store_id].values():
            minx, miny, maxx, maxy = zone_info["polygon"].bounds
            if maxx > 100.0 or maxy > 100.0:
                is_normalized_layout = False
                break

        # If layout coordinates are normalized, we map current pixel coordinates to normalized 0-100 coordinates
        if is_normalized_layout:
            eval_x = (cx / frame_width) * 100.0
            eval_y = (cy / frame_height) * 100.0
        else:
            eval_x = cx
            eval_y = cy

        point = Point(eval_x, eval_y)

        # Check zone intersections
        for zone_id, zone_info in self.stores_zones[store_id].items():
            if zone_info["polygon"].contains(point):
                return zone_id, zone_info["sku_zone"]

        return None

    def is_in_billing_queue(self, store_id: str, cx: float, cy: float, frame_width: int = 1920, frame_height: int = 1080) -> bool:
        """Determines if a visitor centroid falls within the dedicated billing queue polygon."""
        if store_id not in self.stores_zones:
            return False

        # Determine normalized status
        is_normalized_layout = True
        for zone_info in self.stores_zones[store_id].values():
            minx, miny, maxx, maxy = zone_info["polygon"].bounds
            if maxx > 100.0 or maxy > 100.0:
                is_normalized_layout = False
                break

        if is_normalized_layout:
            eval_x = (cx / frame_width) * 100.0
            eval_y = (cy / frame_height) * 100.0
        else:
            eval_x = cx
            eval_y = cy

        point = Point(eval_x, eval_y)

        # Find billing zone
        billing_zone = self.stores_zones[store_id].get("BILLING")
        if billing_zone and billing_zone["queue_polygon"]:
            return billing_zone["queue_polygon"].contains(point)

        return False
