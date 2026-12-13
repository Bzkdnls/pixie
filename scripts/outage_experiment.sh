#!/usr/bin/env bash
# Megfigyelhetőségi kísérlet a futó stacken (make up után): terhelés közben előbb a CLIP,
# majd a backend esik ki, és minden fázis végén pillanatkép készül a Prometheusból
# (SLI-k, burn rate, riasztások, várakozó képek). Eredmény: docs/observability.md.
#
#   scripts/outage_experiment.sh > reports/outage-experiment.txt
set -euo pipefail
cd "$(dirname "$0")/.."

BASELINE_S=${BASELINE_S:-240}
CLIP_DOWN_S=${CLIP_DOWN_S:-180}
RECOVER_S=${RECOVER_S:-90}
BACKEND_DOWN_S=${BACKEND_DOWN_S:-180}
FINAL_S=${FINAL_S:-150}
TOTAL=$((BASELINE_S + CLIP_DOWN_S + RECOVER_S + BACKEND_DOWN_S + FINAL_S))

FE='service="frontend",route!~"/healthz|/static/.*"'

q() { docker compose exec -T prometheus promtool query instant http://127.0.0.1:9090 "$1" || true; }

snapshot() {
  echo
  echo "=================== $1 ($(date -u +%H:%M:%SZ)) ==================="
  echo "--- frontend kérések/s állapotkód szerint (5m)"
  q "round(sum by (status) (rate(pixie_http_requests_total{$FE}[5m])), 0.01)"
  echo "--- frontend p95 késleltetés (5m, s)"
  q "round(histogram_quantile(0.95, sum by (le) (rate(pixie_http_request_duration_seconds_bucket{$FE}[5m]))), 0.001)"
  echo "--- SLO hibaarány (5m)"
  q 'round(pixie:slo_error_ratio:rate5m, 0.0001)'
  echo "--- burn rate (5m / 1h)"
  q 'round(pixie:slo_burn_rate:5m, 0.01)'
  q 'round(pixie:slo_burn_rate:1h, 0.01)'
  echo "--- CLIP-hívások kimenetel szerint (utolsó 5 perc)"
  q 'round(sum by (outcome) (increase(pixie_clip_requests_total[5m])))'
  echo "--- beágyazásra váró képek / beágyazási késés p95 (10m, s)"
  q 'sum(pixie_embedding_pending_images)'
  q 'round(histogram_quantile(0.95, sum by (le) (rate(pixie_embedding_lag_seconds_bucket[10m]))), 0.1)'
  echo "--- riasztások"
  q 'ALERTS'
}

echo "Kísérlet indul: $(date -u +%FT%TZ), teljes hossz ${TOTAL}s"
LOADGEN_OUT=$(mktemp)
uv run --all-packages python scripts/loadgen.py --duration "$TOTAL" --users 4 > "$LOADGEN_OUT" &
LOADGEN=$!

sleep "$BASELINE_S"; snapshot "1. alapállapot (${BASELINE_S}s terhelés)"

docker compose stop clip >/dev/null 2>&1
sleep "$CLIP_DOWN_S"; snapshot "2. CLIP leállítva (${CLIP_DOWN_S}s)"

docker compose start clip >/dev/null 2>&1
sleep "$RECOVER_S"; snapshot "3. CLIP újraindítva (+${RECOVER_S}s)"

docker compose stop backend >/dev/null 2>&1
sleep "$BACKEND_DOWN_S"; snapshot "4. backend leállítva (${BACKEND_DOWN_S}s)"

docker compose start backend >/dev/null 2>&1
sleep "$FINAL_S"; snapshot "5. backend újraindítva (+${FINAL_S}s)"

wait "$LOADGEN" || true
echo
echo "=================== terhelésgenerátor összesítő ==================="
cat "$LOADGEN_OUT"; rm -f "$LOADGEN_OUT"
