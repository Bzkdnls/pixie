# ADR-0009: Monorepo uv workspace-szel, egy lock fájllal

**Állapot:** elfogadva

## Kontextus
Négy Python-csomag (database, backend, frontend, clip) közös eszközökkel (ruff, pyright,
pytest) és részben közös függőségekkel.

## Döntés
Egy repository, `uv` workspace, egy `uv.lock`. Minden Dockerfile a lockból csak a saját
csomagja függőségeit telepíti (`uv sync --frozen --package …`, a CLIP-nél hash-ellenőrzött
exporttal). A CI `UV_LOCKED=1`-gyel fut.

## Következmények
- Reprodukálható, hash-rögzített függőségek a fejlesztői gépen, a CI-ban és az image-ekben.
- Egy közös lint- és típusellenőrzés (ruff minden szabállyal, pyright strict).
- A csomagok nem importálják egymást (a frontendnek saját DTO-i vannak), így a
  szolgáltatások egymástól függetlenül buildelhetők.
