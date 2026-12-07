# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from typing import Any, Optional

from sqlalchemy.orm import Session

from ...models import JobSimExploreCatalog
from .direction import normalize_direction_key
from .schema import sanitize_career_guide
from .safety import contains_html_or_script


def _row_payload(row: JobSimExploreCatalog) -> dict[str, Any]:
    return {
        "id": row.id,
        "direction_key": row.direction_key,
        "display_title": row.display_title,
        "source_query": row.source_query,
        "slot_index": row.slot_index,
        "career": json.loads(row.career_json),
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
    }


def _active_filter():
    return JobSimExploreCatalog.disabled_at.is_(None)


def list_by_direction(db: Session, direction_key: str) -> list[dict[str, Any]]:
    key = normalize_direction_key(direction_key)
    rows = (
        db.query(JobSimExploreCatalog)
        .filter(JobSimExploreCatalog.direction_key == key)
        .filter(_active_filter())
        .order_by(JobSimExploreCatalog.slot_index.asc())
        .all()
    )
    return [_row_payload(r) for r in rows]


def list_all(db: Session, limit: int = 48) -> list[dict[str, Any]]:
    rows = (
        db.query(JobSimExploreCatalog)
        .filter(_active_filter())
        .order_by(JobSimExploreCatalog.updated_at.desc())
        .limit(max(1, min(100, limit)))
        .all()
    )
    return [_row_payload(r) for r in rows]


def try_store_career(
    db: Session,
    *,
    title: str,
    source_query: str,
    career: dict[str, Any],
) -> dict[str, Any]:
    key = normalize_direction_key(title or source_query)
    existing = (
        db.query(JobSimExploreCatalog)
        .filter(JobSimExploreCatalog.direction_key == key)
        .filter(_active_filter())
        .order_by(JobSimExploreCatalog.slot_index.asc())
        .all()
    )
    if len(existing) >= 3:
        return {
            "stored": False,
            "reason": "full",
            "direction_key": key,
            "items": [_row_payload(r) for r in existing],
        }

    # Reject HTML/script in raw query/title before schema work
    if contains_html_or_script(title) or contains_html_or_script(source_query):
        return {"stored": False, "reason": "invalid_career", "direction_key": key, "items": []}

    cleaned = sanitize_career_guide(career)
    if not cleaned:
        return {"stored": False, "reason": "invalid_career", "direction_key": key, "items": []}

    projects = cleaned.get("projects") or []
    if not isinstance(projects, list) or len(projects) < 1:
        return {"stored": False, "reason": "invalid_career", "direction_key": key, "items": []}

    slot = len(existing) + 1
    display = str(cleaned.get("title") or title or source_query).strip()[:200]
    row = JobSimExploreCatalog(
        direction_key=key,
        display_title=display or key,
        source_query=(source_query or "")[:255],
        career_json=json.dumps(cleaned, ensure_ascii=False),
        slot_index=slot,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    items = existing + [row]
    return {
        "stored": True,
        "reason": "ok",
        "direction_key": key,
        "items": [_row_payload(r) for r in items],
    }


def pick_fallback(db: Session, query: str) -> Optional[dict[str, Any]]:
    key = normalize_direction_key(query)
    rows = list_by_direction(db, key)
    if rows:
        return rows[0]
    token = key.split("_")[0]
    if token and token != "unknown":
        hit = (
            db.query(JobSimExploreCatalog)
            .filter(JobSimExploreCatalog.direction_key.contains(token))
            .filter(_active_filter())
            .order_by(JobSimExploreCatalog.slot_index.asc())
            .first()
        )
        if hit:
            return _row_payload(hit)
    return None


def disable_catalog_item(db: Session, item_id: str) -> dict[str, Any]:
    from datetime import datetime

    row = db.get(JobSimExploreCatalog, item_id)
    if row is None:
        return {"ok": False, "reason": "not_found"}
    if row.disabled_at is None:
        row.disabled_at = datetime.utcnow()
        db.commit()
    return {"ok": True, "id": row.id, "disabled_at": row.disabled_at.isoformat() + "Z"}
