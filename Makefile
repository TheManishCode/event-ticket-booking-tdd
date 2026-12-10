.PHONY: up down api-test api-lint seed

up:
	docker compose up --build -d

down:
	docker compose down

api-test:
	cd backend && pytest -q

api-lint:
	cd backend && ruff check .

seed:
	cd backend && python -m scripts.seed
