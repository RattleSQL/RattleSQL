"""An unchecked writer forgets one overflow page. SQLite still reports 'ok'."""
from contextlib import closing
import json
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
        truncated = path.stat().st_size
        crash.require(truncated == 3 * 4096, "expected a truncated file")
        data = log.read_bytes()
        records = int.from_bytes(data[8:12], "big")
        saved = [int.from_bytes(data[i:i+4], "big") for i in range(4096, len(data), 4104)]
        crash.require(saved == list(range(1, records + 1)), "unexpected journal pages")
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
            check = db.execute("PRAGMA integrity_check").fetchall()
            crash.require(check == [("ok",)], check)
            crash.require(db.execute("PRAGMA page_count").fetchone() == (4,), "wrong size")
            crash.require(db.execute("SELECT id FROM items INDEXED BY by_rank WHERE rank=123").fetchall()
                          == [(-999,)], "missing index entry")
            value, = db.execute(QUERY).fetchone()
        restored = path.read_bytes()
        crash.require(not log.exists(), "hot journal remains")
        observation = dict(saved=saved, truncated=truncated // 4096, reopened=len(restored) // 4096,
                           integrity=check[0][0], lost=value.count(chr(0)), tail=value[-20:].encode().hex())
        return observation, value, original, restored


def main(checked, broken, option=None):
    good, value, original, restored = reopen(checked)
    crash.require(len(good["saved"]) == 4 and restored == original and value == LOG, "bad baseline")
    bad, value, start, restored = reopen(broken)
    crash.require(start == original and len(bad["saved"]) == 3, "mutation outside journal rule")
    crash.require(restored == original[:12288] + bytes(4096), "expected one zero page")
    crash.require(value == LOG[:1908] + "\x00" * 4092, "unexpected damaged text")
    replay = dict(bytes=len(LOG), checked=good, broken=bad)
    if option == "--json":
        print(json.dumps(replay, indent=2))
        return
    recorded = Path(__file__).resolve().parents[1] / "site/flight.json"
    crash.require(json.loads(recorded.read_text()) == replay, f"flight replay changed: {replay}")
    print(f"\nSQLite {sqlite3.sqlite_version} · 6,000-byte flight log · SIGKILL immediately after truncation")
    print("Writer       Saved    Reopened    integrity_check    Last 20 bytes")
    print(f"Checked      4 pages  4 pages     ok                 {LOG[-20:]}")
    print(f"Mutated      3 pages  4 pages     ok                 {value[-20:].count(chr(0))} zero bytes")
    print("\nSQLite restored the file length and index entry. The last 4,092 bytes of the log are gone.")


if __name__ == "__main__":
    main(*sys.argv[1:])
