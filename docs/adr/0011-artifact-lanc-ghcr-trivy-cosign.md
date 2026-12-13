# ADR-0011: Artifactlánc: GHCR, Trivy-kapu a push előtt, Syft SBOM, cosign keyless aláírás

**Állapot:** elfogadva (2026-12-13)

## Kontextus
A telepítéshez (következő lépés: környezetek, verzióváltás, GitOps) megváltoztathatatlan,
visszakereshető image-ek kellenek, és bizonyítani kell, hogy ami kikerül, az vizsgált, ismert
tartalmú és ebből a repóból származik. Egy személyes projektben ez nem járhat külön
infrastruktúra üzemeltetésével.

## Döntés
- **Registry:** GitHub Container Registry (GHCR), a repo `GITHUB_TOKEN`-jével; külön fiók, kulcs
  vagy szolgáltatás nem kell, a csomag láthatósága a repóét követi.
- **Címkék:** `sha-<commit>` (megváltoztathatatlan, a telepítés erre vagy a digestre hivatkozik),
  `main`, és szemantikus verzió a `v*` git-címkékből.
- **Vizsgálat a push előtt:** build a runner Dockerébe → Trivy → csak sikeres kapu után push
  (ugyanaz a build a BuildKit-cache-ből). Kapu: javítható HIGH/CRITICAL.
- **SBOM:** Syft (SPDX + CycloneDX), aláírt attestációként is a registryben; a BuildKit saját
  SBOM- és provenance-attestációja mellett.
- **Aláírás:** cosign keyless (GitHub OIDC + Sigstore), a CI utána `cosign verify`-jal ellenőriz.
- **Titkok és repo:** Gitleaks a teljes git-előzményre, Trivy a `uv.lock`-ra, a fájlokra és a
  Dockerfile-okra; mindkettő CI-kapu.
- A szkennerek digestre rögzített Docker-image-ként futnak, nem harmadik féltől származó
  actionként: helyben és a CI-ban azonos, és egy action-címke eltérítése nem érinti őket.
- Biztonsági javítások: `apt-get upgrade` a futtatókörnyezeti rétegben, `pull: true` a CI-ban.

## Következmények
- Sérülékeny (javítható) image nem kerül a registrybe; a kapu az első futáskor 16–107
  javítható találatot szűrt ki image-enként, ezek javítva (lásd [supply-chain.md](../supply-chain.md)).
- Az `apt-get upgrade` miatt ugyanabból a commitból két különböző napon épített image eltérhet;
  a reprodukálhatóságot ezért a **registryben tárolt, digesttel azonosított artifact** adja, nem
  az újraépítés. A telepítés mindig digestet / `sha-` címkét használ.
- Javítás nélküli sebezhetőségek maradnak (Debian `will_not_fix` / még nincs javítás); ezek a
  riportban látszanak, a kapu nem blokkol rájuk.
- A db-image a `gosu` eltávolítása miatt nem tud rootként indulni: ez szándékos (szigorítás).

## Elvetett alternatívák
- **Docker Hub:** külön fiók és hozzáférési token kellene a CI-ban (hosszú életű titok).
- **Harbor / saját registry:** beépített szkenneléssel, de üzemeltetni kellene.
- **Kulcsalapú cosign-aláírás:** a privát kulcsot titokként kellene tárolni és rotálni.
- **Vizsgálat push után:** egyszerűbb, de a sérülékeny image addigra már a registryben van.
- **`trivy-action` / `sbom-action`:** kényelmesebb, de további harmadik féltől származó kód a
  CI-ban magas jogosultsággal; a Docker-image + digest ugyanazt adja kevesebb kockázattal.
- **Distroless minden szolgáltatáshoz:** a CLIP-nél már az; a backend/frontend/migrate
  Debian-slim alapon marad, mert a healthcheckek és a hibakeresés shellt igényelnek, a
  sebezhetőségeket pedig a kapu és az `apt-get upgrade` kezeli.
