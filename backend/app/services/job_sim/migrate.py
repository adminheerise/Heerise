# -*- coding: utf-8 -*-
"""Lightweight column ensure for Job Sim additive schema."""
from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

_ALTERS = [
    ("job_sim_users", "email_verified_at", "datetime"),
    ("job_sim_users", "captcha_passed_at", "datetime"),
    ("job_sim_users", "last_llm_at", "datetime"),
    ("job_sim_users", "gate_issued_at", "datetime"),
    ("job_sim_users", "token_version", "int"),
    ("job_sim_explore_catalog", "disabled_at", "datetime"),
]


def _column_ddl(engine: Engine, kind: str) -> str:
    if kind == "int":
        return "INTEGER NOT NULL DEFAULT 0"
    return "DATETIME" if engine.dialect.name in ("sqlite", "mysql") else "TIMESTAMP"


def _existing_columns(engine: Engine, table: str) -> set[str]:
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            return {r[1] for r in rows}
        rows = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = :t"
            ),
            {"t": table},
        ).fetchall()
        return {str(r[0]) for r in rows}


def ensure_job_sim_schema(engine: Engine) -> None:
    by_table: dict[str, set[str]] = {}
    for table, col, kind in _ALTERS:
        if table not in by_table:
            try:
                by_table[table] = _existing_columns(engine, table)
            except Exception as e:
                logger.warning("Job Sim schema inspect failed for %s: %s", table, e)
                by_table[table] = set()
        if col in by_table[table]:
            continue
        sql = f"ALTER TABLE {table} ADD COLUMN {col} {_column_ddl(engine, kind)}"
        try:
            with engine.begin() as conn:
                conn.execute(text(sql))
            logger.info("Job Sim migrate: %s", sql)
            by_table[table].add(col)
        except Exception as e:
            logger.warning("Job Sim migrate failed (%s): %s", sql, e)
