"""Use SQLite to create a new, closed rollback-mode snapshot for RattleSQL."""
import argparse
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
from tempfile import mkdtemp


def snapshot(source):
    path = source.resolve(strict=True)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("use an ordinary database file with a single hard link")

    def progress(status, remaining, total):
        # Python otherwise keeps retrying a locked source, even with timeout=0.
        if status in (5, 6):  # SQLITE_BUSY and SQLITE_LOCKED, including on Python 3.10
            raise RuntimeError("database is busy, try again after the writer closes")

    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0)) as src:
        # Hold one read transaction for the copy, even if the writer commits again.
        src.execute("BEGIN")
        src.execute("SELECT count(*) FROM sqlite_schema").fetchone()
        if src.execute("PRAGMA page_count").fetchone() == (0,):
            raise ValueError("empty database")
        if src.execute("PRAGMA encoding").fetchone() != ("UTF-8",):
            raise ValueError("RattleSQL needs a UTF-8 database")
        folder = Path(mkdtemp(dir=Path.cwd(), prefix="rattlesql-"))
        output = folder / "snapshot.db"
        try:
            with closing(sqlite3.connect(output)) as dst:
                src.backup(dst, pages=256, progress=progress)
                if dst.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                    raise RuntimeError("could not prepare a rollback-mode file")
                if dst.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise RuntimeError("SQLite found a problem in the snapshot")
            return output
        except BaseException:
            # Only the new private directory belongs to this invocation.
            shutil.rmtree(folder)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    source = parser.parse_args().source
    try:
        print(snapshot(source))
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        hint = ""
        if isinstance(error, sqlite3.Error) and Path(str(source.resolve()) + "-journal").exists():
            hint = ". Let the owning application finish or recover the transaction first"
        parser.exit(1, f"snapshot: {error}{hint}\n")


if __name__ == "__main__":
    main()
