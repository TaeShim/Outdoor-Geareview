# Trail Analyzer

A **data ingestion and analytics pipeline** for trail, weather, and gear review data.  
This project integrates trail geometries (via OpenStreetMap Overpass API + Open-Meteo weather) and Reddit gear reviews (via PRAW + HuggingFace sentiment analysis) into **PostgreSQL** (e.g., Supabase).

---

## Features

- **Trail & weather ingestion** ([`ingestion/trails_api.py`](ingestion/trails_api.py))
  - Queries hiking trails from [OpenStreetMap](https://www.openstreetmap.org/) via Overpass API
  - Deduplicates trail segments by name
  - Fetches daily weather features per trail centroid from [Open-Meteo](https://open-meteo.com/)
  - Upserts results into `trails` and `trail_weather`

- **Gear review ingestion** ([`ingestion/gear_review_api.py`](ingestion/gear_review_api.py))
  - Scrapes hiking/backpacking Reddit communities (`hikinggear`, `CampingGear`, `hiking`, `backpacking`, `Campingandhiking`)
  - Extracts gear mentions, context windows, and associated seasons/conditions
  - Runs sentiment analysis via HuggingFace `cardiffnlp/twitter-roberta-base-sentiment-latest`
  - Upserts deduplicated results into `gear_reviews`

---

## Setup

### 1. Install Dependencies
```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your credentials:
```bash
cp .env.example .env
```
- `DATABASE_URL`: Your PostgreSQL connection string (e.g., Supabase **Session pooler** URI)
- `REDDIT_CLIENT_ID`, `REDDIT_SECRET`, `REDDIT_USER_AGENT`: Required only when ingesting Reddit gear reviews

### 3. Initialize Database Schema
```bash
python data/init_db.py
```

### 4. Run Data Ingestion
```bash
# Run both trails + gear reviews
python data/data_import.py

# Or run trails + weather only (skips Reddit & HuggingFace model load)
python data/data_import.py --trails-only

# Or run gear reviews only
python data/data_import.py --gear-only
```

### 5. Agent Tool Layer (`tools/`)
Reusable, JSON-serializable tool functions for querying trails, live forecasts, and cited Reddit gear reviews:
- `tools.trails.search_trails`, `tools.trails.get_trail_by_name`, `tools.trails.get_live_weather`
- `tools.gear.search_gear_reviews`, `tools.gear.list_available_gear_filters`

Run unit tests:
```bash
python -m unittest discover -s tests
```

Quick live test against your Supabase database:
```bash
python -c "from tools import search_trails; print(search_trails(limit=3))"
```

