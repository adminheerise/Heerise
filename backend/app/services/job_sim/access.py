# -*- coding: utf-8 -*-
"""Shared access checks: revocation (D16), token lifetime (D15), OTP/captcha gates."""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ...models import JobSimRevocation, JobSimUser
from . import captcha as captcha_svc
from . import otp as otp_svc


def idle_days() -> int:
    return max(1, int(os.getenv("JOB_SIM_TOKEN_IDLE_DAYS", "14")))


def absolute_days() -> int:
    return max(1, int(os.getenv("JOB_SIM_TOKEN_ABSOLUTE_DAYS", "90")))


def is_revoked(db: Session, user: JobSimUser) -> bool:
    q = db.query(JobSimRevocation)
    hit = q.filter(
        (JobSimRevocation.user_id == user.id)
        | (JobSimRevocation.email == (user.email or "").lower())
    ).first()
    return hit is not None


def check_token_lifetime(user: JobSimUser) -> Optional[str]:
    """Return reason if expired, else None."""
    now = datetime.utcnow()
    issued = user.gate_issued_at or user.created_at or now
    if now > issued + timedelta(days=absolute_days()):
        return "absolute_expired"
    anchor = max(issued, user.last_llm_at) if user.last_llm_at else issued
    if now > anchor + timedelta(days=idle_days()):
        return "idle_expired"
    return None


def enforce_user_access(db: Session, user: JobSimUser, *, check_lifetime: bool = True) -> None:
    if is_revoked(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "REVOKED", "message": "Please contact support."},
        )
    if not check_lifetime:
        return
    reason = check_token_lifetime(user)
    if reason:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "TOKEN_EXPIRED",
                "reason": reason,
                "message": "Please confirm your email again to continue.",
            },
        )


def enforce_llm_gates(
    db: Session,
    user: JobSimUser,
    *,
    captcha_token: Optional[str] = None,
    ip: Optional[str] = None,
    auto_issue_otp: bool = True,
) -> None:
    """OTP (D14-c) then captcha-on-first-LLM (A4-d second factor)."""
    if otp_svc.otp_required(user):
        if auto_issue_otp:
            otp_svc.issue_otp(db, user)
        raise HTTPException(
            status_code=status.HTTP_428_PRECONDITION_REQUIRED,
            detail={
                "code": "OTP_REQUIRED",
                "message": "Verify your email to unlock AI practice.",
            },
        )

    if captcha_svc.captcha_configured() and user.captcha_passed_at is None:
        ok, why = captcha_svc.verify_turnstile(captcha_token, ip)
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_428_PRECONDITION_REQUIRED,
                detail={
                    "code": "CAPTCHA_REQUIRED",
                    "reason": why,
                    "message": "Complete the captcha to continue.",
                    "site_key": captcha_svc.captcha_site_key(),
                },
            )
        user.captcha_passed_at = datetime.utcnow()
        db.commit()
