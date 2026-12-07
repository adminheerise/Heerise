# -*- coding: utf-8 -*-
"""Lightweight output-shape checks for typed LLM results (E17)."""
from __future__ import annotations

import re
from typing import Any, Optional

from .safety import contains_html_or_script

_MAX_STR = 4000
_MAX_SHORT = 500
_LEVELS = {
    "Demonstrated Independently",
    "Demonstrated with Support",
    "Demonstrated after Modeling",
    "Not Yet Demonstrated",
}


def _s(val: Any, max_len: int = _MAX_STR) -> Optional[str]:
    if val is None:
        return None
    if not isinstance(val, str):
        val = str(val)
    text = val.strip()
    if not text or contains_html_or_script(text):
        return None
    return text[:max_len]


def _str_list(val: Any, *, max_items: int = 12, max_len: int = _MAX_SHORT) -> list[str]:
    if not isinstance(val, list):
        return []
    out: list[str] = []
    for item in val[:max_items]:
        s = _s(item, max_len)
        if s:
            out.append(s)
    return out


def sanitize_simulation_setup(raw: Any) -> Optional[dict[str, str]]:
    if not isinstance(raw, dict):
        return None
    name = _s(raw.get("stakeholderName"), 80)
    role = _s(raw.get("stakeholderRole"), 120)
    scene = _s(raw.get("setScene"), 800)
    opening = _s(raw.get("openingLine"), 600)
    if not (name and role and scene and opening):
        return None
    return {
        "stakeholderName": name,
        "stakeholderRole": role,
        "setScene": scene,
        "openingLine": opening,
    }


def sanitize_project(raw: Any, *, difficulty: Optional[str] = None) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    title = _s(raw.get("title"), 200)
    short = _s(raw.get("shortDesc"), 600)
    ctx = _s(raw.get("businessContext"), 1200)
    obj = _s(raw.get("objective"), 800)
    setup = sanitize_simulation_setup(raw.get("simulationSetup"))
    if not (title and short and ctx and obj and setup):
        return None
    diff = difficulty or _s(raw.get("difficulty"), 16) or "Easy"
    if diff not in ("Easy", "Medium", "Hard"):
        diff = "Easy"
    rubric = _str_list(raw.get("rubric"), max_items=6, max_len=300)
    if len(rubric) < 1:
        rubric = [
            "Clarifies the underlying problem before proposing solutions",
            "Uses relevant data or evidence to support decisions",
            "Prioritizes initiatives based on impact, effort, and constraints",
            "Addresses stakeholder concerns and explains the rationale",
        ]
    return {
        "id": _s(raw.get("id"), 80) or f"p-{title[:24]}",
        "difficulty": diff,
        "title": title,
        "shortDesc": short,
        "tags": _str_list(raw.get("tags"), max_items=8, max_len=40),
        "businessContext": ctx,
        "objective": obj,
        "yourRole": _s(raw.get("yourRole"), 400) or "",
        "deliverables": _s(raw.get("deliverables"), 600) or "",
        "challenges": _s(raw.get("challenges"), 600) or "",
        "skillsApplied": _str_list(raw.get("skillsApplied"), max_items=8, max_len=40),
        "rubric": rubric,
        "simulationSetup": setup,
    }


def sanitize_projects(raw: Any, *, expect: int = 3) -> Optional[list[dict[str, Any]]]:
    if not isinstance(raw, list):
        return None
    diffs = ["Easy", "Medium", "Hard"]
    out: list[dict[str, Any]] = []
    for i, item in enumerate(raw[:expect]):
        p = sanitize_project(item, difficulty=diffs[i] if i < len(diffs) else None)
        if not p:
            return None
        out.append(p)
    if len(out) < 1:
        return None
    return out


def sanitize_parse_jd(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    title = _s(raw.get("title"), 200)
    projects = sanitize_projects(raw.get("projects"), expect=3)
    if not title or not projects:
        return None
    return {
        "title": title,
        "orgType": _s(raw.get("orgType"), 120) or "Target Role",
        "plainResponsibilities": _str_list(
            raw.get("plainResponsibilities") or raw.get("responsibilities"),
            max_items=8,
            max_len=400,
        ),
        "projects": projects,
    }


def sanitize_career_guide(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    title = _s(raw.get("title"), 200)
    projects = sanitize_projects(raw.get("projects"), expect=3)
    if not title or not projects:
        return None
    return {
        "title": title,
        "shortDesc": _s(raw.get("shortDesc"), 600) or f"Explore the {title} role through realistic workplace projects.",
        "whatTheyDo": _s(raw.get("whatTheyDo"), 1200) or "",
        "typicalWorkday": _s(raw.get("typicalWorkday"), 1200) or "",
        "typicalProjects": _s(raw.get("typicalProjects"), 1200) or "",
        "skillsAndTools": _str_list(raw.get("skillsAndTools"), max_items=12, max_len=60),
        "challenges": _s(raw.get("challenges"), 1200) or "",
        "relatedCareers": _str_list(raw.get("relatedCareers"), max_items=8, max_len=80),
        "projects": projects,
    }


def sanitize_turn(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    reply = _s(raw.get("reply"), 800)
    if not reply:
        return None
    complete = raw.get("isComplete")
    return {"reply": reply, "isComplete": bool(complete) if isinstance(complete, bool) else False}


def sanitize_hint(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    hint = _s(raw.get("hint") or raw.get("hintText"), 1200)
    if not hint:
        return None
    sample = _s(raw.get("sampleReply"), 800) or ""
    return {"hint": hint, "sampleReply": sample, "label": _s(raw.get("label"), 80) or ""}


def _evidence_ids(item: dict[str, Any]) -> list[str]:
    raw = item.get("evidence_message_ids")
    if raw is None:
        raw = item.get("evidenceMessageIds")
    out: list[str] = []
    if isinstance(raw, list):
        for x in raw[:4]:
            s = str(x or "").strip().upper()
            if s.startswith("M") and s[1:].isdigit():
                out.append(s)
    elif isinstance(raw, str):
        out.extend(re.findall(r"M\d+", raw.upper()))
    seen = set()
    uniq: list[str] = []
    for i in out:
        if i not in seen:
            seen.add(i)
            uniq.append(i)
    return uniq[:2]


def sanitize_debrief(raw: Any) -> Optional[dict[str, Any]]:
    """Shape-check only. Evidence attribution is enforced in debrief_evidence.py."""
    if not isinstance(raw, dict):
        return None
    summary = _s(raw.get("summary"), 1200)
    if not summary:
        return None
    evaluations: list[dict[str, Any]] = []
    src = raw.get("evaluations")
    if not isinstance(src, list) and isinstance(raw.get("competencies"), list):
        # legacy shape → map
        src = [
            {
                "competency": c.get("name"),
                "level": c.get("level"),
                "quote": c.get("evidence") or "Not yet observed in this session",
                "explanation": c.get("evidence") or "",
                "evidence_message_ids": c.get("evidence_message_ids") or [],
            }
            for c in raw["competencies"]
            if isinstance(c, dict)
        ]
    if isinstance(src, list):
        for item in src[:8]:
            if not isinstance(item, dict):
                continue
            comp = _s(item.get("competency"), 400)
            level = _s(item.get("level"), 80) or "Not Yet Demonstrated"
            if level not in _LEVELS:
                # fuzzy contain
                low = level.lower()
                if "independ" in low:
                    level = "Demonstrated Independently"
                elif "model" in low:
                    level = "Demonstrated after Modeling"
                elif "support" in low:
                    level = "Demonstrated with Support"
                else:
                    level = "Not Yet Demonstrated"
            quote = _s(item.get("quote"), 400) or "Not yet observed in this session"
            expl = _s(item.get("explanation"), 400) or ""
            if comp:
                evaluations.append(
                    {
                        "competency": comp,
                        "level": level,
                        "quote": quote,
                        "explanation": expl,
                        "evidence_message_ids": _evidence_ids(item),
                    }
                )
    if not evaluations:
        return None
    return {
        "summary": summary,
        "evaluations": evaluations,
        "recommendations": _str_list(raw.get("recommendations"), max_items=4, max_len=300),
    }


def sanitize_retry_twist(raw: Any) -> Optional[dict[str, str]]:
    if not isinstance(raw, dict):
        return None
    banner = _s(raw.get("twistBanner"), 300)
    scene = _s(raw.get("setScene"), 800)
    opening = _s(raw.get("openingLine"), 600)
    if not (banner and scene and opening):
        return None
    return {"twistBanner": banner, "setScene": scene, "openingLine": opening}
