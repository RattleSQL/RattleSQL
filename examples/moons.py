"""One disposable SQLite snapshot for the CLI and packaged driver examples."""
from contextlib import closing
import sqlite3


def create(path):
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE moons (id INTEGER PRIMARY KEY, name TEXT, planet TEXT)")
        db.executemany("INSERT INTO moons VALUES (?, ?, ?)", [
            (1, "Io", "Jupiter"), (127, "Europa", "Jupiter"), (128, "Titan", "Saturn"),
            (2**56, "Triton", "Neptune")])
        db.commit()
