# -*- coding: utf-8 -*-
"""Regression tests for debrief evidence attribution."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.job_sim import debrief_evidence as ev  # noqa: E402

CHAR_SOLUTION = (
    "We should dedicate three days of engineering effort next sprint to rebuild the "
    "reporting pipeline and ship the dashboard before the board meeting."
)
LEARNER_INDEPENDENT = (
    "I recommend prioritizing the activation funnel first: freeze the dashboard rebuild, "
    "run a 2-week pilot on onboarding drop-off, and review conversion before adding scope."
)
LEARNER_ASK = (
    "Before I recommend a sprint plan, can you share the current engineering capacity "
    "and which funnel metric dropped the most last quarter?"
)
LEARNER_INTERPRET = (
    "Given that capacity is only six engineers and activation fell 18%, I would sequence "
    "a two-week diagnosis on onboarding before any dashboard rebuild."
)
LEARNER_ECHO = (
    "We should dedicate three days of engineering effort next sprint to rebuild the "
    "reporting pipeline and ship the dashboard before the board meeting."
)


def _msgs(*pairs):
    return [{"role": role, "content": content} for role, content in pairs]


def _index(messages):
    return ev.build_message_index(
        messages,
        stakeholder_name="Alex Rivera",
        stakeholder_role="VP Engineering",
    )


def _resolve(messages, evaluations, hints=0):
    index = _index(messages)
    return ev.validate_and_resolve_evaluations(
        evaluations,
        index,
        max_hint_level_used=hints,
    )


def test_transcript_labels_and_ids():
    messages = _msgs(
        ("assistant", "Opening line from stakeholder about capacity."),
        ("user", LEARNER_INDEPENDENT),
    )
    index = _index(messages)
    text = ev.format_transcript(index)
    assert index[0]["id"] == "M1"
    assert index[0]["speaker"] == "character"
    assert "AI_CHARACTER (Alex Rivera, VP Engineering)" in text
    assert index[1]["id"] == "M2"
    assert index[1]["speaker"] == "learner"
    assert "[M2] LEARNER (You):" in text


def test_valid_learner_evidence():
    messages = _msgs(
        ("assistant", "What is your sprint priority?"),
        ("user", LEARNER_INDEPENDENT),
    )
    out = _resolve(
        messages,
        [
            {
                "competency": "Sprint prioritization",
                "level": "Demonstrated Independently",
                "evidence_message_ids": ["M2"],
                "explanation": "Clear prioritization trade-off.",
            }
        ],
    )
    assert len(out) == 1
    assert out[0]["level"] == ev.LEVEL_INDEPENDENT
    assert out[0]["evidence_message_ids"] == ["M2"]
    assert out[0]["quote"] == LEARNER_INDEPENDENT
    assert "three days of engineering" not in out[0]["quote"]


def test_character_evidence_rejected():
    messages = _msgs(
        ("assistant", CHAR_SOLUTION),
        ("user", "OK"),
    )
    out = _resolve(
        messages,
        [
            {
                "competency": "Sprint prioritization",
                "level": "Demonstrated Independently",
                "evidence_message_ids": ["M1"],
                "explanation": "Cited character plan.",
            }
        ],
    )
    assert out[0]["level"] == ev.LEVEL_NOT_YET
    assert out[0]["evidence_message_ids"] == []
    assert out[0]["quote"] == ev._NO_LEARNER_EVIDENCE


def test_mixed_learner_and_character_evidence():
    messages = _msgs(
        ("assistant", CHAR_SOLUTION),
        ("user", LEARNER_INDEPENDENT),
    )
    out = _resolve(
        messages,
        [
            {
                "competency": "Sprint prioritization",
                "level": "Demonstrated Independently",
                "evidence_message_ids": ["M1", "M2"],
                "explanation": "Mixed citations.",
            }
        ],
    )
    assert out[0]["evidence_message_ids"] == ["M2"]
    assert out[0]["quote"] == LEARNER_INDEPENDENT
    assert out[0]["level"] == ev.LEVEL_INDEPENDENT


def test_fabricated_evidence_ids():
    messages = _msgs(("user", LEARNER_INDEPENDENT))
    out = _resolve(
        messages,
        [
            {
                "competency": "Sprint prioritization",
                "level": "Demonstrated Independently",
                "evidence_message_ids": ["M99", "MX"],
                "explanation": "Invented IDs.",
            }
        ],
    )
    assert out[0]["level"] == ev.LEVEL_NOT_YET
    assert out[0]["evidence_message_ids"] == []
    assert out[0]["quote"] == ev._NO_LEARNER_EVIDENCE


def test_insufficient_learner_evidence_blocks_independent():
    messages = _msgs(
        ("assistant", "Share your plan."),
        ("user", "I need more time."),
    )
    out = _resolve(
        messages,
        [
            {
                "competency": "Sprint prioritization",
                "level": "Demonstrated Independently",
                "evidence_message_ids": ["M2"],
                "explanation": "Short reply.",
            }
        ],
    )
    assert out[0]["level"] == ev.LEVEL_NOT_YET
    assert out[0]["evidence_message_ids"] == []


def test_minimal_yes_ok_insufficient():
    messages = _msgs(
        ("assistant", CHAR_SOLUTION),
        ("user", "Yes"),
        ("assistant", "Proceed?"),
        ("user", "OK"),
    )
    out = _resolve(
        messages,
        [
            {
                "competency": "Sprint prioritization",
                "level": "Demonstrated Independently",
                "evidence_message_ids": ["M2", "M4"],
                "explanation": "Acks only.",
            }
        ],
    )
    assert out[0]["level"] == ev.LEVEL_NOT_YET
    assert out[0]["quote"] == ev._NO_LEARNER_EVIDENCE


def test_learner_repeats_character_solution_not_independent():
    messages = _msgs(
        ("assistant", CHAR_SOLUTION),
        ("user", LEARNER_ECHO),
    )
    out = _resolve(
        messages,
        [
            {
                "competency": "Sprint prioritization",
                "level": "Demonstrated Independently",
                "evidence_message_ids": ["M2"],
                "explanation": "Echoed character.",
            }
        ],
    )
    assert out[0]["evidence_message_ids"] == ["M2"]
    assert out[0]["quote"] == LEARNER_ECHO
    assert out[0]["level"] != ev.LEVEL_INDEPENDENT
    assert out[0]["level"] in {ev.LEVEL_SUPPORT, ev.LEVEL_MODELING, ev.LEVEL_NOT_YET}
    # With no hints, echo caps at with Support
    assert out[0]["level"] == ev.LEVEL_SUPPORT


def test_learner_requests_and_interprets_business_data():
    messages = _msgs(
        ("assistant", "What do you need to decide?"),
        ("user", LEARNER_ASK),
        (
            "assistant",
            "We have six engineers available and activation dropped 18% last quarter.",
        ),
        ("user", LEARNER_INTERPRET),
    )
    out = _resolve(
        messages,
        [
            {
                "competency": "Evidence-based prioritization",
                "level": "Demonstrated Independently",
                "evidence_message_ids": ["M2", "M4"],
                "explanation": "Asked for data then interpreted it.",
            }
        ],
    )
    assert out[0]["evidence_message_ids"] == ["M2", "M4"]
    assert out[0]["level"] == ev.LEVEL_INDEPENDENT
    assert "six engineers" not in out[0]["quote"]  # quote is learner text (M2 first)
    assert out[0]["quote"] == LEARNER_ASK


def test_hint_ceiling_blocks_independent():
    messages = _msgs(("user", LEARNER_INDEPENDENT))
    out = _resolve(
        messages,
        [
            {
                "competency": "Sprint prioritization",
                "level": "Demonstrated Independently",
                "evidence_message_ids": ["M1"],
                "explanation": "Had hints.",
            }
        ],
        hints=2,
    )
    assert out[0]["level"] == ev.LEVEL_SUPPORT


def test_fallback_uses_only_substantive_learner():
    messages = _msgs(
        ("assistant", CHAR_SOLUTION),
        ("user", "OK"),
        ("user", LEARNER_INDEPENDENT),
    )
    index = _index(messages)
    evals = ev.fallback_evaluations_from_rubric(
        ["Sprint prioritization", "Stakeholder handling"],
        index,
        max_hint_level_used=0,
    )
    assert evals[0]["evidence_message_ids"] == ["M3"]
    assert evals[0]["quote"] == LEARNER_INDEPENDENT
    assert evals[1]["level"] == ev.LEVEL_NOT_YET


if __name__ == "__main__":
    import traceback

    tests = [n for n, f in globals().items() if n.startswith("test_") and callable(f)]
    failed = 0
    for name in tests:
        try:
            globals()[name]()
            print("PASS", name)
        except Exception:
            failed += 1
            print("FAIL", name)
            traceback.print_exc()
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    raise SystemExit(failed)
