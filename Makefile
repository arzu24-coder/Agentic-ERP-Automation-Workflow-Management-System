include .env
export

ifeq ($(ENVIRONMENT),development)
COMPOSE = docker compose -f docker-compose.yml -f docker-compose.local.yml
else ifeq ($(ENVIRONMENT),prod)
COMPOSE = docker compose -f docker-compose.yml
else
$(error ENVIRONMENT must be "development" or "prod", got "$(ENVIRONMENT)")
endif

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

rebuild:
	$(COMPOSE) down
	$(COMPOSE) up --build

db-check:
	docker exec docforensic-postgresql psql -U $(POSTGRES_USER) -d workflow_db -c "SELECT 1;"

migrate-status:
	docker exec docforensic-email-workflow alembic current

migration:
	docker exec docforensic-email-workflow alembic revision --autogenerate -m "$(name)"

migrate:
	docker exec docforensic-email-workflow alembic upgrade head

seed_activity:
	docker exec docforensic-email-workflow python seed_script/seed_activity.py