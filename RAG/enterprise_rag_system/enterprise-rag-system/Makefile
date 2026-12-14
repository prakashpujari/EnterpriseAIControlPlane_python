# Enterprise RAG System - Makefile
# Usage: make <target>

.PHONY: help install dev-install test lint format run-api run-ingestion docker-up docker-down docker-logs clean

# Default target
help:
	@echo "Enterprise RAG System - Available Commands"
	@echo ""
	@echo "Setup:"
	@echo "  make install        Install production dependencies"
	@echo "  make dev-install    Install with dev dependencies"
	@echo ""
	@echo "Development:"
	@echo "  make run-api        Start FastAPI server (uvicorn with reload)"
	@echo "  make run-ingestion  Ingest documents (usage: make run-ingestion PDF=data/file.pdf)"
	@echo "  make test           Run end-to-end tests"
	@echo "  make lint           Run linting (ruff)"
	@echo "  make format         Format code (ruff format)"
	@echo ""
	@echo "Docker:"
	@echo "  make docker-up      Start all services (Qdrant, Redis, API)"
	@echo "  make docker-down    Stop all services"
	@echo "  make docker-logs    View service logs"
	@echo "  make docker-build   Build API Docker image"
	@echo ""
	@echo "Maintenance:"
	@echo "  make clean          Remove cache and build artifacts"

# Install production dependencies
install:
	pip install --upgrade pip
	pip install -r requirements.txt

# Install with dev dependencies
dev-install: install
	pip install ruff pytest httpx

# Run API server
run-api:
	uvicorn src.main:app --reload --port 8000 --host 0.0.0.0

# Ingest documents
# Usage: make run-ingestion PDF=data/your_file.pdf
run-ingestion:
	python -m src.ingestion $(PDF) --recreate

# Run tests
test:
	python test_rag.py

# Lint code
lint:
	ruff check src/ test_rag.py

# Format code
format:
	ruff format src/ test_rag.py

# Docker commands
docker-up:
	docker-compose up -d

docker-down:
	docker-compose down

docker-logs:
	docker-compose logs -f

docker-build:
	docker-compose build api

docker-restart:
	docker-compose restart api

# Clean up
clean:
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	rm -rf .pytest_cache .ruff_cache 2>/dev/null || true

# Quick start (run everything)
quickstart: docker-up
	@echo "Waiting for services to be ready..."
	@sleep 10
	@echo "Running ingestion (place PDF in data/ first)..."
	@make run-ingestion PDF=data/au_bank_policy.pdf || echo "Add a PDF to data/ first"
	@echo "Starting API..."
	@make run-api