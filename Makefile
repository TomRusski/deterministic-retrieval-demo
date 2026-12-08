PY := .venv/bin/python
PIP := .venv/bin/pip

up:            ## поднять PostgreSQL+pgvector и дождаться healthy
	docker compose up -d --wait --wait-timeout 120 db
	@echo "DB ready"

init:          ## применить схему
	docker compose exec -T db psql -U demo -d demo < sql/001_schema.sql

seed:          ## загрузить синтетику, собрать связи и факты
	$(PY) -m src.seed

api:           ## запустить API
	.venv/bin/uvicorn src.api:app --reload --port 8000

test:
	$(PY) -m pytest

bench:
	$(PY) -m bench.broken_vs_contract

deps:
	$(PIP) install -r requirements.txt

reset:         ## полный сброс данных
	docker compose down -v && make up && make init && make seed
