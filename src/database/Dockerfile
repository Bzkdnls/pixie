# PostgreSQL 17 + pgvector (a CLIP képbeágyazások hasonlósági kereséséhez)
FROM pgvector/pgvector:0.8.1-pg17-bookworm
COPY conf/pg_hba.conf /etc/postgresql/pg_hba.conf
COPY init/ /docker-entrypoint-initdb.d/
CMD ["postgres", "-c", "hba_file=/etc/postgresql/pg_hba.conf"]
