import csv
import os
from datetime import datetime, timezone
from typing import List, Dict, Any

class PosLoader:
    def __init__(self, csv_path: str):
        self.csv_path = csv_path
        self.transactions: List[Dict[str, Any]] = []
        self.load_transactions()

    def load_transactions(self) -> None:
        """Loads and parses transactions from the POS CSV file into memory."""
        if not os.path.exists(self.csv_path):
            print(f"[PosLoader] Warning: POS CSV not found at {self.csv_path}")
            return
        
        try:
            with open(self.csv_path, mode="r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    # Strip spaces from keys and values
                    clean_row = {k.strip(): v.strip() for k, v in row.items()}
                    
                    try:
                        timestamp_str = clean_row["timestamp"]
                        # Support both Z and offset timestamps
                        if timestamp_str.endswith("Z"):
                            timestamp_str = timestamp_str[:-1] + "+00:00"
                        
                        dt = datetime.fromisoformat(timestamp_str)
                        # Ensure timezone-aware UTC
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        else:
                            dt = dt.astimezone(timezone.utc)
                        
                        self.transactions.append({
                            "store_id": clean_row["store_id"],
                            "transaction_id": clean_row["transaction_id"],
                            "timestamp": dt,
                            "basket_value_inr": float(clean_row["basket_value_inr"])
                        })
                    except Exception as e:
                        print(f"[PosLoader] Error parsing row {clean_row}: {e}")
            
            # Sort transactions by timestamp for fast querying
            self.transactions.sort(key=lambda x: x["timestamp"])
            print(f"[PosLoader] Loaded {len(self.transactions)} POS transactions successfully.")
        except Exception as e:
            print(f"[PosLoader] Failed to read transactions: {e}")

    def get_transactions_for_store(self, store_id: str) -> List[Dict[str, Any]]:
        """Filters and returns transactions belonging to a specific store."""
        return [t for t in self.transactions if t["store_id"] == store_id]

    def has_subsequent_pos(self, store_id: str, leave_time: datetime, window_seconds: float = 300.0) -> bool:
        """Checks if there is a POS transaction at the store within the window [leave_time, leave_time + window_seconds]."""
        for t in self.transactions:
            if t["store_id"] != store_id:
                continue
            delta = (t["timestamp"] - leave_time).total_seconds()
            if 0 <= delta <= window_seconds:
                return True
        return False

    def find_matching_pos(self, store_id: str, visit_time: datetime, window_seconds: float = 300.0) -> Optional[Dict[str, Any]]:
        """Finds any transaction that occurred within window_seconds after visit_time at the store."""
        for t in self.transactions:
            if t["store_id"] != store_id:
                continue
            delta = (t["timestamp"] - visit_time).total_seconds()
            if 0 <= delta <= window_seconds:
                return t
        return None
