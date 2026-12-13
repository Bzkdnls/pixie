# Architektúra-döntések (ADR)

Rövid, [Michael Nygard-féle](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions)
döntési jegyzőkönyvek: kontextus → döntés → következmények → elvetett alternatívák.
A korábban meghozott döntéseket utólag, a kód és a kommentek alapján rögzítettük.

| # | Döntés | Állapot |
|---|---|---|
| [0001](0001-szolgaltatasokra-bontas.md) | Négy szolgáltatás: frontend, backend, CLIP, adatbázis | elfogadva |
| [0002](0002-pgvector-vektorkereses.md) | Vektorkeresés PostgreSQL + pgvectorral, külön vektor-adatbázis helyett | elfogadva |
| [0003](0003-clip-onnx-kvantalt.md) | CLIP ONNX Runtime-mal, kvantált modellel, distroless image-ben | elfogadva |
| [0004](0004-szerveroldali-rendereles-htmx.md) | Szerveroldali renderelés (Flask + htmx) SPA helyett | elfogadva |
| [0005](0005-hitelesites-jwt-rotalt-refresh.md) | Rövid életű JWT + rotált refresh token, belső token a szolgáltatások között | elfogadva |
| [0006](0006-docker-compose-es-secrets.md) | Helyi környezet: Docker Compose, Docker secrets, szegmentált hálózatok | elfogadva |
| [0007](0007-kepek-az-adatbazisban.md) | Képek az adatbázisban (BYTEA), objektumtár helyett | elfogadva, felülvizsgálandó |
| [0008](0008-megfigyelhetoseg-prometheus-grafana.md) | Megfigyelhetőség: Prometheus + Grafana, JSON-naplók a stdout-on | elfogadva |
| [0009](0009-uv-workspace-monorepo.md) | Monorepo uv workspace-szel, egy lock fájllal | elfogadva |
| [0010](0010-logikai-mentes-pg-dump.md) | Mentés: logikai pg_dump, automatizált helyreállítási gyakorlattal | elfogadva |
| [0011](0011-artifact-lanc-ghcr-trivy-cosign.md) | Artifactlánc: GHCR, Trivy-kapu a push előtt, SBOM, cosign keyless aláírás | elfogadva |
