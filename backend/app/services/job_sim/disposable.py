# -*- coding: utf-8 -*-
"""A6-b: disposable email domain blocklist."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

# Starter list — extend via JOB_SIM_DISPOSABLE_DOMAINS_FILE or monthly refresh.
_DEFAULT = {
    "mailinator.com",
    "guerrillamail.com",
    "guerrillamail.org",
    "sharklasers.com",
    "tempmail.com",
    "temp-mail.org",
    "10minutemail.com",
    "yopmail.com",
    "trashmail.com",
    "discard.email",
    "getnada.com",
    "maildrop.cc",
    "throwawaymail.com",
    "fakeinbox.com",
    "emailondeck.com",
}


@lru_cache(maxsize=1)
def _domains() -> set[str]:
    out = set(_DEFAULT)
    path = (os.getenv("JOB_SIM_DISPOSABLE_DOMAINS_FILE") or "").strip()
    if path:
        p = Path(path)
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                d = line.strip().lower()
                if d and not d.startswith("#"):
                    out.add(d)
    extra = (os.getenv("JOB_SIM_DISPOSABLE_DOMAINS") or "").strip()
    if extra:
        for d in extra.split(","):
            d = d.strip().lower()
            if d:
                out.add(d)
    return out


def _allowlist() -> set[str]:
    raw = (os.getenv("JOB_SIM_EMAIL_ALLOWLIST") or "").strip()
    if not raw:
        return set()
    return {x.strip().lower() for x in raw.split(",") if x.strip()}


def is_disposable_email(email: str) -> bool:
    email = (email or "").strip().lower()
    if "@" not in email:
        return False
    domain = email.rsplit("@", 1)[-1]
    if domain in _allowlist():
        return False
    return domain in _domains()
