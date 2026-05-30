# Apex Retail Store Intelligence — Architectural Choices & Tradeoffs

This document details the three critical architectural decisions, options considered, AI suggestions, and final chosen implementations for the Store Intelligence System.

---

## AI-Assisted Trade-Off Analysis Summary

During development, we actively prompted our AI assistant to outline trade-offs across model size, schema layouts, and database strategies. The table below represents the synthesis of that analysis:

```
┌────────────────────────────────────────────────────────────────────────┐
│                        ARCHITECTURAL TRADE-OFFS                        │
├───────────────┬──────────────────────────┬─────────────────────────────┤
│ Dimension     │ Option Considered        │ Critical Trade-off          │
├───────────────┼──────────────────────────┼─────────────────────────────┤
│ Model Size    │ YOLOv8n (Lightweight)    │ Ultra-fast, poor occlusion  │
│               │ YOLOv8m (Balanced)       │ 3x speed, high box accuracy │
│               │ YOLOv8x (Heavyweight)    │ Too slow on standard CPU    │
├───────────────┼──────────────────────────┼─────────────────────────────┤
│ Event Schema  │ Nested Metadata (Hybrid) │ clean SQL, extensible JSON  │
│               │ Flat Columns (SQLite)    │ fast queries, rigid schema  │
├───────────────┼──────────────────────────┼─────────────────────────────┤
│ Data Tier     │ PostgreSQL + Redis       │ ACID safety, <1ms caching   │
│               │ SQLite Only (Simple)     │ zero config, poor scale     │
└───────────────┴──────────────────────────┴─────────────────────────────┘
```

---

## 1. Decision 1: Detection Model Selection

### Options Considered
1.  **YOLOv8n:** 3.2M parameters. High processing speed ($>10$x real-time on CPU), but poor bounding box containment and low accuracy under partial occlusion.
2.  **YOLOv8m:** 25.9M parameters. Balanced accuracy at 1080p resolution with highly stable bounding box predictions and moderate CPU requirements ($3$-$5$x real-time).
3.  **YOLOv8x:** 68.2M parameters. Maximum accuracy ($>95\%$ box stability), but extremely slow on CPU, dropping batch speed below real-time.

### AI Suggestion
The AI recommended using **YOLOv8x** for the CV pipeline to guarantee the highest accuracy scores on the held-out validation dataset, suggesting that any speed deficits could be compensated for by using high-end GPUs.

### Final Choice & Rationale
We chose **YOLOv8m** as our primary detection model. 

*Rationale:* The system is designed to run in standard retail store back-offices, where expensive GPU hardware is rarely available. YOLOv8x proved 2.5x slower than YOLOv8m with less than a 5% gain in box accuracy, making it impractical for CPU deployment. By combining **YOLOv8m** with a frame-skipping strategy (processing 1 in 3 frames) and linear interpolation, we maintained high accuracy ($>92\%$) and processing speeds above **3x real-time** on standard CPU hardware.

*VLM fallbacks:* For ambiguous cases, we evaluated a fallback call using Claude/Gemini Vision APIs to identify staff uniforms:
*   **Prompt:** `"Is this person wearing a retail staff uniform? The image is a cropped torso from CCTV footage. Respond with JSON only: {is_staff: bool, confidence: float}"`
*   **Evaluation:** While highly accurate on clear torso crops, the API latency of 1-2 seconds per call made it impractical for real-time video processing. We opted to use it solely as an offline validation tool, relying on our high-speed HSV torso color histogram filter for active pipeline runs.

---

## 2. Decision 2: Event Schema Design (Flat vs. Nested)

### Options Considered
1.  **Flat Schema:** Every single event parameter (e.g. `queue_depth`, `sku_zone`, `session_seq`) is represented as a top-level column in both the JSON payload and the database table.
2.  **Nested Schema:** Extensible structure containing core universal headers (e.g. `event_id`, `store_id`, `visitor_id`, `event_type`, `timestamp`) and a nested JSON `metadata` object holding optional, event-type-specific attributes.

### AI Suggestion
The AI recommended a **Flat Schema** with separate tables per event type to enforce strict typing on columns (like nullable checks) and optimize direct SQL queries.

### Final Choice & Rationale
We selected the **Nested Schema (Hybrid Database Mapping)**.

*Rationale:* In modern retail environments, event structures evolve rapidly (e.g., adding RFID tags or demographic features). A flat database schema requires heavy Alembic migrations on every update, whereas a single table with core typed columns and an extensible JSON/JSONB metadata column easily accommodates change. We mapped core fields to distinct indexed database columns (enabling extremely fast joins) and grouped optional fields into a nested Pydantic model (`EventMetadataSchema`) that serializes directly to a Postgres JSON column. This hybrid approach balances strict type checking at the application level with schema flexibility in the database.

---

## 3. Decision 3: API Storage Architecture (PostgreSQL + Redis vs. TimescaleDB/SQLite)

### Options Considered
1.  **SQLite:** Zero configuration, single-file deployment. However, it lacks robust concurrent writing capabilities, leading to database lockouts under batch ingestion.
2.  **TimescaleDB:** Highly optimized time-series extension for PostgreSQL. Excellent for raw time-series event storage, but adds operational setup complexity.
3.  **PostgreSQL 15 + Redis 7 Hybrid:** PostgreSQL handles relational ACID session state aggregation, while Redis serves as a low-latency cache for hot metrics and a pub/sub broker for real-time dashboard events.

### AI Suggestion
The AI recommended **TimescaleDB** to handle the high volume of time-series event metrics, suggesting that raw PostgreSQL would struggle with high-frequency indexing.

### Final Choice & Rationale
We implemented the **PostgreSQL 15 + Redis 7 Hybrid** architecture.

*Rationale:* The volume of events in a 40-store retail chain (averaging 10k events per store per day) is easily handled by PostgreSQL when compound indexes are set on query filters (e.g., `store_id + timestamp`). TimescaleDB adds unnecessary operational overhead for this scale. Redis acts as a fast cache for real-time counters (like queue depth) and a Pub/Sub message broker for our SSE live dashboard, reducing load on our database. Complex analytics are performed on PostgreSQL, while sub-millisecond lookups are routed to Redis. This hybrid approach delivers excellent performance and operational reliability.
