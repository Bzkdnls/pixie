#!/usr/bin/env bash
# Visszaállítás egy scripts/backup.sh által készített mentésből.
#
#   scripts/restore.sh backups/pixie-20261213T201500Z.dump
#
# Lépések: sha256 ellenőrzés → az írók (backend, frontend) leállítása → pg_restore egyetlen
# tranzakcióban (hiba esetén semmi nem változik) → az alkalmazás újraindítása és
# egészség-ellenőrzése. Üres (pl. elveszett kötet utáni) és meglévő adatbázisra is működik.
set -euo pipefail
cd "$(dirname "$0")/.."

file=${1:?használat: scripts/restore.sh <mentés.dump>}
[ -f "$file" ] || { echo "nincs ilyen fájl: $file" >&2; exit 1; }
if [ -f "$file.sha256" ]; then
  (cd "$(dirname "$file")" && shasum -a 256 -c "$(basename "$file").sha256" >&2)
else
  echo "figyelem: nincs $file.sha256, az épség nem ellenőrizhető" >&2
fi

echo "adatbázis indítása / ellenőrzése" >&2
docker compose up -d --wait db >&2
echo "az írók leállítása (backend, frontend)" >&2
docker compose stop backend frontend >&2

echo "visszaállítás: $file" >&2
docker compose exec -T db pg_restore -U pixie_owner -d pixie \
  --clean --if-exists --single-transaction --exit-on-error < "$file"

echo "alkalmazás indítása" >&2
docker compose up -d --wait >&2
docker compose exec -T db psql -U pixie_owner -d pixie -At -c \
  "SELECT 'users=' || (SELECT count(*) FROM users) || ' posts=' || (SELECT count(*) FROM posts)
          || ' images=' || (SELECT count(*) FROM post_images)" >&2
echo "visszaállítás kész" >&2
