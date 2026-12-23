# Sparks. Works with GNU make on macOS/Linux and on Windows (GnuWin32 make).
API = services/api
WEB = apps/web
JOB ?= all

# Optional local settings (see .env.example)
-include .env
export

.PHONY: help install dev api web seed test metrics eval process llm-setup lint build start ais-fetch ais-shortlist ais-build ais-weather ais-utc-check ais-assess ais-label

help:
	@echo "make install    install API (uv) and web (pnpm) dependencies"
	@echo "make llm-setup  pull qwen3:4b-instruct + nomic-embed-text and warm up the model"
	@echo "make seed       generate sample data and load it"
	@echo "make dev        start API (:8000) and web (:3000)"
	@echo "make test       backend tests"
	@echo "make metrics    print validation and analysis metrics"
	@echo "make process    run L1 + L2 over all sample emails (fills the cache)"
	@echo "make eval       run LLM evals (JOB=all|L1|L2|L3|L4|L5|L6|L7)"
	@echo "make ais-fetch START=YYYY-MM-DD [END=YYYY-MM-DD]  download real AIS days (Danish Maritime Authority)"
	@echo "make ais-shortlist  rank real ships by continuous steaming in the fetched days"
	@echo "make ais-build MMSI=\"123 456\"  hourly tables and passages for the chosen ships"
	@echo "make ais-weather SHIPS=\"SHIP-A SHIP-K\"  hourly wind, waves and currents along their tracks (Open-Meteo)"
	@echo "make ais-utc-check SHIPS=\"SHIP-A SHIP-K\"  check that AIS timestamps are UTC against modelled currents"
	@echo "make ais-assess SHIPS=\"SHIP-A SHIP-K\"  Clause 29 good-weather speed assessment of the real ships"
	@echo "make ais-label                       Label sample hours from raw AIS, coastline and DMI observations; score the classifier"

install:
	cd $(API) && uv sync
	cd $(WEB) && pnpm install

llm-setup:
	ollama pull qwen3:4b-instruct
	ollama pull nomic-embed-text
	cd $(API) && uv run python -m app.llm.warmup

seed:
	cd $(API) && uv run python -m app.cli seed

dev:
	uv run --project $(API) python scripts/dev.py

api:
	cd $(API) && uv run uvicorn app.main:app --port 8000 --reload

web:
	cd $(WEB) && pnpm dev

build:
	cd $(WEB) && pnpm build

start:
	uv run --project $(API) python scripts/dev.py --prod

test:
	cd $(API) && uv run pytest --cov=app/pipeline --cov=app/analysis --cov-report=term-missing

metrics:
	cd $(API) && uv run python -m app.cli metrics

process:
	cd $(API) && uv run python -m app.cli process

eval:
	cd $(API) && uv run python -m app.evals.runner --job $(JOB)

ais-fetch:
	cd $(API) && uv run python -m app.cli ais-fetch --start $(START) $(if $(END),--end $(END))

ais-shortlist:
	cd $(API) && uv run python -m app.cli ais-shortlist

ais-build:
	cd $(API) && uv run python -m app.cli ais-build --mmsi $(MMSI)

ais-weather:
	cd $(API) && uv run python -m app.cli ais-weather --ship $(SHIPS)

ais-utc-check:
	cd $(API) && uv run python -m app.cli ais-utc-check --ship $(SHIPS)

ais-assess:
	cd $(API) && uv run python -m app.cli ais-assess --ship $(SHIPS)

ais-label:
	cd $(API) && uv run python -m app.cli ais-label

test-web:
	cd $(WEB) && pnpm test

lint:
	cd $(API) && uv run ruff check app tests && uv run mypy app/llm app/analysis app/standards app/realdata
	cd $(WEB) && pnpm lint
