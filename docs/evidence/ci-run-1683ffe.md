# CI-bizonyíték: az első teljes futás az artifactlánccal (`1683ffe`)

- **Futás:** https://github.com/Bzkdnls/pixie/actions/runs/49168561151
- **Commit:** `1683ffe634a4a26fc166a2561565f6bd17ec5cab` (push a `main`-re), 2026-12-13 21:50–21:56 UTC
- **Eredmény:** mind a 11 job sikeres, teljes futásidő ≈ 6 perc

| Job | Eredmény | Idő |
|---|---|---|
| Lint és típusellenőrzés (ruff, pyright strict, promtool) | success | 23 s |
| Unit tesztek (Python 3.12) | success | 17 s |
| Unit tesztek (Python 3.13) | success | 19 s |
| Integrációs tesztek (PostgreSQL + pgvector) | success | 42 s |
| Biztonsági vizsgálat (Gitleaks, Trivy: uv.lock, titkok, Dockerfile-ok) | success | 36 s |
| Teljes stack (build, végponttól végpontig, terhelés, helyreállítási gyakorlat) | success | 5 p 19 s |
| Image (backend) | success | 2 p 0 s |
| Image (frontend) | success | 1 p 32 s |
| Image (clip) | success | 3 p 52 s |
| Image (migrate) | success | 1 p 55 s |
| Image (db) | success | 3 p 41 s |

A futás artifactjai (90 napig letölthetők a futás oldaláról, bejelentkezve): unit- és
integrációs riportok, `stack-reports` (stack-teszt, terhelési SLI, helyreállítási gyakorlat,
naplók), és image-enként `image-reports-<szolgáltatás>` (Trivy JSON + SARIF, SPDX és CycloneDX SBOM).

## Közzétett image-ek

Mind publikus a GHCR-ben, címkék: `main`, `sha-1683ffe`.

| Image | Digest |
|---|---|
| `ghcr.io/bzkdnls/pixie-backend` | `sha256:c16ed528410d119b9ee4e9a8f5579899c24d24552a3b87c1eee0fbaf99a5fd67` |
| `ghcr.io/bzkdnls/pixie-frontend` | `sha256:8f9da0920546abc7a9abb74344c1c247457374c8bd3f8e359d105e1ee74c7dcf` |
| `ghcr.io/bzkdnls/pixie-clip` | `sha256:f66f0bc2e38dd532f92ca47f26790c05fca02cf27c12d751efcb53860723a6b4` |
| `ghcr.io/bzkdnls/pixie-migrate` | `sha256:214b2be8d23ab2f06e4e1776306b5c2fe5fee708569acc5340acae31aaed1ad4` |
| `ghcr.io/bzkdnls/pixie-db` | `sha256:fb140cb4f245e5d9f2fd9a209aba7f21f38aeb9bf1a6ef34fbb2fe7cc84ccb92` |

## Független ellenőrzés a CI-n kívül (2026-12-13, fejlesztői gép, cosign v3.1.6)

Az aláírást és az SBOM-attestációt nem csak a CI ellenőrizte: egy másik gépről, a CI
eszközeitől függetlenül is lefuttattuk ([supply-chain.md](../supply-chain.md#aláírás-és-ellenőrzés)):

```bash
COSIGN=ghcr.io/sigstore/cosign/cosign:v3.1.6@sha256:7d08ec40d6f6fd9ced81a498c367ee6d4dd90d73218f58a791f78661bdbef769
docker run --rm $COSIGN verify ghcr.io/bzkdnls/pixie-<szolgáltatás>@<digest> \
  --certificate-identity-regexp '^https://github.com/Bzkdnls/pixie/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
docker run --rm $COSIGN verify-attestation ghcr.io/bzkdnls/pixie-<szolgáltatás>@<digest> --type spdxjson \
  --certificate-identity-regexp '^https://github.com/Bzkdnls/pixie/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

| Image | `cosign verify` | `cosign verify-attestation --type spdxjson` | Csomagok az aláírt SBOM-ban |
|---|---|---|---|
| backend | ✅ | ✅ | 149 |
| frontend | ✅ | ✅ | 141 |
| clip | ✅ | ✅ | 43 |
| migrate | ✅ | ✅ | 122 |
| db | ✅ | ✅ | 156 |

A cosign kimenete: *„The cosign claims were validated; Existence of the claims in the
transparency log was verified offline; The code-signing certificate was verified using trusted
certificate authority certificates”*. Az attestáció tárgya pontosan a fenti digest
(`predicateType: https://spdx.dev/Document`).

**Negatív kontroll:** ugyanez az ellenőrzés egy másik repó identitásával
(`^https://github.com/someone-else/pixie/`) elbukik (*„expected SAN value to match regex …,
got https://github.com/Bzkdnls/pixie/…”*), vagyis az ellenőrzés ténylegesen a forrásrepót
köti meg, nem csak az aláírás meglétét.
