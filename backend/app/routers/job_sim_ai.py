# -*- coding: utf-8 -*-
"""Job Simulation LLM proxy + explore catalog (server-side Gemini only)."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock
from typing import Any, Deque, Dict, Optional

import os
import secrets as secrets_mod

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..deps import db_sess
from ..models import JobSimLlmUsage, JobSimUser
from ..routers.job_sim import _client_ip, get_job_sim_user
from ..services.job_sim import alerts as alerts_svc
from ..services.job_sim import captcha as captcha_svc
from ..services.job_sim import catalog as catalog_svc
from ..services.job_sim import debrief_evidence as debrief_ev
from ..services.job_sim import otp as otp_svc
from ..services.job_sim import schema as schema_svc
from ..services.job_sim.access import enforce_llm_gates
from ..services.job_sim.direction import normalize_direction_key
from ..services.job_sim.gemini import api_key_configured, generate_json
from ..services.job_sim.quota import QuotaExceeded, consume_quota, daily_call_limit, utc_day
from ..services.job_sim.safety import classify_user_text
from ..services.job_sim.telemetry import Timer, log_event

router = APIRouter(prefix="/job-sim", tags=["job-sim-ai"])

# Authenticated LLM calls: allow a full practice session (turns + hints + debrief).
_LLM_RATE_LIMIT = 60
_LLM_RATE_WINDOW_SEC = 600
_llm_hits: Dict[str, Deque[float]] = defaultdict(deque)
_llm_lock = Lock()


def _llm_rate_limit_or_raise(ip: str) -> None:
    now = time.time()
    with _llm_lock:
        q = _llm_hits[ip]
        while q and now - q[0] > _LLM_RATE_WINDOW_SEC:
            q.popleft()
        if len(q) >= _LLM_RATE_LIMIT:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many Job Simulation requests. Please try again in a few minutes.",
            )
        q.append(now)


def _begin_llm(
    *,
    endpoint: str,
    request: Request,
    user: JobSimUser,
    db: Session,
    captcha_token: Optional[str] = None,
) -> Timer:
    """IP short-window + OTP/captcha gates (quota charged later via _charge_llm)."""
    ip = _client_ip(request)
    _llm_rate_limit_or_raise(ip)
    enforce_llm_gates(
        db,
        user,
        captcha_token=captcha_token or request.headers.get("X-Job-Sim-Captcha-Token"),
        ip=ip,
        auto_issue_otp=True,
    )
    return Timer()


def _charge_llm(*, endpoint: str, request: Request, user: JobSimUser, db: Session) -> dict:
    """Consume 1 daily call after content checks pass; alerts + telemetry."""
    ip = _client_ip(request)
    if not api_key_configured():
        log_event(endpoint=endpoint, user_id=user.id, ip=ip, ok=True, fallback=True, reason="no_api_key")
        return {}
    try:
        meta = consume_quota(db, user)
    except QuotaExceeded as e:
        log_event(
            endpoint=endpoint,
            user_id=user.id,
            ip=ip,
            reason="quota_exceeded",
            ok=False,
            extra={"call_count": e.meta.get("call_count"), "day_utc": e.meta.get("day_utc")},
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "QUOTA_EXCEEDED",
                "message": "Today's AI practice is used up. Come back after 00:00 UTC.",
                "reset_at": e.meta.get("reset_at"),
                "limit": e.meta.get("limit"),
                "call_count": e.meta.get("call_count"),
            },
        )
    try:
        total = (
            db.query(JobSimLlmUsage)
            .filter(JobSimLlmUsage.day_utc == utc_day())
            .with_entities(JobSimLlmUsage.call_count)
            .all()
        )
        approx = sum(int(r[0] or 0) for r in total)
        alerts_svc.maybe_alert_daily_volume(db, approx)
    except Exception:
        pass
    log_event(
        endpoint=endpoint,
        user_id=user.id,
        ip=ip,
        ok=True,
        extra={"call_count": meta.get("call_count"), "day_utc": meta.get("day_utc")},
    )
    return meta


class ParseJdIn(BaseModel):
    jd_text: str = Field(min_length=20, max_length=20000)


class CareerGuideIn(BaseModel):
    query: str = Field(min_length=1, max_length=200)


class ProjectsMoreIn(BaseModel):
    role_title: str = Field(min_length=1, max_length=200)
    responsibilities: list[str] = Field(default_factory=list)
    batch_index: int = Field(default=0, ge=0, le=2)


class TurnIn(BaseModel):
    role_title: str
    project: dict[str, Any]
    messages: list[dict[str, str]]
    turn_count: int = Field(ge=1, le=20)
    max_turns: int = Field(default=8, ge=3, le=12)


class HintIn(BaseModel):
    role_title: str
    project: dict[str, Any]
    messages: list[dict[str, str]]
    level: int = Field(ge=1, le=5)


class DebriefIn(BaseModel):
    role_title: str
    project: dict[str, Any]
    messages: list[dict[str, str]]
    max_hint_level_used: int = Field(default=0, ge=0, le=5)
    support_history: list[dict[str, Any]] = Field(default_factory=list)


class RetryTwistIn(BaseModel):
    role_title: str = Field(min_length=1, max_length=200)
    project: dict[str, Any]
    recommendations: list[str] = Field(default_factory=list)


class CatalogStoreIn(BaseModel):
    source_query: str = Field(default="", max_length=255)
    career: dict[str, Any]


def _gate_user_text(text: str, db: Optional[Session] = None) -> str:
    """
    Scan user-controlled text only (E18).
    hard → 400; soft → raise SoftBlock so caller returns fallback without Gemini.
    """
    severity, reason = classify_user_text(text)
    if severity == "hard":
        if db is not None:
            try:
                alerts_svc.note_content_blocked(db)
            except Exception:
                pass
        log_event(endpoint="safety", reason=reason, ok=False)
        raise HTTPException(
            status_code=400,
            detail={"code": "CONTENT_BLOCKED", "reason": reason},
        )
    if severity == "soft":
        raise SoftBlock(reason or "soft_block")
    return reason or ""


class SoftBlock(Exception):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _require_job_sim_admin(key: Optional[str]) -> None:
    expected = (os.getenv("JOB_SIM_ADMIN_KEY") or os.getenv("LUMINA_ADMIN_KEY") or "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="JOB_SIM_ADMIN_KEY is not configured")
    provided = (key or "").strip()
    if not provided or not secrets_mod.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid Job Sim admin key")


@router.get("/status")
def job_sim_status():
    return {
        "ok": True,
        "llm": "gemini",
        "api_key_configured": api_key_configured(),  # F21-S4: boolean only, never the key
        "fallback_mode": not api_key_configured(),
        "complete_endpoint": "disabled",
        "daily_llm_limit": daily_call_limit(),
        "sessions_per_day": 1,
        "otp_enabled": otp_svc.otp_enabled(),
        "captcha_required": captcha_svc.captcha_configured(),
        "captcha_site_key": captcha_svc.captcha_site_key() if captcha_svc.captcha_configured() else "",
    }


@router.get("/explore-catalog")
def get_explore_catalog(
    direction: Optional[str] = None,
    limit: int = 48,
    db: Session = Depends(db_sess),
):
    if direction:
        return {
            "direction_key": normalize_direction_key(direction),
            "items": catalog_svc.list_by_direction(db, direction),
        }
    return {"items": catalog_svc.list_all(db, limit=limit)}


@router.post("/explore-catalog")
def post_explore_catalog(
    body: CatalogStoreIn,
    request: Request,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    _llm_rate_limit_or_raise(_client_ip(request))
    title = str((body.career or {}).get("title") or body.source_query or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="career.title or source_query required")
    return catalog_svc.try_store_career(
        db,
        title=title,
        source_query=body.source_query or title,
        career=body.career,
    )


@router.post("/llm/complete")
async def llm_complete(
    request: Request,
    user: JobSimUser = Depends(get_job_sim_user),
):
    """Retired: use typed /llm/* endpoints. Prompts stay server-side."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail={
            "code": "COMPLETE_DISABLED",
            "message": "Use typed /job-sim/llm/* endpoints instead of /llm/complete.",
        },
    )


@router.post("/llm/parse-jd")
async def llm_parse_jd(
    body: ParseJdIn,
    request: Request,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    _begin_llm(endpoint="llm_parse_jd", request=request, user=user, db=db)
    try:
        _gate_user_text(body.jd_text, db)
    except SoftBlock:
        return {"ok": False, "fallback": True, "result": None}
    sys = (
        "You are an expert career coach and simulation designer. Given a job description, "
        "translate what the role actually involves into 4 concise plain-English responsibilities, "
        "and generate 3 realistic workplace projects (1 Easy, 1 Medium, 1 Hard) with observable "
        "evaluation criteria and simulationSetup. Never use em dashes. "
        "Return ONLY valid JSON with: title, orgType, plainResponsibilities, projects."
    )
    _charge_llm(endpoint="llm_parse_jd", request=request, user=user, db=db)
    parsed = await generate_json(system_instruction=sys, user_prompt=body.jd_text)
    cleaned = schema_svc.sanitize_parse_jd(parsed) if parsed else None
    if not cleaned:
        return {"ok": False, "fallback": True, "result": None}
    return {"ok": True, "fallback": False, "result": cleaned}


@router.post("/llm/career-guide")
async def llm_career_guide(
    body: CareerGuideIn,
    request: Request,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    _begin_llm(endpoint="llm_career_guide", request=request, user=user, db=db)
    try:
        _gate_user_text(body.query, db)
    except SoftBlock:
        fb = catalog_svc.pick_fallback(db, body.query)
        if fb:
            return {
                "ok": True,
                "fallback": True,
                "result": fb.get("career"),
                "source": "catalog",
                "catalog_meta": {"id": fb.get("id"), "direction_key": fb.get("direction_key")},
            }
        return {"ok": False, "fallback": True, "result": None, "source": "none"}

    sys = f"""You are an expert career advisor and workplace simulation architect.
Create a complete career exploration guide and 3 realistic workplace projects
(1 Easy, 1 Medium, 1 Hard) for the career role: "{body.query}".
Do NOT use em dashes. Ensure every simulationSetup.openingLine ends with ONLY ONE clear question.
Return ONLY valid JSON with:
title, shortDesc, whatTheyDo, typicalWorkday, typicalProjects, skillsAndTools,
challenges, relatedCareers, projects (array of 3 with full project fields including simulationSetup)."""

    _charge_llm(endpoint="llm_career_guide", request=request, user=user, db=db)
    parsed = await generate_json(
        system_instruction=sys,
        user_prompt=f"Generate career exploration guide and 3 leveled projects for: {body.query}",
    )
    cleaned = schema_svc.sanitize_career_guide(parsed) if parsed else None
    if cleaned:
        try:
            catalog_svc.try_store_career(
                db,
                title=str(cleaned.get("title") or body.query),
                source_query=body.query,
                career=cleaned,
            )
        except Exception:
            db.rollback()
        return {"ok": True, "fallback": False, "result": cleaned, "source": "gemini"}

    fb = catalog_svc.pick_fallback(db, body.query)
    if fb:
        return {
            "ok": True,
            "fallback": True,
            "result": fb.get("career"),
            "source": "catalog",
            "catalog_meta": {"id": fb.get("id"), "direction_key": fb.get("direction_key")},
        }
    return {"ok": False, "fallback": True, "result": None, "source": "none"}


@router.post("/llm/projects-more")
async def llm_projects_more(
    body: ProjectsMoreIn,
    request: Request,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    _begin_llm(endpoint="llm_projects_more", request=request, user=user, db=db)
    try:
        _gate_user_text(body.role_title, db)
    except SoftBlock:
        return {"ok": False, "fallback": True, "result": None}
    resp = "; ".join((body.responsibilities or [])[:12])
    sys = (
        f"Generate exactly 3 workplace simulation projects (Easy, Medium, Hard) for role "
        f"{body.role_title}. Batch {body.batch_index + 1}. "
        "Each project needs: id, difficulty, title, shortDesc, tags, businessContext, objective, "
        "yourRole, deliverables, challenges, skillsApplied, rubric (4 observable behaviors), "
        "simulationSetup {{stakeholderName, stakeholderRole, setScene, openingLine}}. "
        "Return JSON {{ projects: [...] }}."
    )
    _charge_llm(endpoint="llm_projects_more", request=request, user=user, db=db)
    parsed = await generate_json(
        system_instruction=sys,
        user_prompt=f"Role: {body.role_title}\nResponsibilities: {resp}",
    )
    projects = None
    if parsed:
        projects = schema_svc.sanitize_projects(parsed.get("projects") if isinstance(parsed, dict) else None)
    if not projects:
        return {"ok": False, "fallback": True, "result": None}
    return {"ok": True, "fallback": False, "result": {"projects": projects}}


@router.post("/llm/retry-twist")
async def llm_retry_twist(
    body: RetryTwistIn,
    request: Request,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    _begin_llm(endpoint="llm_retry_twist", request=request, user=user, db=db)
    p = body.project or {}
    setup = p.get("simulationSetup") or {}
    sys = (
        f'You are designing a "Retry with New Twist" simulation opening for a {body.role_title} '
        f'working on "{p.get("title", "project")}". '
        f'Keep the same stakeholder ({setup.get("stakeholderName", "Alex")}, '
        f'{setup.get("stakeholderRole", "Stakeholder")}) and same evaluation rubric, but introduce '
        "a realistic modified constraint so the user can practice transferring improvements. "
        "Never use em dashes. Ask ONLY ONE clear question at the end of openingLine. "
        "Return ONLY valid JSON: { twistBanner, setScene, openingLine }."
    )
    rec = "; ".join((body.recommendations or [])[:6])
    _charge_llm(endpoint="llm_retry_twist", request=request, user=user, db=db)
    parsed = await generate_json(
        system_instruction=sys,
        user_prompt=f"Original context: {p.get('businessContext', '')}\nPrevious feedback: {rec}",
    )
    cleaned = schema_svc.sanitize_retry_twist(parsed) if parsed else None
    if not cleaned:
        return {"ok": False, "fallback": True, "result": None}
    return {"ok": True, "fallback": False, "result": cleaned}


@router.post("/llm/turn")
async def llm_turn(
    body: TurnIn,
    request: Request,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    _begin_llm(endpoint="llm_turn", request=request, user=user, db=db)
    last_user = ""
    for m in reversed(body.messages):
        if m.get("role") == "user":
            last_user = m.get("content") or ""
            break
    try:
        _gate_user_text(last_user or "x", db)
    except SoftBlock:
        return {
            "ok": False,
            "fallback": True,
            "result": {
                "reply": "What outcome are you recommending, and what evidence supports it?",
                "isComplete": body.turn_count >= body.max_turns,
            },
        }

    p = body.project or {}
    setup = p.get("simulationSetup") or {}
    transcript = "\n".join(
        f"{'USER' if m.get('role') == 'user' else setup.get('stakeholderName', 'Stakeholder')}: {m.get('content', '')}"
        for m in body.messages
    )
    sys = f"""You are playing {setup.get('stakeholderName', 'Alex')} ({setup.get('stakeholderRole', 'Stakeholder')})
in a focused workplace simulation. The user is a {body.role_title} on "{p.get('title', 'project')}".
Business Context: {p.get('businessContext', '')}
Objective: {p.get('objective', '')}
Ask ONE question at a time. Never use em dashes.
Return JSON: {{ "reply": "...", "isComplete": false }}
Set isComplete true only if turn_count >= 5 AND user proposed a concrete next step,
or turn_count >= {body.max_turns}."""
    _charge_llm(endpoint="llm_turn", request=request, user=user, db=db)
    parsed = await generate_json(
        system_instruction=sys,
        user_prompt=f"Current turn: {body.turn_count}/{body.max_turns}\nConversation:\n{transcript}",
    )
    cleaned = schema_svc.sanitize_turn(parsed) if parsed else None
    if not cleaned:
        return {
            "ok": False,
            "fallback": True,
            "result": {
                "reply": "What outcome are you recommending, and what evidence supports it?",
                "isComplete": body.turn_count >= body.max_turns,
            },
        }
    return {"ok": True, "fallback": False, "result": cleaned}


@router.post("/llm/hint")
async def llm_hint(
    body: HintIn,
    request: Request,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    _begin_llm(endpoint="llm_hint", request=request, user=user, db=db)
    p = body.project or {}
    setup = p.get("simulationSetup") or {}
    transcript = "\n".join(
        f"{m.get('role', '')}: {m.get('content', '')}" for m in body.messages[-8:]
    )
    levels = {
        1: "Open-ended prompt only. Ask one gentle follow-up question.",
        2: "Directional hint: one or two considerations, do not reveal the answer.",
        3: "Structured options: 2-3 approaches with brief trade-offs; ask user to choose.",
        4: "Example response sketch the user can adapt (not a full model answer).",
        5: "Model answer with short reasoning, then invite the user to continue.",
    }
    sys = (
        f"You coach a {body.role_title} in a simulation. Hint level {body.level}: {levels.get(body.level, '')} "
        "Return JSON { hint, sampleReply }. sampleReply is non-empty only at level 5. "
        "No em dashes. Do not shame the user. No HTML tags."
    )
    _charge_llm(endpoint="llm_hint", request=request, user=user, db=db)
    parsed = await generate_json(
        system_instruction=sys,
        user_prompt=f"Scene: {setup.get('setScene', '')}\nObjective: {p.get('objective', '')}\nRecent:\n{transcript}",
    )
    cleaned = schema_svc.sanitize_hint(parsed) if parsed else None
    if not cleaned:
        defaults = {
            1: "What information would help you decide how to approach this?",
            2: "Consider both stakeholder impact and delivery constraints before choosing a path.",
            3: "Option A: gather more data. Option B: propose a scoped pilot. Option C: align on the decision criteria first. Which fits and why?",
            4: "A professional might say: 'Here is the trade-off I see, and the recommendation I would make next.' Adapt that to your case.",
            5: "Model: Clarify the goal, cite one metric, propose one next step, and ask if they agree. Continue in your own words.",
        }
        return {
            "ok": False,
            "fallback": True,
            "result": {
                "hint": defaults.get(body.level, defaults[1]),
                "sampleReply": "" if body.level < 5 else defaults[5],
                "label": f"Level {body.level}",
            },
        }
    return {"ok": True, "fallback": False, "result": cleaned}


@router.post("/llm/debrief")
async def llm_debrief(
    body: DebriefIn,
    request: Request,
    user: JobSimUser = Depends(get_job_sim_user),
    db: Session = Depends(db_sess),
):
    _begin_llm(endpoint="llm_debrief", request=request, user=user, db=db)
    p = body.project or {}
    rubric = p.get("rubric") or []
    setup = p.get("simulationSetup") or {}
    stakeholder_name = str(setup.get("stakeholderName") or "Stakeholder")
    stakeholder_role = str(setup.get("stakeholderRole") or "Stakeholder")

    index = debrief_ev.build_message_index(
        body.messages,
        stakeholder_name=stakeholder_name,
        stakeholder_role=stakeholder_role,
    )
    transcript = debrief_ev.format_transcript(index)

    sys = (
        "You evaluate a workplace simulation against a predefined rubric.\n"
        "Transcript speakers are ONLY LEARNER and AI_CHARACTER. Each line has a message ID like [M3].\n"
        "Rules:\n"
        "1) Primary competency evidence MUST be LEARNER messages only. "
        "Return evidence_message_ids (0-2 IDs). Never invent quotes; the server retrieves text.\n"
        "2) AI_CHARACTER lines are supporting context only (facts, pushback, constraints). "
        "Do not use them as primary evidence.\n"
        "3) Asking the character for missing business information is expected and must not be penalized. "
        "Score the learner's interpretation and recommendation.\n"
        "4) Demonstrated Independently requires learner-authored evidence AND max hint level 0. "
        "If evidence is insufficient, return Not Yet Demonstrated.\n"
        "5) If the learner only repeats a solution already supplied by the AI character, "
        "do not assign Demonstrated Independently.\n"
        "Levels: Demonstrated Independently | Demonstrated with Support | "
        "Demonstrated after Modeling | Not Yet Demonstrated.\n"
        "Return JSON: { summary, evaluations: [{ competency, level, evidence_message_ids, explanation }], "
        "recommendations: [..] }. No em dashes. No HTML."
    )
    _charge_llm(endpoint="llm_debrief", request=request, user=user, db=db)
    parsed = await generate_json(
        system_instruction=sys,
        user_prompt=(
            f"Role: {body.role_title}\nProject: {p.get('title')}\n"
            f"Rubric: {rubric}\nMax hint level: {body.max_hint_level_used}\n"
            f"Support: {body.support_history}\n"
            f"Transcript (use message IDs for evidence_message_ids):\n{transcript}"
        ),
    )
    cleaned = schema_svc.sanitize_debrief(parsed) if parsed else None
    if not cleaned:
        evals = debrief_ev.fallback_evaluations_from_rubric(
            rubric,
            index,
            max_hint_level_used=body.max_hint_level_used,
        )
        return {
            "ok": False,
            "fallback": True,
            "result": {
                "summary": "You completed the practice scenario. Focus next on clearer evidence and a concrete ask.",
                "evaluations": evals,
                "recommendations": [
                    "Lead with the decision criteria before the recommendation.",
                    "Name one metric or constraint when answering pushback.",
                ],
            },
        }

    resolved = debrief_ev.validate_and_resolve_evaluations(
        cleaned.get("evaluations") or [],
        index,
        max_hint_level_used=body.max_hint_level_used,
    )
    if not resolved:
        resolved = debrief_ev.fallback_evaluations_from_rubric(
            rubric,
            index,
            max_hint_level_used=body.max_hint_level_used,
        )
    cleaned["evaluations"] = resolved
    return {"ok": True, "fallback": False, "result": cleaned}

@router.post("/admin/catalog/{item_id}/disable")
def admin_disable_catalog(
    item_id: str,
    db: Session = Depends(db_sess),
    x_job_sim_admin_key: Optional[str] = Header(None, alias="X-Job-Sim-Admin-Key"),
    x_lumina_admin_key: Optional[str] = Header(None, alias="X-Lumina-Admin-Key"),
):
    """E19-d: disable a shared catalog item (D17-c: no revoke UI; admin key only)."""
    _require_job_sim_admin(x_job_sim_admin_key or x_lumina_admin_key)
    result = catalog_svc.disable_catalog_item(db, item_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail="Catalog item not found")
    return result

