# -*- coding: utf-8 -*-
"""Deterministic debrief evidence attribution: message IDs, validation, quote resolve."""
from __future__ import annotations

import re
from typing import Any, Optional

LEVEL_INDEPENDENT = "Demonstrated Independently"
LEVEL_SUPPORT = "Demonstrated with Support"
LEVEL_MODELING = "Demonstrated after Modeling"
LEVEL_NOT_YET = "Not Yet Demonstrated"

_LEVEL_RANK = {
    LEVEL_INDEPENDENT: 3,
    LEVEL_SUPPORT: 2,
    LEVEL_MODELING: 1,
    LEVEL_NOT_YET: 0,
}

_MINIMAL_ACK = {
    "yes",
    "y",
    "ok",
    "okay",
    "sure",
    "thanks",
    "thank you",
    "got it",
    "understood",
    "agree",
    "i agree",
    "sounds good",
    "will do",
    "noted",
    "alright",
    "right",
    "cool",
    "perfect",
}

_NO_LEARNER_EVIDENCE = "No learner-authored evidence for this competency."
_REJECTED_EXPLANATION = (
    "Cited evidence was not learner-authored or was insufficient; "
    "this competency is not yet demonstrated."
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _norm_role(role: Any) -> str:
    r = str(role or "").strip().lower()
    if r in {"user", "learner", "human"}:
        return "learner"
    return "character"


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").lower()))


def jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    return inter / union if union else 0.0


def is_minimal_ack(text: str) -> bool:
    t = re.sub(r"[^\w\s]", "", (text or "").strip().lower())
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return True
    if t in _MINIMAL_ACK:
        return True
    if len(t) < 12 and t.split()[0] in _MINIMAL_ACK:
        return True
    return False


def is_substantive_learner(text: str, *, prior_character_texts: list[str]) -> bool:
    raw = (text or "").strip()
    if len(raw) < 40:
        return False
    if is_minimal_ack(raw):
        return False
    for prior in prior_character_texts:
        if not prior:
            continue
        # Near-echo of character solution / guidance
        if jaccard(raw, prior) >= 0.85:
            return False
        # Long character span copied into learner reply
        pn = re.sub(r"\s+", " ", prior.lower())
        rn = re.sub(r"\s+", " ", raw.lower())
        if len(pn) >= 40 and pn in rn:
            return False
    return True


def hint_level_ceiling(max_hint_level_used: int) -> str:
    h = int(max_hint_level_used or 0)
    if h <= 0:
        return LEVEL_INDEPENDENT
    if h <= 3:
        return LEVEL_SUPPORT
    return LEVEL_MODELING


def cap_level(level: str, ceiling: str) -> str:
    if _LEVEL_RANK.get(level, 0) > _LEVEL_RANK.get(ceiling, 0):
        return ceiling
    return level if level in _LEVEL_RANK else LEVEL_NOT_YET


def normalize_level(raw: Any) -> str:
    level = str(raw or "").strip() or LEVEL_NOT_YET
    if level in _LEVEL_RANK:
        return level
    low = level.lower()
    if "independ" in low:
        return LEVEL_INDEPENDENT
    if "model" in low:
        return LEVEL_MODELING
    if "support" in low:
        return LEVEL_SUPPORT
    return LEVEL_NOT_YET


def build_message_index(
    messages: list[dict[str, Any]],
    *,
    stakeholder_name: str = "Stakeholder",
    stakeholder_role: str = "Stakeholder",
) -> list[dict[str, Any]]:
    """Assign M1..Mn and speaker labels. Does not mutate caller messages."""
    index: list[dict[str, Any]] = []
    char_so_far: list[str] = []
    name = (stakeholder_name or "Stakeholder").strip() or "Stakeholder"
    role = (stakeholder_role or "Stakeholder").strip() or "Stakeholder"

    for i, m in enumerate(messages or []):
        if not isinstance(m, dict):
            continue
        content = str(m.get("content") or "").strip()
        speaker = _norm_role(m.get("role"))
        mid = f"M{i + 1}"
        if speaker == "learner":
            label = "LEARNER (You)"
            substantive = is_substantive_learner(content, prior_character_texts=char_so_far)
            echoed = (not substantive) and len(content) >= 40 and any(
                jaccard(content, p) >= 0.85 or (len(p) >= 40 and re.sub(r"\s+", " ", p.lower()) in re.sub(r"\s+", " ", content.lower()))
                for p in char_so_far
            )
        else:
            label = f"AI_CHARACTER ({name}, {role})"
            substantive = False
            echoed = False
            if content:
                char_so_far.append(content)
        index.append(
            {
                "id": mid,
                "speaker": speaker,
                "label": label,
                "content": content,
                "substantive": substantive,
                "echoed_character": echoed,
                "minimal": is_minimal_ack(content) if speaker == "learner" else False,
            }
        )
    return index


def format_transcript(index: list[dict[str, Any]]) -> str:
    lines = []
    for row in index:
        lines.append(f"[{row['id']}] {row['label']}: {row['content']}")
    return "\n".join(lines)


def _extract_ids(item: dict[str, Any]) -> list[str]:
    raw = item.get("evidence_message_ids")
    if raw is None:
        raw = item.get("evidenceMessageIds")
    out: list[str] = []
    if isinstance(raw, list):
        for x in raw[:4]:
            s = str(x or "").strip().upper()
            if re.fullmatch(r"M\d+", s):
                out.append(s)
    elif isinstance(raw, str):
        for part in re.findall(r"M\d+", raw.upper()):
            out.append(part)
    # de-dupe preserve order
    seen = set()
    uniq = []
    for i in out:
        if i not in seen:
            seen.add(i)
            uniq.append(i)
    return uniq[:2]


def validate_and_resolve_evaluations(
    evaluations: list[dict[str, Any]],
    index: list[dict[str, Any]],
    *,
    max_hint_level_used: int = 0,
) -> list[dict[str, Any]]:
    by_id = {row["id"]: row for row in index}
    ceiling = hint_level_ceiling(max_hint_level_used)
    resolved: list[dict[str, Any]] = []

    for item in evaluations or []:
        if not isinstance(item, dict):
            continue
        competency = str(item.get("competency") or "").strip()
        if not competency:
            continue
        level = normalize_level(item.get("level"))
        explanation = str(item.get("explanation") or "").strip()
        ids = _extract_ids(item)

        kept: list[str] = []
        rejected_character = False
        rejected_unknown = False
        for mid in ids:
            row = by_id.get(mid)
            if row is None:
                rejected_unknown = True
                continue
            if row["speaker"] != "learner":
                rejected_character = True
                continue
            kept.append(mid)

        substantive_ids = [mid for mid in kept if by_id[mid].get("substantive")]
        echoed_ids = [mid for mid in kept if by_id[mid].get("echoed_character")]
        usable_ids = substantive_ids or echoed_ids
        minimal_only = bool(kept) and not usable_ids and all(
            by_id[mid].get("minimal") or len(by_id[mid].get("content") or "") < 40 for mid in kept
        )

        if not usable_ids:
            level = LEVEL_NOT_YET
            quote = _NO_LEARNER_EVIDENCE
            kept = []
            if rejected_character or rejected_unknown or minimal_only or ids:
                explanation = _REJECTED_EXPLANATION
            elif not explanation:
                explanation = _REJECTED_EXPLANATION
        else:
            level = cap_level(level, ceiling)
            # Echo of character guidance cannot be Independently
            if not substantive_ids and echoed_ids:
                echo_ceiling = LEVEL_MODELING if int(max_hint_level_used or 0) >= 4 else LEVEL_SUPPORT
                level = cap_level(level, echo_ceiling)
                if not explanation:
                    explanation = (
                        "Response closely follows guidance already provided by the AI character."
                    )
            first = by_id[usable_ids[0]]
            quote = first["content"]
            if len(quote) > 400:
                quote = quote[:397] + "..."
            kept = usable_ids[:2]
            if (rejected_character or rejected_unknown) and not explanation:
                explanation = "Scored from learner-authored messages only."

        # Independently requires substantive (non-echo) learner evidence and zero hints
        if level == LEVEL_INDEPENDENT:
            if max_hint_level_used > 0:
                level = cap_level(LEVEL_INDEPENDENT, ceiling)
            if not substantive_ids:
                level = LEVEL_NOT_YET if not kept else cap_level(level, LEVEL_SUPPORT)

        resolved.append(
            {
                "competency": competency[:400],
                "level": level,
                "quote": quote[:400],
                "explanation": (explanation or "")[:400],
                "evidence_message_ids": kept,
            }
        )
    return resolved


def apply_evidence_pipeline(
    *,
    messages: list[dict[str, Any]],
    evaluations: list[dict[str, Any]],
    stakeholder_name: str = "Stakeholder",
    stakeholder_role: str = "Stakeholder",
    max_hint_level_used: int = 0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    """Returns (index, resolved_evaluations, transcript_text)."""
    index = build_message_index(
        messages,
        stakeholder_name=stakeholder_name,
        stakeholder_role=stakeholder_role,
    )
    transcript = format_transcript(index)
    resolved = validate_and_resolve_evaluations(
        evaluations,
        index,
        max_hint_level_used=max_hint_level_used,
    )
    return index, resolved, transcript


def fallback_evaluations_from_rubric(
    rubric: list[Any],
    index: list[dict[str, Any]],
    *,
    max_hint_level_used: int = 0,
) -> list[dict[str, Any]]:
    """Deterministic fallback: only use substantive learner messages as evidence."""
    learner = [r for r in index if r["speaker"] == "learner" and r.get("substantive")]
    ceiling = hint_level_ceiling(max_hint_level_used)
    level = cap_level(LEVEL_INDEPENDENT if max_hint_level_used == 0 else LEVEL_SUPPORT, ceiling)
    if max_hint_level_used >= 4:
        level = LEVEL_MODELING
    items = []
    comps = [str(r) for r in (rubric or [])[:4] if str(r).strip()] or [
        "Clarify the problem",
        "Use evidence",
        "Handle pushback",
        "Propose next step",
    ]
    for i, comp in enumerate(comps):
        if i < len(learner):
            row = learner[i]
            items.append(
                {
                    "competency": comp,
                    "level": level,
                    "quote": row["content"][:400],
                    "explanation": "Demonstrated in your dialogue with the stakeholder.",
                    "evidence_message_ids": [row["id"]],
                }
            )
        else:
            items.append(
                {
                    "competency": comp,
                    "level": LEVEL_NOT_YET,
                    "quote": _NO_LEARNER_EVIDENCE,
                    "explanation": "Try explicitly addressing this behavior in your next practice run.",
                    "evidence_message_ids": [],
                }
            )
    return items
