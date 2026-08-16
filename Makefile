.PHONY: help install ingest test lint fmt serve-stdio serve-http clean

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

install:  ## Install dependencies into .venv
	uv sync --extra dev

ingest:  ## Download CanadaBuys data and build the SQLite database
	uv run python -m maple_procure.ingest

test:  ## Run the test suite
	uv run pytest

lint:  ## Check formatting and lint rules
	uv run ruff check .
	uv run ruff format --check .

fmt:  ## Auto-format and auto-fix
	uv run ruff format .
	uv run ruff check --fix .

serve-stdio:  ## Run the MCP server over stdio (for Claude Desktop / Claude Code)
	uv run python -m maple_procure.server

serve-http:  ## Run the FastAPI host with the MCP server mounted over streamable HTTP
	uv run uvicorn maple_procure.app:app --host 127.0.0.1 --port 8000

clean:  ## Remove the database and downloaded data
	rm -rf data/ exports/ .pytest_cache/ .ruff_cache/
