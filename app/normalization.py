"""
normalization.py
────────────────
Takes the output of parser.py and writes it to the database.

Responsibilities:
  - Create an Import record (with SHA-256 hash for deduplication).
  - Bulk-insert TimelineObject rows.
  - Update the Import record's status and record_count on completion.

This module is the only place that writes to the database on behalf of
the ingestion pipeline, keeping the parser pure and the routers thin.
"""

from __future__ import annotations

import hashlib
from typing import Iterable

from sqlalchemy.orm import Session

from app.models import Import, TimelineObject
from app.parser import ParsedTimelineObject


# ─────────────────────────────────────────────────────────────
# Deduplication helper
# ─────────────────────────────────────────────────────────────

def compute_file_hash(zip_bytes: bytes) -> str:
    """Return a hex SHA-256 digest of the raw ZIP bytes."""
    return hashlib.sha256(zip_bytes).hexdigest()


def find_existing_import(db: Session, file_hash: str) -> Import | None:
    return db.query(Import).filter(Import.file_hash == file_hash).first()


# ─────────────────────────────────────────────────────────────
# Main ingestion function
# ─────────────────────────────────────────────────────────────

def ingest_parsed_objects(
    db: Session,
    filename: str,
    file_hash: str,
    parsed_objects: Iterable[ParsedTimelineObject],
) -> Import:
    """
    Persist an iterable of ParsedTimelineObject to the database.

    Creates a pending Import record first so that partial failures are
    visible.  On success sets status='done'; on exception sets
    status='error' and stores the message.

    Returns the Import ORM instance.
    """
    import_record = Import(
        filename=filename,
        file_hash=file_hash,
        status="pending",
        record_count=0,
    )
    db.add(import_record)
    db.flush()  # get import_record.id without committing

    try:
        count = _bulk_insert(db, import_record.id, parsed_objects)
        import_record.record_count = count
        import_record.status = "done"
        db.commit()
        db.refresh(import_record)
    except Exception as exc:
        db.rollback()
        # Re-open session to write error status
        import_record.status = "error"
        import_record.error_msg = str(exc)
        db.add(import_record)
        db.commit()
        db.refresh(import_record)
        raise

    return import_record


def _bulk_insert(
    db: Session,
    import_id: int,
    parsed_objects: Iterable[ParsedTimelineObject],
    batch_size: int = 500,
) -> int:
    """
    Insert ParsedTimelineObject instances in batches.
    Returns total number of rows inserted.
    """
    batch: list[TimelineObject] = []
    total = 0

    for obj in parsed_objects:
        row = TimelineObject(
            import_id=import_id,
            source_file=obj.source_file,
            object_type=obj.object_type,
            start_timestamp=obj.start_timestamp,
            end_timestamp=obj.end_timestamp,
            latitude=obj.latitude,
            longitude=obj.longitude,
            end_latitude=obj.end_latitude,
            end_longitude=obj.end_longitude,
            name=obj.name,
            address=obj.address,
            activity_type=obj.activity_type,
        )
        batch.append(row)

        if len(batch) >= batch_size:
            db.add_all(batch)
            db.flush()
            total += len(batch)
            batch = []

    if batch:
        db.add_all(batch)
        db.flush()
        total += len(batch)

    return total
