import pytest

from src import facts, linker, seed
from src.db import write_conn


@pytest.fixture(scope="session", autouse=True)
def prepared_db():
    with write_conn() as conn:
        seed.load(conn)
        linker.build(conn)
        facts.rebuild(conn)
    yield
