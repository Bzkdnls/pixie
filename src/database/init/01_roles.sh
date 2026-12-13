#!/bin/bash
# Alkalmazás-szerepkör: csak adatkezelés (DML), sémát nem módosíthat.
set -euo pipefail
APP_PW="$(cat /run/secrets/db_app_password)"
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -v app_pw="$APP_PW" -v db="$POSTGRES_DB" -v owner="$POSTGRES_USER" <<'SQL'
CREATE ROLE pixie_app LOGIN PASSWORD :'app_pw';
GRANT CONNECT ON DATABASE :"db" TO pixie_app;
GRANT USAGE ON SCHEMA public TO pixie_app;
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pixie_app;
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO pixie_app;
SQL
