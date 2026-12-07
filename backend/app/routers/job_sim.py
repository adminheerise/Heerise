"""Job Simulation registration and saved sessions."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime
from threading import Lock
from typing import Deque, Dict, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..deps import db_sess
from ..models import JobSimSession, JobSimUser
from ..services.job_sim import captcha as captcha_svc
from ..services.job_sim import disposable as disposable_svc
from ..services.job_sim import otp as otp_svc
from ..services.job_sim.access import enforce_user_access

router = APIRouter(prefix="/job-sim", tags=["job-sim"])

# In-memory rate limit: max N register attempts per IP per window
_RATE_LIMIT = 8
_RATE_WINDOW_SEC = 600
_rate_hits: Dict[str, Deque[float]] = defaultdict(deque)
_rate_lock = Lock()


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr = Field(max_length=255)
    terms_accepted: bool
    subscribed: bool = False
    captcha_token: Optional[str] = None


class OtpVerifyIn(BaseModel):
    code: str = Field(min_length=4, max_length=12)


class OtpResendIn(BaseModel):
    pass


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _rate_limit_or_raise(ip: str) -> None:
    now = time.time()
    with _rate_lock:
        q = _rate_hits[ip]
        while q and now - q[0] > _RATE_WINDOW_SEC:
            q.popleft()
        if len(q) >= _RATE_LIMIT:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many registration attempts. Please try again later.",
            )
        q.append(now)


def _gate_secret() -> str:
    return (
        (os.getenv("JOB_SIM_GATE_SECRET") or "").strip()
        or (os.getenv("JWT_SECRET") or "").strip()
        or "heerise-job-sim-dev-gate"
    )


def _sign(payload: str) -> str:
    return hmac.new(_gate_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def make_gate_token(user_id: str, version: int = 0) -> str:
    # Version 0 keeps the legacy "<user_id>.<sig>" format so already-issued tokens stay valid.
    if not version:
        return f"{user_id}.{_sign(user_id)}"
    return f"{user_id}.v{version}.{_sign(f'{user_id}:{version}')}"


def parse_gate_token(token: str) -> Optional[tuple[str, int]]:
    """Return (user_id, version) when the signature is valid."""
    parts = (token or "").strip().split(".")
    if len(parts) == 2:
        user_id, version = parts[0], 0
    elif len(parts) == 3 and parts[1].startswith("v") and parts[1][1:].isdigit():
        user_id, version = parts[0], int(parts[1][1:])
    else:
        return None
    if not user_id:
        return None
    expected = make_gate_token(user_id, version)
    if not secrets.compare_digest((token or "").strip().encode("utf-8"), expected.encode("utf-8")):
        return None
    return user_id, version


def verify_gate_token(token: str) -> Optional[str]:
    parsed = parse_gate_token(token)
    return parsed[0] if parsed else None


def _issue_gate_token(db: Session, user: JobSimUser, *, rotate: bool) -> str:
    """rotate=True bumps token_version so every previously issued token stops working."""
    if rotate:
        user.token_version = int(user.token_version or 0) + 1
        user.gate_issued_at = datetime.utcnow()
        db.commit()
        db.refresh(user)
    return make_gate_token(user.id, int(user.token_version or 0))


@router.post("/register")
def register(body: RegisterIn, request: Request, db: Session = Depends(db_sess)):
    """Public write-only endpoint. No list/read of stored registrants."""
    if not body.terms_accepted:
        raise HTTPException(status_code=400, detail="Terms of Service must be accepted")

    _rate_limit_or_raise(_client_ip(request))

    full_name = " ".join((body.full_name or "").split()).strip()
    if not full_name:
        raise HTTPException(status_code=400, detail="Full name is required")

    email = str(body.email).strip().lower()
    if disposable_svc.is_disposable_email(email):
        raise HTTPException(
            status_code=400,
            detail={"code": "DISPOSABLE_EMAIL", "message": "Please use a permanent email address."},
        )

    # A4-b: captcha at register when configured
    if captcha_svc.captcha_configured():
        ok, why = captcha_svc.verify_turnstile(body.captcha_token, _client_ip(request))
        if not ok:
            raise HTTPException(
                status_code=400,
                detail={"code": "CAPTCHA_FAILED", "reason": why, "message": "Captcha verification failed."},
            )

    now = datetime.utcnow()

    row = db.query(JobSimUser).filter(JobSimUser.email == email).one_or_none()
    if row and otp_svc.otp_enabled():
        # Existing email: prove ownership before handing out a token; profile edits wait for verify.
        enforce_user_access(db, row, check_lifetime=False)
        ok, detail = otp_svc.issue_otp(db, row)
        if not ok and detail != "resend_cooldown":
            raise HTTPException(
                status_code=503,
                detail={"code": "OTP_SEND_FAILED", "message": "Could not send verification email."},
            )
        out = {"ok": True, "otp_pending": True, "email": row.email}
        if ok and _is_dev_code(detail):
            out["dev_code"] = detail
        return out

    if row:
        enforce_user_access(db, row, check_lifetime=False)
        row.full_name = full_name
        row.subscribed = bool(body.subscribed)
        row.terms_accepted_at = now
        row.updated_at = now
        db.commit()
        token = _issue_gate_token(db, row, rotate=True)
    else:
        row = JobSimUser(
            full_name=full_name,
            email=email,
            subscribed=bool(body.subscribed),
            terms_accepted_at=now,
            gate_issued_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        token = _issue_gate_token(db, row, rotate=False)

    return {
        "ok": True,
        "gate_token": token,
        "full_name": row.full_name,
        "email": row.email,
        "email_verified": bool(row.email_verified_at),
        "browse_only": otp_svc.otp_required(row),
    }


def _is_dev_code(detail: str) -> bool:
    return len(detail or "") == 6 and detail.isdigit()


class RegisterVerifyIn(BaseModel):
    email: EmailStr = Field(max_length=255)
    code: str = Field(min_length=4, max_length=12)
    full_name: Optional[str] = Field(default=None, max_length=200)
    subscribed: Optional[bool] = None


class RegisterResendIn(BaseModel):
    email: EmailStr = Field(max_length=255)


@router.post("/register/verify")
def register_verify(body: RegisterVerifyIn, request: Request, db: Session = Depends(db_sess)):
    """Second step of re-register: OTP proves email ownership, then a fresh token is issued."""
    _rate_limit_or_raise(_client_ip(request))
    email = str(body.email).strip().lower()
    row = db.query(JobSimUser).filter(JobSimUser.email == email).one_or_none()
    if row is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "OTP_INVALID", "reason": "no_challenge", "message": "Invalid or expired code."},
        )
    enforce_user_access(db, row, check_lifetime=False)
    ok, reason = otp_svc.verify_otp(db, row, body.code)
    if not ok:
        raise HTTPException(
            status_code=400,
            detail={"code": "OTP_INVALID", "reason": reason, "message": "Invalid or expired code."},
        )
    now = datetime.utcnow()
    full_name = " ".join((body.full_name or "").split()).strip()
    if full_name:
        row.full_name = full_name
    if body.subscribed is not None:
        row.subscribed = bool(body.subscribed)
    row.terms_accepted_at = now
    row.updated_at = now
    db.commit()
    token = _issue_gate_token(db, row, rotate=True)
    return {
        "ok": True,
        "gate_token": token,
        "full_name": row.full_name,
        "email": row.email,
        "email_verified": True,
        "browse_only": False,
    }


@router.post("/register/resend")
def register_resend(body: RegisterResendIn, request: Request, db: Session = Depends(db_sess)):
    _rate_limit_or_raise(_client_ip(request))
    email = str(body.email).strip().lower()
    row = db.query(JobSimUser).filter(JobSimUser.email == email).one_or_none()
    if row is None or not otp_svc.otp_enabled():
        return {"ok": True, "sent": True}
    ok, detail = otp_svc.issue_otp(db, row)
    if not ok and detail == "resend_cooldown":
        raise HTTPException(
            status_code=429,
            detail={"code": "RESEND_COOLDOWN", "message": "Please wait before requesting another code."},
        )
    out = {"ok": True, "sent": True}
    if ok and _is_dev_code(detail):
        out["dev_code"] = detail
    return out


class SessionIn(BaseModel):
    role_title: str = Field(min_length=1, max_length=200)
    project_title: str = Field(min_length=1, max_length=255)
    difficulty: Literal["easy", "medium", "hard"]
    project: dict


class SessionResultsIn(BaseModel):
    results: dict


def get_job_sim_user(
    token: Optional[str] = Header(None, alias="X-Job-Sim-Token"),
    db: Session = Depends(db_sess),
) -> JobSimUser:
    parsed = parse_gate_token(token) if token else None
    user = db.get(JobSimUser, parsed[0]) if parsed else None
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or missing Job Simulation token")
    if parsed[1] != int(user.token_version or 0):
        raise HTTPException(
            status_code=401,
            detail={
                "code": "TOKEN_SUPERSEDED",
                "message": "You signed in again elsewhere. Please confirm your email to continue here.",
            },
        )
    enforce_user_access(db, user)
    return user


@router.post("/otp/request")
def otp_request(user: JobSimUser = Depends(get_job_sim_user), db: Session = Depends(db_sess)):
    if user.email_verified_at is not None:
        return {"ok": True, "already_verified": True}
    ok, detail = otp_svc.issue_otp(db, user)
    if not ok and detail == "resend_cooldown":
        raise HTTPException(status_code=429, detail={"code": "RESEND_COOLDOWN", "message": "Please wait before requesting another code."})
    if not ok:
        raise HTTPException(status_code=503, detail={"code": "OTP_SEND_FAILED", "message": "Could not send verification email."})
    out = {"ok": True, "sent": True}
    if _is_dev_code(detail):
        out["dev_code"] = detail
    return out


@router.post("/otp/verify")
def otp_verify(
    body: OtpVerifyIn,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    ok, reason = otp_svc.verify_otp(db, user, body.code)
    if not ok:
        raise HTTPException(
            status_code=400,
            detail={"code": "OTP_INVALID", "reason": reason, "message": "Invalid or expired code."},
        )
    db.refresh(user)
    return {
        "ok": True,
        "email_verified": True,
        "gate_token": _issue_gate_token(db, user, rotate=False),
    }


def _lock_session_writes(db: Session, user_id: str) -> None:
    # Serialize session mutations on the parent row. SQLite also acquires its write lock.
    # Explicitly preserve updated_at so a session write does not modify the user profile.
    db.execute(
        update(JobSimUser)
        .where(JobSimUser.id == user_id)
        .values(updated_at=JobSimUser.updated_at)
    )


def _session_payload(row: JobSimSession) -> dict:
    return {
        "id": row.id,
        "role_title": row.role_title,
        "project_title": row.project_title,
        "difficulty": row.difficulty,
        "project": json.loads(row.project_json),
        "status": row.status,
        "results": json.loads(row.results_json) if row.results_json is not None else None,
        "created_at": row.created_at.isoformat() + "Z",
        "updated_at": row.updated_at.isoformat() + "Z",
    }


@router.post("/sessions")
def start_session(
    body: SessionIn,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    project_json = json.dumps(body.project, ensure_ascii=False)
    if len(project_json) > 50_000:
        raise HTTPException(status_code=413, detail="Project exceeds 50,000 characters")

    user_id = user.id
    try:
        _lock_session_writes(db, user_id)
        expired = (
            db.query(JobSimSession)
            .filter(JobSimSession.user_id == user_id)
            .order_by(JobSimSession.updated_at.desc(), JobSimSession.created_at.desc(), JobSimSession.id.desc())
            .offset(2)
            .all()
        )
        for row in reversed(expired):
            db.delete(row)
        session = JobSimSession(
            user_id=user_id,
            role_title=body.role_title,
            project_title=body.project_title,
            difficulty=body.difficulty,
            project_json=project_json,
            status="in_progress",
        )
        db.add(session)
        db.flush()
        payload = _session_payload(session)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return payload


@router.patch("/sessions/{session_id}")
def complete_session(
    session_id: str,
    body: SessionResultsIn,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    user_id = user.id
    try:
        _lock_session_writes(db, user_id)
        session = (
            db.query(JobSimSession)
            .filter(JobSimSession.id == session_id, JobSimSession.user_id == user_id)
            .one_or_none()
        )
        if session is None:
            raise HTTPException(status_code=404, detail="Job Simulation session not found")
        session.results_json = json.dumps(body.results, ensure_ascii=False)
        session.status = "completed"
        # A repeated completion still counts as activity for recent-session ordering.
        flag_modified(session, "results_json")
        db.flush()
        payload = _session_payload(session)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return payload


@router.get("/sessions/recent")
def recent_sessions(
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    sessions = (
        db.query(JobSimSession)
        .filter(JobSimSession.user_id == user.id)
        .order_by(JobSimSession.updated_at.desc(), JobSimSession.created_at.desc(), JobSimSession.id.desc())
        .limit(3)
        .all()
    )
    return [_session_payload(row) for row in sessions]
