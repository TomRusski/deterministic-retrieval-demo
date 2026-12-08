"""Паспорт выборки: воронка, причины исключения, версии, инвариант полноты."""

import json
from uuid import uuid4

from .config import CFG, RULES_VERSION
from .embedder import EMBEDDER_VERSION


def build(mode, plan, phash, dversion, res) -> dict:
    found = res["found"]
    inc, exc = len(res["included"]), len(res["excluded"])
    return {
        "mode": mode,
        "intent": plan.intent,
        "plan_hash": phash,
        "data_version": dversion,
        "embedder_version": EMBEDDER_VERSION,
        "rules_version": RULES_VERSION,
        "config": CFG.fingerprint(),
        "sources_used": res["sources"],
        "partial": res["partial"],
        "uncovered_sources": res["uncovered"],
        "funnel": {
            "found": found,
            "included": inc,
            "excluded": exc,
            "operations": res["operations"],
        },
        "invariant_found_eq_included_plus_excluded": found == inc + exc,
        "excluded_detail": res["excluded"],
        "total": None if res["total"] is None else str(res["total"]),
    }


def save(conn, question, phash, dversion, mode, passport) -> str:
    run_id = str(uuid4())
    conn.execute(
        """INSERT INTO runs (run_id, question, plan_hash, data_version, mode, passport)
                    VALUES (%s,%s,%s,%s,%s,%s)""",
        (
            run_id,
            question,
            phash,
            dversion,
            mode,
            json.dumps(passport, ensure_ascii=False),
        ),
    )
    return run_id
