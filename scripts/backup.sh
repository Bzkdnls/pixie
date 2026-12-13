#!/usr/bin/env bash
# Logikai mentés a futó adatbázisról: pg_dump (custom formátum, tömörítve) + ellenőrzés + sha256.
#
#   scripts/backup.sh               → backups/pixie-<UTC időbélyeg>.dump (+ .sha256)
#   BACKUP_DIR=/mnt/x scripts/backup.sh
#
# A mentés konzisztens pillanatkép (pg_dump egy tranzakcióban olvas), a stack közben fut.
# A szerepkörök (pixie_owner, pixie_app) nem részei: azokat az init szkript hozza létre
# a secrets/ jelszavaiból, így a mentés nem tartalmaz jelszó-hasht.
set -euo pipefail
cd "$(dirname "$0")/.."

dir=${BACKUP_DIR:-backups}
mkdir -p "$dir"
file="$dir/pixie-$(date -u +%Y%m%dT%H%M%SZ).dump"

docker compose exec -T db pg_dump -U pixie_owner -d pixie --format=custom --compress=6 \
  > "$file.partial"
# a mentés csak akkor "kész", ha a pg_restore be tudja olvasni a tartalomjegyzékét
docker compose exec -T db pg_restore --list < "$file.partial" > /dev/null
mv "$file.partial" "$file"
(cd "$dir" && shasum -a 256 "$(basename "$file")" > "$(basename "$file").sha256")

echo "mentés kész: $file ($(du -h "$file" | cut -f1))" >&2
echo "$file"
