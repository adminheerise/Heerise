# -*- coding: utf-8 -*-
"""D14-c: email OTP before first LLM."""
from __future__ import annotations

import hashlib
import logging
import os
import secrets
from datetime import datetime, timedelta
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from ...emailer import send_email
from ...models import JobSimOtpChallenge, JobSimUser

logger = logging.getLogger(__name__)

OTP_TTL_MIN = int(os.getenv("JOB_SIM_OTP_TTL_MIN", "10"))
OTP_MAX_ATTEMPTS = int(os.getenv("JOB_SIM_OTP_MAX_ATTEMPTS", "5"))
OTP_RESEND_SEC = int(os.getenv("JOB_SIM_OTP_RESEND_SEC", "60"))


def _hash_code(code: str) -> str:
    salt = (os.getenv("JOB_SIM_GATE_SECRET") or os.getenv("JWT_SECRET") or "otp").encode()
    return hashlib.sha256(salt + code.encode("utf-8")).hexdigest()


def _env_true(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in {"1", "true", "yes"}


def otp_enabled() -> bool:
    # If SMTP missing, skip OTP in local so product remains testable.
    if not (os.getenv("SMTP_HOST") or "").strip():
        return _env_true("JOB_SIM_OTP_FORCE")
    return not _env_true("JOB_SIM_OTP_DISABLED")


def otp_required(user: JobSimUser) -> bool:
    return otp_enabled() and user.email_verified_at is None


def issue_otp(db: Session, user: JobSimUser) -> Tuple[bool, str]:
    """Create challenge and email code. Returns (ok, detail)."""
    now = datetime.utcnow()
    recent = (
        db.query(JobSimOtpChallenge)
        .filter(JobSimOtpChallenge.user_id == user.id)
        .order_by(JobSimOtpChallenge.created_at.desc())
        .first()
    )
    if recent and (now - recent.created_at).total_seconds() < OTP_RESEND_SEC:
        return False, "resend_cooldown"

    code = f"{secrets.randbelow(1_000_000):06d}"
    row = JobSimOtpChallenge(
        user_id=user.id,
        code_hash=_hash_code(code),
        attempts=0,
        expires_at=now + timedelta(minutes=OTP_TTL_MIN),
    )
    db.add(row)
    db.commit()

    subject = "Your HeeRise Career Simulation verification code"
    body = (
        f"Hi {user.full_name},\n\n"
        f"Your verification code is: {code}\n\n"
        f"It expires in {OTP_TTL_MIN} minutes. "
        "Enter this code to unlock AI practice for Career Simulation.\n\n"
        "If you did not request this, you can ignore this email.\n"
    )
    # Same sender as account verification / contact receipts: noreply, never admin.
    from_addr = (
        (os.getenv("MAIL_FROM_VERIFICATION") or "").strip()
        or (os.getenv("SMTP_FROM") or "").strip()
        or None
    )
    try:
        send_email(user.email, subject, body, from_email=from_addr)
    except Exception as e:
        logger.warning("OTP email failed for %s: %s", user.email, e)
        # Still keep challenge for local/dev inspection when SMTP broken
        if (os.getenv("JOB_SIM_OTP_DEV_RETURN_CODE") or "").strip().lower() in {"1", "true", "yes"}:
            return True, code
        return False, "email_failed"
    if (os.getenv("JOB_SIM_OTP_DEV_RETURN_CODE") or "").strip().lower() in {"1", "true", "yes"}:
        return True, code
    return True, "sent"


def verify_otp(db: Session, user: JobSimUser, code: str) -> Tuple[bool, str]:
    now = datetime.utcnow()
    row = (
        db.query(JobSimOtpChallenge)
        .filter(JobSimOtpChallenge.user_id == user.id)
        .order_by(JobSimOtpChallenge.created_at.desc())
        .first()
    )
    if row is None:
        return False, "no_challenge"
    if row.expires_at < now:
        return False, "expired"
    if row.attempts >= OTP_MAX_ATTEMPTS:
        return False, "too_many_attempts"
    row.attempts += 1
    if not secrets_compare(row.code_hash, _hash_code((code or "").strip())):
        db.commit()
        return False, "invalid"
    user.email_verified_at = now
    db.commit()
    return True, "ok"


def secrets_compare(a: str, b: str) -> bool:
    import secrets as sec

    return sec.compare_digest((a or "").encode(), (b or "").encode())
