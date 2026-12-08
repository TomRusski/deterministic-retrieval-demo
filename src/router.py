"""Оркестрация: снапшот → план → класс запроса → исполнение → паспорт."""

import time

from . import passport, retrieval
from .config import CFG
from .db import data_version, snapshot, write_conn
from .planner import plan_hash, resolve_plan


def ask(question: str, mode: str = "contract", fail_source: str | None = None) -> dict:
    t0 = time.monotonic()
    deadline = t0 + CFG.deadline_ms / 1000.0
    with snapshot(CFG.deadline_ms) as conn:
        dv = data_version(conn)
        cps = conn.execute(
            "SELECT cp_id, alias FROM counterparties ORDER BY cp_id"
        ).fetchall()
        plan = resolve_plan(question, cps)
        ph = plan_hash(plan, dv)

        if mode == "broken":
            res = retrieval.broken(conn, plan)
        elif plan.intent in ("registry", "aggregate"):
            res = retrieval.registry(conn, plan)
        else:
            res = retrieval.semantic(
                conn, plan, fail_source=fail_source, deadline=deadline
            )
        rec = (
            retrieval.reconcile(conn, plan)
            if plan.intent in ("registry", "aggregate")
            else []
        )

    p = passport.build(mode, plan, ph, dv, res)
    with write_conn() as w:
        run_id = passport.save(w, question, ph, dv, mode, p)

    return {
        "run_id": run_id,
        "mode": mode,
        "plan_hash": ph,
        "data_version": dv,
        "documents_count": len(res["included"]),
        "operations_count": res["operations"],
        "total": None if res["total"] is None else str(res["total"]),
        "rows": res["rows"],
        "partial": res["partial"],
        "uncovered_sources": res["uncovered"],
        "reconciliation": rec,
        "passport": p,
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
    }
