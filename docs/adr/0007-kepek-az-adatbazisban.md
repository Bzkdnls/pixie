# ADR-0007: Képek az adatbázisban (BYTEA), objektumtár helyett

**Állapot:** elfogadva, a méret növekedésével felülvizsgálandó

## Kontextus
A képeket (újrakódolt teljes méret + bélyegkép) tárolni és a jogosultság-ellenőrzés után
kiszolgálni kell. Egy objektumtár (pl. MinIO) újabb állapottartó szolgáltatás lenne.

## Döntés
A képek a `post_images.data` és `thumb` BYTEA oszlopokban vannak (`STORAGE EXTERNAL`, mert
a már tömörített képeket a TOAST nem tudja tovább tömöríteni). A backend ETag-gel szolgálja
ki őket, a frontend továbbítja.

## Következmények
- Egy tranzakcióban jön létre a poszt, a kép és a hashtagek; nincs "árva" fájl.
- Egyetlen mentés (pg_dump) minden adatot tartalmaz, a visszaállítás konzisztens.
- A DB mérete és a mentés ideje a képekkel arányosan nő; a képek kiszolgálása is a DB-t terheli.
- Átállási pont: néhány tíz GB fölött objektumtár + CDN, a DB-ben csak hivatkozás.

## Elvetett alternatívák
- **MinIO / S3:** jobban skálázódik, de két adattár konzisztens mentését és törlését kellene megoldani.
- **Helyi fájlrendszer-kötet:** a csak olvasható konténer-fájlrendszer és a mentés konzisztenciája miatt nem.
