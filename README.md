# residency-engine-backend

A clean, testable backend for ingesting Google Location History (Google Timeline / Takeout) data and converting it into normalised timeline records and daily summaries.

**No tax logic. No residency rules. Pure data pipeline.**

---

## Architecture

```
residency-engine-backend/
├── app/
│   ├── main.py            # FastAPI app & lifespan
│   ├── database.py        # SQLAlchemy engine, session, init_db()
│   ├── models.py          # ORM models: Import, TimelineObject
│   ├── schemas.py         # Pydantic v2 request/response schemas
│   ├── parser.py          # ZIP extraction & Google Timeline JSON parsing
│   ├── normalization.py   # DB ingestion (deduplication + bulk insert)
│   ├── daily_expander.py  # Per-day interval expansion (midnight crossing, etc.)
│   └── routers/
│       ├── imports.py     # POST /imports/timeline-zip, GET /imports
│       └── timeline.py    # GET /timeline/objects|day|daily-summary
└── tests/
    ├── conftest.py        # Fixtures: in-memory DB, TestClient, data factories
    ├── test_parser.py
    ├── test_normalization.py
    ├── test_daily_expander.py
    └── test_api.py
```

---

## Setup

### Requirements

- Python 3.11+

### Install

```bash
git clone <repo>
cd residency-engine-backend
pip install -r requirements.txt
```

### Run

```bash
uvicorn app.main:app --reload
```

The app will start on `http://localhost:8000`. The SQLite database file (`residency.db`) is created automatically on first run.

**Override the database path:**

```bash
DATABASE_URL=sqlite:///./mydata.db uvicorn app.main:app --reload
```

---

## API Endpoints

Interactive docs: `http://localhost:8000/docs`

### POST `/imports/timeline-zip`

Upload a Google Takeout ZIP file containing Semantic Location History.

```bash
curl -X POST http://localhost:8000/imports/timeline-zip \
  -F "file=@/path/to/takeout.zip"
```

**Response (201):**
```json
{
  "id": 1,
  "filename": "takeout.zip",
  "uploaded_at": "2025-03-15T14:32:00",
  "file_hash": "a3f2...",
  "record_count": 4821,
  "status": "done",
  "error_msg": null
}
```

Duplicate ZIPs (same SHA-256) return `409 Conflict`.

---

### GET `/imports`

List all past imports.

```bash
curl "http://localhost:8000/imports?limit=10&offset=0"
```

**Response:**
```json
[
  {
    "id": 1,
    "filename": "takeout.zip",
    "uploaded_at": "2025-03-15T14:32:00",
    "file_hash": "a3f2...",
    "record_count": 4821,
    "status": "done",
    "error_msg": null
  }
]
```

---

### GET `/timeline/objects`

Paginated list of raw timeline objects. Supports filtering.

```bash
# All objects
curl "http://localhost:8000/timeline/objects?limit=50"

# Filter by type
curl "http://localhost:8000/timeline/objects?object_type=placeVisit"

# Filter by import
curl "http://localhost:8000/timeline/objects?import_id=1"
```

**Response:**
```json
{
  "total": 4821,
  "offset": 0,
  "limit": 50,
  "items": [
    {
      "id": 1,
      "import_id": 1,
      "source_file": "Takeout/Location History/Semantic Location History/2025/2025_JANUARY.json",
      "object_type": "placeVisit",
      "start_timestamp": "2025-01-10T08:00:00",
      "end_timestamp": "2025-01-10T18:00:00",
      "latitude": 40.7128,
      "longitude": -74.006,
      "end_latitude": null,
      "end_longitude": null,
      "name": "Empire State Building",
      "address": "20 W 34th St, New York, NY 10001",
      "activity_type": null
    }
  ]
}
```

---

### GET `/timeline/day/{date}`

All location/activity intervals for a single calendar day.

Objects that span midnight are **clipped** to the day's boundaries — the same underlying object will appear in *both* adjacent days.

```bash
curl http://localhost:8000/timeline/day/2025-01-10
```

**Response:**
```json
{
  "date": "2025-01-10",
  "intervals": [
    {
      "object_id": 1,
      "object_type": "placeVisit",
      "name": "New York",
      "address": "Empire State Building, NYC",
      "activity_type": null,
      "latitude": 40.7128,
      "longitude": -74.006,
      "interval_start": "2025-01-10T08:00:00",
      "interval_end": "2025-01-10T14:00:00"
    },
    {
      "object_id": 2,
      "object_type": "activitySegment",
      "name": null,
      "address": null,
      "activity_type": "FLYING",
      "latitude": 40.7128,
      "longitude": -74.006,
      "interval_start": "2025-01-10T15:00:00",
      "interval_end": "2025-01-10T23:00:00"
    }
  ]
}
```

---

### GET `/timeline/daily-summary`

Daily summaries for a date range (max 366 days). Empty days are included with an empty `intervals` list.

```bash
curl "http://localhost:8000/timeline/daily-summary?start=2025-01-01&end=2025-01-31"
```

**Response:**
```json
{
  "start_date": "2025-01-01",
  "end_date": "2025-01-31",
  "days": [
    {
      "date": "2025-01-01",
      "intervals": []
    },
    {
      "date": "2025-01-10",
      "intervals": [
        {
          "object_id": 1,
          "object_type": "placeVisit",
          "name": "New York",
          "address": "...",
          "activity_type": null,
          "latitude": 40.7128,
          "longitude": -74.006,
          "interval_start": "2025-01-10T08:00:00",
          "interval_end": "2025-01-10T18:00:00"
        }
      ]
    }
  ]
}
```

---

## Running Tests

```bash
pytest                      # all tests
pytest -v                   # verbose
pytest tests/test_parser.py # single file
pytest -k "midnight"        # filter by name
```

### Test coverage by module

| File | What's tested |
|------|--------------|
| `test_parser.py` | ZIP ingestion, placeVisit/activitySegment parsing, multi-file ZIPs, malformed files, alternate path formats |
| `test_normalization.py` | Hash deduplication, bulk insert, field mapping, multi-import isolation |
| `test_daily_expander.py` | Same-day travel, midnight crossing, multi-day stays, range queries |
| `test_api.py` | All 5 endpoints: status codes, pagination, filters, 409/422 error cases |

---

## Key Design Decisions

| Decision | Rationale |
|----------|-----------|
| All times stored as **naive UTC** datetimes | Avoids timezone ambiguity in storage; callers can apply local offsets above this layer |
| **No day collapsing** — one interval per timeline object per day | Preserves full granularity for future residency logic |
| Midnight-crossing objects appear in **both** days (clipped) | Correctly models e.g. a red-eye flight that spans two calendar dates |
| `file_hash` deduplication on upload | Prevents double-counting the same Takeout export |
| Parser is **pure / side-effect-free** | Easy to unit test without a database |
| `daily_expander` operates on **in-memory objects** | Decoupled from DB; testable with simple stubs |
| `StaticPool` in tests | Ensures all SQLAlchemy connections share the same in-memory SQLite instance |

---

## Google Takeout ZIP Structure

The importer looks for files matching this pattern (case-insensitive):

```
Takeout/Location History*/Semantic Location History/<year>/<YEAR_MONTH>.json
```

Both known export formats are supported:
- `Takeout/Location History/Semantic Location History/...`
- `Takeout/Location History (Timeline)/Semantic Location History/...`

All other files (`Records.json`, `Settings.json`, etc.) are ignored.

---

## What's Not Implemented (by design)

- Tax residency rules
- Day-count thresholds per country
- Timezone-aware display
- External geocoding
- Authentication
- Frontend
