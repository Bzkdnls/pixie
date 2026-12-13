# ADR-0005: Rövid életű JWT + rotált refresh token, belső token a szolgáltatások között

**Állapot:** elfogadva

## Kontextus
A backend állapotmentes API; a frontend a felhasználó nevében hívja. A tokeneknek nem
szabad a böngésző JavaScriptje számára elérhetőnek lenniük, és egy ellopott tokennek
korlátozott értéke legyen.

## Döntés
- Access token: HS256 JWT, 15 perc élettartam.
- Refresh token: véletlen érték, az adatbázisban csak a hash-e; minden használatkor
  rotálódik, egy már felhasznált token bemutatása a teljes tokenláncot visszavonja.
- A tokenek a frontend Fernet-titkosított munkamenet-sütijében vannak (HttpOnly).
- A frontend → backend hívásokhoz kötelező belső token (`X-Internal-Token`).
- Jelszavak: Argon2; rate limit a bejelentkezésre (felhasználónév + IP, 5/perc) az
  adatbázisban, így újraindítás után is érvényes.

## Következmények
- A lejárt access tokent a frontend automatikusan frissíti; ha nem sikerül, kijelentkeztet.
- A visszavonás azonnali (refresh token), illetve legfeljebb 15 perc (access token).
- A belső token rotálása mindkét szolgáltatás újraindítását igényli.

## Elvetett alternatívák
- **Hosszú életű JWT visszavonás nélkül:** ellopás esetén nem érvényteleníthető.
- **Szerveroldali munkamenet a backendben:** a backend állapottartóvá válna.
