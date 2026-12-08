"""Подключения к PostgreSQL.

Типизация: соединение всегда возвращает строки как dict[str, Any].
Способ фиксации типа строк — подкласс Connection[DictRow] с принудительной
фабрикой dict_row; это документированный приём psycopg для статической типизации.

Важно: snapshot.__exit__ аннотирован как Literal[False]. По спецификации типизации
возвращаемый тип bool или Literal[True] означает «исключения могут подавляться»,
и тогда анализатор считает переменные из тела with возможно не привязанными.
Literal[False] фиксирует реальное поведение: исключения пробрасываются.
"""
from __future__ import annotations

from types import TracebackType
from typing import Any, Literal

import psycopg
from psycopg import sql
from psycopg.rows import DictRow, dict_row

from .config import DSN


class DictConnection(psycopg.Connection[DictRow]):
    """Соединение, у которого фабрика строк всегда dict_row.

    Так анализатор видит Cursor[DictRow] и не выводит перегрузку с TupleRow.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["row_factory"] = dict_row
        super().__init__(*args, **kwargs)


def write_conn() -> DictConnection:
    """Запись: загрузка данных, пересборка связей и фактов, сохранение паспорта."""
    return DictConnection.connect(DSN, autocommit=True)


class snapshot:
    """Один снапшот на весь запрос: REPEATABLE READ + READ ONLY.

    Все источники читают одно состояние данных, иначе «14 или 9» — это гонка, а не баг.
    """

    def __init__(self, statement_timeout_ms: int = 5000) -> None:
        self.ms = int(statement_timeout_ms)
        self.conn: DictConnection | None = None

    def __enter__(self) -> DictConnection:
        conn = DictConnection.connect(DSN)
        # SET TRANSACTION обязан быть первым оператором транзакции.
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        # Значение подставляется через sql.Literal, а не f-строкой: PEP 675 и безопасность.
        conn.execute(sql.SQL("SET LOCAL statement_timeout = {}").format(sql.Literal(self.ms)))
        self.conn = conn
        return conn

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> Literal[False]:
        """Никогда не подавляет исключения: rollback, close, проброс дальше."""
        if self.conn is not None:
            self.conn.rollback()
            self.conn.close()
            self.conn = None
        return False


def data_version(conn: psycopg.Connection[DictRow]) -> str:
    """Отпечаток среза данных: меняется при загрузке, исправлении, смене статуса."""
    row = conn.execute("""
        SELECT md5(coalesce(string_agg(
                 external_id || ':' || content_hash || ':' || version || ':' || status,
                 '|' ORDER BY doc_id), '')) AS v
        FROM documents
    """).fetchone()
    assert row is not None, "агрегат всегда возвращает одну строку"
    return row["v"]
