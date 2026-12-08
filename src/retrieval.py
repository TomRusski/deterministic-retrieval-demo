"""Исполнение запросов: три стратегии плюс режим broken для контраста.

Классы запросов:
  A (registry/aggregate) — полный отбор по атрибутам и расчёт по фактам операций, без top-k;
  B (semantic) — префильтр, точный KNN и полнотекстовый поиск, RRF, дедуп по операции;
  broken — намеренная эмуляция дефектов продакшена: пост-фильтр после top-k, гонки
           источников, дедуп по фрагменту, тихая обрезка. Рандом здесь внесён сознательно.

Все SQL-запросы статические. Необязательный период задан NULL-safe предикатом
(%s::date IS NULL OR ...), значения приходят только через параметры: динамическая
склейка строк SQL не используется ни для значений, ни для фрагментов.
"""
from __future__ import annotations

import random
import time
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import DictRow

from .config import CFG, RetrievalConfig
from .embedder import vector_literal
from .models import Plan

# Причины исключения документа из расчёта. Формулировки — для паспорта выборки.
EXCLUDE_LABELS = {
    "payment_request": "счёт на оплату — не первичный документ",
    "advance_vat": "авансовый счёт-фактура — не выручка",
    "vat_companion": "НДС-компаньон комплекта — сумма учтена в первичном",
    "transport": "ТТН/ТН — подтверждение перевозки, не суммы",
    "duplicate_scan": "повторный скан того же документа",
    "superseded": "заменён исправленным документом",
    "missing_amount": "сумма не распознана — требует проверки",
    "unlinked": "комплект не собран — в очередь оператору",
    "not_in_topk": "не попал в top-k семантического списка",
}


def _expired(deadline: float | None) -> bool:
    """Дедлайн считается на запрос целиком, а не отдельно на каждый источник."""
    return deadline is not None and time.monotonic() > deadline


def _candidates(conn: psycopg.Connection[DictRow], plan: Plan) -> list[DictRow]:
    """Широкий фильтр для класса A.

    Берём документы с датой отгрузки в периоде и документы без даты отгрузки
    (счета, авансовые), у которых дата документа попадает в период: они должны
    быть исключены ЯВНО, с причиной, а не отфильтрованы молча.
    Если период не задан — берём весь архив контрагента.
    """
    return conn.execute(
        """
        SELECT * FROM documents
        WHERE (%s::bigint IS NULL OR cp_id = %s)
          AND ( %s::date IS NULL
             OR (shipment_date >= %s AND shipment_date < %s)
             OR (shipment_date IS NULL AND doc_date >= %s AND doc_date < %s) )
        ORDER BY doc_id
        """,
        (plan.cp_id, plan.cp_id,
         plan.date_from, plan.date_from, plan.date_to, plan.date_from, plan.date_to),
    ).fetchall()


def _exclude_reason(d: DictRow, dup_ids: set[int], superseded_ids: set[int],
                    linked_ids: set[int]) -> str | None:
    """Порядок проверок фиксирован: одна причина на документ, детерминированно."""
    if d["doc_id"] in dup_ids:
        return "duplicate_scan"
    if d["doc_id"] in superseded_ids:
        return "superseded"
    if d["doc_role"] == "payment_request":
        return "payment_request"
    if d["doc_type"] == "sf_advance":
        return "advance_vat"
    if d["doc_role"] == "transport":
        return "transport"
    if d["doc_role"] == "vat":
        return "vat_companion"
    if d["net"] is None:
        return "missing_amount"
    if d["doc_id"] not in linked_ids:
        return "unlinked"
    return None


def registry(conn: psycopg.Connection[DictRow], plan: Plan,
             cfg: RetrievalConfig = CFG) -> dict[str, Any]:
    """Класс A: сумма считается по фактам операций, а не по документам."""
    cands = _candidates(conn, plan)

    dup_ids = {r["src_doc_id"] for r in conn.execute(
        "SELECT src_doc_id FROM doc_links WHERE link_type = 'duplicate_scan'").fetchall()}
    superseded_ids = {r["supersedes"] for r in conn.execute(
        "SELECT supersedes FROM documents WHERE supersedes IS NOT NULL").fetchall()}
    linked_ids = {r["doc_id"] for r in conn.execute(
        "SELECT doc_id FROM operation_documents").fetchall()}

    included: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for d in cands:
        reason = _exclude_reason(d, dup_ids, superseded_ids, linked_ids)
        if reason:
            excluded.append({"doc_id": d["doc_id"], "external_id": d["external_id"],
                             "reason": reason, "label": EXCLUDE_LABELS[reason]})
        else:
            included.append({"doc_id": d["doc_id"], "external_id": d["external_id"]})

    # Полный порядок: дата отгрузки, затем op_id. Ничьи невозможны.
    rows = conn.execute(
        """
        SELECT o.op_id, o.shipment_date,
               sum(f.net) AS net, sum(f.vat) AS vat, sum(f.net + f.vat) AS total,
               min(d.external_id) FILTER (WHERE f.kind = 'shipment') AS source_doc
        FROM operations o
        JOIN amount_fact f USING (op_id)
        JOIN documents d ON d.doc_id = f.source_doc_id
        WHERE (%s::bigint IS NULL OR o.cp_id = %s)
          AND (%s::date IS NULL OR (o.shipment_date >= %s AND o.shipment_date < %s))
        GROUP BY o.op_id, o.shipment_date
        ORDER BY o.shipment_date, o.op_id
        LIMIT %s
        """,
        (plan.cp_id, plan.cp_id, plan.date_from, plan.date_from, plan.date_to, cfg.page_size),
    ).fetchall()

    total = sum((r["total"] for r in rows), Decimal("0.00"))
    return {"rows": rows, "total": total, "found": len(cands), "included": included,
            "excluded": excluded, "operations": len(rows),
            "partial": False, "uncovered": [], "sources": ["sql_registry"]}


def semantic(conn: psycopg.Connection[DictRow], plan: Plan, cfg: RetrievalConfig = CFG,
             fail_source: str | None = None, deadline: float | None = None) -> dict[str, Any]:
    """Класс B: префильтр ДО поиска, точный KNN, фиксированный RRF, полный порядок.

    Полнотекстовый источник работает по правилу AND → OR: если plainto_tsquery
    не дал ничего (все лексемы через И), выполняется websearch_to_tsquery через ИЛИ.
    Фолбэк детерминированный и отражается в паспорте именем источника fts_and / fts_or.
    """
    params: list[Any] = [plan.cp_id, plan.cp_id, plan.date_from, plan.date_from, plan.date_to]
    cands = conn.execute(
        """
        SELECT * FROM documents
        WHERE (%s::bigint IS NULL OR cp_id = %s)
          AND (%s::date IS NULL OR (shipment_date >= %s AND shipment_date < %s))
        ORDER BY doc_id
        """,
        params,
    ).fetchall()
    cand_ids = [d["doc_id"] for d in cands]

    lists: dict[str, list[int]] = {}
    uncovered: list[str] = []
    sources: list[str] = []
    qvec = vector_literal(plan.question)

    # Источник 1: вектор. Точный KNN внутри отфильтрованного множества, без ANN-индекса.
    if _expired(deadline) or fail_source == "vector":
        uncovered.append("vector")
    else:
        vrows = conn.execute(
            """
            SELECT doc_id FROM documents
            WHERE (%s::bigint IS NULL OR cp_id = %s)
              AND (%s::date IS NULL OR (shipment_date >= %s AND shipment_date < %s))
            ORDER BY embedding <=> %s::vector, doc_id
            LIMIT %s
            """,
            params + [qvec, cfg.knn_k],
        ).fetchall()
        lists["vector"] = [r["doc_id"] for r in vrows]
        sources.append("vector")

    # Источник 2: полнотекстовый поиск с явным фолбэком AND → OR.
    if _expired(deadline) or fail_source == "fts":
        uncovered.append("fts")
    else:
        frows = conn.execute(
            """
            SELECT doc_id FROM documents
            WHERE (%s::bigint IS NULL OR cp_id = %s)
              AND (%s::date IS NULL OR (shipment_date >= %s AND shipment_date < %s))
              AND tsv @@ plainto_tsquery('russian', %s)
            ORDER BY ts_rank(tsv, plainto_tsquery('russian', %s)) DESC, doc_id
            LIMIT %s
            """,
            params + [plan.question, plan.question, cfg.fts_k],
        ).fetchall()
        mode = "fts_and"
        if not frows:
            or_query = " or ".join(plan.question.split())
            frows = conn.execute(
                """
                SELECT doc_id FROM documents
                WHERE (%s::bigint IS NULL OR cp_id = %s)
                  AND (%s::date IS NULL OR (shipment_date >= %s AND shipment_date < %s))
                  AND tsv @@ websearch_to_tsquery('russian', %s)
                ORDER BY ts_rank(tsv, websearch_to_tsquery('russian', %s)) DESC, doc_id
                LIMIT %s
                """,
                params + [or_query, or_query, cfg.fts_k],
            ).fetchall()
            mode = "fts_or"
        lists["fts"] = [r["doc_id"] for r in frows]
        sources.append(mode)

    # Слияние: Reciprocal Rank Fusion с фиксированным параметром и порядком источников.
    scores: dict[int, float] = {}
    for name in sorted(lists):
        for rank, doc_id in enumerate(lists[name], start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (cfg.rrf_k + rank)

    # Дедуп по операции, а не по chunk_id: представитель выбирается детерминированно.
    op_of = {r["doc_id"]: r["op_id"] for r in conn.execute(
        "SELECT doc_id, op_id FROM operation_documents").fetchall()}
    best: dict[str, tuple[float, int]] = {}
    for doc_id in sorted(scores):
        key = f"op:{op_of[doc_id]}" if doc_id in op_of else f"doc:{doc_id}"
        cand = (-scores[doc_id], doc_id)
        if key not in best or cand < best[key]:
            best[key] = cand
    ids = [doc_id for _, doc_id in sorted(best.values())[:cfg.page_size]]

    by_id = {d["doc_id"]: d for d in cands}
    included = [{"doc_id": i, "external_id": by_id[i]["external_id"]} for i in ids]
    excluded = [{"doc_id": d["doc_id"], "external_id": d["external_id"],
                 "reason": "not_in_topk", "label": EXCLUDE_LABELS["not_in_topk"]}
                for d in cands if d["doc_id"] not in ids]

    return {"rows": included, "total": None, "found": len(cand_ids), "included": included,
            "excluded": excluded, "operations": len(best),
            "partial": bool(uncovered), "uncovered": uncovered, "sources": sources}


def broken(conn: psycopg.Connection[DictRow], plan: Plan,
           cfg: RetrievalConfig = CFG) -> dict[str, Any]:
    """Эмуляция дефектов: top-k по всему корпусу, фильтр ПОСЛЕ, гонки, тихая обрезка.

    Рандом НАМЕРЕННЫЙ: он изображает недетерминизм продакшена (ANN-recall, таймауты),
    а не утверждает, что PostgreSQL сам по себе случаен. Инвариант воронки здесь
    закономерно нарушен — это и есть предмет демонстрации.
    """
    rnd = random.Random(time.time_ns())
    top = [r["doc_id"] for r in conn.execute(
        """
        SELECT doc_id FROM documents
        ORDER BY embedding <=> %s::vector
        LIMIT %s
        """,
        (vector_literal(plan.question), cfg.knn_k),
    ).fetchall()]

    docs = conn.execute("SELECT * FROM documents WHERE doc_id = ANY(%s)", (top,)).fetchall()
    kept = [
        d for d in docs
        if (plan.cp_id is None or d["cp_id"] == plan.cp_id)
        and d["shipment_date"] is not None
        and (plan.date_from is None or plan.date_from <= d["shipment_date"] < plan.date_to)
    ]
    if rnd.random() < 0.5:                       # «источник не успел»
        kept = kept[:max(1, len(kept) - rnd.randint(1, 3))]
    rnd.shuffle(kept)                            # нестабильный tie-break

    seen: set[str] = set()
    uniq: list[DictRow] = []
    for d in kept:
        key = d["external_id"]                   # дедуп по «фрагменту», а не по операции
        if key not in seen:
            seen.add(key)
            uniq.append(d)
    uniq = uniq[:rnd.randint(6, 12)]             # тихая обрезка

    total = sum((d["net"] + d["vat"] for d in uniq if d["net"] is not None), Decimal("0.00"))
    return {"rows": [{"external_id": d["external_id"]} for d in uniq], "total": total,
            "found": len(top), "included": [{"doc_id": d["doc_id"]} for d in uniq],
            "excluded": [], "operations": None, "partial": False, "uncovered": [],
            "sources": ["broken_vector"]}


def reconcile(conn: psycopg.Connection[DictRow], plan: Plan) -> list[dict[str, Any]]:
    """Отчёт расхождений: то, что в текущей архитектуре теряется молча.

    Осмыслен только при заданном периоде — иначе возвращаем пустой список.
    """
    if plan.date_from is None:
        return []

    out: list[dict[str, Any]] = []
    for r in conn.execute(
        """
        SELECT external_id, number, net FROM documents
        WHERE doc_role = 'payment_request'
          AND (%s::bigint IS NULL OR cp_id = %s)
          AND doc_date >= %s AND doc_date < %s
          AND number NOT IN (
              SELECT base_number FROM documents
              WHERE base_number IS NOT NULL AND shipment_date >= %s AND shipment_date < %s)
        ORDER BY doc_id
        """,
        (plan.cp_id, plan.cp_id, plan.date_from, plan.date_to, plan.date_from, plan.date_to),
    ).fetchall():
        out.append({"kind": "invoice_without_shipment", "doc": r["external_id"],
                    "number": r["number"], "net": r["net"]})

    for r in conn.execute(
        """
        SELECT external_id FROM documents
        WHERE net IS NULL AND doc_role = 'primary'
          AND (%s::bigint IS NULL OR cp_id = %s)
          AND shipment_date >= %s AND shipment_date < %s
        ORDER BY doc_id
        """,
        (plan.cp_id, plan.cp_id, plan.date_from, plan.date_to),
    ).fetchall():
        out.append({"kind": "missing_amount", "doc": r["external_id"]})

    for r in conn.execute(
        """
        SELECT i.external_id AS inv, d.external_id AS doc, i.net AS inv_net, f.net AS fact_net
        FROM documents i
        JOIN documents d ON d.base_number = i.number AND d.cp_id = i.cp_id
        JOIN operation_documents od ON od.doc_id = d.doc_id AND od.role = 'authoritative'
        JOIN amount_fact f ON f.op_id = od.op_id AND f.kind = 'shipment'
        WHERE i.doc_role = 'payment_request' AND i.net <> f.net
        ORDER BY i.doc_id
        """,
    ).fetchall():
        out.append({"kind": "invoice_vs_fact_mismatch", **r})

    return out
