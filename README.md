# Verse Database

A kiadások önálló SQLite-fájlokban tölthetők le. A `catalog.json` tartalmazza a fájlok elérési útját, méretét és SHA-256 ellenőrzőösszegét.

Minden fájlban a `translation_sources` tárolja a forrás URL-jét, a forrásfájl nevét és ellenőrzőösszegét. A `translation_provenance` táblában olvasható a származás és a helyi változtatások leírása. A licencmezők az adott állományhoz dokumentált nyílt licencet jelölik. Üres mező esetén a forrás felhasználási feltételei irányadók.

## Párhuzamos Bibliakorpusz

A szöveg a Nyelvtudományi Kutatóközpont Párhuzamos Bibliakorpuszából származik. A kért hivatkozás Simon Eszter és Kalivoda Ágnes, *A Párhuzamos Bibliakorpusz és Bibliaolvasó fejlesztése*, Általános Nyelvészeti Tanulmányok 32 (2020). A felhasznált forrás az alábbi rögzített kiadás. [Forrásrepó](https://github.com/nytud/parallelbible/tree/d2395bf1c286cc982e512b5bf21ed596ee66cc9d)

A korpusz és az abból készített SQLite-adatfájlok licence [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.hu). Az import a könyvkódokat az adatbázis sémájához igazítja. A történeti szövegek olvasónézetében feloldja a korpusz sortörés- és tokenjelöléseit. Az eredeti forrássorokat a `corpus_source_rows` tábla tárolja, az esetleges helyi versszám-korrekciókkal együtt. A versszámmal nem rendelkező előszavak, fejezetösszefoglalók és egyéb kísérőszövegek ebben a táblában érhetők el. A TSV eredeti tartalma a `raw_line` mezők `line_number` szerinti összefűzésével állítható vissza.

A Vizsolyi Biblia két állománya az 1590-es Újszövetség betűhű és normalizált szövegét tartalmazza. A `H_Karoli_snc` és a `H_Karoli_HG` azonosítók a korpusz 1908-as Károli-szövegére mutatnak, a korpusz versszámozásával. A Csolák Béla-féle „Lélek–Szellem” modul és a KSZE-revízió önálló kiadásként szerepelnek.

### Az import megismétlése

A Párhuzamos Bibliakorpusz repójából a fenti commit tiszta checkoutját használd. A szkript az eredményt egy üres kimeneti könyvtárba írja.

```sh
python3 import_parallel_bible.py /útvonal/parallelbible /útvonal/kimenet
```
