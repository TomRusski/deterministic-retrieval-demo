"""Отказ источника помечается, а не превращается в тихую потерю документов."""

from src.router import ask

Q_SEM = "поставка оборудования ромашка"
Q_AGG = "Найди все УПД по ООО Ромашка за март 2026 и посчитай сумму"


def test_source_failure_is_loud():
    ans = ask(Q_SEM, fail_source="vector")
    assert ans["partial"] is True
    assert "vector" in ans["uncovered_sources"]
    assert ans["passport"]["partial"] is True
    assert ans["rows"]  # уцелевший FTS отдаёт результат, а не пустоту


def test_registry_unaffected_by_vector_failure():
    ans = ask(Q_AGG, fail_source="vector")
    assert ans["partial"] is False and ans["total"] == "557540.00"
