"""Инварианты учёта и расчёта: то, ради чего заказчик платит."""
from decimal import Decimal

from src.db import snapshot
from src.router import ask

Q = "Найди все УПД по ООО Ромашка за март 2026 и посчитай сумму"


def test_invoice_and_transport_never_in_facts():
    """Счёт на оплату и ТТН/ТН не могут быть источником суммы."""
    with snapshot() as conn:
        row = conn.execute(
            """SELECT count(*) AS c FROM amount_fact f
               JOIN documents d ON d.doc_id = f.source_doc_id
               WHERE d.doc_role IN ('payment_request', 'transport')"""
        ).fetchone()
        assert row is not None
        bad = row["c"]
    assert bad == 0


def test_corrected_replaces_not_adds():
    """Исправленный УПД заменяет исходный: одна строка shipment, сумма 32000."""
    with snapshot() as conn:
        rows = conn.execute(
            """SELECT f.net FROM amount_fact f
               JOIN documents d ON d.doc_id = f.source_doc_id
               WHERE d.number = 'УПД-104' AND f.kind = 'shipment'"""
        ).fetchall()
    assert [r["net"] for r in rows] == [Decimal("32000.00")]


def test_ukd_is_delta():
    """Корректировка идёт дельтой, а не второй абсолютной суммой."""
    with snapshot() as conn:
        rows = conn.execute(
            """SELECT f.net FROM amount_fact f
               JOIN documents d ON d.doc_id = f.source_doc_id
               WHERE d.doc_type = 'ukd' AND f.kind = 'correction'"""
        ).fetchall()
    assert [r["net"] for r in rows] == [Decimal("-2000.00")]


def test_no_duplicate_facts():
    """На операцию и вид факта — не более одной строки от одного документа."""
    with snapshot() as conn:
        row = conn.execute(
            """SELECT count(*) AS c FROM (
                   SELECT op_id, kind, source_doc_id
                   FROM amount_fact
                   GROUP BY op_id, kind, source_doc_id
                   HAVING count(*) > 1) t"""
        ).fetchone()
        assert row is not None
        dup = row["c"]
    assert dup == 0


def test_identical_shipments_not_merged():
    """Две поставки с одинаковой датой и суммой, но разными номерами, остаются разными."""
    ans = ask(Q)
    docs = {r["source_doc"] for r in ans["rows"]}
    assert {"upd-108", "upd-109"} <= docs


def test_funnel_numbers():
    """Воронка паспорта: 30 кандидатов → 10 включённых → 20 исключённых → 9 операций."""
    passport = ask(Q)["passport"]
    assert passport["funnel"] == {
        "found": 30, "included": 10, "excluded": 20, "operations": 9,
    }
    assert passport["invariant_found_eq_included_plus_excluded"] is True
