# ADR-0004: Szerveroldali renderelés (Flask + htmx) SPA helyett

**Állapot:** elfogadva

## Kontextus
A felületnek interaktívnak kell lennie (like, komment, végtelen görgetés, üzenetek), de egy
személy fejleszti, és a hangsúly a rendszer üzemeltethetőségén van.

## Döntés
Flask + Jinja sablonok, a részleges frissítésekhez htmx (a vendorolt fájl a repóban van).
A frontend nem fér hozzá az adatbázishoz: minden adatot a backend REST API-jától kér.

## Következmények
- Nincs JavaScript build lánc (npm, bundler), a frontend egy Python image.
- Szigorú CSP valósítható meg (`script-src 'self' 'nonce-…'`, inline stílus nélkül).
- A felhasználó által érzékelt kiszolgálási idő a frontend szerverén mérhető, ezért az
  elérhetőségi és késleltetési SLO-k a frontend metrikáira épülnek ([observability.md](../observability.md)).

## Elvetett alternatívák
- **React/Vue SPA:** külön build, kliensoldali állapotkezelés, tokenek a böngészőben.
