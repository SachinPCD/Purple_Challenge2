# Apex Retail Store Intelligence System

A production-grade computer vision and analytics intelligence system designed to eliminate retail blind spots. This system tracks store conversion rates, customer journeys, queue dynamics, and anomalies in real-time.

---

## ⚡ 5-Command Quick Setup

Get the full containerized stack (API, database, Redis cache, and Celery processing worker) running on your local machine instantly:

```bash
# 1. Clone the repository and navigate inside
git clone https://github.com/SachinPCD/Purple_Challenge2.git && cd Purple_Challenge2

# 2. Copy the environment configuration and adjust local dataset mounts if needed
cp .env.example .env

# 3. Spin up all container services in background detached mode
docker compose up -d --build

# 4. Initialize database schemas and tables
docker compose exec api python -m app.core.init_db

# 5. Execute the computer vision detection pipeline against CCTV clips
docker compose exec worker python pipeline/detect.py --clips /data/clips --output /data/events
```

---

## 🛠️ Operating Instructions

### feeding Detection Outputs to the API
Once the CV pipeline writes event logs (`.jsonl`) to `/data/events`, feed these events directly to the ingestion API:
```bash
docker compose exec api python pipeline/ingest_events.py --events /data/events
```

### Running the Test Suite
Trigger the full asynchronous test suite with comprehensive statement coverage reporting:
```bash
docker compose exec api pytest --cov=app tests/
```

### Useful URLs
*   **API Health Status:** [http://localhost:8000/health](http://localhost:8000/health)
*   **OpenAPI Documentation:** [http://localhost:8000/docs](http://localhost:8000/docs)
*   **Live Dashboard Web Interface:** [http://localhost:3000](http://localhost:3000)

---

## 🏛️ System Core Architecture

```
[ CCTV Clips ] ────► [ Stage 1: CV Pipeline ] ────► [ JSONL Event Stream ]
                                                           │
                                                           ▼
[ Live Dashboard ] ◄──── [ Stage 3: FastAPI ] ◄──── [ Stage 2: Ingest API ]
```
See details on components and decisions in our architectural documents:
*   [DESIGN.md](docs/DESIGN.md)
*   [CHOICES.md](docs/CHOICES.md)