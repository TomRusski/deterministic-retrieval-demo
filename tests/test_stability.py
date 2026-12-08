"""20 прогонов одного вопроса: идентичный состав и идентичная сумма."""

import hashlib
import json

from src.router import ask

Q_AGG = "Найди все УПД по ООО Ромашка за март 2026 и посчитай сумму"
# Вопрос подобран так, чтобы работали ОБА источника: лексемы есть в корпусе (upd-101).
Q_SEM = "поставка оборудования ромашка"


def _fingerprint(ans):
    rows = ans["rows"]
    if rows and "external_id" in rows[0]:
        ids = sorted(r["external_id"] for r in rows)
    else:
        ids = sorted(str(r.get("source_doc")) for r in rows)
    return hashlib.sha256(
        json.dumps([ids, ans["total"]], ensure_ascii=False).encode()
    ).hexdigest()


def test_registry_stability_20_runs():
    runs = [ask(Q_AGG) for _ in range(20)]
    assert len({_fingerprint(r) for r in runs}) == 1
    assert all(r["total"] == "557540.00" for r in runs)
    assert all(r["operations_count"] == 9 for r in runs)
    assert all(r["passport"]["invariant_found_eq_included_plus_excluded"] for r in runs)


def test_semantic_stability_20_runs():
    runs = [ask(Q_SEM) for _ in range(20)]
    assert len({_fingerprint(r) for r in runs}) == 1
    assert all(r["rows"] for r in runs)
    assert all(not r["partial"] for r in runs)
