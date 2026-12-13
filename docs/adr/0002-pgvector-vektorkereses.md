# ADR-0002: Vektorkeresés PostgreSQL + pgvectorral

**Állapot:** elfogadva

## Kontextus
Az AI-kereséshez 512 dimenziós vektorok közötti koszinusz-hasonlóság kell. A vektorok a
posztokhoz és a képekhez tartoznak, és ugyanazokkal a jogosultsági és törlési szabályokkal
kell kezelni őket, mint a többi adatot.

## Döntés
A vektorok a `post_images.embedding` (`vector(512)`) oszlopban vannak, HNSW indexszel
(`vector_cosine_ops`). Az adatbázis image-e a `pgvector/pgvector:0.8.1-pg17` alapra épül.

## Következmények
- Egyetlen adattár: a poszt törlése a vektort is törli (`ON DELETE CASCADE`), a mentés
  (pg_dump) a vektorokat is tartalmazza, a visszaállítás után nincs újraszámolás
  ([recovery.md](../recovery.md)).
- A keresés SQL-ből szűrhető és lapozható a többi adattal együtt.
- Nagyon nagy (több tízmillió vektoros) állománynál egy dedikált vektor-adatbázis
  gyorsabb lehet; ez a projekt léptékében nem várható.

## Elvetett alternatívák
- **Qdrant / Milvus / Weaviate:** +1 állapottartó szolgáltatás, külön mentés, és a két
  adattár közötti konzisztenciát (pl. törlésnél) kézzel kellene biztosítani.
- **Teljes átvizsgálás (index nélkül) a backendben:** egyszerű, de lineárisan lassul.
