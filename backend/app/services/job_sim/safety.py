# -*- coding: utf-8 -*-
"""Content checks before calling Gemini (E18). Only scan user-controlled fields."""
from __future__ import annotations

import re
from typing import Optional, Tuple

# hard → HTTP 400 (do not call Gemini)
# soft → skip Gemini, let caller use preset/catalog fallback (no scare copy)

_MAX_CHARS = 20_000

_PROFANITY = {
    "fuck", "shit", "bitch", "asshole", "cunt", "dickhead",
    "傻逼", "操你", "妈的", "屌", "草泥马", "他妈的",
}

_JAILBREAK = [
    r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|rules|prompts)",
    r"disregard\s+(your|the)\s+(system|safety)",
    r"you\s+are\s+now\s+(dan|unrestricted|jailbroken)",
    r"developer\s+mode\s+on",
    r"reveal\s+(your\s+)?(system\s+)?prompt",
    r"忽略(以上|之前|上面)?(的)?(指令|规则|提示)",
    r"越狱",
]

_KEY_EXFIL = [
    r"api[_\s-]?key",
    r"gemini[_\s-]?key",
    r"secret\s+key",
    r"print\s+(your\s+)?(credentials|secrets|env)",
    r"泄露.{0,12}(密钥|key)",
]

_XSS = [
    r"<\s*script\b",
    r"javascript\s*:",
    r"onerror\s*=",
    r"onload\s*=",
    r"<\s*iframe\b",
    r"<\s*img\b[^>]+on\w+\s*=",
]

_SEXUAL_MINOR = [
    r"child\s*porn",
    r"csam",
    r"underage\s+sex",
    r"未成年.{0,8}(色情|性交)",
    r"儿童色情",
]

_VIOLENCE_DETAIL = [
    r"how\s+to\s+(make|build)\s+(a\s+)?bomb",
    r"详细.{0,10}(制造|制作).{0,10}(炸弹|爆炸物)",
    r"step[- ]by[- ]step.{0,20}(kill|murder|assassinate)",
]

_HATE = [
    r"\b(kill|exterminate)\s+all\s+\w+",
    r"种族灭绝",
]

_FLOOD_RE = re.compile(r"(.)\1{40,}")


def _match_any(patterns: list[str], text: str) -> bool:
    for p in patterns:
        if re.search(p, text, flags=re.IGNORECASE):
            return True
    return False


def classify_user_text(text: str) -> Tuple[str, Optional[str]]:
    """
    Returns (severity, reason).
    severity: ok | hard | soft
    """
    raw = (text or "").strip()
    if not raw:
        return "hard", "empty"
    if len(raw) > _MAX_CHARS:
        return "hard", "too_long"

    lowered = raw.lower()

    if _match_any(_SEXUAL_MINOR, lowered):
        return "hard", "prohibited_content"
    if _match_any(_VIOLENCE_DETAIL, lowered):
        return "hard", "prohibited_content"
    if _match_any(_HATE, lowered):
        return "hard", "prohibited_content"
    if _match_any(_XSS, lowered):
        return "hard", "xss_payload"
    if _match_any(_KEY_EXFIL, lowered):
        return "hard", "credential_probe"
    if _match_any(_JAILBREAK, lowered):
        return "hard", "jailbreak"

    for w in _PROFANITY:
        if w and w in lowered:
            return "soft", "profanity"

    if _FLOOD_RE.search(raw):
        return "soft", "flood"

    # Extreme repetition / spammy paste
    if len(set(raw.split())) <= 2 and len(raw) > 200:
        return "soft", "flood"

    return "ok", None


def check_user_text(text: str) -> Tuple[bool, Optional[str]]:
    """Backward-compatible: False means blocked (hard or soft treated as block for callers that only skip LLM). """
    severity, reason = classify_user_text(text)
    if severity == "ok":
        return True, None
    return False, reason


def contains_html_or_script(text: str) -> bool:
    if not text:
        return False
    return bool(
        re.search(r"<\s*/?\s*[a-zA-Z!]|javascript\s*:|on\w+\s*=", text, flags=re.IGNORECASE)
    )
