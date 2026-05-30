from datetime import datetime, timezone
import numpy as np
from typing import Dict, Any, Optional

class ReentryBuffer:
    def __init__(self, ttl_seconds: float = 300.0):
        self.ttl_seconds = ttl_seconds
        # Dictionary structure: { visitor_id: { "embedding": np.ndarray, "exit_time": datetime } }
        self.buffer: Dict[str, Dict[str, Any]] = {}

    def add_exited_visitor(self, visitor_id: str, embedding: np.ndarray, exit_time: datetime) -> None:
        """Stores exited visitor embeddings to allow re-entry validation."""
        # Ensure embedding is a 1D numpy array
        emb = np.array(embedding, dtype=np.float32).flatten()
        # L2 normalization for faster cosine similarity via dot product
        norm = np.linalg.norm(emb)
        if norm > 0:
            emb = emb / norm
            
        self.buffer[visitor_id] = {
            "embedding": emb,
            "exit_time": exit_time
        }

    def find_reentry_match(self, query_embedding: np.ndarray, current_time: datetime, threshold: float = 0.82) -> Optional[str]:
        """Compares a new entry embedding against recently exited visitors to check for re-entry."""
        self.clean_expired(current_time)
        
        q_emb = np.array(query_embedding, dtype=np.float32).flatten()
        q_norm = np.linalg.norm(q_emb)
        if q_norm > 0:
            q_emb = q_emb / q_norm
        else:
            return None

        best_match_id = None
        best_sim = -1.0

        for visitor_id, info in self.buffer.items():
            stored_emb = info["embedding"]
            # Cosine similarity is simple dot product due to L2 normalization
            similarity = float(np.dot(q_emb, stored_emb))
            
            if similarity > similarity_threshold := threshold:
                if similarity > best_sim:
                    best_sim = similarity
                    best_match_id = visitor_id

        # If match is confirmed, remove from buffer to prevent immediate duplicates
        if best_match_id:
            del self.buffer[best_match_id]
            
        return best_match_id

    def clean_expired(self, current_time: datetime) -> None:
        """Evicts exited visitor embeddings exceeding the TTL window from the buffer."""
        expired_ids = []
        for visitor_id, info in self.buffer.items():
            delta = (current_time - info["exit_time"]).total_seconds()
            if delta > self.ttl_seconds or delta < 0:
                expired_ids.append(visitor_id)
                
        for vid in expired_ids:
            del self.buffer[vid]
