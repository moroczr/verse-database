"""Build the licensed Parallel Bible Corpus imports and update edition provenance."""
import argparse
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess

from generate_catalog import describe


SOURCE_URL = "https://github.com/nytud/parallelbible"
SOURCE_COMMIT = "d2395bf1c286cc982e512b5bf21ed596ee66cc9d"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
ATTRIBUTION = (
    "Nyelvtudományi Kutatóközpont, Párhuzamos Bibliakorpusz. "
    "Hivatkozás: Simon Eszter és Kalivoda Ágnes, A Párhuzamos Bibliakorpusz és Bibliaolvasó "
    "fejlesztése, Általános Nyelvészeti Tanulmányok 32 (2020)."
)

PROVENANCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS translation_provenance (
    translation TEXT PRIMARY KEY NOT NULL REFERENCES translations(id),
    source_description TEXT NOT NULL,
    changes_description TEXT NOT NULL,
    license TEXT,
    license_url TEXT
)
"""

SOURCE_ROWS_SCHEMA = """
CREATE TABLE corpus_source_rows (
    line_number INTEGER PRIMARY KEY,
    raw_line TEXT NOT NULL,
    translation TEXT NOT NULL REFERENCES translations(id),
    book TEXT,
    chapter INTEGER,
    verse INTEGER,
    FOREIGN KEY (translation, book, chapter, verse)
        REFERENCES verses(translation, book, chapter, verse)
)
"""


@dataclass(frozen=True)
class Edition:
    file: str
    id: str
    name: str
    collection: str
    history: str
    language: str = "hu"


def historical_pair(file, edition_id, name, collection, history):
    return [
        Edition(f"{file}_{suffix}.tsv", f"{edition_id}_{suffix}", f"{name} ({label})", collection, history)
        for suffix, label in (("b", "betűhű"), ("n", "normalizált"))
    ]


EDITIONS = [
    Edition("Aranyos_m.tsv", "H_Aranyas", "Aranyos Biblia (1685)", "Complete Bible",
            "Misztótfalusi Kis Miklós kiadása, az Arcanum Biblia Téka normalizált szövege."),
    Edition("KaroliRevid_m.tsv", "H_Karoli_snc", "Károli Biblia (1908, Párhuzamos Bibliakorpusz)",
            "Complete Bible", "Az 1908-as revízió, a korpusz forrása a Szentírás.hu."),
    Edition("KaroliRevid_m.tsv", "H_Karoli_HG", "Károli Biblia (1908, korábbi HG-azonosító)",
            "Complete Bible", "Az 1908-as revízió, a korpusz forrása a Szentírás.hu."),
    *historical_pair("Karoli", "H_Karoli_1590", "Vizsolyi Biblia – Újszövetség (1590)", "New Testament",
                     "Károli Gáspár Vizsolyi Bibliájának újszövetségi átírása az Ómagyar Korpuszból."),
    *historical_pair("Kaldi", "H_Kaldi_1626", "Káldi György Bibliája (1626)", "New Testament and appendices",
                     "Az Ómagyar Korpusz átírása. Az Újszövetség mellett Manassé imáját és Ezsdrás "
                     "harmadik és negyedik könyvét tartalmazza."),
    *historical_pair("AporK", "H_Apor", "Apor-kódex (15. század)", "Selections",
                     "Zsoltárok és más bibliai részletek az Ómagyar Korpuszból."),
    *historical_pair("BecsiK", "H_Becsi", "Bécsi kódex (15. század)", "Old Testament selections",
                     "Ószövetségi könyvek az Ómagyar Korpuszból."),
    *historical_pair("Heltai", "H_Heltai_1565", "Heltai Gáspár Újtestamentuma (1565)", "New Testament",
                     "Heltai Gáspár Újtestamentuma az Ómagyar Korpuszból."),
    *historical_pair("JordK", "H_Jordanszky", "Jordánszky-kódex (1516–1519)", "New Testament selections",
                     "A korpuszban elérhető újszövetségi részletek az Ómagyar Korpuszból."),
    *historical_pair("MunchK", "H_Muncheni", "Müncheni kódex (1466)", "Gospels",
                     "A négy evangélium az Ómagyar Korpuszból."),
    *historical_pair("Pesti", "H_Pesti_1536", "Pesti Gábor Újtestamentuma (1536)", "Gospels",
                     "A négy evangélium az Ómagyar Korpuszból."),
    *historical_pair("Sylvester", "H_Sylvester_1541", "Sylvester János Újtestamentuma (1541)",
                     "New Testament", "Sylvester János Újtestamentuma az Ómagyar Korpuszból."),
    Edition("KJV_m.tsv", "E_KJV_1769", "King James Version (1769)", "Complete Bible",
            "Az angol King James Version 1769-es szövege, a korpusz forrása az Unbound Bible. "
            "Az apokrif könyveket is tartalmazza.", "en"),
    Edition("AgricolaO_m.tsv", "F_Agricola_OT", "Mikael Agricola – Vanhan testamentin osia",
            "Selections", "Agricola ószövetségi részletei, továbbá a forrásban található négy "
            "újszövetségi könyvből vett idézet. A korpusz forrása a Corpus of Old Literary Finnish.", "fi"),
    Edition("AgricolaUj_m.tsv", "F_Agricola_NT", "Mikael Agricola – Se Wsi Testamenti", "New Testament",
            "A korpusz forrása a Corpus of Old Literary Finnish.", "fi"),
    Edition("Ofinn_m.tsv", "F_Pyha_Raamattu_1642", "Coco Pyhä Raamattu (1642) – osia", "Selections",
            "A finn Biblia 1642-es kiadásának a TSV-ben közölt részei. A korpusz forrása a Corpus "
            "of Old Literary Finnish. A TSV például az evangéliumok és az Apostolok cselekedetei "
            "szövegét nem tartalmazza.", "fi"),
]

BOOK_CODES = dict(zip(
    ("Ter Kiv Lev Szam MTorv Jozs Bir Rut 1Sam 2Sam 1Kir 2Kir 1Kron 2Kron Ezdr Neh Eszt Job "
     "Zsolt Peld Pred En Iz Jer Siralm Ez Dan Oz Jo Am Abd Jon Mik Nah Hab Szof Agg Zak Mal "
     "Mt Mk Lk Jn ApCsel Rom 1Kor 2Kor Gal Ef Fil Kol 1Tesz 2Tesz 1Tim 2Tim Tit Filem Zsid "
     "Jak 1Pt 2Pt 1Jn 2Jn 3Jn Jud Jel Tob Judit Bolcs Sir Bar 1Makk 2Makk 3Ezdr 4Ezdr Man").split(),
    ("GEN EXO LEV NUM DEU JOS JDG RUT 1SA 2SA 1KI 2KI 1CH 2CH EZR NEH EST JOB "
     "PSA PRO ECC SOL ISA JER LAM EZE DAN HOS JOE AMO OBA JON MIC NAH HAB ZEP HAG ZEC MAL "
     "MAT MAR LUK JOH ACT ROM 1CO 2CO GAL EPH PHI COL 1TH 2TH 1TI 2TI TIT PHM HEB "
     "JAM 1PE 2PE 1JO 2JO 3JO JUD REV TOB JDT WIS SIR BAR 1MA 2MA 1ES 2ES MAN").split(),
    strict=True,
))

BOOK_CODES["Kor"] = "1CO"  # Sylvester 1 Corinthians 10 omits the letter number.

EXTRA_BOOK_NAMES = {
    "TOB": ("Tóbiás", "Tobit"),
    "JDT": ("Judit", "Judith"),
    "WIS": ("Bölcsesség könyve", "Wisdom of Solomon"),
    "SIR": ("Sirák fia könyve", "Sirach"),
    "BAR": ("Báruk", "Baruch"),
    "1MA": ("Makkabeusok 1. könyve", "1 Maccabees"),
    "2MA": ("Makkabeusok 2. könyve", "2 Maccabees"),
    "1ES": ("Ezsdrás 3. könyve", "1 Esdras"),
    "2ES": ("Ezsdrás 4. könyve", "2 Esdras"),
    "MAN": ("Manassé imája", "Prayer of Manasseh"),
    "ESG": ("Eszter könyve kiegészítésekkel", "Esther with Additions"),
}

# Verified against the surrounding chapters and the previous Aranyos edition.
ARANYOS_CHAPTERS = (("Jozs", "8", 6033, 6059, 9), ("Zak", "6", 23016, 23029, 7))
REPLACED_IDS = {"H_Aranyas", "H_Karoli_HG", "H_Karoli_snc"}


def open_readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def import_template(repository):
    with closing(open_readonly(repository / "hu/H_Karoli_snc.sqlite3")) as db:
        schema = [row[0] for row in db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' "
            "AND name IN ('translations', 'books', 'book_aliases', 'verses', 'translation_sources')"
        )]
        books = {
            book: (hu, abbreviation, en)
            for book, hu, abbreviation, en in db.execute(
                "SELECT b.id, b.name, a.hungarian_abbreviation, a.source_book_name "
                "FROM books b JOIN book_aliases a ON a.translation = b.translation AND a.book = b.id"
            )
        }
    books.update({code: (hu, "", en) for code, (hu, en) in EXTRA_BOOK_NAMES.items()})
    return schema, books


def verse_text(text, tokenized):
    if tokenized:
        text = text.replace("-@@", "").replace("@@", "").replace("==", " ")
        text = " ".join(text.split())
        text = re.sub(r" +([,.;:!?%)\]])|([(\[]) +", r"\1\2", text)
    return re.sub(r" *§§ *", "\n", text).strip()


def corpus_rows(path, edition):
    verses = defaultdict(list)
    source_rows = []
    chapters = {}
    seen_books = {}
    missing = defaultdict(int)
    tokenized = edition.file.endswith(("_b.tsv", "_n.tsv"))

    for line_number, raw in enumerate(path.read_bytes().splitlines(keepends=True), 1):
        raw_line = raw.decode("utf-8")
        columns = raw_line.removeprefix("\ufeff").rstrip("\r\n").split("\t", 3)
        locus = (None, None, None)
        if len(columns) == 4:
            short, chapter_label, verse_label, original = columns
            number = re.fullmatch(r"([0-9]+)([a-z]?)", verse_label)
            if chapter_label.isdecimal() and number:
                if short not in BOOK_CODES:
                    raise ValueError(f"{path.name}:{line_number}: unknown book {short!r}")
                book = BOOK_CODES[short]
                chapter = int(chapter_label)
                verse = int(number[1])
                text = verse_text(original, tokenized)
                if chapter > 0 and verse > 0 and text:
                    if edition.file == "Aranyos_m.tsv":
                        for name, old, start, end, correction in ARANYOS_CHAPTERS:
                            if start <= line_number <= end:
                                if (short, chapter_label) != (name, old):
                                    raise ValueError(f"{path.name}:{line_number}: unexpected chapter label")
                                chapter = correction
                    if edition.file == "KJV_m.tsv" and 31753 <= line_number <= 32022:
                        if book != "EST":
                            raise ValueError(f"{path.name}:{line_number}: expected Esther")
                        book = "ESG"
                    locus = (book, chapter, verse)
                    seen_books.setdefault(book, short)
                    chapters[book] = max(chapters.get(book, 0), chapter)
                    verses[locus].append(f"{verse_label} {text}" if number[2] else text)
                elif not text:
                    missing["empty"] += 1

        if locus[0] is None:
            missing["unmapped"] += 1
        source_rows.append((line_number, raw_line, edition.id, *locus))

    return verses, seen_books, chapters, source_rows, missing


def replacement_note(edition_id):
    return {
        "H_Aranyas": "Az előző Aranyos-modul helyére került. A TSV-ben ismételt Józsué 8 második "
                    "blokkja Józsué 9-ként, a Zakariás 6 második blokkja Zakariás 7-ként szerepel, "
                    "a meglévő Aranyos-adatbázissal ellenőrizve. ",
        "H_Karoli_HG": "A Harmai Gábor-modul korábbi azonosítója. A megjelenített szöveget és a "
                       "versszámozást a korpusz 1908-as TSV-je váltotta fel. ",
        "H_Karoli_snc": "A korábbi angol versszámozáshoz igazított Károli-modult váltotta fel, "
                        "a TSV saját számozásával. A 45d9ef8 commit helyi szövegjavításait "
                        "nem vittük át az új szövegre. ",
        "E_KJV_1769": "A TSV második Eszter-blokkja külön könyvként szerepel (ESG). ",
        "H_Sylvester_1541_b": "A TSV Kor 10 jelölésű fejezete 1Kor 10-ként szerepel. ",
        "H_Sylvester_1541_n": "A TSV Kor 10 jelölésű fejezete 1Kor 10-ként szerepel. ",
    }.get(edition_id, "")


def build_edition(source, output, edition, schema, names):
    path = source / edition.file
    target = output / edition.language / f"{edition.id}.sqlite3"
    target.parent.mkdir(exist_ok=True)
    verses, labels, chapters, source_rows, missing = corpus_rows(path, edition)
    duplicates = sum(len(parts) - 1 for parts in verses.values())
    if not verses:
        raise ValueError(f"No verses in {path}")
    if edition.file == "Aranyos_m.tsv" and duplicates:
        raise ValueError(f"{path.name}: unresolved duplicate verse references")

    source_link = f"{SOURCE_URL}/blob/{SOURCE_COMMIT}/{edition.file}"
    origin = f"{edition.history}\n{ATTRIBUTION}\nForrásfájl: {source_link}"
    changes = (
        replacement_note(edition.id)
        + "TSV-import SQLite-ba, a könyvkódok megfeleltetésével. "
          "A teljes eredeti TSV a corpus_source_rows táblában, forrássorrendben visszaállítható. "
    )
    if edition.file.endswith(("_b.tsv", "_n.tsv")):
        changes += (
            "Az olvasónézetben a sortörés- és tokenjelölések feloldása, írásjelközök rendezése. "
            "A §§ jellel elválasztott változatok külön sorban jelennek meg. "
        )
    if duplicates:
        changes += f"A közös versszámú részversek szövege soronként került egy versrekordba ({duplicates} további sor). "
    if missing["unmapped"]:
        changes += (
            f"{missing['unmapped']} kísérő, üres vagy versszám nélküli forrássor "
            f"(ebből {missing['empty']} üres versszöveg) csak a forrástáblában szerepel. "
        )

    with closing(sqlite3.connect(target)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        for statement in schema:
            db.execute(statement)
        db.execute(PROVENANCE_SCHEMA)
        db.execute(SOURCE_ROWS_SCHEMA)
        db.execute("INSERT INTO translations VALUES (?, ?)", (edition.id, edition.name))
        for position, (book, short) in enumerate(labels.items()):
            hu, abbreviation, en = names[book]
            name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", en) if edition.language == "en" else hu
            db.execute("INSERT INTO books VALUES (?, ?, ?, ?, ?)",
                       (edition.id, book, name, chapters[book], position))
            db.execute("INSERT INTO book_aliases VALUES (?, ?, ?, ?)",
                       (edition.id, book, en if edition.id in REPLACED_IDS else short, abbreviation or short))

        db.executemany("INSERT INTO verses VALUES (?, ?, ?, ?, ?)", (
            (edition.id, book, chapter, verse, "\n".join(parts))
            for (book, chapter, verse), parts in verses.items()
        ))
        db.executemany("INSERT INTO corpus_source_rows VALUES (?, ?, ?, ?, ?, ?)", source_rows)
        db.execute("INSERT INTO translation_sources VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
            edition.id, edition.collection, SOURCE_URL, SOURCE_COMMIT, edition.file,
            hashlib.sha256(path.read_bytes()).hexdigest(), "README.md; LICENSE", origin,
        ))
        db.execute("INSERT INTO translation_provenance VALUES (?, ?, ?, ?, ?)",
                   (edition.id, origin, changes.strip(), "CC BY-SA 4.0", LICENSE_URL))
    return target


def describe_legacy(path, output):
    target = output / path.parent.name / path.name
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(path, target)
    edition_id = path.stem
    with closing(sqlite3.connect(target)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute(PROVENANCE_SCHEMA)
        name, url, revision, filename, digest = db.execute(
            "SELECT t.name, s.repository_url, s.source_commit, s.source_file, s.source_sha256 "
            "FROM translations t JOIN translation_sources s ON s.translation = t.id WHERE t.id = ?",
            (edition_id,),
        ).fetchone()
        origin = f"{name}. Korábbi digitális forrás: {url}\nÁllomány: {filename}\nSHA-256: {digest}"
        if revision:
            origin += f"\nForráscommit: {revision}"
        changes = (
            "A repó eredeti importja a forrást a könyv-, fejezet- és verssémába rendezte. "
            "A mostani frissítés az adatbázis leírását adta hozzá."
        )
        if edition_id == "H_Karoli_Sz_P":
            origin += "\nCsolák Béla önálló, a lélek és a szellem szóhasználatát megkülönböztető modulja."
        if edition_id == "H_rev_Karoli_KSZE":
            origin += (
                "\nBaranyi László Zsolt theWord-modulja a Krisztus Szeretete Egyház engedélyével, "
                "angol versszámozáshoz igazítva. Nyilvános, további terjesztést engedő licenc "
                "a modul forrásleírásában nincs feltüntetve."
            )
            changes = (
                "Korábbi helyi javítások: 482da65 (Zak 13,8) és 48a28f0 (szöveg- és "
                "versbeosztási javítások). A 45d9ef8 állapotban az első repóverzióhoz képest 703 versszöveg "
                "módosult és két versrekord került be (3Jn 1,15 és Jel 12,18). "
                "A mostani frissítés az adatbázis leírását adta hozzá."
            )
        db.execute(
            """
            INSERT INTO translation_provenance VALUES (?, ?, ?, NULL, NULL)
            ON CONFLICT(translation) DO UPDATE SET
                source_description = excluded.source_description,
                changes_description = excluded.changes_description
            WHERE translation_provenance.source_description IS NOT excluded.source_description
               OR translation_provenance.changes_description IS NOT excluded.changes_description
            """,
            (edition_id, origin, changes),
        )
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path, help="Checkout of the Parallel Bible Corpus")
    parser.add_argument("output", type=Path, help="Empty directory for the assembled databases and catalog")
    parser.add_argument("--repository", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    source = args.corpus.resolve()
    repository = args.repository.resolve()
    output = args.output.resolve()
    revision = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if revision != SOURCE_COMMIT or subprocess.check_output(
        ["git", "-C", str(source), "status", "--porcelain"], text=True
    ):
        parser.error(f"The source checkout must be clean at {SOURCE_COMMIT}")
    if {path.name for path in source.glob("*.tsv")} != {edition.file for edition in EDITIONS}:
        parser.error("The import must account for every source TSV")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("The output directory must be empty")

    schema, names = import_template(repository)
    imported_ids = {edition.id for edition in EDITIONS}
    paths = [build_edition(source, output, edition, schema, names) for edition in EDITIONS]
    paths.extend(
        describe_legacy(path, output)
        for path in sorted(repository.glob("*/*.sqlite3")) if path.stem not in imported_ids
    )
    editions = [describe(path, output) for path in sorted(paths)]
    if len(editions) != len({item["id"].lower() for item in editions}):
        raise ValueError("Translation IDs must be unique")
    (output / "catalog.json").write_text(
        json.dumps({"version": 1, "translations": editions}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
