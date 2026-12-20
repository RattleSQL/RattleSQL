"""One SQLite producer for the C, Python and Node.js readers."""
from contextlib import closing
import sqlite3


def create(path):
    rows = [(-(2**63), None, 7.0, "a\x00b", b"\x00\xff"),
            (42, -99, 1.25, "雪", b""), (2**63 - 1, 200, -2.25, "", bytes(range(256))*64)]
    with closing(sqlite3.connect(path)) as db:
        db.executescript("PRAGMA page_size=512; CREATE TABLE t(id INTEGER PRIMARY KEY, "
                         "n INTEGER, x REAL, s TEXT, b BLOB); CREATE INDEX ix ON t(n);")
        db.executemany("INSERT INTO t VALUES(?,?,?,?,?)", rows)
        db.commit()
    return rows
