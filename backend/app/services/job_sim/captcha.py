# -*- coding: utf-8 -*-
"""A4-d: Cloudflare Turnstile (register + first LLM). Skips when secret unset (local)."""
from __future__ import annotations

import logging
import os
from typing import Optional, Tuple

import httpx

logger = logging.getLogger(__name__)


def captcha_configured() -> bool:
    return bool((os.getenv("JOB_SIM_TURNSTILE_SECRET") or "").strip())


def captcha_site_key() -> str:
    return (os.getenv("JOB_SIM_TURNSTILE_SITE_KEY") or "").strip()


def verify_turnstile(token: Optional[str], remote_ip: Optional[str] = None) -> Tuple[bool, str]:
    secret = (os.getenv("JOB_SIM_TURNSTILE_SECRET") or "").strip()
    if not secret:
        # Dev / unconfigured: treat as passed (production must set secret).
        return True, "skipped_unconfigured"
    tok = (token or "").strip()
    if not tok:
        return False, "missing_token"
    payload = {"secret": secret, "response": tok}
    if remote_ip:
        payload["remoteip"] = remote_ip
    try:
        with httpx.Client(timeout=8.0) as client:
            r = client.post("https://challenges.cloudflare.com/turnstile/v0/siteverify", data=payload)
            data = r.json() if r.status_code == 200 else {}
        if data.get("success"):
            return True, "ok"
        return False, "invalid"
    except Exception as e:
        logger.warning("Turnstile verify failed: %s", e)
        return False, "verify_error"
