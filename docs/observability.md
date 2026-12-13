# Megfigyelhetőség: metrikák, naplók, SLI/SLO, dashboard

Döntés és elvetett alternatívák: [ADR-0008](adr/0008-megfigyelhetoseg-prometheus-grafana.md).

## Áttekintés

| Elem | Hol | Hogyan érhető el |
|---|---|---|
| Metrikák (backend) | `src/backend/src/pixie_api/observability.py` | `backend:9100/metrics` (csak a `metrics_net` hálózatról) |
| Metrikák (frontend) | `src/frontend/src/pixie_web/observability.py`, `gunicorn_conf.py` | `frontend:9100/metrics` (a gunicorn master összesíti a workereket) |
| Gyűjtés, SLI-k, riasztások | `observability/prometheus/` | a Grafanán keresztül; `docker compose exec prometheus promtool query instant http://127.0.0.1:9090 '<PromQL>'` |
| Szabálytesztek | `observability/prometheus/tests/slo_test.yml` | `make check-observability` (a CI lint jobja is futtatja) |
| Dashboard | `observability/grafana/dashboards/pixie.json` | <http://127.0.0.1:3000> (kezdőlap), `admin` / `secrets/grafana_admin_password` |
| Naplók | minden szolgáltatás stdout-ja, JSON | `docker compose logs --no-log-prefix <szolgáltatás> \| jq` |

## Metrikák

| Metrika | Típus | Címkék | Jelentés |
|---|---|---|---|
| `pixie_http_requests_total` | counter | `service`, `method`, `route`, `status` | kiszolgált kérések; a `route` az útvonal-sablon (pl. `/p/<int:post_id>`, `/api/v1/posts/{post_id}`), ismeretlen útvonalnál `unmatched` |
| `pixie_http_request_duration_seconds` | histogram | `service`, `method`, `route` | kiszolgálási idő (10 ms … 30 s) |
| `pixie_http_requests_in_progress` | gauge | `service` | folyamatban lévő kérések (backend) |
| `pixie_clip_requests_total` | counter | `op` (text/image), `outcome` (ok/unavailable/rejected) | a CLIP felé indított hívások kimenetele |
| `pixie_clip_request_duration_seconds` | histogram | `op` | a CLIP válaszideje |
| `pixie_embedding_pending_images` | gauge | – | beágyazásra váró (még nem kereshető) képek |
| `pixie_embedding_lag_seconds` | histogram | – | a poszt feltöltésétől a kép beágyazásáig eltelt idő |
| `pixie_embedding_rejected_total` | counter | – | a CLIP által véglegesen elutasított képek |
| `process_*`, `python_gc_*` | – | – | a backend folyamatának CPU-, memória- és GC-adatai |

A címkék értékkészlete korlátos (útvonal-sablon, nem a konkrét URL; állapotkód), így a
Prometheus idősorainak száma a forgalomtól független.

## Naplók

Minden szolgáltatás egy sor = egy JSON-objektum formátumban ír a stdout-ra; a Docker
`json-file` driver forgatja (5 × 10 MB szolgáltatásonként).

```json
{"ts": "2026-12-13T20:31:02.114+00:00", "level": "info", "service": "backend",
 "logger": "pixie_api.access", "msg": "GET /api/v1/feed 200", "request_id": "3f9c0a1b7e2d4c55",
 "http": {"method": "GET", "route": "/api/v1/feed", "status": 200, "duration_ms": 12.4}}
```

- A frontend minden kéréshez `request_id`-t rendel (vagy átveszi a bejövő `X-Request-ID`-t,
  ha az érvényes: legfeljebb 64 karakter, `[A-Za-z0-9._-]`), visszaadja a válaszfejlécben, és
  továbbküldi a backendnek. Így egy felhasználói művelet mindkét szolgáltatás naplójában
  ugyanazzal az azonosítóval szerepel:

  ```bash
  docker compose logs --no-log-prefix frontend backend | jq -c 'select(.request_id=="3f9c0a1b7e2d4c55")'
  ```

- A hozzáférési naplót az alkalmazás írja (útvonal-sablonnal, idővel); a `/healthz` és a
  statikus fájlok kérései nem kerülnek bele, hogy a napló a valódi forgalmat mutassa.
- A korrelációt a `test_request_id_correlates_frontend_and_backend_logs` stack-teszt ellenőrzi.

## SLI-k és SLO-k

Az SLO-k 30 napos gördülő ablakra vonatkoznak. Az elérhetőséget és a késleltetést a
**frontenden** mérjük, mert az a felhasználó által ténylegesen érzékelt kiszolgálás (a
backend hibája is itt jelenik meg 5xx-ként).

| SLO | SLI (jó események aránya) | Cél | Hibakeret / 30 nap | Miért ennyi |
|---|---|---|---|---|
| **Elérhetőség** | frontend-kérések, amelyek nem 5xx-szel végződnek (`/healthz` és statikus fájlok nélkül) | 99,5% | 0,5% (≈ 3,6 óra teljes kiesés) | egy hostos, egy példányos rendszer: a karbantartás és az újraindítások beleférjenek |
| **Késleltetés** | frontend-kérések, amelyek 500 ms alatt teljesülnek (a képfeltöltés nélkül) | 95% | 5% | szerveroldalon renderelt oldalaknál 500 ms fölött érezhető a lassulás; a feltöltés ideje a fájlmérettől függ, ezért kimarad |
| **AI-keresés frissessége** | feltöltött képek, amelyek 60 s-on belül kereshetők (beágyazva) | 99% | 1% | a felhasználó a feltöltés után rövidesen keresni fog rá; a CLIP rövid kiesése még beleférjen |

A 4xx válaszok (pl. hibás jelszó, nem létező poszt) nem számítanak hibának: ezek a kliens
hibái, nem a szolgáltatásé. A frissességi SLI csak a beágyazás *elkészültekor* rögzít,
ezért a CLIP kiesése alatt a várakozó képeket a `pixie_embedding_pending_images` és a
`PixieEmbeddingBacklog` riasztás jelzi; a késve elkészült képek a helyreállás után
"rossz" eseményként kerülnek az SLI-be.

### Megvalósítás (`observability/prometheus/rules/slo.yml`)

- `pixie:slo_error_ratio:rate{5m,30m,1h,6h,3d}{slo=…}`: a rossz események aránya az ablakban.
- `pixie:slo_burn_rate:<ablak>{slo=…}`: a hibaarány és a hibakeret hányadosa. 1 = a keret
  pontosan a 30 napos időszak végére fogy el.

## Riasztások és teendők

A riasztások a [Google SRE Workbook](https://sre.google/workbook/alerting-on-slos/)
többablakos burn-rate módszerét követik: a hosszú ablak a jelentőséget, a rövid a
jelenlegiséget biztosítja (a riasztás a helyreállás után gyorsan megszűnik).

| Riasztás | Feltétel | Súlyosság | Teendő |
|---|---|---|---|
| `PixieSLOBurnRateFast` | burn rate > 14,4 az 1 órás **és** az 5 perces ablakban (2 percig) | critical | azonnali beavatkozás: `docker compose ps`, a hibás szolgáltatás naplója (`jq 'select(.level=="error")'`), újraindítás |
| `PixieSLOBurnRateMedium` | burn rate > 6 a 6 órás **és** a 30 perces ablakban | critical | mint fent; tartós részleges hiba (pl. egy útvonal hibázik) |
| `PixieSLOBurnRateSlow` | burn rate > 1 a 3 napos **és** a 6 órás ablakban (1 óráig) | warning | munkaidőben: a dashboard "Leglassabb útvonalak" panelje, kapacitás, regresszió |
| `PixieTargetDown` | egy metrikavégpont 1 perce nem érhető el | critical | `docker compose ps`, `docker compose logs <szolgáltatás>`; a `restart: unless-stopped` általában magától helyreállítja |
| `PixieClipUnavailable` | a CLIP-hívások legalább 90%-a sikertelen (2 perces ablak, 1 percig) | warning | `docker compose logs clip`, `docker compose restart clip`; a kiesés alatti képeket a worker automatikusan pótolja |
| `PixieEmbeddingBacklog` | 10 perce van beágyazásra váró kép | warning | a CLIP állapota és válaszideje a dashboardon; tartós lassulásnál a `CLIP_THREADS` növelése |

A szabályok helyességét a `observability/prometheus/tests/slo_test.yml` promtool-tesztjei
ellenőrzik: 10%-os hibaaránynál a gyors riasztás 20-szoros burn rate-tel elsül, 0,1%-nál
nem; a késleltetési és frissességi burn rate számítása; a CLIP-riasztás csak akkor szól,
ha a hívások túlnyomó része sikertelen; a célpont-kiesés és a beragadt sor riasztása.

Értesítés (Alertmanager) nincs bekötve: fejlesztői gépen nincs kit értesíteni; a riasztások
a Prometheusban és a dashboard "Aktív és függő riasztások" paneljén látszanak.

## Dashboard

A „Pixie – szolgáltatásszint és működés” dashboard (a Grafana kezdőlapja) három szakaszból áll:

1. **SLO-k:** a három SLI 30 napos értéke, a maradék hibakeret, a burn rate SLO-nként és az
   aktív riasztások.
2. **Felhasználói forgalom:** kérések/s állapotkód szerint, 5xx-arány, p50/p95/p99
   késleltetés, a leglassabb útvonalak, a backend API forgalma.
3. **AI-keresés és háttérfeldolgozás:** CLIP-hívások kimenetele és válaszideje, várakozó
   képek, a feltöltéstől a kereshetőségig eltelt idő, a célpontok állapota.

## Kiesési kísérlet

A `scripts/outage_experiment.sh` a futó stacken terhelés közben (`scripts/loadgen.py`, 4
virtuális felhasználó a valódi webes felületen: hírfolyam, poszt, like, hashtag- és
AI-keresés, feltöltés) előbb a CLIP-et, majd a backendet állítja le, és minden fázis végén
pillanatképet készít a Prometheusból. Nyers kimenet:
[evidence/outage-experiment.txt](evidence/outage-experiment.txt) (2. futás) és
[evidence/outage-experiment-run1.txt](evidence/outage-experiment-run1.txt) (1. futás, a javítások előtt).

```bash
make up && scripts/outage_experiment.sh > reports/outage-experiment.txt
```

### Eredmények (2. futás, 2026-12-13 20:33–20:46 UTC, 16 152 kérés)

| Fázis | Mit mutattak a metrikák | Riasztás |
|---|---|---|
| **Alapállapot** (3 perc) | ~19,5 kérés/s; frontend p95 **91 ms**, p99 224 ms; 0 db 5xx; CLIP p95: szöveg 49 ms, kép 231 ms; a feltöltéstől a kereshetőségig p95 **0,95 s** | – (az 1 órás ablakokban még az 1. futás kiesései látszottak) |
| **CLIP leállítva** (3 perc) | az elérhetőség és a késleltetés **nem romlott** (az AI-keresés figyelmeztetést ad, a többi funkció működik); a várakozó képek száma 0 → **63**; a CLIP-hívások 58%-a `unavailable` (5 perces ablak) | `PixieEmbeddingBacklog` függőben; **`PixieClipUnavailable` elsült ~3,4 perc után** (20:39:30) |
| **CLIP újraindítva** (+2 perc) | a várakozó képek 0-ra csökkentek (a worker magától pótolt); a kiesés alatti képek késése p95 **244 s** → a frissességi SLI-ben "rossz" események (5 perces hibaarány 54%) | **`PixieSLOBurnRateFast` (freshness) elsült** 20:43:15-kor |
| **Backend leállítva** (3 perc) | frontend 5xx: **~21/s** (a kérések ~49%-a az 5 perces ablakban); a p95 nem nőtt (a hiba gyors 503) | **`PixieTargetDown` elsült ~80 s után** (20:42:30) |
| **Backend újraindítva** (+2 perc) | az 5xx-arány **1 percen belül 0**; a 3 perces kiesés **4068 hibás kérést** okozott | **`PixieSLOBurnRateFast` (availability) elsült** 20:45:15-kor, a helyreállás után is aktív marad, amíg az 1 órás ablak ki nem tisztul |

**Hibakeret:** az alapállapoti forgalommal (19,5 kérés/s) 30 nap alatt ~50,5 millió kérés
várható, a 0,5%-os keret ~252 000 hibás kérés. A 3 perces backend-kiesés (4068 hiba) ennek
**~1,6%-át** fogyasztotta el, vagyis a keretbe kb. 60 ilyen kiesés férne bele havonta.

### Tanulságok és javítások

1. **Az 1. futás kimutatta, hogy az elérhetőségi SLI alulbecsült.** A frontend teljes oldalas
   kérésnél a hibát popupos átirányítással (303) jelzi; a metrika ezt sikerként rögzítette
   (a backend kiesése alatt 8,75/s 303 és csak 4/s 503). Javítás: a hibák a tényleges
   kimenetelükkel (`503`) kerülnek a metrikába (`notify.error_response` → `g.outcome_status`),
   unit teszttel. A 2. futásban a kiesés alatt már ~21/s 503 látszik, a 303-ak aránya 0,1/s.
2. **A `PixieClipUnavailable` az 1. futásban 3 perc teljes kiesés alatt sem sült el**, mert
   "nincs sikeres hívás az 5 perces ablakban" volt a feltétel, és a kiesés előtti sikeres
   hívások ezt kitolták. Új feltétel: a hívások ≥ 90%-a sikertelen 2 perces ablakban, 1 percig.
   A 2. futásban ~3,4 perc alatt elsült; warning szintű riasztásnál ez elfogadható.
3. **Az elérhetőségi SLI üres volt, amíg nem volt 5xx** (a hibaszámláló idősora még nem
   létezett), a dashboard „nincs adat”-ot mutatott 100% helyett: `or vector(0)` és promtool-teszt.
4. **A CLIP helyreállása után a worker 60–90 s-ig még várt**, mert a visszalépési idő 60 s-ig
   nő. Ez a frissességi SLO-ba belefér; ha gyorsabb pótlás kellene, a maximális
   visszalépést kell csökkenteni (`MAX_BACKOFF_S`), cserébe kiesés alatt több a felesleges hívás.
5. **Észlelési idő:** a teljes kiesést a tünetalapú `PixieTargetDown` ~80 s alatt jelzi; a
   burn-rate riasztás később szól, viszont azt mutatja meg, hogy a kiesés mennyit fogyasztott a
   hibakeretből. A kettő együtt adja a gyors észlelést és a hatás mértékét.
6. A terhelésgenerátor a posztolási rate limitbe (60/óra/felhasználó) is beleütközött
   (`429`); ez kliensoldali korlát, ezért helyesen nem rontja az elérhetőségi SLI-t.
