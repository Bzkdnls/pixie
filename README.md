# Pixie

[![CI](https://github.com/Bzkdnls/pixie/actions/workflows/ci.yml/badge.svg)](https://github.com/Bzkdnls/pixie/actions/workflows/ci.yml)

Képmegosztó közösségi alkalmazás: posztok több képpel, hírfolyam, like, mentés, komment,
követés, privát üzenetek, valamint **AI-alapú képkeresés** — a felhasználó szöveggel
(„a red car on the beach”) kereshet a feltöltött képek tartalmában, egy saját CLIP
beágyazó szolgáltatás és pgvector segítségével.

## Architektúra röviden

```
 böngésző ──► frontend (Flask + htmx) ──► backend (FastAPI) ──► db (PostgreSQL + pgvector)
  127.0.0.1:8080      edge / app_net            │  app_net / data_net
                                                └──► clip (ONNX CLIP ViT-B/32)  ml_net
```

| Szolgáltatás | Kód | Feladat |
|---|---|---|
| `frontend` | `src/frontend` | Szerveroldalon renderelt felület (Flask, Jinja, htmx), munkamenet, CSRF |
| `backend` | `src/backend` | REST API (`/api/v1`), hitelesítés (JWT + rotált refresh token), képfeldolgozás, háttérben futó beágyazás |
| `clip` | `src/clip` | Szöveg- és képbeágyazás (512 dim.), distroless image, a modell az image-ben van (sha256-tal ellenőrizve) |
| `db` | `src/database` | PostgreSQL + pgvector, külön tulajdonos (`pixie_owner`) és alkalmazás (`pixie_app`) szerepkör |
| `migrate` | `src/database` | Egyszer lefutó Alembic-migráció a backend indulása előtt |
| `prometheus` | `observability/prometheus` | Metrikagyűjtés, SLI-k, SLO-k és riasztási szabályok |
| `grafana` | `observability/grafana` | Provisionált dashboard (SLO, hibakeret, forgalom, AI-keresés) |

Részletes leírás: [docs/architecture.md](docs/architecture.md), döntések: [docs/adr/](docs/adr/).

Kívülről csak a frontend és a Grafana érhető el, azok is csak a `127.0.0.1`-en; a belső hálózatok
`internal: true`-k (nincs internetelérés), a backend minden kéréshez belső tokent
(`X-Internal-Token`) vár. A konténerek nem root felhasználóval, csak olvasható
fájlrendszerrel, `cap_drop: ALL` beállítással futnak. Ezeket a `make test-stack` ellenőrzi.

## Előfeltételek

- Docker Engine + Docker Compose v2 (a `--wait` kapcsolóhoz ≥ 2.1)
- [uv](https://docs.astral.sh/uv/) (a Python 3.12-t és a függőségeket a `uv.lock` alapján telepíti)
- `make`, `openssl`, `python3` (a titkok generálásához)

## Indítás tiszta környezetben

```bash
git clone <repo-url> pixie && cd pixie
make up          # titkok generálása (secrets/), image-ek buildelése, stack indítása, várakozás a healthcheckekre
```

Ezután az alkalmazás a <http://127.0.0.1:8080> címen érhető el (más port: `PORT=9000 make up`).
Az első build a CLIP-modell letöltése miatt néhány percig tart.

Hasznos parancsok:

| Parancs | Leírás |
|---|---|
| `make logs` | A szolgáltatások naplóinak követése |
| `make down` | A stack leállítása (az adatbázis kötete megmarad) |
| `docker compose down -v` | Leállítás az adatok törlésével |
| `make migrate` | Migráció kézi futtatása |
| `make loadgen` | Terhelés a futó stackre (`DURATION=300 USERS=8`) |
| `make backup` / `make restore FILE=…` | Adatbázis-mentés és visszaállítás |
| `make recovery-drill` | Teljes helyreállítási gyakorlat külön stackben |

A Grafana a <http://127.0.0.1:3000> címen érhető el (`admin`, jelszó: `cat secrets/grafana_admin_password`).

### Titkok

A `make secrets` (a `make up` automatikusan meghívja) véletlenszerű értékeket generál a
`secrets/` mappába; ezek a gitből ki vannak zárva (`.gitignore`), és Docker secretként,
fájlként (`/run/secrets/...`) jutnak a konténerekbe, nem környezeti változóként. A repository
nem tartalmaz valódi titkot; a `tests/fixtures/test_db_app_password` kizárólag az eldobható
tesztadatbázis jelszava.

## Tesztek és ellenőrzések

```bash
make sync              # fejlesztői környezet: a workspace összes csomagja + dev eszközök
make lint              # ruff (minden szabály) + formázás ellenőrzése
make typecheck         # pyright strict módban
make test              # unit tesztek (Docker nélkül)
make test-integration  # API-tesztek valódi PostgreSQL + pgvector adatbázison (eldobható konténer)
make clean-test-db     # a tesztadatbázis eltávolítása
make test-stack        # a futó teljes stacken (make up után): izoláció, hardening, valódi CLIP,
                       # metrikagyűjtés, dashboard, naplókorreláció
make check-observability  # Prometheus-konfiguráció + a riasztási szabályok unit tesztjei (promtool)
make recovery-drill    # mentés → adatvesztés → visszaállítás → ellenőrzés, külön stackben
make security-scan     # Gitleaks (git-előzmény) + Trivy (uv.lock, Dockerfile-ok, image-ek), a CI kapujával
make sbom              # SPDX + CycloneDX SBOM image-enként: reports/sbom/
```

| Csomag | Tesztek | Mit fed le |
|---|---|---|
| `tests/unit` | 80 | Képfeldolgozás, hashtagek, tokenek, CLIP-kliens és -szerver, frontend oldalak és htmx-válaszok (mockolt backenddel), metrikák, kérésazonosító, JSON-naplók |
| `tests/integration/test_api.py` | 13 | A teljes API valódi adatbázison, a korlátozott `pixie_app` szerepkörrel (a GRANT-ok is tesztelve vannak), a beágyazási metrikákkal |
| `tests/integration/test_stack.py` | 31 | Hálózati szegmentáció (a megfigyelési hálózatokkal együtt), publikált portok, belső token, non-root + read-only, a valódi CLIP-modell rangsorolása, metrikagyűjtés, provisionált dashboard, naplókorreláció |
| `observability/prometheus/tests` | 7 forgatókönyv | A riasztási és SLI-szabályok (promtool) |

### Folyamatos integráció (GitHub Actions)

A `.github/workflows/ci.yml` minden `main`-re érkező pushra és minden pull requestre lefut,
és ugyanazokat a Makefile-célokat hívja, mint a helyi fejlesztés, így ami a CI-ban zöld,
az helyben is reprodukálható.

| Job | Mit futtat | Miért így |
|---|---|---|
| `lint` | `make lint`, `make typecheck`, `make check-observability` | Gyors, olcsó hibák kiszűrése elsőként, a riasztási szabályokkal együtt |
| `unit` | `make test` lefedettséggel, Python 3.12 és 3.13 mátrixon | A backend/frontend image 3.12-es, a CLIP image (distroless Debian 13) 3.13-as Pythonnal fut |
| `integration` | `make test-integration` | Valódi PostgreSQL + pgvector, a korlátozott DB-szerepkörrel; a vektoros keresés és a GRANT-ok csak így ellenőrizhetők |
| `security` | `make scan-secrets`, `make scan-repo` | Titkok a teljes git-előzményben, függőség-sebezhetőségek (`uv.lock`), Dockerfile-hibák; SARIF a Code Scanningbe |
| `images` | image-enként: build → Trivy-kapu → SBOM → push (main / `v*`) → cosign-aláírás és SBOM-attestáció | Sérülékeny (javítható HIGH/CRITICAL) image nem kerül a registrybe; a közzétett image eredete ellenőrizhető ([docs/supply-chain.md](docs/supply-chain.md)) |
| `stack` | `make up`, `make test-stack`, `make loadgen`, `make recovery-drill` | Az összes image buildje, a teljes stack ellenőrzése (izoláció, hardening, valódi CLIP-modell, metrikák), SLI-pillanatkép terhelés után és a helyreállítási gyakorlat; csak a `lint` és `unit` sikere után indul, mert ez a legdrágább |

Bizonyítékok minden futásnál: JUnit XML és lefedettségi riport artifactként (30 napig
megőrizve), lefedettségi táblázat és image-méretek a futás összesítőjében, valamint a
konténernaplók a `stack` jobból. A CI `UV_LOCKED=1`-gyel fut, tehát elbukik, ha a `uv.lock`
nincs szinkronban a `pyproject.toml`-okkal; a felhasznált actionök commit SHA-ra vannak
rögzítve, a workflow token csak olvasási jogot kap.

## Felhasználói folyamatok

Minden folyamat mellett szerepel, melyik automatizált teszt igazolja.

### 1. Regisztráció, bejelentkezés, munkamenet

1. A `/register` oldalon a felhasználó létrehozza a fiókját (a felhasználónév kis- és nagybetűre nem érzékeny, nem lehet foglalt).
2. A `/login` oldalon bejelentkezik; a frontend titkosított munkamenet-sütiben tárolja a rövid életű (15 perces) access tokent és a refresh tokent.
3. Az access token lejártakor a frontend a felhasználó számára észrevétlenül frissíti (a refresh token minden használatkor rotálódik).
4. A `/logout` visszavonja a refresh tokent.

Tesztek: `test_auth_flow`, `test_login_flow`, `test_access_token_refresh`, `test_pages_require_login`, `test_csrf_required`.

### 2. Poszt létrehozása és interakciók

1. A `/create` oldalon a felhasználó 1–N képet tölt fel leírással; a backend ellenőrzi és újrakódolja a képeket (EXIF-forgatás, méretezés, átlátszóság kezelése, „image bomb” elleni védelem), a leírásból kinyeri a hashtageket.
2. A poszt megjelenik a követők hírfolyamában (`/`), a profilon (`/u/<név>`) és a hashtag oldalán (`/tags/<tag>`).
3. Mások like-olhatják, elmenthetik (`/saved`) és kommentelhetik; a számlálók htmx-szel frissülnek.

Tesztek: `test_posts_feed_likes_saves_comments`, `test_pagination`, `test_upload_validation`, `test_images_and_avatar`, `test_like_returns_oob_counter`, `test_comment`, `test_create_requires_images`.

### 3. AI-alapú képkeresés

1. A háttérben futó `EmbeddingWorker` minden feltöltött képet elküld a CLIP szolgáltatásnak, és eltárolja a 512 dimenziós vektort.
2. A `/search` oldalon „AI” módban a felhasználó szabad szöveget ír be; a backend a szöveg beágyazása alapján koszinusz-hasonlóság szerint rangsorolja a képeket (pgvector).
3. Ugyanitt hashtagre és felhasználóra is lehet keresni.

Tesztek: `test_ai_image_search`, `test_search_hashtag_and_user`, `test_search_modes`, `test_clip_real_model_ranks_text_correctly` (valódi modellel).

### 4. Privát üzenetek

1. A felhasználó a `/messages` oldalon beszélgetést kezd egy másik felhasználóval, üzenetet küld.
2. A címzett olvasatlan-jelzést kap, a beszélgetés lapozható és pollinggal frissül.

Tesztek: `test_messages` (API és frontend), `test_message_thread_pagination`.

## Hiba- és helyreállítási útvonalak

### A. A CLIP szolgáltatás kiesése

A CLIP opcionális függőség: kiesése alatt az alkalmazás többi része tovább működik.

- **Feltöltés:** a poszt létrejön, a képek beágyazás nélkül tárolódnak.
- **AI-keresés:** a backend `503`-at ad, a frontend hibaoldal helyett figyelmeztetést jelenít meg („Az AI keresés nem elérhető”), a hashtag- és felhasználókeresés működik.
- **Helyreállítás:** a worker exponenciális visszalépéssel (1 s → max. 60 s) újrapróbálkozik; amint a CLIP újra elérhető, automatikusan pótolja a kiesés alatt feltöltött képek beágyazását, kézi beavatkozás nélkül. A CLIP által véglegesen elutasított képeket legfeljebb 5-ször próbálja újra.

Tesztek: `test_worker_retries_when_clip_down`, `test_ai_image_search` (503-ág), `test_image_search_when_clip_down`.

Kézi kipróbálás a futó stacken:

```bash
docker compose stop clip
# → tölts fel egy posztot a felületen, majd próbáld az AI-keresést: figyelmeztetés jelenik meg
make logs   # backend: "CLIP nem elérhető (...), újra N s múlva"
docker compose start clip
# → néhány másodpercen belül a kiesés alatt feltöltött kép is megtalálható az AI-keresésben
```

### B. Lejárt vagy visszavont munkamenet

- Lejárt access token esetén a frontend a refresh tokennel újat kér, és megismétli az eredeti kérést.
- Ha a refresh token is érvénytelen, a felhasználót kijelentkezteti és a `/login` oldalra irányítja, a hiba nem jut el hibaoldalig.
- Egy már felhasznált refresh token újbóli bemutatása (lopott token) a teljes token-láncot visszavonja.

Tesztek: `test_access_token_refresh`, `test_refresh_failure_logs_out`, `test_auth_flow`.

### C. Túl sok sikertelen bejelentkezés

Ugyanarra a felhasználónévre ugyanarról az IP-címről percenként 5 sikertelen próbálkozás után a backend `429`-et ad;
az ablak lejárta után a bejelentkezés újra lehetséges. A korlát az adatbázisban tárolódik, így
a backend újraindítása sem nullázza.

Teszt: `test_login_rate_limit_survives_failed_attempts`.

## Megfigyelhetőség

- **Metrikák:** a backend és a frontend Prometheus-metrikái (kérések, késleltetés útvonal-sablon
  szerint, CLIP-hívások kimenetele, beágyazási sor és késés), külön belső hálózaton gyűjtve.
- **SLO-k:** elérhetőség (99,5% nem 5xx), késleltetés (95% < 500 ms), AI-keresés frissessége
  (99% 60 s-on belül kereshető), többablakos burn-rate riasztásokkal; a szabályokat promtool-tesztek ellenőrzik.
- **Dashboard:** Grafana, kódból provisionálva (`observability/grafana/dashboards/pixie.json`).
- **Naplók:** minden szolgáltatás JSON-sorokat ír; a `request_id` a frontendtől a backendig követhető:
  `docker compose logs --no-log-prefix backend frontend | jq 'select(.request_id=="<id>")'`.

Definíciók, mért eredmények és a kiesési kísérlet: [docs/observability.md](docs/observability.md).

## Artifactok, biztonsági vizsgálat, SBOM

- **Image-ek:** `ghcr.io/<tulajdonos>/pixie-{backend,frontend,clip,migrate,db}`, címkék:
  `sha-<commit>` (megváltoztathatatlan, a telepítés ezt használja), `main`, illetve `1.2.3` a `v1.2.3` git-címkéből.
- **Kapu:** a CI a push *előtt* vizsgál; javítható HIGH/CRITICAL sebezhetőségnél, titoknál vagy
  Dockerfile-hibánál elbukik. Jelenleg mind az 5 image-ben 0 javítható HIGH/CRITICAL.
- **SBOM:** Syft, SPDX + CycloneDX; aláírt attestációként a registryben is.
- **Aláírás:** cosign keyless (GitHub OIDC), hosszú életű kulcs nélkül; ellenőrzés: [docs/supply-chain.md](docs/supply-chain.md#aláírás-és-ellenőrzés).
- **Függőségfrissítés:** Dependabot (Actions, uv, alap-image-ek), a PR-eken a teljes CI fut.

## Mentés és helyreállítás

`make backup` futó rendszerről konzisztens mentést készít (`backups/`), `make restore FILE=…`
egy tranzakcióban visszaállítja. A `make recovery-drill` a teljes forgatókönyvet (mentés →
a kötet törlése → visszaállítás → ujjlenyomat- és funkcionális ellenőrzés) külön compose
projektben futtatja le; a CI minden futásnál végrehajtja. Eljárás és mért RTO/RPO:
[docs/recovery.md](docs/recovery.md).

## Dokumentáció

| Dokumentum | Tartalom |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Komponensek, folyamatok, hálózatok, hibamódok, korlátok |
| [docs/adr/](docs/adr/) | Architektúra-döntések indoklással és elvetett alternatívákkal |
| [docs/observability.md](docs/observability.md) | Metrikák, SLI/SLO, riasztások, dashboard, kiesési kísérlet eredménye |
| [docs/recovery.md](docs/recovery.md) | Mentési és visszaállítási eljárás, a kipróbált gyakorlat jegyzőkönyve |
| [docs/supply-chain.md](docs/supply-chain.md) | Image-ek és címkék, biztonsági vizsgálat és eredménye, SBOM, aláírás, titokkezelés és -rotáció |
| [docs/evidence/](docs/evidence/) | Bizonyítékok: CI-futás a közzétett digestekkel és független aláírás-ellenőrzéssel, helyreállítási gyakorlat, kiesési kísérlet |
| [docs/ai-usage.md](docs/ai-usage.md) | Az AI-támogatott munkafolyamat és ellenőrzése |

## Repository felépítése

```
src/
  backend/    FastAPI API (pixie_api)
  frontend/   Flask webes felület (pixie_web)
  clip/       CLIP beágyazó szolgáltatás (pixie_clip)
  database/   PostgreSQL image, init szkriptek, Alembic migrációk (pixie_db)
tests/        unit és integrációs tesztek
observability/  Prometheus-konfiguráció, SLO-szabályok és tesztjeik, Grafana provisioning + dashboard
scripts/      terhelésgenerátor, kiesési kísérlet, mentés / visszaállítás / helyreállítási gyakorlat
docs/         architektúra, ADR-ek, megfigyelhetőség, helyreállítás, AI-használat
typings/      típuscsonkok a pyrighthoz
docker-compose.yml       teljes stack
docker-compose.test.yml  eldobható integrációs adatbázis
Makefile                 a fenti parancsok
```

A Python-csomagok egy uv workspace tagjai, közös `uv.lock`-kal; minden szolgáltatás
saját, többlépcsős Dockerfile-lal, csak a saját függőségeivel épül.
