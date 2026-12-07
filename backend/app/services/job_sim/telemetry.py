# -*- coding: utf-8 -*-
"""F22-b: aggregate / hashed telemetry — no raw JD or transcripts."""
from __future__ import annotations

import hashlib
import logging
import os
import time
from typing import Any, Optional

logger = logging.getLogger("job_sim.telemetry")


def _hash(value: str) -> str:
    salt = (os.getenv("JOB_SIM_LOG_SALT") or os.getenv("JWT_SECRET") or "heerise").encode()
    return hashlib.sha256(salt + (value or "").encode("utf-8")).hexdigest()[:16]


def log_event(
    *,
    endpoint: str,
    user_id: Optional[str] = None,
    ip: Optional[str] = None,
    reason: Optional[str] = None,
    ok: bool = True,
    fallback: bool = False,
    latency_ms: Optional[float] = None,
    extra: Optional[dict[str, Any]] = None,
) -> None:
    payload = {
        "endpoint": endpoint,
        "user_hash": _hash(user_id) if user_id else None,
        "ip_hash": _hash(ip) if ip else None,
        "reason": reason,
        "ok": ok,
        "fallback": fallback,
        "latency_ms": None if latency_ms is None else round(latency_ms, 1),
    }
    if extra:
        # only allow non-PII keys
        for k in ("code", "source", "call_count", "day_utc"):
            if k in extra:
                payload[k] = extra[k]
    logger.info("job_sim_event %s", payload)


class Timer:
    def __init__(self) -> None:
        self.t0 = time.perf_counter()

    def ms(self) -> float:
        return (time.perf_counter() - self.t0) * 1000.0
