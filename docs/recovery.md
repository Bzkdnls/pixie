# Mentés és helyreállítás

Döntés és elvetett alternatívák: [ADR-0010](adr/0010-logikai-mentes-pg-dump.md).

## Mit kell menteni

| Adat | Hol | Mentés |
|---|---|---|
| Felhasználók, posztok, képek (BYTEA), vektorok, kommentek, üzenetek, tokenek | `db` → `pgdata` kötet | **`make backup`** (pg_dump) |
| Titkok (DB-jelszavak, JWT-, Flask-, belső token, Grafana) | `secrets/` (gitből kizárva) | külön, biztonságos helyre (pl. jelszókezelő); nélkülük a mentés a szerepkör-jelszavak miatt nem állítható vissza, a munkamenetek és tokenek pedig érvénytelenné válnak |
| Prometheus-idősorok, Grafana-állapot | `promdata`, `grafanadata` | nem mentjük: a konfiguráció és a dashboard a repóban van, a metrikák elvesztése nem érinti a felhasználókat |
| Konfiguráció, séma, dashboard | Git | a repository maga |

## Mentés

```bash
make backup                       # → backups/pixie-<UTC időbélyeg>.dump + .sha256
BACKUP_DIR=/mnt/backup make backup
```

A `scripts/backup.sh` lépései:

1. `pg_dump --format=custom --compress=6` a futó adatbázisról. A pg_dump egyetlen
   tranzakcióban olvas, ezért a mentés konzisztens pillanatkép, a stackot nem kell leállítani.
2. A mentés olvashatóságának ellenőrzése (`pg_restore --list`); csak ezután kapja meg a
   végleges nevét (`.partial` → `.dump`), így egy félbeszakadt mentés nem téveszthető össze egy jóval.
3. sha256 ellenőrzőösszeg a mentés mellé.

**Ütemezés (javaslat):** óránként cron / systemd timer a hoston, a mentések másolata egy
másik gépre vagy objektumtárba, 7 napi + 4 heti megőrzés. Ezzel **RPO ≤ 1 óra**.

```cron
0 * * * * cd /srv/pixie && make backup >> /var/log/pixie-backup.log 2>&1
```

## Visszaállítás

```bash
make restore FILE=backups/pixie-20261213T201500Z.dump
```

A `scripts/restore.sh` lépései:

1. Az sha256 ellenőrzése (sérült mentéssel nem indul el).
2. Az adatbázis indítása, ha nem fut (elveszett kötet esetén az init szkript újra létrehozza
   a szerepköröket a `secrets/` jelszavaival).
3. Az írók (`backend`, `frontend`) leállítása, hogy visszaállítás közben ne érkezzen írás.
4. `pg_restore --clean --if-exists --single-transaction --exit-on-error`: a teljes
   visszaállítás egy tranzakció, hiba esetén az adatbázis változatlan marad.
5. A teljes stack indítása (`docker compose up --wait`, a healthcheckek megvárásával);
   a migráció a visszaállított `alembic_version` miatt nem változtat semmit.

## Kipróbált helyreállítási gyakorlat

```bash
make recovery-drill
```

A `scripts/recovery_drill.sh` egy **külön compose projektben** (`pixie-drill`, saját kötetek,
saját portok) végigjátssza a katasztrófát, így a fejlesztői adatokhoz nem nyúl, és a CI
minden futásnál végrehajtja:

1. Gyakorlati stack indítása.
2. Adatok betöltése a valódi API-n keresztül: 3 felhasználó, követések, 4 képes poszt, like,
   mentés, komment, üzenet; a CLIP-beágyazások megvárása.
3. Az adatbázis **ujjlenyomata**: sorok száma táblánként, a képek tartalmának és a
   vektoroknak a hash-e, a sémaverzió.
4. Mentés (`scripts/backup.sh`).
5. **Katasztrófa:** `docker compose down -v`, az adatbázis kötete törlődik (ellenőrizve).
6. Helyreállítás: üres stack indítása, majd `scripts/restore.sh`; az idő mérése.
7. Ellenőrzés: az ujjlenyomat bájtra egyezik, és funkcionálisan is működik: a korábbi
   jelszóval be lehet lépni, a hírfolyamban ott a 4 poszt a like-kal és a kommenttel, a kép
   letölthető, az AI-keresés a visszaállított vektorokkal (újraszámolás nélkül) a piros képet
   adja első találatnak, az üzenet megvan.

### Jegyzőkönyv (2026-12-13)

Teljes kimenet: [evidence/recovery-drill.txt](evidence/recovery-drill.txt). A CI `stack` jobja
minden futásnál megismétli, az eredmény a futás összesítőjében látszik.

| Lépés | Eredmény |
|---|---|
| Betöltött adatok | 3 felhasználó, 2 követés, 4 poszt / 4 kép (mind beágyazva), 1 like, 1 mentés, 1 komment, 1 üzenet, 1 hashtag |
| Mentés | `pixie-20261213T203127Z.dump`, 50 KB, sha256 rendben, futó stackről |
| Katasztrófa | `docker compose down -v`: a `pixie-drill_pgdata` kötet törölve, az új adatbázis üres (0 felhasználó) |
| Visszaállítás | sikeres, egy tranzakcióban; a stack egészséges |
| Ujjlenyomat | **mind a 13 érték egyezik**: táblánkénti sorszámok, a képtartalmak md5-je (`e0bad26c…`), a vektorok md5-je (`2aee48c5…`), sémaverzió `0001` |
| Funkcionális ellenőrzés | belépés a korábbi jelszóval: ok; hírfolyam: 4 poszt; a kép letölthető és piros (220, 30, 30); AI-keresés „a red square”: első találat a piros poszt, **újraszámolás nélkül**; üzenet: 1 |
| **Helyreállítási idő** | **69 s**: az üres stack indításától a visszaállított, egészséges stackig |

### RTO és RPO

| Mutató | Érték | Megjegyzés |
|---|---|---|
| **RTO** (helyreállítási idő) | ~70 s mérve | a mentés mérete itt kicsi; az idő nagy részét a stack kétszeri indítása és a healthcheckek adják (a CLIP-modell betöltése). Nagyobb adatbázisnál a `pg_restore` ideje az adatmennyiséggel arányosan nő, ezért a gyakorlatot a valós mérethez közeli adaton is érdemes időnként lefuttatni. |
| **RPO** (max. adatvesztés) | a mentési időköz, óránkénti mentésnél ≤ 1 óra | a gyakorlatban 0, mert a mentés közvetlenül a katasztrófa előtt készült. Percre pontos RPO-hoz WAL-archiválás kell ([ADR-0010](adr/0010-logikai-mentes-pg-dump.md)). |

### A gyakorlat közben talált és javított hiba

Az első futáskor az ujjlenyomat-lekérdezés típushiba miatt (`bigint` és `text` egy
`UNION`-ban) nem adott eredményt, a szkript mégis „egyezik”-et írt, mert két üres kimenetet
hasonlított össze. Javítás: `psql -v ON_ERROR_STOP=1`, szöveges típusok, és a szkript
megköveteli, hogy mind a 13 érték meglegyen. Tanulság: az ellenőrzésnek magának is
ellenőrzöttnek kell lennie, különben a hiba sikernek látszik.

## Egyéb helyreállítási útvonalak

| Hiba | Helyreállítás | Bizonyíték |
|---|---|---|
| Egy szolgáltatás leáll / összeomlik | `restart: unless-stopped`, healthcheck; a frontend 503-as popupot ad, amíg a backend nem válaszol | [observability.md – kiesési kísérlet](observability.md#kiesési-kísérlet) |
| A CLIP nem elérhető | a worker exponenciális visszalépéssel (≤ 60 s) újrapróbál, és automatikusan pótolja a kimaradt beágyazásokat | `test_worker_retries_when_clip_down`, kiesési kísérlet |
| Sérült mentésfájl | a `restore.sh` az sha256 eltérésénél el sem indul; a `pg_restore --single-transaction` hiba esetén nem módosít | `scripts/restore.sh` |
| Hibás migráció | a migráció a backend előtt fut (`service_completed_successfully`), hiba esetén a backend el sem indul; visszaállítás az előző mentésből | `docker-compose.yml` |
