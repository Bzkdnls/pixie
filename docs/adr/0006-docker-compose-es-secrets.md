# ADR-0006: Helyi környezet: Docker Compose, Docker secrets, szegmentált hálózatok

**Állapot:** elfogadva

## Kontextus
A rendszernek tiszta gépen egy paranccsal reprodukálhatónak kell lennie, valódi titkok
nélkül, és a helyi környezetnek a lehető legjobban kell hasonlítania az élesre.

## Döntés
- `make up` = titkok generálása (`make secrets`, `openssl rand`) + `docker compose up --build --wait`.
- A titkok Docker secretként, fájlként jutnak a konténerekbe (`*_FILE` környezeti változók),
  a `secrets/` mappa a gitből ki van zárva.
- Szolgáltatásonként szűkített `internal` hálózatok, csak a `127.0.0.1`-re publikált portok.
- Minden alkalmazáskonténer: nem root, csak olvasható fájlrendszer, `cap_drop: ALL`.
- Az integrációs tesztekhez külön, eldobható adatbázis (`docker-compose.test.yml`, tmpfs).

## Következmények
- Egy paranccsal indul, a CI ugyanezt a parancsot futtatja.
- A titkok fájlként kezelése közvetlenül átvihető Kubernetes Secretekre.
- A compose egy hostra korlátozódik: nincs magas rendelkezésre állás, rolling update.

## Elvetett alternatívák
- **Környezeti változók a titkokhoz:** a `docker inspect` és a hibanaplók kiadhatják őket.
- **Helyi Kubernetes (kind/k3d) már a fejlesztéshez:** lassabb visszacsatolás; a
  telepítési környezetekhez külön lépésben kerül sorra.
