# PostgreSQL 17 + pgvector (a CLIP képbeágyazások hasonlósági kereséséhez)
FROM pgvector/pgvector:0.8.7-pg17-bookworm
# biztonsági frissítések: az alap-image címkéje ritkábban frissül, mint a Debian-csomagok
# (a CI Trivy-kapuja a javítható HIGH/CRITICAL sebezhetőségeknél megállítja a kiadást)
RUN apt-get update && apt-get -y upgrade --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && rm /usr/local/bin/gosu
# A konténer eleve a postgres felhasználóval fut, így a belépési szkriptnek nem kell rootként
# indulnia és a gosu-val jogot váltania. A gosu egy régi Go-fordítóval készült bináris, a
# Trivy-kapu a Go standard könyvtárának javítható sebezhetőségei miatt jelezné.
USER postgres
COPY conf/pg_hba.conf /etc/postgresql/pg_hba.conf
COPY init/ /docker-entrypoint-initdb.d/
CMD ["postgres", "-c", "hba_file=/etc/postgresql/pg_hba.conf"]
