"""Факты суммы: одна строка на операцию. Корректировки — дельтой, не второй суммой."""

from .config import RULES_VERSION


def rebuild(conn) -> None:
    conn.execute("DELETE FROM amount_fact")
    ops = conn.execute(
        "SELECT op_id, shipment_date FROM operations ORDER BY op_id"
    ).fetchall()
    for o in ops:
        auth = conn.execute(
            """SELECT d.* FROM operation_documents od JOIN documents d USING (doc_id)
                               WHERE od.op_id=%s AND od.role='authoritative'""",
            (o["op_id"],),
        ).fetchone()
        if auth:
            conn.execute(
                """INSERT INTO amount_fact
                            (op_id, kind, source_doc_id, net, vat, vat_rate, recognition_date, rule_id)
                            VALUES (%s,'shipment',%s,%s,%s,%s,%s,%s)
                            ON CONFLICT DO NOTHING""",
                (
                    o["op_id"],
                    auth["doc_id"],
                    auth["net"],
                    auth["vat"],
                    auth["vat_rate"],
                    o["shipment_date"],
                    f"{RULES_VERSION}:authoritative_priority",
                ),
            )
        for corr in conn.execute(
            """SELECT d.* FROM operation_documents od JOIN documents d USING (doc_id)
                                    WHERE od.op_id=%s AND d.doc_type='ukd' ORDER BY d.doc_id""",
            (o["op_id"],),
        ).fetchall():
            conn.execute(
                """INSERT INTO amount_fact
                            (op_id, kind, source_doc_id, net, vat, vat_rate, recognition_date, rule_id)
                            VALUES (%s,'correction',%s,%s,%s,%s,%s,%s)
                            ON CONFLICT DO NOTHING""",
                (
                    o["op_id"],
                    corr["doc_id"],
                    corr["net"],
                    corr["vat"],
                    corr["vat_rate"],
                    o["shipment_date"],
                    f"{RULES_VERSION}:ukd_delta",
                ),
            )
