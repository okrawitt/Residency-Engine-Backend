"""
main.py – FastAPI application entrypoint for residency-engine-backend.
"""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.database import init_db
from app.routers import imports, timeline
from app.routers import rules


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialise the database schema on startup."""
    init_db()
    yield


app = FastAPI(
    title="Residency Engine – Backend",
    description=(
        "Ingest Google Takeout Location History data, produce normalised "
        "daily summaries, and evaluate tax-jurisdiction day counts using "
        "versioned rule sets."
    ),
    version="0.2.0",
    lifespan=lifespan,
)

# ── CORS ─────────────────────────────────────────────────────
# ALLOWED_ORIGINS env var: comma-separated list of allowed origins.
# Defaults to * (open) so the app works immediately after deploy.
# Tighten before going to production, e.g.:
#   ALLOWED_ORIGINS=https://yourapp.lovable.app,https://custom.domain.com
_raw_origins = os.getenv("ALLOWED_ORIGINS", "*")
if _raw_origins == "*":
    allow_origins = ["*"]
else:
    allow_origins = [o.strip() for o in _raw_origins.split(",")]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=_raw_origins != "*",   # credentials not allowed with wildcard
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(imports.router)
app.include_router(timeline.router)
app.include_router(rules.router)


@app.get("/health", tags=["meta"])
def health_check():
    """Simple liveness probe."""
    return JSONResponse(content={"status": "ok", "version": "0.2.0"})
