"""Конфигурация и версии. Всё, что влияет на результат, входит в отпечаток конфига."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

RULES_VERSION = "rules-v1"  # версия правил склейки комплектов и признания суммы
PLANNER_VERSION = "planner-v1"  # версия разбора вопроса в план


@dataclass(frozen=True)
class RetrievalConfig:
    knn_k: int = 10  # размер списка кандидатов для семантики (класс B)
    fts_k: int = 10  # размер списка полнотекстового поиска
    rrf_k: int = 60  # фиксированный параметр Reciprocal Rank Fusion
    page_size: int = 50  # лимит реестра берётся из конфига, не из генерации модели
    deadline_ms: int = 5000  # дедлайн на запрос целиком, а не на каждый источник

    def fingerprint(self) -> str:
        return (
            f"knn{self.knn_k}|fts{self.fts_k}|rrf{self.rrf_k}"
            f"|page{self.page_size}|dl{self.deadline_ms}"
        )


CFG = RetrievalConfig(
    knn_k=int(os.getenv("KNN_K", "10")),
    fts_k=int(os.getenv("FTS_K", "10")),
    rrf_k=int(os.getenv("RRF_K", "60")),
    page_size=int(os.getenv("PAGE_SIZE", "50")),
    deadline_ms=int(os.getenv("DEADLINE_MS", "5000")),
)
DSN = os.getenv("PG_DSN", "postgresql://demo:demo@localhost:5433/demo")
