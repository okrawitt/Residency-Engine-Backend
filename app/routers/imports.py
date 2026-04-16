"""
routers/imports.py
──────────────────
Endpoints:
  POST /imports/timeline-zip  – upload a Google Takeout ZIP
  GET  /imports               – list all past imports
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Import
from app.normalization import compute_file_hash, find_existing_import, ingest_parsed_objects
from app.parser import parse_zip
from app.schemas import ImportRead

router = APIRouter(prefix="/imports", tags=["imports"])


@router.post(
    "/timeline-zip",
    response_model=ImportRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a Google Takeout ZIP file",
    description=(
        "Upload a Google Takeout ZIP that contains a "
        "'Semantic Location History' folder. "
        "Returns the created Import record. "
        "Duplicate uploads (same SHA-256) are rejected with 409."
    ),
)
async def upload_timeline_zip(
    file: UploadFile = File(..., description="Google Takeout ZIP file"),
    db: Session = Depends(get_db),
) -> ImportRead:
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only .zip files are accepted.",
        )

    zip_bytes = await file.read()
    file_hash = compute_file_hash(zip_bytes)

    # Deduplication
    existing = find_existing_import(db, file_hash)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This file has already been imported (import_id={existing.id}).",
        )

    # Parse
    try:
        parsed_objects = list(parse_zip(zip_bytes))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    # Persist
    import_record = ingest_parsed_objects(
        db=db,
        filename=file.filename,
        file_hash=file_hash,
        parsed_objects=parsed_objects,
    )

    return ImportRead.model_validate(import_record)


@router.get(
    "",
    response_model=list[ImportRead],
    summary="List all imports",
)
def list_imports(
    offset: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
) -> list[ImportRead]:
    rows = (
        db.query(Import)
        .order_by(Import.uploaded_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [ImportRead.model_validate(r) for r in rows]
