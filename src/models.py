"""Строгая схема плана. Модель не имеет права добавлять произвольные поля."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Intent = Literal["registry", "aggregate", "semantic"]


class Plan(BaseModel):
    intent: Intent
    cp_id: int | None = None
    date_from: date | None = None
    date_to: date | None = None  # полуинтервал [from, to)
    question: str
    limit: int = Field(ge=1, le=500)

    model_config = {"extra": "forbid"}
