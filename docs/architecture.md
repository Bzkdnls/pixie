# Architektúra

A Pixie egy képmegosztó közösségi alkalmazás AI-alapú (szöveg → kép) kereséssel. Ez a
dokumentum a rendszer felépítését, a komponensek felelősségét, a megbízhatósági határokat
és a hibamódokat írja le. Az egyes döntések indoklása a [`docs/adr/`](adr/) mappában van.

## Rendszerkörnyezet

```mermaid
flowchart LR
  user([Felhasználó<br/>böngésző])
  op([Üzemeltető])
  subgraph host[Docker host - docker compose]
    fe[frontend<br/>Flask + htmx<br/>gunicorn]
    be[backend<br/>FastAPI<br/>uvicorn]
    clip[clip<br/>ONNX CLIP ViT-B/32]
    db[(db<br/>PostgreSQL 17<br/>+ pgvector)]
    mig[migrate<br/>Alembic, egyszer fut]
    prom[prometheus]
    graf[grafana]
  end
  user -- "HTTP 127.0.0.1:8080" --> fe
  op -- "HTTP 127.0.0.1:3000" --> graf
  fe -- "REST /api/v1<br/>X-Internal-Token, X-Request-ID" --> be
  be -- SQL --> db
  mig -- DDL --> db
  be -- "POST /embed/text, /embed/image" --> clip
  prom -- "scrape :9100" --> fe
  prom -- "scrape :9100" --> be
  graf -- PromQL --> prom
```

## Komponensek

| Komponens | Felelősség | Állapot | Erőforrás / skálázás |
|---|---|---|---|
| `frontend` | HTML-oldalak renderelése, munkamenet (Fernet-titkosított süti), CSRF, a backend hívása; a felhasználó által érzékelt kiszolgálás mérése | állapotmentes | gunicorn, 2 worker × 8 szál; vízszintesen skálázható |
| `backend` | REST API: hitelesítés, posztok, kommentek, követés, üzenetek, keresés; képfeldolgozás (Pillow); háttérben a képek beágyazása (`EmbeddingWorker`) | állapotmentes (az állapot a DB-ben) | 1 uvicorn worker (a háttérfeladat folyamatonként egyszer fut, lásd lent) |
| `clip` | Szöveg- és képbeágyazás (512 dimenziós, normalizált vektor) | állapotmentes, a modell az image-ben | `mem_limit: 1g`, 2 szál, 2 párhuzamos kérés |
| `db` | Minden tartós adat: felhasználók, posztok, képek (BYTEA), vektorok (pgvector HNSW index), tokenek, rate-limit ablakok | állapottartó (`pgdata` kötet) | egy példány; mentés: [recovery.md](recovery.md) |
| `migrate` | A séma létrehozása és frissítése (Alembic) a tulajdonos szerepkörrel, a backend indulása előtt | – | egyszer lefutó konténer |
| `prometheus` | Metrikagyűjtés, SLI-recording rule-ok, riasztási szabályok | `promdata` kötet, 35 nap | – |
| `grafana` | Provisionált dashboard (SLO, hibakeret, forgalom, CLIP) | `grafanadata` kötet | – |

## Fő folyamatok

### Kérés útja (pl. hírfolyam)

```mermaid
sequenceDiagram
  participant B as Böngésző
  participant F as frontend
  participant A as backend
  participant D as db
  B->>F: GET / (munkamenet-süti)
  F->>F: request id, CSRF / belépés ellenőrzése
  F->>A: GET /api/v1/feed (Bearer access token, X-Internal-Token, X-Request-ID)
  alt access token lejárt (401)
    F->>A: POST /auth/refresh (rotált refresh token)
    A->>D: régi token felhasználása, új pár kiadása
    F->>A: GET /api/v1/feed (új token)
  end
  A->>D: SELECT (pixie_app szerepkör)
  A-->>F: JSON
  F-->>B: HTML (htmx-partial vagy teljes oldal)
```

### Képfeltöltés és AI-keresés

1. A frontend továbbítja a feltöltést; a backend minden képet ellenőriz (méret, felbontás,
   formátum), újrakódol (EXIF-forgatás, átméretezés, bélyegkép), és **egy tranzakcióban**
   menti a poszttal, a hashtagekkel együtt. A feltöltés nem vár a CLIP-re.
2. A `notify()` felébreszti az `EmbeddingWorker`-t, amely a bélyegképet elküldi a CLIP-nek,
   és a vektort a `post_images.embedding` oszlopba írja.
3. AI-keresésnél a backend a keresőszöveget is beágyaztatja, majd koszinusz-hasonlóság
   szerint rangsorol a pgvector HNSW indexével.

A worker a beágyazásra váró képeket az adatbázisból olvassa (`embedding IS NULL`), ezért
nincs külön üzenetsor: ami a CLIP kiesése alatt jött, az a következő körben feldolgozódik.

## Megbízhatósági határok és hálózatok

| Hálózat | Tagjai | `internal` | Miért |
|---|---|---|---|
| `edge` | frontend | nem | a host felé publikált port (csak `127.0.0.1`) |
| `app_net` | frontend, backend | igen | a backend csak a frontendtől kap kérést |
| `data_net` | backend, migrate, db | igen | az adatbázist csak ezek érik el |
| `ml_net` | backend, clip | igen | a CLIP-et csak a backend hívja |
| `metrics_net` | prometheus, backend, frontend | igen | csak metrikagyűjtés (`:9100`) |
| `obs_net` | prometheus, grafana | igen | a Grafana csak a Prometheust látja |
| `obs_edge` | grafana | nem | a Grafana felülete (csak `127.0.0.1:3000`) |

További védelmi rétegek:

- **Belső token:** a backend minden API-kérésnél `X-Internal-Token`-t vár; így egy, a
  hálózatra bekerült idegen konténer sem tudja közvetlenül hívni.
- **Adatbázis-szerepkörök:** a backend a `pixie_app` szerepkörrel fut (csak DML), a sémát a
  `pixie_owner` (migrate) kezeli.
- **Konténer-hardening:** nem root felhasználó, csak olvasható gyökér-fájlrendszer,
  `cap_drop: ALL`, `no-new-privileges`; a CLIP distroless image-ben fut (nincs shell).
- **Titkok:** Docker secretként, fájlként (`/run/secrets/*`), nem környezeti változóban.

Ezeket a `tests/integration/test_stack.py` a futó stacken ellenőrzi.

## Hibamódok

| Hiba | Hatás | Kezelés | Bizonyíték |
|---|---|---|---|
| CLIP nem elérhető | AI-keresés nem működik, új képek nem kereshetők | a backend 503-at ad, a frontend figyelmeztet; a worker exponenciális visszalépéssel újrapróbál és pótol; riasztás: `PixieClipUnavailable` | `test_worker_retries_when_clip_down`, [observability.md](observability.md#kiesési-kísérlet) |
| Backend nem elérhető | minden bejelentkezett oldal hibát ad | a frontend 503-as hibaoldalt mutat; `restart: unless-stopped`; riasztás: `PixieTargetDown`, burn-rate | [observability.md](observability.md#kiesési-kísérlet) |
| Access token lejárt | – | automatikus frissítés, sikertelenség esetén kijelentkeztetés | `test_access_token_refresh`, `test_refresh_failure_logs_out` |
| Ellopott refresh token újrahasználata | – | a teljes tokenlánc visszavonása | `test_auth_flow` |
| Adatbázis-kötet elvesztése | teljes adatvesztés | mentésből visszaállítás | [recovery.md](recovery.md), `make recovery-drill` |
| Túlterhelés / brute force | – | rate limit a DB-ben (bejelentkezés, regisztráció, posztolás) | `test_login_rate_limit_survives_failed_attempts` |

## Ismert korlátok

- **Egy backend-példány:** az `EmbeddingWorker` és a karbantartó ciklus a backend
  folyamatában fut. Több példánynál a worker `SELECT ... FOR UPDATE SKIP LOCKED`-re
  vagy külön worker-szolgáltatásra szorulna.
- **Képek az adatbázisban:** egyszerű és konzisztens mentés, de a DB mérete a képekkel
  nő; nagyobb méretnél objektumtár (S3-kompatibilis) javasolt ([ADR-0007](adr/0007-kepek-az-adatbazisban.md)).
- **Egy host:** a compose-stack nem ad magas rendelkezésre állást; a telepítési és
  környezetkezelési lépés (Kubernetes) ezt célozza.
