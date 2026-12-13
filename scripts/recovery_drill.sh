#!/usr/bin/env bash
# Helyreállítási gyakorlat: adatvesztés (az adatbázis kötetének törlése) és visszaállítás
# mentésből, végig automatizálva és ellenőrizve. Leírás és mért eredmények: docs/recovery.md.
#
#   make recovery-drill          (vagy: scripts/recovery_drill.sh)
#
# Külön compose projektben (alapértelmezés: pixie-drill) és külön portokon fut, ezért a
# fejlesztői stack adataihoz nem nyúl. A végén a gyakorlati stacket a köteteivel együtt törli
# (KEEP=1 esetén megtartja).
set -euo pipefail
cd "$(dirname "$0")/.."

export COMPOSE_PROJECT_NAME=${DRILL_PROJECT:-pixie-drill}
export PORT=${DRILL_PORT:-18080}
export GRAFANA_PORT=${DRILL_GRAFANA_PORT:-13000}
export BACKUP_DIR=${BACKUP_DIR:-backups/drill}

step() { printf '\n[%s] == %s\n' "$(date -u +%H:%M:%S)" "$*"; }
cleanup() {
  if [ "${KEEP:-0}" != 1 ]; then
    docker compose down -v --remove-orphans > /dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

# az adatbázis "ujjlenyomata": sorszámok táblánként + a képek és vektorok tartalmának hash-e
fingerprint() {
  docker compose exec -T db psql -U pixie_owner -d pixie -At -F ' ' -v ON_ERROR_STOP=1 <<'SQL'
SELECT 'users', count(*)::text FROM users UNION ALL
SELECT 'follows', count(*)::text FROM follows UNION ALL
SELECT 'posts', count(*)::text FROM posts UNION ALL
SELECT 'post_images', count(*)::text FROM post_images UNION ALL
SELECT 'embedded_images', count(*)::text FROM post_images WHERE embedding IS NOT NULL UNION ALL
SELECT 'likes', count(*)::text FROM likes UNION ALL
SELECT 'saved_posts', count(*)::text FROM saved_posts UNION ALL
SELECT 'comments', count(*)::text FROM comments UNION ALL
SELECT 'messages', count(*)::text FROM messages UNION ALL
SELECT 'hashtags', count(*)::text FROM hashtags UNION ALL
SELECT 'images_md5', md5(string_agg(md5(data), '' ORDER BY id)) FROM post_images UNION ALL
SELECT 'vectors_md5', md5(string_agg(embedding::text, '' ORDER BY id)) FROM post_images UNION ALL
SELECT 'alembic', version_num FROM alembic_version;
SQL
}

step "1. gyakorlati stack indítása ($COMPOSE_PROJECT_NAME, port $PORT)"
make -s secrets
docker compose up -d --build --wait > /dev/null

step "2. adatok betöltése az API-n keresztül (és a CLIP-beágyazások megvárása)"
docker compose exec -T backend python - seed < scripts/drill_client.py
before=$(fingerprint)
echo "$before"
# egy hibás lekérdezés ne adhasson "egyező" üres ujjlenyomatot
[ "$(echo "$before" | wc -l | tr -d ' ')" -eq 13 ] || { echo "HIBA: hiányos ujjlenyomat" >&2; exit 1; }

step "3. mentés"
backup=$(scripts/backup.sh)
ls -l "$backup" "$backup.sha256"

step "4. katasztrófa: a stack leállítása és az adatbázis kötetének törlése"
docker compose down -v > /dev/null 2>&1
if docker volume inspect "${COMPOSE_PROJECT_NAME}_pgdata" > /dev/null 2>&1; then
  echo "HIBA: a kötet még létezik" >&2; exit 1
fi
echo "a ${COMPOSE_PROJECT_NAME}_pgdata kötet törölve"

step "5. helyreállítás: üres stack indítása, majd visszaállítás a mentésből"
start=$(date +%s)
docker compose up -d --wait > /dev/null
echo "üres adatbázis: $(docker compose exec -T db psql -U pixie_owner -d pixie -At -c 'SELECT count(*)::text FROM users') felhasználó"
scripts/restore.sh "$backup"
rto=$(( $(date +%s) - start ))

step "6. ellenőrzés: az adatbázis ujjlenyomata egyezik-e"
after=$(fingerprint)
if [ "$before" != "$after" ]; then
  echo "HIBA: eltérés a visszaállítás után" >&2
  diff <(echo "$before") <(echo "$after") >&2 || true
  exit 1
fi
echo "egyezik ($(echo "$after" | wc -l | tr -d ' ') ellenőrzött érték)"

step "7. funkcionális ellenőrzés: belépés, hírfolyam, kép, AI-keresés, üzenetek"
docker compose exec -T backend python - verify < scripts/drill_client.py

step "EREDMÉNY: sikeres helyreállítás, a helyreállítás ideje (üres stacktől): ${rto} s"
