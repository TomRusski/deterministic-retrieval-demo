"""Слой операций: сборка комплектов документов в одну хозяйственную поставку.

Принципы:
  * правила детерминированные и упорядоченные, каждое ребро помечено rule_id;
  * носитель суммы выбирается по приоритету: исправленный УПД-1 (старшая версия)
    → УПД-1 → ТОРГ-12 → УПД-2. Счёт на оплату, ТТН/ТН и авансовый счёт-фактура
    источником суммы не бывают никогда;
  * исправленный документ ЗАМЕНЯЕТ исходный, УКД даёт дельту (см. facts.py);
  * повторный скан (тот же content_hash) не создаёт вторую операцию;
  * две реальные поставки с одинаковой датой и суммой, но разными номерами, НЕ склеиваются;
  * непокрытый комплект не теряется молча: попадает в stats["unlinked"] и отчёт расхождений.

Точка расширения: вероятностное сопоставление (нормализация наименований, bge-m3)
должно возвращать confidence и очередь спорных случаев оператору.
"""
from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import DictRow

from .config import RULES_VERSION

# Приоритет документа-носителя суммы поставки.
PRIORITY = {"upd1": 3, "torg12": 2, "upd2": 1}

# Типы, не прикрепляемые как сопроводительные: авансовый счёт-фактура — не факт реализации.
SKIP_SUPPORTING_TYPES = {"sf_advance"}


def _rule(name: str) -> str:
    """Единый формат идентификатора правила: версия правил + имя правила."""
    return f"{RULES_VERSION}:{name}"


def build(conn: psycopg.Connection[DictRow]) -> dict[str, Any]:
    """Полная идемпотентная пересборка связей и операций. Возвращает счётчики."""
    stats: dict[str, Any] = {
        "operations": 0,
        "operation_documents": 0,
        "doc_links": 0,
        "duplicate_scans": 0,
        "superseded": 0,
        "unlinked": [],
    }

    def link(src: int, dst: int, kind: str, rule: str, confidence: str = "1.000") -> None:
        """Ребро графа документов. Повторное добавление того же ребра игнорируется."""
        cur = conn.execute(
            """INSERT INTO doc_links (src_doc_id, dst_doc_id, link_type, rule_id, confidence)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (src, dst, kind, _rule(rule), confidence),
        )
        stats["doc_links"] += cur.rowcount

    def add_member(op_id: int, doc_id: int, role: str) -> None:
        """Привязка документа к операции: authoritative или supporting."""
        cur = conn.execute(
            """INSERT INTO operation_documents (op_id, doc_id, role)
               VALUES (%s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (op_id, doc_id, role),
        )
        stats["operation_documents"] += cur.rowcount

    # Атомарность: при сбое архив не останется без операций и фактов.
    with conn.transaction():
        docs = conn.execute("SELECT * FROM documents ORDER BY doc_id").fetchall()

        conn.execute("DELETE FROM doc_links")
        conn.execute("DELETE FROM operation_documents")
        conn.execute("DELETE FROM operations")      # каскадно очищает amount_fact

        if not docs:
            return stats

        by_id = {d["doc_id"]: d for d in docs}

        # Индекс первичных документов: представитель — младший doc_id (обход упорядочен).
        primaries: dict[tuple[int, str], DictRow] = {}
        for d in docs:
            if d["doc_type"] in PRIORITY:
                primaries.setdefault((d["cp_id"], d["number"]), d)

        invoices = {(d["cp_id"], d["number"]): d
                    for d in docs if d["doc_role"] == "payment_request"}

        # R4: повторные сканы.
        reps: dict[str, int] = {}
        dup_of: dict[int, int] = {}
        for d in docs:
            rep = reps.setdefault(d["content_hash"], d["doc_id"])
            if d["doc_id"] != rep:
                dup_of[d["doc_id"]] = rep
        stats["duplicate_scans"] = len(dup_of)

        # R5: документы, заменённые исправленными.
        superseded = {d["supersedes"] for d in docs if d["supersedes"]}
        stats["superseded"] = len(superseded)

        def group_number(d: DictRow) -> str | None:
            """Номер комплекта: счёт-основание либо номер первичного документа."""
            bn = d["base_number"]
            if d["doc_type"] in PRIORITY:
                return bn or d["number"]
            if bn and (d["cp_id"], bn) in primaries:
                target = primaries[(d["cp_id"], bn)]
                return target["base_number"] or target["number"]
            if bn and (d["cp_id"], bn) in invoices:
                return bn
            return None

        # Явные связи: исправление, корректировка, дубль скана.
        for d in docs:
            if d["supersedes"]:
                link(d["doc_id"], d["supersedes"], "supersedes", "R5_explicit")
            if d["corrects"]:
                link(d["doc_id"], d["corrects"], "corrects", "R6_explicit")
        for dup, rep in sorted(dup_of.items()):
            link(dup, rep, "duplicate_scan", "R4_content_hash")

        # Формирование операций: только первичные, не дубль, не заменённые, с суммой и датой.
        groups: dict[str, dict[str, Any]] = {}
        for d in docs:
            if d["doc_type"] not in PRIORITY:
                continue
            if d["doc_id"] in dup_of or d["doc_id"] in superseded:
                continue
            if d["net"] is None or d["shipment_date"] is None:
                continue
            key = f'{d["cp_id"]}|{d["shipment_date"]}|{group_number(d)}'
            groups.setdefault(
                key, {"cp_id": d["cp_id"], "shipment_date": d["shipment_date"], "members": []}
            )["members"].append(d)

        op_ids: dict[str, int] = {}
        auth_of: dict[str, int] = {}
        for key in sorted(groups):                  # стабильный порядок вставки
            g = groups[key]
            row = conn.execute(
                """INSERT INTO operations (op_key, cp_id, shipment_date)
                   VALUES (%s, %s, %s) RETURNING op_id""",
                (key, g["cp_id"], g["shipment_date"]),
            ).fetchone()
            assert row is not None, "INSERT … RETURNING обязан вернуть строку"
            op_id = row["op_id"]
            op_ids[key] = op_id
            stats["operations"] += 1

            # Приоритет источника, затем старшая версия, затем младший doc_id.
            # min возвращает первый минимальный элемент — как и sorted(...)[0], ничьи не плывут.
            auth = min(
                g["members"],
                key=lambda d: (-PRIORITY[d["doc_type"]], -d["version"], d["doc_id"]),
            )
            auth_of[key] = auth["doc_id"]

            for d in g["members"]:
                role = "authoritative" if d["doc_id"] == auth["doc_id"] else "supporting"
                add_member(op_id, d["doc_id"], role)

        # Сопроводительные документы: НДС-компаньоны, транспорт, корректировки.
        for d in docs:
            if (d["doc_type"] in PRIORITY
                    or d["doc_type"] in SKIP_SUPPORTING_TYPES
                    or d["doc_role"] == "payment_request"):
                continue

            # УКД привязывается к корректируемому документу, а не к собственной дате.
            target = by_id.get(d["corrects"]) if d["corrects"] else None
            ref = target or d
            gn = group_number(ref)
            if gn is None or ref["shipment_date"] is None:
                stats["unlinked"].append(d["external_id"])
                continue

            key = f'{d["cp_id"]}|{ref["shipment_date"]}|{gn}'
            if key not in op_ids:
                stats["unlinked"].append(d["external_id"])
                continue

            add_member(op_ids[key], d["doc_id"], "supporting")
            kind = ("corrects" if d["doc_type"] == "ukd"
                    else "vat_companion" if d["doc_role"] == "vat"
                    else "accompanies")
            link(d["doc_id"], auth_of[key], kind, "R1_R3_reference")

        # Счёт-основание → авторитетный документ операции.
        for key in sorted(op_ids):
            auth_doc = by_id[auth_of[key]]
            bn = auth_doc["base_number"]
            inv = invoices.get((auth_doc["cp_id"], bn)) if bn else None
            if inv:
                link(inv["doc_id"], auth_doc["doc_id"], "basis_for", "R1_invoice_number")

    return stats
