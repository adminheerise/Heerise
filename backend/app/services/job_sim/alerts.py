# -*- coding: utf-8 -*-
"""F20-b: email alerts with per-rule daily dedup."""
from __future__ import annotations

import logging
import os
from collections import defaultdict
from datetime import datetime
from threading import Lock
from typing import Optional

from sqlalchemy.orm import Session

from ...emailer import send_email
from ...models import JobSimAlertSent
from .quota import utc_day

logger = logging.getLogger(__name__)

_hour_blocks: dict[str, int] = defaultdict(int)
_hour_key: Optional[str] = None
_lock = Lock()


def alert_email() -> str:
    return (
        (os.getenv("JOB_SIM_ALERT_EMAIL") or "").strip()
        or (os.getenv("CONTACT_NOTIFY_EMAIL") or "").strip()
        or "admin@heeriseacademy.com"
    )


def daily_llm_alert_threshold() -> int:
    return max(1, int(os.getenv("JOB_SIM_ALERT_DAILY_LLM", "500")))


def blocked_hourly_threshold() -> int:
    return max(1, int(os.getenv("JOB_SIM_ALERT_BLOCKED_HOURLY", "30")))


def _already_sent(db: Session, rule_key: str, day: str) -> bool:
    return (
        db.query(JobSimAlertSent)
        .filter(JobSimAlertSent.rule_key == rule_key, JobSimAlertSent.day_utc == day)
        .first()
        is not None
    )


def _mark_sent(db: Session, rule_key: str, day: str) -> None:
    db.add(JobSimAlertSent(rule_key=rule_key, day_utc=day))
    try:
        db.commit()
    except Exception:
        db.rollback()


def send_job_sim_alert(db: Session, rule_key: str, subject: str, body: str) -> bool:
    day = utc_day()
    if _already_sent(db, rule_key, day):
        return False
    to = alert_email()
    try:
        send_email(to, subject, body)
    except Exception as e:
        logger.warning("Job Sim alert email failed: %s", e)
        return False
    _mark_sent(db, rule_key, day)
    return True


def maybe_alert_daily_volume(db: Session, total_calls_today_approx: int) -> None:
    thr = daily_llm_alert_threshold()
    if total_calls_today_approx < thr:
        return
    send_job_sim_alert(
        db,
        f"daily_llm_{thr}",
        "[Career Sim] Daily LLM volume threshold",
        f"Approx LLM calls today (UTC) reached {total_calls_today_approx} (threshold {thr}).\n"
        "No user content included. Check logs for job_sim_event aggregates.",
    )


def note_content_blocked(db: Session) -> None:
    global _hour_key
    hour = datetime.utcnow().strftime("%Y%m%d%H")
    with _lock:
        if _hour_key != hour:
            _hour_key = hour
            _hour_blocks.clear()
        _hour_blocks["n"] += 1
        n = _hour_blocks["n"]
    if n < blocked_hourly_threshold():
        return
    send_job_sim_alert(
        db,
        f"blocked_hour_{hour}",
        "[Career Sim] CONTENT_BLOCKED spike",
        f"CONTENT_BLOCKED count this UTC hour ≈ {n} (threshold {blocked_hourly_threshold()}).\n"
        "Inspect job_sim_event reason codes. No raw user text included.",
    )


def alert_llm_disabled(db: Session) -> None:
    send_job_sim_alert(
        db,
        "llm_disabled",
        "[Career Sim] LLM disabled by admin",
        "Career Simulation LLM was turned OFF via admin/runtime flag.\n"
        "Users fall back to presets/catalog until re-enabled.",
    )
