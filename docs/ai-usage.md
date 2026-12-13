# AI-támogatott munkafolyamat

Ez a dokumentum leírja, mire és hogyan használtam AI-asszisztenst a projektben, és hogyan
ellenőriztem a munkáját. Az elv: **az AI javaslatot és vázlatot ad, a döntés és az
ellenőrzés az enyém**. Semmi nem került be úgy, hogy ne futott volna le rajta a teljes
ellenőrzés (lint, típusellenőrzés, tesztek), és a dokumentációs állításokat a kóddal vetettem össze.

> **Kiegészítendő:** az alábbi, a megfigyelhetőségi és üzemeltetési fázisról szóló rész
> egy konkrét munkamenetet ír le. A korábbi fázisokat (az alkalmazás kódja, a tesztek, a
> Dockerfile-ok) a szerzőnek kell kiegészítenie a saját tapasztalataival.

## Eszköz és keretek

- **Eszköz:** Claude Code (Anthropic, Claude Opus modell), terminálban, a repository-ban futtatva.
- **Jogosultságok:** az asszisztens fájlokat olvashatott és szerkeszthetett, parancsokat
  futtathatott (Docker, uv, make). Commitot, pusht és külső szolgáltatás felé irányuló
  műveletet csak kifejezett jóváhagyással végezhetett.
- **Titkok:** a `secrets/` tartalmát az asszisztens nem olvasta ki és nem írta
  dokumentumba; csak a fájlneveket látta. A tesztek eldobható tesztjelszavakat használnak.

## Mire használtam

| Feladat | Az AI szerepe | Saját döntés / ellenőrzés |
|---|---|---|
| Követelmények összevetése a projekttel | hiányelemzés a pontozási szempontok szerint | a prioritási sorrendet én választottam |
| `.gitignore`, `make test` javítása | észrevette, hogy a `uv run` a workspace-csomagokat nem telepíti | tiszta virtuális környezetben újrafuttatva |
| README, felhasználói folyamatok | vázlat a kód és a tesztek alapján | minden folyamat mellé a tesztet igazolásként; a szövegeket a kóddal összevetve |
| CI (GitHub Actions) | workflow-vázlat, action-verziók SHA-ra rögzítése | a jobok parancsai helyben, tiszta környezetben lefuttatva |
| Metrikák, naplózás, SLO-k, dashboard | implementáció és szabályok | SLO-célok és küszöbök indoklása; promtool-unit-tesztek; élő kísérlet |
| Mentés, visszaállítás, gyakorlat | szkriptek | a gyakorlat lefuttatva, az eredmény mérve ([recovery.md](recovery.md)) |
| Architektúra és ADR-ek | szerkezet és megfogalmazás a kód és a kommentek alapján | a döntések indoklását átnéztem és javítottam |

## Hogyan ellenőriztem

1. **Minden változtatás után a teljes ellenőrzés:** `make lint` (ruff, minden szabály),
   `make typecheck` (pyright strict), `make test`, `make test-integration`, `make test-stack`.
2. **Tiszta környezet:** a reprodukálhatóságot a meglévő `.venv` helyett egy új, üres
   virtuális környezetben is lefuttattam, Python 3.12-vel és 3.13-mal.
3. **Élő rendszer:** a dokumentált hibautakat (CLIP-kiesés, backend-kiesés, adatvesztés)
   a futó stacken kipróbáltam, nem csak a tesztekre hagyatkoztam.
4. **Dokumentáció a kóddal szemben:** a README és az ADR-ek tényállításait (pl.
   hibaüzenet szövege, rate-limit kulcsa, token-élettartam) a forráskódban ellenőriztem.

## Hibák, amelyeket az ellenőrzés kiszűrt

Az utolsó sor kivételével ezek a hibák az AI által írt kódban vagy szövegben voltak, és az
ellenőrzés fogta meg őket; az utolsó egy korábbi, meglévő hiba, amely az új naplókban
vált láthatóvá. Ezek mutatják, miért nem lehet az ellenőrzést kihagyni:

| Hiba | Hogyan derült ki | Javítás |
|---|---|---|
| A README egy nem létező hibaüzenet-szöveget idézett a CLIP kieséséhez | összevetés a `blueprints/search.py`-jal | a valódi szöveg idézése |
| A rate limit leírása pontatlan volt ("felhasználónként és IP-címenként") | a kulcs ellenőrzése: `login:{ip}:{username}` | "ugyanarra a felhasználónévre ugyanarról az IP-ről" |
| A backend metrikáinak `route` címkéjéből hiányzott az `/api/v1` előtag (a FastAPI újabb verziója a beágyazott router útvonalát előtag nélkül adja) | a metrika unit tesztje elbukott | az előtag visszaállítása a tényleges útvonalból, plusz egy teszt szöveges paraméterre |
| A frontend és a backend metrikái ugyanabba a globális registrybe kerültek, és a tesztfolyamatban ütköztek | a teljes tesztkészlet gyűjtési hibája | a frontend saját registryt kap (élesben a többfolyamatos gyűjtő olvassa) |
| A szabálygenerátor a célértékek helyén formázatlan `{t}`-t hagyott | `promtool check config` | javítás, majd promtool-unit-tesztek a riasztásokra |
| A terhelésgenerátor nem létező posztokat kért, ami 404-ekkel torzította volna a mért SLI-t | a generátor összesítője (26 db 404) | csak ténylegesen látott posztok megnyitása |
| Az elérhetőségi SLI üres volt, amíg egyetlen 5xx sem történt (a hibaszámláló idősora nem létezett), így a dashboard "nincs adat"-ot mutatott 100% helyett | a dashboard-lekérdezések lefuttatása az élő Prometheuson | `or vector(0)`, plusz promtool-teszt a hibátlan esetre |
| **A backend kiesése alatt a hibák jelentős része 303-ként (sikerként) került a metrikába**, mert a frontend teljes oldalnál popupos átirányítással jelzi a hibát; az elérhetőségi SLI így kevesebb hibát mutatott a valósnál | az élő kiesési kísérlet állapotkód-eloszlása (a kiesés alatt 8,75/s 303 és csak 4/s 503) | a metrika a hiba tényleges kimenetelét (`outcome_status`) rögzíti; unit teszt |
| A `PixieClipUnavailable` riasztás 3 perc teljes CLIP-kiesés alatt sem sült el, mert az 5 perces ablakban még benne voltak a kiesés előtti sikeres hívások | az élő kiesési kísérlet | arányalapú feltétel 2 perces ablakon; promtool-teszt |
| A helyreállítási gyakorlat ujjlenyomat-lekérdezése típushiba miatt üres volt, a szkript mégis egyezést jelentett | a gyakorlat kimenetének átolvasása | `ON_ERROR_STOP`, a 13 érték megkövetelése ([recovery.md](recovery.md)) |
| A megfigyelési konténerek hálózati tesztje `getent`/`nslookup`-ot használt, ami a `prom/prometheus` image-ben nincs meg: a „nem érhető el” esetek így a próba hibája miatt voltak zöldek, a „elérhető” esetek pedig a GitHub Actions futtatón elbuktak | az első CI-futás (`make test-stack`) | busybox `wget`-alapú próba, amely a névfeloldási hibát (`bad address`) különíti el; a próba sikertelen futása a tesztet bukatja; plusz egy nem létező gépnév mint negatív kontroll |
| Az AI-generált Trivy-ellenőrző parancs zsh alatt hibás image-nevet adott (`$img:latest` → a zsh `:l` módosítója miatt `pixie-backendatest`), a szkript pedig az üres kimenetet próbálta feldolgozni | a hibaüzenet elolvasása, nem az összesítő | `${img}:latest` |
| A gunicorn 27 vezérlő socketje hibát naplózott a csak olvasható fájlrendszeren (meglévő hiba) | a JSON-naplók átnézése | `control_socket_disable = True` |

## Az artifactlánc kialakításánál hozott szakmai döntések

A kényelmesebb, de gyengébb megoldások helyett mindenhol a kockázatot ténylegesen csökkentő
változatot választottuk, és ezt ellenőrzéssel igazoltuk:

- a szkennerek digestre rögzített Docker-image-ként futnak (kevesebb harmadik féltől származó
  kód magas jogosultsággal, helyben és a CI-ban azonos verzió);
- a Gitleaks-kivétel csak a CLIP Dockerfile-jára és csak 64 jegyű hexadecimális értékre
  vonatkozik, és egy negatív kontrollal (egy kamu kulcs egy másik fájlban) igazoltuk, hogy
  máshol a szabály továbbra is jelez;
- a db-image `gosu`-sebezhetőségeire nem kivétel került, hanem a konténer nem rootként fut, és
  a `gosu` el lett távolítva; ezt a tesztadatbázis tmpfs-ével, a meglévő fejlesztői kötettel és
  a helyreállítási gyakorlattal is kipróbáltuk.

## Korlátok és tanulságok

- A GitHub Actions workflow-t először helyben, parancsszinten ellenőriztem; az első valódi
  futás egy, a helyi gépen rejtve maradt tesztelési hibát talált (lásd fent), vagyis a helyi
  ellenőrzés nem helyettesíti a tiszta CI-környezetet.
- Az AI gyorsan ír nagy mennyiségű, hihetően hangzó szöveget; a dokumentációban ez a
  legnagyobb kockázat, ezért minden tényállítást a kódhoz kötöttem (fájl, teszt neve).
- A kísérletek (terhelés, kiesés, helyreállítás) eredményei mérések, nem becslések:
  a nyers kimenetek a `docs/evidence/` mappában vannak.
