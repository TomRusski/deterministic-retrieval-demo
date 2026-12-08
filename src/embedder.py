"""Детерминированный синтетический эмбеддинг.

Зачем не bge-m3: демо изолирует воспроизводимость ПАЙПЛАЙНА, а не качество модели.
Хеш-эмбеддинг даёт битовую стабильность и не тянет torch/GPU.
Точка замены на реальную модель — функция embed(), версия фиксируется в EMBEDDER_VERSION.
"""

import hashlib
import math
import re

DIM = 64
EMBEDDER_VERSION = "synthetic-hash-v1"


def embed(text: str) -> list[float]:
    vec = [0.0] * DIM
    for tok in re.findall(r"[а-яa-z0-9]+", text.lower()):
        h = int.from_bytes(hashlib.sha256(tok.encode("utf-8")).digest()[:8], "big")
        vec[h % DIM] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [round(x / norm, 6) for x in vec]  # округление фиксирует представление


def vector_literal(text: str) -> str:
    """Литерал для приведения %s::vector в pgvector."""
    return "[" + ",".join(f"{x:.6f}" for x in embed(text)) + "]"
