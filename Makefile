# A uv workspace minden csomagja (backend, frontend, clip, database) kell a tesztekhez
# és a típusellenőrzéshez; a sima `uv run` csak a gyökércsomagot telepítené.
RUN := uv run --all-packages
# extra pytest kapcsolók, pl. make test PYTEST_ARGS="--junitxml=report.xml"
PYTEST_ARGS ?=

.PHONY: check-observability backup restore recovery-drill loadgen sync secrets lint typecheck test test-db test-integration test-stack up down logs migrate build image-sizes vendor clean-test-db

sync:
	uv sync --all-packages

secrets:
	mkdir -p secrets
	for s in db_owner_password db_app_password internal_token jwt_secret grafana_admin_password; do \
	  [ -f secrets/$$s ] || openssl rand -hex 24 | tr -d '\n' > secrets/$$s; done
	[ -f secrets/flask_secret ] || python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode(),end='')" > secrets/flask_secret

lint:
	$(RUN) ruff check src tests scripts && $(RUN) ruff format --check src tests scripts
# Prometheus-konfiguráció és a riasztási szabályok unit tesztjei (promtool, Dockerben)
PROMETHEUS_IMAGE := prom/prometheus:v3.17.0
check-observability:
	docker run --rm --entrypoint promtool -v "$(CURDIR)/observability/prometheus:/etc/prometheus:ro" \
	  $(PROMETHEUS_IMAGE) check config /etc/prometheus/prometheus.yml
	docker run --rm --entrypoint promtool -v "$(CURDIR)/observability/prometheus:/etc/prometheus:ro" \
	  -w /etc/prometheus/tests $(PROMETHEUS_IMAGE) test rules slo_test.yml
	python3 -c "import json,sys; json.load(open('observability/grafana/dashboards/pixie.json'))" \
	  && echo "Grafana dashboard: valid JSON"
typecheck:
	$(RUN) pyright
test:
	$(RUN) pytest $(PYTEST_ARGS)

# Eldobható adatbázis az integrációs tesztekhez (127.0.0.1:55432)
test-db:
	docker compose -f docker-compose.test.yml up -d --build --wait
clean-test-db:
	docker compose -f docker-compose.test.yml down -v
test-integration: test-db
	$(RUN) pytest -m integration tests/integration/test_api.py $(PYTEST_ARGS)
# A futó teljes stacken (make up után): hálózati izoláció, CLIP, végponttól végpontig
test-stack:
	$(RUN) pytest -m integration tests/integration/test_stack.py $(PYTEST_ARGS)

build: secrets
	docker compose build
up: secrets
	docker compose up -d --build --wait
down:
	docker compose down
logs:
	docker compose logs -f --tail=100
migrate:
	docker compose run --rm migrate
image-sizes:
	docker images --format '{{.Repository}}:{{.Tag}}\t{{.Size}}' | grep pixie

vendor:
	curl -fsSL https://unpkg.com/htmx.org@2/dist/htmx.min.js -o src/frontend/src/pixie_web/static/vendor/htmx.min.js
	curl -fsSL https://cdn.jsdelivr.net/npm/motion@11/dist/motion.js -o src/frontend/src/pixie_web/static/vendor/motion.js

# Mentés / visszaállítás (docs/recovery.md)
backup:
	scripts/backup.sh
restore:
	@test -n "$(FILE)" || { echo "használat: make restore FILE=backups/pixie-....dump"; exit 1; }
	scripts/restore.sh "$(FILE)"
# Teljes helyreállítási gyakorlat külön compose projektben (a fejlesztői adatokat nem érinti)
recovery-drill: secrets
	scripts/recovery_drill.sh
# Terhelés a futó stackre (a dashboard és az SLI-k kipróbálásához)
loadgen:
	$(RUN) python scripts/loadgen.py --duration $(or $(DURATION),120) --users $(or $(USERS),4)
