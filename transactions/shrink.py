"""An unchecked writer forgets one overflow page. SQLite still reports 'ok'."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

import batches
import crash

MESSAGE = "Touchdown confirmed."
LOG = "0123456789" * 598 + MESSAGE
QUERY = "SELECT value FROM items WHERE id=-999"


def reopen(writer):
    with TemporaryDirectory(prefix="rattlesql-loss-") as tmp:
        folder = Path(tmp)
        path = folder / "transfer.db"
        log = folder / "transfer.db-journal"
        args = batches.encode(batches.START + [(-999, 123, LOG)], [("delete", -999)])
        with crash.child(folder, "commit", *args, writer=writer) as p:
            for name in ("ready", "locked", "draft", "records", "published", "armed",
                         "write-1", "write-2", "write-3", "truncate"):
                crash.step(p, name)
                if name == "ready":
                    original = path.read_bytes()
                    crash.require(len(original) == 4 * 4096 and original.endswith(MESSAGE.encode()), "fixture")
                if name == "truncate":
                    crash.kill(p)
                    break
                crash.resume(p)
        crash.require(path.stat().st_size == 3 * 4096, "expected a truncated file")
        records = int.from_bytes(log.read_bytes()[8:12], "big")
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            check = db.execute("PRAGMA integrity_check").fetchall()
            crash.require(check == [("ok",)], check)
            crash.require(db.execute("PRAGMA page_count").fetchone() == (4,), "wrong size")
            crash.require(db.execute("SELECT id FROM items INDEXED BY by_rank WHERE rank=123").fetchall()
                          == [(-999,)], "missing index entry")
            value, = db.execute(QUERY).fetchone()
        return records, value, original, path.read_bytes()


def main(checked, broken):
    count, value, original, restored = reopen(checked)
    crash.require(count == 4 and restored == original and value == LOG, "bad baseline")
    count, value, start, restored = reopen(broken)
    crash.require(start == original and count == 3, "mutation outside journal rule")
    crash.require(restored == original[:12288] + bytes(4096), "expected one zero page")
    crash.require(value == LOG[:1908] + "\x00" * 4092, "unexpected damaged text")
    print(f"\nSQLite {sqlite3.sqlite_version} · 6,000-byte flight log · SIGKILL immediately after truncation")
    print("Writer       Saved    Reopened    integrity_check    Last 20 bytes")
    print(f"Checked      4 pages  4 pages     ok                 {LOG[-20:]}")
    print(f"Mutated      3 pages  4 pages     ok                 {value[-20:].count(chr(0))} zero bytes")
    print("\nSQLite restored the file length and index entry. The last 4,092 bytes of the log are gone.")


if __name__ == "__main__":
    main(*sys.argv[1:])
