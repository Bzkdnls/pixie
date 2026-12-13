# ADR-0010: Mentés: logikai pg_dump, automatizált helyreállítási gyakorlattal

**Állapot:** elfogadva

## Kontextus
Minden tartós adat (a képek és a vektorok is) egyetlen PostgreSQL-adatbázisban van
([ADR-0002](0002-pgvector-vektorkereses.md), [ADR-0007](0007-kepek-az-adatbazisban.md)).
A kötet elvesztése teljes adatvesztést jelentene.

## Döntés
- `scripts/backup.sh`: `pg_dump --format=custom`, futó rendszeren (konzisztens pillanatkép),
  a mentés olvashatóságának ellenőrzése (`pg_restore --list`) és sha256.
- `scripts/restore.sh`: hash-ellenőrzés, az írók leállítása, `pg_restore --clean
  --single-transaction` (hiba esetén semmi nem változik), újraindítás.
- `scripts/recovery_drill.sh` (`make recovery-drill`): a teljes katasztrófa-forgatókönyv
  külön compose projektben, ujjlenyomat-összevetéssel és funkcionális ellenőrzéssel; a CI
  minden futásnál végrehajtja.

## Következmények
- RPO = a mentések közötti idő (pl. óránkénti mentésnél legfeljebb 1 óra adatvesztés).
- RTO: a gyakorlatban mért érték, lásd [recovery.md](../recovery.md).
- A szerepkörök (és jelszavaik) nincsenek a mentésben; azokat az init szkript a
  `secrets/`-ből hozza létre, ezért a visszaállításhoz a titkok is kellenek.

## Elvetett alternatívák
- **Folyamatos WAL-archiválás + PITR (pl. pgBackRest, WAL-G):** percre pontos RPO, de
  külső tároló és bonyolultabb üzemeltetés; a felhasználói adatok mennyisége és
  kritikussága ezt jelenleg nem indokolja. Éles környezetben ez a következő lépés.
- **Kötet-pillanatkép (fájlrendszer szinten):** futó adatbázisnál nem konzisztens.
