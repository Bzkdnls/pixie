# A uv workspace minden csomagja (backend, frontend, clip, database) kell a tesztekhez
# és a típusellenőrzéshez; a sima `uv run` csak a gyökércsomagot telepítené.
RUN := uv run --all-packages
# extra pytest kapcsolók, pl. make test PYTEST_ARGS="--junitxml=report.xml"
PYTEST_ARGS ?=

.PHONY: security-scan scan-secrets scan-repo scan-images sbom check-observability backup restore recovery-drill loadgen sync secrets lint typecheck test test-db test-integration test-stack up down logs migrate build image-sizes vendor clean-test-db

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

# ---- Biztonsági vizsgálat és SBOM (docs/supply-chain.md) ----
# A szkennerek Docker-image-ként, digestre rögzítve futnak: helyben és a CI-ban ugyanaz a verzió.
TRIVY_IMAGE := aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36
SYFT_IMAGE := anchore/syft:v1.57.2@sha256:e97e20b6e6d1699c60296b66ab337941724f9bd06ac279d893eda89601fc4b2a
GITLEAKS_IMAGE := zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
TRIVY_CACHE ?= $(HOME)/.cache/trivy
IMAGES ?= pixie-backend pixie-frontend pixie-clip pixie-migrate pixie-db
TRIVY := docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$(TRIVY_CACHE):/root/.cache/trivy" \
  -v "$(CURDIR):/repo" -w /repo $(TRIVY_IMAGE)
# kapu: javítható HIGH/CRITICAL sebezhetőség, bármilyen titok vagy HIGH/CRITICAL konfigurációs hiba
TRIVY_GATE := --exit-code 1 --ignore-unfixed --severity HIGH,CRITICAL

security-scan: scan-secrets scan-repo scan-images

# titkok a teljes git-előzményben
scan-secrets:
	docker run --rm -v "$(CURDIR):/repo:ro" $(GITLEAKS_IMAGE) git --redact --no-banner \
	  --config /repo/.gitleaks.toml /repo

# függőségek (uv.lock), titkok a fájlokban, Dockerfile-hibák
scan-repo:
	@mkdir -p "$(TRIVY_CACHE)" reports
	$(TRIVY) fs -q --scanners vuln,secret,misconfig $(TRIVY_GATE) \
	  --skip-dirs .venv --skip-dirs secrets --skip-dirs backups --skip-dirs reports .

# a megépített image-ek (make build után); IMAGES="..." TAG=... felülírható
TAG ?= latest
scan-images:
	@mkdir -p "$(TRIVY_CACHE)"
	@for img in $(IMAGES); do echo "== $$img:$(TAG)"; \
	  $(TRIVY) image -q --scanners vuln $(TRIVY_GATE) "$$img:$(TAG)" || exit 1; done

# SBOM (SPDX és CycloneDX) a megépített image-ekről: reports/sbom/
sbom:
	@mkdir -p reports/sbom
	@for img in $(IMAGES); do echo "== $$img:$(TAG)"; \
	  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$(CURDIR)/reports/sbom:/out" \
	    $(SYFT_IMAGE) "docker:$$img:$(TAG)" -q -o "spdx-json=/out/$$img.spdx.json" \
	    -o "cyclonedx-json=/out/$$img.cdx.json" || exit 1; done
	@ls -la reports/sbom
