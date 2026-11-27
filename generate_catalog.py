"""Generate the public catalog from the edition databases in this repository."""
import hashlib
import json
import re
import sqlite3
from pathlib import Path


def describe(database: Path, root: Path) -> dict:
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        editions = connection.execute("SELECT id, name FROM translations").fetchall()
        if len(editions) != 1 or editions[0][0] != database.stem:
            raise ValueError(f"{database.name} must contain the edition named by its filename")
        edition, name = editions[0]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", edition):
            raise ValueError(f"Invalid translation ID {edition}")
        source = connection.execute(
            "SELECT collection, repository_url FROM translation_sources WHERE translation = ?", (edition,)
        ).fetchone()
        books = connection.execute("SELECT count(*) FROM books WHERE translation = ?", (edition,)).fetchone()[0]
        verses = connection.execute("SELECT count(*) FROM verses WHERE translation = ?", (edition,)).fetchone()[0]
    with database.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {
        "id": edition,
        "name": name,
        "language": database.parent.name,
        "collection": source[0] if source else None,
        "source": source[1] if source else None,
        "books": books,
        "verses": verses,
        "bytes": database.stat().st_size,
        "path": database.relative_to(root).as_posix(),
        "sha256": digest,
    }


def main() -> None:
    root = Path(__file__).resolve().parent
    files = sorted(
        database for language in root.iterdir()
        if language.is_dir() and re.fullmatch(r"[a-z]{2,3}", language.name)
        for database in language.glob("*.sqlite3")
    )
    editions = [describe(database, root) for database in files]
    if len({edition["id"].lower() for edition in editions}) != len(editions):
        raise ValueError("Translation IDs must be unique")
    catalog = {"version": 1, "translations": editions}
    (root / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
