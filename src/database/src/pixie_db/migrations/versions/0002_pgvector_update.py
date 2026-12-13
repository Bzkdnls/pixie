"""A pgvector bővítmény SQL-szintű frissítése a telepített könyvtárverzióra.

Az adatbázis-image alapja pgvector 0.8.1-ről 0.8.7-re váltott (src/database/Dockerfile).
A meglévő adatbázisokban a bővítmény a létrehozáskori verzión marad, amíg nem frissítjük;
az ``ALTER EXTENSION ... UPDATE`` idempotens: friss adatbázison nem csinál semmit.
"""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("ALTER EXTENSION vector UPDATE")


def downgrade() -> None:
    # a bővítmény nem állítható vissza régebbi verzióra (nincs visszafelé frissítő szkript),
    # és a régebbi SQL-definíciókkal az újabb könyvtár is működik: szándékosan üres
    pass
