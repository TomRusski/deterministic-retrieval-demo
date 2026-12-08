"""Синтетический архив: 9 поставок ООО «Ромашка» за март 2026 и шум вокруг них.

Эталон (заверенный «бухгалтером» в рамках демо): 557 540,00 ₽.
Загрузка идемпотентна по external_id; повторный скан имеет тот же content_hash.
"""

import hashlib
import json
from decimal import Decimal

from . import facts, linker
from .db import write_conn
from .embedder import vector_literal

CP = [
    ("7701234567", "770101001", "ООО «Ромашка»", "ромашка"),
    ("7709876543", "770901001", "АО «Альфа»", "альфа"),
]

# (external_id, type, role, cp_inn, number, doc_date, shipment_date, net, vat, base, body)
ROWS = [
    # --- поставка 1: счёт + УПД-1 + ТТН
    (
        "inv-101",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-101",
        "2026-03-03",
        None,
        "100000.00",
        "22000.00",
        None,
        "счёт на оплату поставка оборудования",
    ),
    (
        "upd-101",
        "upd1",
        "primary",
        "7701234567",
        "УПД-101",
        "2026-03-05",
        "2026-03-05",
        "100000.00",
        "22000.00",
        "С-101",
        "упд поставка оборудования ромашка март",
    ),
    (
        "ttn-101",
        "ttn",
        "transport",
        "7701234567",
        "ТТН-101",
        "2026-03-05",
        "2026-03-05",
        "100000.00",
        "22000.00",
        "С-101",
        "товарно транспортная накладная перевозка груза",
    ),
    # --- поставка 2: УПД + повторный скан того же документа
    (
        "inv-102",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-102",
        "2026-03-09",
        None,
        "50000.00",
        "11000.00",
        None,
        "счёт на оплату материалы",
    ),
    (
        "upd-102",
        "upd1",
        "primary",
        "7701234567",
        "УПД-102",
        "2026-03-10",
        "2026-03-10",
        "50000.00",
        "11000.00",
        "С-102",
        "упд материалы ромашка",
    ),
    (
        "upd-102-dup",
        "upd1",
        "primary",
        "7701234567",
        "УПД-102",
        "2026-03-10",
        "2026-03-10",
        "50000.00",
        "11000.00",
        "С-102",
        "упд материалы ромашка",
    ),
    # --- поставка 3: комплект ТОРГ-12 + счёт-фактура + транспортная накладная
    (
        "inv-103",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-103",
        "2026-03-11",
        None,
        "80000.00",
        "17600.00",
        None,
        "счёт на оплату комплект мебели",
    ),
    (
        "torg-103",
        "torg12",
        "primary",
        "7701234567",
        "Т-103",
        "2026-03-12",
        "2026-03-12",
        "80000.00",
        "17600.00",
        "С-103",
        "торг 12 накладная мебель",
    ),
    (
        "sf-103",
        "sf",
        "vat",
        "7701234567",
        "СФ-103",
        "2026-03-12",
        "2026-03-12",
        "80000.00",
        "17600.00",
        "Т-103",
        "счёт фактура ндс мебель",
    ),
    (
        "tn-103",
        "tn",
        "transport",
        "7701234567",
        "ТН-103",
        "2026-03-12",
        "2026-03-12",
        None,
        None,
        "Т-103",
        "транспортная накладная перевозка без стоимости",
    ),
    # --- поставка 4: исправленный УПД заменяет исходный (30000 → 32000)
    (
        "inv-104",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-104",
        "2026-03-14",
        None,
        "30000.00",
        "6600.00",
        None,
        "счёт на оплату услуги монтажа",
    ),
    (
        "upd-104-v1",
        "upd1",
        "primary",
        "7701234567",
        "УПД-104",
        "2026-03-15",
        "2026-03-15",
        "30000.00",
        "6600.00",
        "С-104",
        "упд услуги монтажа",
    ),
    (
        "upd-104-v2",
        "upd1",
        "primary",
        "7701234567",
        "УПД-104",
        "2026-03-15",
        "2026-03-15",
        "32000.00",
        "7040.00",
        "С-104",
        "упд услуги монтажа исправленный",
    ),
    # --- поставка 5: УПД + УКД (дельта -2000)
    (
        "inv-105",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-105",
        "2026-03-17",
        None,
        "20000.00",
        "4400.00",
        None,
        "счёт на оплату запчасти",
    ),
    (
        "upd-105",
        "upd1",
        "primary",
        "7701234567",
        "УПД-105",
        "2026-03-18",
        "2026-03-18",
        "20000.00",
        "4400.00",
        "С-105",
        "упд запчасти ромашка",
    ),
    (
        "ukd-105",
        "ukd",
        "correction",
        "7701234567",
        "УКД-105",
        "2026-03-19",
        "2026-03-18",
        "-2000.00",
        "-440.00",
        "УПД-105",
        "укд корректировка стоимости запчасти",
    ),
    # --- поставка 6: УПД статус 2 + отдельный счёт-фактура
    (
        "inv-106",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-106",
        "2026-03-19",
        None,
        "45000.00",
        "9900.00",
        None,
        "счёт на оплату кабель",
    ),
    (
        "upd-106",
        "upd2",
        "primary",
        "7701234567",
        "УПД-106",
        "2026-03-20",
        "2026-03-20",
        "45000.00",
        "9900.00",
        "С-106",
        "упд статус 2 кабель передаточный документ",
    ),
    (
        "sf-106",
        "sf",
        "vat",
        "7701234567",
        "СФ-106",
        "2026-03-20",
        "2026-03-20",
        "45000.00",
        "9900.00",
        "УПД-106",
        "счёт фактура ндс кабель",
    ),
    # --- поставка 7: одна поставка, две машины (две ТТН)
    (
        "inv-107",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-107",
        "2026-03-24",
        None,
        "12000.00",
        "2640.00",
        None,
        "счёт на оплату крепёж",
    ),
    (
        "upd-107",
        "upd1",
        "primary",
        "7701234567",
        "УПД-107",
        "2026-03-25",
        "2026-03-25",
        "12000.00",
        "2640.00",
        "С-107",
        "упд крепёж ромашка",
    ),
    (
        "ttn-107a",
        "ttn",
        "transport",
        "7701234567",
        "ТТН-107А",
        "2026-03-25",
        "2026-03-25",
        "6000.00",
        "1320.00",
        "С-107",
        "ттн первая машина крепёж",
    ),
    (
        "ttn-107b",
        "ttn",
        "transport",
        "7701234567",
        "ТТН-107Б",
        "2026-03-25",
        "2026-03-25",
        "6000.00",
        "1320.00",
        "С-107",
        "ттн вторая машина крепёж",
    ),
    # --- поставки 8 и 9: одинаковые дата и сумма, РАЗНЫЕ номера → склеивать нельзя
    (
        "inv-108",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-108",
        "2026-03-26",
        None,
        "60000.00",
        "13200.00",
        None,
        "счёт на оплату партия металла",
    ),
    (
        "upd-108",
        "upd1",
        "primary",
        "7701234567",
        "УПД-108",
        "2026-03-27",
        "2026-03-27",
        "60000.00",
        "13200.00",
        "С-108",
        "упд партия металла первая",
    ),
    (
        "inv-109",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-109",
        "2026-03-26",
        None,
        "60000.00",
        "13200.00",
        None,
        "счёт на оплату партия металла",
    ),
    (
        "upd-109",
        "upd1",
        "primary",
        "7701234567",
        "УПД-109",
        "2026-03-27",
        "2026-03-27",
        "60000.00",
        "13200.00",
        "С-109",
        "упд партия металла вторая",
    ),
    # --- шум: счёт марта, отгрузка апреля; другой контрагент; авансовый СФ; нераспознанная сумма
    (
        "inv-110",
        "invoice_payment",
        "payment_request",
        "7701234567",
        "С-110",
        "2026-03-28",
        None,
        "70000.00",
        "15400.00",
        None,
        "счёт на оплату апрельская поставка",
    ),
    (
        "upd-110",
        "upd1",
        "primary",
        "7701234567",
        "УПД-110",
        "2026-04-02",
        "2026-04-02",
        "70000.00",
        "15400.00",
        "С-110",
        "упд апрельская поставка",
    ),
    (
        "upd-201",
        "upd1",
        "primary",
        "7709876543",
        "УПД-201",
        "2026-03-15",
        "2026-03-15",
        "90000.00",
        "19800.00",
        "С-201",
        "упд альфа март",
    ),
    (
        "sf-adv-101",
        "sf_advance",
        "vat",
        "7701234567",
        "СФ-АВ-101",
        "2026-03-02",
        None,
        "0.00",
        "22000.00",
        "С-101",
        "счёт фактура на аванс предоплата",
    ),
    (
        "upd-111",
        "upd1",
        "primary",
        "7701234567",
        "УПД-111",
        "2026-03-29",
        "2026-03-29",
        None,
        None,
        "С-111",
        "упд сумма не распознана ocr",
    ),
]

# Явные связи «исправляет» и «корректирует» — по внешним идентификаторам
SUPERSEDES = {"upd-104-v2": "upd-104-v1"}
CORRECTS = {"ukd-105": "upd-105"}
# Повторный скан: тот же content_hash, другой external_id
DUP_OF = {"upd-102-dup": "upd-102"}


def content_hash(row: dict) -> str:
    payload = {
        "doc_type": row["doc_type"],
        "number": row["number"],
        "doc_date": row["doc_date"],
        "shipment_date": row["shipment_date"],
        "net": row["net"],
        "vat": row["vat"],
        "body": row["body"],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def load(conn) -> int:
    for inn, kpp, name, alias in CP:
        conn.execute(
            """INSERT INTO counterparties (inn, kpp, name, alias) VALUES (%s,%s,%s,%s)
                        ON CONFLICT (inn, kpp) DO NOTHING""",
            (inn, kpp, name, alias),
        )
    cp = {
        r["inn"]: r["cp_id"]
        for r in conn.execute("SELECT cp_id, inn FROM counterparties")
    }

    inserted = 0
    for ext, dtype, role, inn, number, ddate, sdate, net, vat, base, body in ROWS:
        row = dict(
            doc_type=dtype,
            number=number,
            doc_date=ddate,
            shipment_date=sdate,
            net=net,
            vat=vat,
            body=body,
        )
        cur = conn.execute(
            """
            INSERT INTO documents (external_id, content_hash, doc_type, doc_role, cp_id, number,
                                   doc_date, shipment_date, net, vat, vat_rate, version, base_number, body, embedding)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::vector)
            ON CONFLICT (external_id) DO NOTHING
        """,
            (
                ext,
                content_hash(row),
                dtype,
                role,
                cp[inn],
                number,
                ddate,
                sdate,
                None if net is None else Decimal(net),
                None if vat is None else Decimal(vat),
                Decimal("22.00"),
                2 if ext.endswith("v2") else 1,
                base,
                body,
                vector_literal(body),
            ),
        )
        inserted += cur.rowcount

    ids = {
        r["external_id"]: r["doc_id"]
        for r in conn.execute("SELECT doc_id, external_id FROM documents")
    }
    for new, old in SUPERSEDES.items():
        conn.execute(
            "UPDATE documents SET supersedes=%s WHERE doc_id=%s", (ids[old], ids[new])
        )
    for corr, target in CORRECTS.items():
        conn.execute(
            "UPDATE documents SET corrects=%s WHERE doc_id=%s", (ids[target], ids[corr])
        )
    return inserted


def main():
    with write_conn() as conn:
        n = load(conn)
        stats = linker.build(conn)
        facts.rebuild(conn)
        row = conn.execute("""SELECT sum(f.net + f.vat) AS t FROM amount_fact f
                              JOIN operations o USING (op_id)
                              WHERE o.cp_id = (SELECT cp_id FROM counterparties WHERE alias='ромашка')
                                AND o.shipment_date >= '2026-03-01' AND o.shipment_date < '2026-04-01'""").fetchone()
        assert row is not None
        total = row["t"]
    print(f"Новых документов: {n}")
    print(f"Сборка: {stats}")
    print(f"Эталонная сумма за март: {total}")

if __name__ == "__main__":
    main()
