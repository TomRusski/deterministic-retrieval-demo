"""Вопрос → план. Даты, контрагент и лимиты резолвит СЕРВЕР, не модель.

Здесь rule-based парсер как заглушка LLM: он изолирует демо от недетерминизма генерации.
Боевая замена: LLM со structured output по схеме Plan, temperature=0, тот же резолвер дат
и обязательный кэш по plan_hash. Принцип не меняется: модель предлагает план, сервер его
нормализует и исполняет детерминированно.
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from .config import CFG, PLANNER_VERSION, RULES_VERSION
from .embedder import EMBEDDER_VERSION
from .models import Plan

MONTHS = {
    "январ": 1,
    "феврал": 2,
    "март": 3,
    "апрел": 4,
    "май": 5,
    "мая": 5,
    "июн": 6,
    "июл": 7,
    "август": 8,
    "сентябр": 9,
    "октябр": 10,
    "ноябр": 11,
    "декабр": 12,
}

def _resolve_month(q: str) -> int | None:
    """Месяц ищется по началу слова: 'ромашка' и 'сумма' не должны давать 'май'."""
    for stem, num in MONTHS.items():
        if re.search(r"\b" + stem, q):
            return num
    return None


DEFAULT_YEAR = 2026
_plan_cache: dict[str, Plan] = {}


def _norm(q: str) -> str:
    return " ".join(q.lower().split())


def resolve_plan(question: str, cps: Sequence[Mapping[str, Any]]) -> Plan:
    q = _norm(question)
    if q in _plan_cache:
        return _plan_cache[q]

    if any(w in q for w in ("сумм", "итог", "посчитай")):
        intent = "aggregate"
    elif any(w in q for w in ("все", "найди", "реестр", "упд")):
        intent = "registry"
    else:
        intent = "semantic"

    cp_id = next((c["cp_id"] for c in cps if c["alias"] in q), None)

    m = re.search(r"20\d{2}", q)
    year = int(m.group()) if m else DEFAULT_YEAR
    month = _resolve_month(q)

    dfrom = dto = None
    if month:
        dfrom = date(year, month, 1)
        dto = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)

    plan = Plan(
        intent=intent,
        cp_id=cp_id,
        date_from=dfrom,
        date_to=dto,
        question=question,
        limit=CFG.page_size,
    )
    _plan_cache[q] = plan
    return plan


def plan_hash(plan: Plan, data_version: str) -> str:
    """Ключ воспроизводимости: план + срез данных + версии моделей/правил + конфиг."""
    payload = {
        "plan": json.loads(plan.model_dump_json()),
        "data": data_version,
        "embedder": EMBEDDER_VERSION,
        "rules": RULES_VERSION,
        "planner": PLANNER_VERSION,
        "cfg": CFG.fingerprint(),
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
