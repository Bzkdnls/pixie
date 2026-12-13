# ADR-0008: Megfigyelhetőség: Prometheus + Grafana, JSON-naplók a stdout-on

**Állapot:** elfogadva

## Kontextus
Mérni kell a felhasználó által érzékelt elérhetőséget és késleltetést, az AI-keresés
állapotát, és egy hiba esetén a naplókból vissza kell tudni követni egy kérés útját.

## Döntés
- **Metrikák:** `prometheus-client` a backendben és a frontendben, külön porton (`:9100`),
  egy külön belső hálózaton (`metrics_net`); a backend API-portja továbbra is belső
  tokent kér. A `route` címke az útvonal-sablon (korlátos kardinalitás). A frontend a
  gunicorn több workere miatt többfolyamatos módban gyűjt.
- **SLI/SLO:** recording rule-ok és többablakos burn-rate riasztások a Prometheusban,
  promtool-unit-tesztekkel; provisionált Grafana-dashboard (kódban, verziókezelve).
- **Naplók:** minden szolgáltatás JSON-sorokat ír a stdout-ra (`ts`, `level`, `service`,
  `msg`, `request_id`, `http`); a `X-Request-ID` a frontendtől a backendig továbbmegy.
  Lekérdezés: `docker compose logs <szolgáltatás> | jq`.

## Következmények
- A riasztások a Prometheus és a Grafana felületén látszanak; értesítést (e-mail, Slack)
  nem küldünk, mert egy fejlesztői gépen nincs kit értesíteni. Éles környezetben
  Alertmanager kell a szabályok módosítása nélkül.
- Naplóaggregátor (Loki, ELK) nincs: egy hoston a `docker compose logs` + `jq` elég, és
  a JSON-formátum miatt a későbbi bekötés (pl. Grafana Alloy → Loki) kódmódosítás nélküli.
- Elosztott nyomkövetés (OpenTelemetry) helyett csak kérésazonosító: két szolgáltatás
  közötti egyetlen hívásnál ez a korreláció elegendő.

## Elvetett alternatívák
- **OpenTelemetry Collector + Tempo + Loki:** teljesebb, de 3 további szolgáltatás egy
  személyes projekt egy hostos környezetében.
- **Metrikák az API-porton:** a belső token miatt a Prometheusnak is ismernie kellene a
  tokent, vagy a végpontot ki kellene venni az ellenőrzés alól.
