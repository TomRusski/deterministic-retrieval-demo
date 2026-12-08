"""HTTP-слой демо.

Особенности:
  * деньги отдаются строками, а не float: JSON не должен округлять копейки;
  * паспорт доступен по run_id — видна причина исключения каждого документа;
  * /demo/contrast даёт контраст режимов прямо в браузере, для скринкаста.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from . import facts, linker, seed
from .db import snapshot, write_conn
from .router import ask

app = FastAPI(title="Deterministic Retrieval Demo", version="1.0")

DEFAULT_QUESTION = "Найди все УПД по ООО Ромашка за март 2026 и посчитай сумму"


def _jsonable(obj: Any) -> Any:
    """Decimal → строка, даты → ISO. Рекурсивно по dict/list."""
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj


class AskIn(BaseModel):
    question: str
    mode: Literal["contract", "broken"] = "contract"
    fail_source: Literal["vector", "fts"] | None = None


@app.get("/health")
def health() -> dict[str, Any]:
    with snapshot() as conn:
        row = conn.execute("SELECT count(*) AS c FROM documents").fetchone()
        assert row is not None
        n = row["c"]
    return {"status": "ok", "documents": n}


@app.post("/ask")
def ask_endpoint(body: AskIn) -> dict[str, Any]:
    ans = ask(body.question, body.mode, body.fail_source)
    ans["rows"] = _jsonable(ans["rows"])
    ans["reconciliation"] = _jsonable(ans["reconciliation"])
    return ans


@app.get("/passport/{run_id}")
def get_passport(run_id: str) -> dict[str, Any]:
    with snapshot() as conn:
        row = conn.execute("SELECT passport FROM runs WHERE run_id = %s", (run_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="run not found")
    return row["passport"]


@app.post("/rebuild")
def rebuild() -> dict[str, Any]:
    """Пересборка связей и фактов после загрузки или исправлений. Идемпотентна."""
    with write_conn() as conn:
        stats = linker.build(conn)
        facts.rebuild(conn)
    return {"status": "rebuilt", "stats": stats}


@app.post("/reingest")
def reingest() -> dict[str, Any]:
    """Демонстрация идемпотентности: повторная загрузка того же набора."""
    with write_conn() as conn:
        n = seed.load(conn)
        stats = linker.build(conn)
        facts.rebuild(conn)
    return {"new_documents": n, "stats": stats}


@app.get("/demo/contrast")
def demo_contrast(
    question: str = DEFAULT_QUESTION,
    broken_runs: int = Query(default=5, ge=1, le=20),
    contract_runs: int = Query(default=20, ge=1, le=50),
) -> dict[str, Any]:
    """Один вопрос: N прогонов broken против N прогонов contract."""
    broken = [ask(question, mode="broken") for _ in range(broken_runs)]
    contract = [ask(question) for _ in range(contract_runs)]

    fingerprints = {
        (a["documents_count"], a["operations_count"], a["total"]) for a in contract
    }
    last = contract[-1]
    return {
        "question": question,
        "broken": [
            {"run": i + 1, "documents": a["documents_count"], "total": a["total"]}
            for i, a in enumerate(broken)
        ],
        "contract": {
            "runs": contract_runs,
            "unique_results": len(fingerprints),
            "totals": sorted({a["total"] for a in contract}),
            "documents": last["documents_count"],
            "operations": last["operations_count"],
            "funnel": last["passport"]["funnel"],
            "invariant_ok": last["passport"]["invariant_found_eq_included_plus_excluded"],
            "run_id": last["run_id"],
        },
        "reconciliation": _jsonable(last["reconciliation"]),
    }
