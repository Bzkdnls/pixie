# Artifactkezelés, biztonsági vizsgálat, SBOM és titokkezelés

Döntés és elvetett alternatívák: [ADR-0011](adr/0011-artifact-lanc-ghcr-trivy-cosign.md).

## Az artifact útja

```mermaid
flowchart LR
  pr[Pull request] --> build1[build<br/>helyi Dockerbe]
  main[push: main / v1.2.3] --> build1
  build1 --> gate{Trivy-kapu<br/>javítható HIGH/CRITICAL?}
  gate -- igen --> fail[CI elbukik,<br/>nincs push]
  gate -- nem --> sbom[SBOM<br/>SPDX + CycloneDX]
  sbom --> pub{main vagy<br/>v* tag?}
  pub -- nem, PR --> done[riportok artifactként]
  pub -- igen --> push[push a GHCR-be<br/>+ BuildKit provenance]
  push --> sign[cosign aláírás<br/>+ SBOM-attestáció]
  sign --> verify[cosign verify]
```

A CI `images` jobja (`.github/workflows/ci.yml`) image-enként (backend, frontend, clip, migrate,
db) fut, és csak a `lint` és a `unit` sikere után indul. **A vizsgálat a push előtt történik:**
ha egy image javítható HIGH vagy CRITICAL sebezhetőséget tartalmaz, a registrybe nem kerül ki.

## Elnevezés és címkék

`ghcr.io/<tulajdonos>/pixie-<szolgáltatás>`

| Címke | Mikor | Változik? | Mire |
|---|---|---|---|
| `sha-<7 jegyű commit>` | minden `main` push és verziócímke | **nem** (egy commit = egy image) | telepítés, visszaállítás egy korábbi verzióra |
| `main` | minden `main` push | igen, a legutóbbira mutat | fejlesztői környezet, kipróbálás |
| `1.2.3`, `1.2` | `v1.2.3` git-címke | `1.2.3` nem, `1.2` a legutóbbi patchre | kiadások |

A telepítés a **digestre** (`@sha256:…`) vagy a `sha-…` címkére hivatkozik, soha nem a `main`-re,
így a telepített verzió pontosan visszakereshető a commitig. Az OCI-címkék
(`org.opencontainers.image.source`, `.revision`, `.created`) az image-ben is rögzítik a forrást.

## Biztonsági vizsgálat

| Mit | Eszköz | Hol fut | Kapu (a CI elbukik, ha …) |
|---|---|---|---|
| Titkok a teljes git-előzményben | Gitleaks 8.30.1 | `security` job, `make scan-secrets` | bármilyen találat (a kivételek a `.gitleaks.toml`-ban, indoklással) |
| Python-függőségek (`uv.lock`) | Trivy 0.77.0 | `security` job, `make scan-repo` | javítható HIGH/CRITICAL |
| Titkok a munkakönyvtárban | Trivy | `security` job | bármilyen találat |
| Dockerfile-hibák (root user, ADD, …) | Trivy misconfig | `security` job | HIGH/CRITICAL |
| Image-ek (OS-csomagok + Python-csomagok) | Trivy | `images` job, `make scan-images` | javítható HIGH/CRITICAL |

- A szkennerek **Docker-image-ként, digestre rögzítve** futnak (nem harmadik féltől származó
  GitHub Actionként), így helyben (`make security-scan`) és a CI-ban pontosan ugyanaz a verzió
  és szabályrendszer fut, és egy kompromittált action-címke sem cserélheti ki őket.
- Minden találat (minden súlyosság) SARIF-ként a GitHub **Code Scanning** felületére kerül, a
  CI-futás összesítője pedig image-enként súlyosság szerinti táblázatot mutat.
- **Javítás nélküli sebezhetőségek:** nem blokkolnak (a build közben nem lehet rajtuk segíteni),
  de a riportban szerepelnek; amint a Debian kiadja a javítást, a következő build az
  `apt-get upgrade` lépéssel felveszi, a kapu pedig onnantól megköveteli.

### Mért eredmény (helyben, 2026-12-13, Trivy 0.77.0, HIGH + CRITICAL)

| Image | Előtte: javítható | Utána: javítható | Utána: javítás nélküli | Mit változtattunk |
|---|---|---|---|---|
| backend | 16 HIGH | **0** | 69 HIGH, 2 CRITICAL | `apt-get upgrade` a futtatókörnyezeti rétegben |
| frontend | 16 HIGH | **0** | 69 HIGH, 2 CRITICAL | ugyanaz |
| migrate | 16 HIGH | **0** | 69 HIGH, 2 CRITICAL | ugyanaz |
| clip | 0 | **0** | 34 HIGH | (distroless; explicit `USER 65532`) |
| db | 17 CRITICAL, 90 HIGH | **0** | 81 HIGH, 3 CRITICAL | `apt-get upgrade`; pgvector 0.8.1 → 0.8.7 alap; a `gosu` eltávolítva, a konténer eleve a `postgres` felhasználóval fut |

A db-image utolsó javítható találatai (1 CRITICAL, 25 HIGH) a `gosu` segédprogram régi
Go-fordítóval készült standard könyvtárában voltak; ezt az alap-image frissítése sem oldotta
meg. A `gosu` csak arra kell, hogy a rootként induló konténer jogot váltson; a konténer most
eleve nem rootként fut (`USER postgres`), így a `gosu` szükségtelen, és el lett távolítva.
Ez egyben szigorítás: a db is a többi szolgáltatáshoz hasonlóan nem rootként fut
(`test_database_runs_as_non_root_without_gosu`). A pgvector-bővítményt a meglévő
adatbázisokban a `0002_pgvector_update` migráció frissíti.

## SBOM

- **Syft** készít image-enként SPDX 2.3 és CycloneDX JSON SBOM-ot (`make sbom` helyben →
  `reports/sbom/`); a CI-ban a futás artifactjai között 90 napig letölthető.
- Közzétételkor az SPDX SBOM **aláírt attestációként** (`cosign attest --type spdxjson`) az
  image mellé kerül a registrybe, és a BuildKit is csatol saját SBOM- és provenance-attestációt
  (`sbom: true`, `provenance: mode=max`).
- Tartalom: az OS-csomagok (deb) és az alkalmazás Python-csomagjai is, pl. a backendben 105
  Debian- és 36 PyPI-csomag (fastapi 0.168.0, pillow 13.0.0, sqlalchemy 2.1.10, …), a CLIP-ben
  pontosan a Dockerfile által telepített 4 csomag (numpy, onnxruntime, pillow, tokenizers).

## Aláírás és ellenőrzés

A közzétett image-eket a **cosign keyless** módban írja alá: a GitHub Actions OIDC-tokenje
alapján a Sigstore rövid életű tanúsítványt ad, az aláírás a Rekor átláthatósági naplóba
kerül. **Nincs hosszú életű aláírókulcs**, amit tárolni vagy védeni kellene.

Bárki ellenőrizheti, hogy egy image ebből a repóból, a CI-ból származik:

```bash
IMG=ghcr.io/<tulajdonos>/pixie-backend@sha256:<digest>
cosign verify "$IMG" \
  --certificate-identity-regexp '^https://github.com/<tulajdonos>/pixie/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
cosign verify-attestation "$IMG" --type spdxjson \
  --certificate-identity-regexp '^https://github.com/<tulajdonos>/pixie/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  | jq -r '.payload' | base64 -d | jq '.predicate.packages | length'
```

A CI a közzététel után maga is lefuttatja ezt az ellenőrzést.

## Ellátási lánc: függőségek rögzítése és frissítése

| Mi | Rögzítés | Frissítés |
|---|---|---|
| Python-függőségek | `uv.lock` (hash-ekkel), a CI `UV_LOCKED=1` | Dependabot (`uv`), hetente |
| GitHub Actions | commit SHA-ra rögzítve, a verzió kommentben | Dependabot (`github-actions`) |
| Alap-image-ek | verziócímke (pl. `python:3.12-slim-bookworm`, `pgvector:0.8.7-pg17-bookworm`) + `apt-get upgrade` buildkor | Dependabot (`docker`, `docker-compose`) |
| Szkennerek | Docker-image digestre rögzítve (Makefile, CI) | kézi, a változásnapló átnézése után |
| CLIP-modell | rögzített Hugging Face revízió + sha256 a Dockerfile-ban | kézi |

A Dependabot PR-jein a teljes CI lefut (tesztek, Trivy-kapu), mielőtt bármi bekerülne.
A Python-alap-image verzióváltását (pl. 3.12 → 3.15) a Dependabot nem javasolja (`ignore`), mert
az a `uv.lock`-kal, a `requires-python`-nal és a CI-mátrixszal együtt, kézzel váltandó. Az első
ilyen automatikus javaslat a CI-ban el is bukott. Az adatbázis főverzió-váltásait (pgvector
1.x, PostgreSQL 18) a Dependabot javasolja, de az adatkompatibilitás miatt csak külön, a
helyreállítási gyakorlattal kipróbálva vesszük fel.

Bizonyíték az első teljes futásról, a közzétett digestekkel és a CI-tól független
aláírás-ellenőrzéssel: [evidence/ci-run-1683ffe.md](evidence/ci-run-1683ffe.md).

## Titokkezelés

| Szempont | Megoldás |
|---|---|
| **Generálás** | `make secrets`: `openssl rand` / `os.urandom`, gépenként egyedi értékek; nincs alapértelmezett jelszó |
| **Tárolás** | `secrets/` (a gitből kizárva, `.gitignore`); éles környezetben titokkezelő (pl. Vault, felhős KMS) vagy Kubernetes Secret |
| **Bejuttatás** | Docker secretként, fájlként (`/run/secrets/*`), a szolgáltatások `*_FILE` változókkal olvassák; **nem** környezeti változóként (nem látszik a `docker inspect`-ben és a hibanaplókban) |
| **Minimális jogosultság** | minden szolgáltatás csak a saját titkait kapja meg (pl. a frontend nem látja a DB-jelszót, a CLIP semmilyen titkot) |
| **Naplók** | a titkok nem kerülnek naplóba; a mentés nem tartalmaz szerepkör-jelszót ([recovery.md](recovery.md)) |
| **CI** | csak a futásonként kiadott `GITHUB_TOKEN` (`packages: write` csak az `images` jobban); az aláírás kulcs nélküli (OIDC); a CI saját, eldobható titkokat generál |
| **Szivárgás elleni védelem** | Gitleaks a teljes előzményen, Trivy secret-szkenner, mindkettő CI-kapu |

### Titokrotáció

Kézi eljárás (nincs automatizálva és nincs a CI-ban kipróbálva); éles környezetben a
titokkezelő rotációs funkciója váltaná ki.

| Titok | Lépések | Hatás |
|---|---|---|
| `jwt_secret` | `rm secrets/jwt_secret && make secrets && docker compose up -d backend` | minden access token érvénytelen; a frontend a refresh tokennel újat kér |
| `flask_secret` | `rm secrets/flask_secret && make secrets && docker compose up -d frontend` | minden munkamenet-süti érvénytelen: újra be kell lépni |
| `internal_token` | `rm secrets/internal_token && make secrets && docker compose up -d backend frontend` | rövid kiesés, amíg mindkettő újraindul |
| `db_app_password` | új érték a fájlba, majd `docker compose exec db psql -U pixie_owner -d pixie -c "ALTER ROLE pixie_app PASSWORD '…'"`, végül `docker compose up -d backend` | a szerepkör jelszava az adatbázisban van, ezért azt is módosítani kell |
| `grafana_admin_password` | új érték, majd `docker compose exec grafana grafana cli admin reset-admin-password "$(cat secrets/grafana_admin_password)"` | – |

## Helyi futtatás

```bash
make build            # image-ek
make security-scan    # Gitleaks + Trivy (repo + image-ek), ugyanazzal a kapuval, mint a CI
make sbom             # SBOM-ok: reports/sbom/
```
