# ADR-0001: Négy szolgáltatás: frontend, backend, CLIP, adatbázis

**Állapot:** elfogadva

## Kontextus
Az alkalmazásnak van egy webes felülete, egy üzleti logikát és adatkezelést végző része,
valamint egy gépi tanulási modellt futtató része. A modell erőforrásigénye (memória, CPU,
image-méret) nagyságrendekkel nagyobb, mint a többi komponensé, és a kiesése nem
akadályozhatja az alapfunkciókat.

## Döntés
- `frontend` (Flask): csak megjelenítés és munkamenet; adatbázishoz nem fér hozzá.
- `backend` (FastAPI): REST API, az egyetlen komponens, amely az adatbázist írja.
- `clip`: külön szolgáltatás, saját memóriakorláttal (`mem_limit: 1g`).
- `db`: PostgreSQL; a sémát egy külön, egyszer lefutó `migrate` konténer kezeli.

## Következmények
- A CLIP kiesése csak az AI-keresést érinti (lásd [architecture.md](../architecture.md#hibamódok)).
- A frontend kompromittálódása sem ad közvetlen adatbázis-hozzáférést (hálózati szegmentáció).
- Több mozgó rész: belső hitelesítés (belső token), külön image-ek, több healthcheck.
- Egy személy számára még kezelhető méret: négy, egyértelmű felelősségű szolgáltatás.

## Elvetett alternatívák
- **Monolit (a modell a backend folyamatában):** a backend image ~300 MB-tal nagyobb lenne,
  egy modellhiba vagy memóriacsúcs a teljes API-t vinné magával.
- **Finomabb mikroszolgáltatás-bontás (auth, posts, messages külön):** egy személyes
  projekt léptékében csak üzemeltetési terhet adna, valódi független skálázási igény nélkül.
