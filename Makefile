.DEFAULT_GOAL := help
.PHONY: help up down logs check contract rehearse seed demo demo-down

help: ## Show the commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

.env:
	cp .env.example .env

up: .env ## Build and start everything, then wait until it is healthy
	docker compose up --build --detach --wait
	@echo "Web: http://localhost:5174   API: http://localhost:8100/readyz"

down: ## Stop everything and keep the data
	docker compose down

seed: ## Add demo organizations, users and interviews (password in backend/.demo-password)
	docker compose run --rm -T api python manage.py seed_demo --password-file /app/.demo-password

logs: ## Follow the logs
	docker compose logs --follow

check: ## Run every check that CI runs
	scripts/check.sh

demo: ## Deploy releases A, B and C with blue/green and demo data, then serve http://localhost:8200
	scripts/demo_release_train.sh

demo-down: ## Remove the demo stack and its data
	scripts/demo_release_train.sh down

rehearse: ## Try risky releases and rollbacks under traffic (slow)
	deploy/rehearsal/run.sh build
	for n in 1 2 3 4 5 6; do deploy/rehearsal/run.sh $$n || exit 1; done

contract: .env ## Regenerate the OpenAPI schema and the web client types
	docker compose build --quiet api web
	docker compose run --rm --no-deps -T api python manage.py spectacular --validate --fail-on-warn > backend/openapi.yaml.tmp
	mv backend/openapi.yaml.tmp backend/openapi.yaml
	docker compose run --rm --no-deps -T web npx openapi-typescript < backend/openapi.yaml > web/src/api/schema.d.ts.tmp
	mv web/src/api/schema.d.ts.tmp web/src/api/schema.d.ts
