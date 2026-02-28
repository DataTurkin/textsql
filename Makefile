.PHONY: up down logs api worker index

up:
	docker compose -f infra/docker-compose.yaml --env-file infra/.env up -d --build
	docker compose -f infra/docker-compose.yaml --env-file infra/.env run --rm worker

index:
	docker compose -f infra/docker-compose.yaml --env-file infra/.env run --rm worker

logs:
	docker compose -f infra/docker-compose.yaml --env-file infra/.env logs -f

down:
	docker compose -f infra/docker-compose.yaml --env-file infra/.env down -v --remove-orphans
