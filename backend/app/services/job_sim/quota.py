# -*- coding: utf-8 -*-
"""A1-b / A2: per-user UTC-day LLM quota (~1 session/day)."""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from ...models import JobSimLlmUsage, JobSimUser


def daily_call_limit() -> int:
    # ~1 heavy session (parse/guide + turns + hints + debrief + extras)
    return max(1, int(os.getenv("JOB_SIM_DAILY_LLM_CALLS", "20")))


def utc_day(now: Optional[datetime] = None) -> str:
    return (now or datetime.utcnow()).strftime("%Y-%m-%d")


def reset_at_iso(now: Optional[datetime] = None) -> str:
    n = now or datetime.utcnow()
    nxt = datetime(n.year, n.month, n.day) + timedelta(days=1)
    return nxt.strftime("%Y-%m-%dT00:00:00Z")


def _row(db: Session, user_id: str, day: str) -> JobSimLlmUsage:
    row = (
        db.query(JobSimLlmUsage)
        .filter(JobSimLlmUsage.user_id == user_id, JobSimLlmUsage.day_utc == day)
        .one_or_none()
    )
    if row is None:
        row = JobSimLlmUsage(user_id=user_id, day_utc=day, call_count=0)
        db.add(row)
        db.flush()
    return row


def current_count(db: Session, user_id: str) -> int:
    row = (
        db.query(JobSimLlmUsage)
        .filter(JobSimLlmUsage.user_id == user_id, JobSimLlmUsage.day_utc == utc_day())
        .one_or_none()
    )
    return int(row.call_count) if row else 0


def check_quota(db: Session, user_id: str) -> Tuple[bool, dict]:
    """Return (allowed, meta). Does not increment."""
    limit = daily_call_limit()
    count = current_count(db, user_id)
    meta = {
        "call_count": count,
        "limit": limit,
        "day_utc": utc_day(),
        "reset_at": reset_at_iso(),
        "sessions_per_day": 1,
    }
    return count < limit, meta


def consume_quota(db: Session, user: JobSimUser) -> dict:
    """
    Reserve one LLM call for today. Raises ValueError with meta if exceeded.
    Also bumps last_llm_at (D15 sliding window).
    """
    ok, meta = check_quota(db, user.id)
    if not ok:
        raise QuotaExceeded(meta)
    day = meta["day_utc"]
    row = _row(db, user.id, day)
    row.call_count = int(row.call_count or 0) + 1
    user.last_llm_at = datetime.utcnow()
    db.commit()
    meta["call_count"] = row.call_count
    return meta


class QuotaExceeded(Exception):
    def __init__(self, meta: dict):
        self.meta = meta
        super().__init__("QUOTA_EXCEEDED")
