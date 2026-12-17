.PHONY: up down build logs migrate seed test test-backend test-frontend eval fmt

up:            ## start db, redis, api, worker
	docker compose up -d --build
down:
	docker compose down
build:
	docker compose build
logs:
	docker compose logs -f api worker
migrate:
	docker compose exec api alembic upgrade head
seed:          ## demo firms, users, clients (+ optional fixture upload)
	docker compose exec api python -m scripts.seed
test: test-backend test-frontend
test-backend:
	docker compose exec api pytest -q
test-frontend:
	cd frontend && npm test --silent
eval:          ## run the repeatable evaluation harness, write evaluation/evaluation-results.md
	docker compose exec api python -m scripts.run_evaluation
