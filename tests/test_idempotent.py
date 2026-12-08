"""Повторная загрузка того же набора не меняет ни состав, ни сумму."""
from src import facts, linker, seed
from src.db import snapshot, write_conn
from src.router import ask

Q = "Найди все УПД по ООО Ромашка за март 2026 и посчитай сумму"


def _documents_count() -> int:
    with snapshot() as conn:
        row = conn.execute("SELECT count(*) AS c FROM documents").fetchone()
        assert row is not None
        return row["c"]


def test_reingest_is_idempotent():
    before = ask(Q)
    n_before = _documents_count()

    with write_conn() as conn:
        added = seed.load(conn)
        linker.build(conn)
        facts.rebuild(conn)

    n_after = _documents_count()
    after = ask(Q)

    assert added == 0, "повторная загрузка не должна добавлять документы"
    assert n_before == n_after
    assert before["total"] == after["total"] == "557540.00"
    assert before["documents_count"] == after["documents_count"]
    assert before["operations_count"] == after["operations_count"] == 9
