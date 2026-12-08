"""Контраст режимов на одних данных: то, что показываем заказчику за 2 минуты."""

from src.router import ask

Q = "Найди все УПД по ООО Ромашка за март 2026 и посчитай сумму"


def main():
    print("=== BROKEN: пост-фильтр после top-k, гонки, тихая обрезка ===")
    for i in range(5):
        a = ask(Q, mode="broken")
        print(
            f"прогон {i + 1}: документов={a['documents_count']:>2}  сумма={a['total']}"
        )

    print("\n=== CONTRACT: префильтр, факты операций, паспорт выборки ===")
    hashes, totals = set(), set()
    for _ in range(20):
        a = ask(Q)
        hashes.add(
            a["plan_hash"]
            + "|"
            + str(a["documents_count"])
            + "|"
            + str(a["operations_count"])
        )
        totals.add(a["total"])
    print(f"уникальных результатов за 20 прогонов: {len(hashes)}; суммы: {totals}")

    a = ask(Q)
    f = a["passport"]["funnel"]
    print(
        f"воронка: найдено {f['found']} → включено {f['included']} → операций {f['operations']}"
    )
    print(
        f"инвариант полноты: {a['passport']['invariant_found_eq_included_plus_excluded']}"
    )
    print("\nПричины исключений:")
    for e in a["passport"]["excluded_detail"]:
        print(f"  {e['external_id']:<14} {e['label']}")
    print("\nОтчёт расхождений:")
    for r in a["reconciliation"]:
        print(" ", r)


if __name__ == "__main__":
    main()
