"""Replay real SQLite DELETE journals without supplying the old image or an edit plan."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import crash
from crash import journal_frame as frame
import reverse

MAGIC = bytes.fromhex("d9d505f920a163d7")
READS = (
    "SELECT id, label, payload FROM samples ORDER BY id",
    "SELECT label, id FROM samples ORDER BY label, id",
    "SELECT name, amount, note FROM totals ORDER BY name",
)


def worker():
    with reverse.transaction(sys.stdin.buffer.read(int(sys.argv[2]))) as (sql, flush):
        sql(b"UPDATE samples SET label='edited', payload=x'cafe' WHERE id=1")
        flush()
        reverse.checkpoint("one")
        sql(b"UPDATE totals SET amount=9.5, note='changed' WHERE name='net'")
        flush()
        reverse.checkpoint("two")
        sql(b"INSERT INTO samples VALUES (3, 'large', zeroblob(150000))")
        flush()
        reverse.checkpoint("growth")


def typed(rows):
    return [[(type(value), value) for value in row] for row in rows]


def reader(path, sql):
    output = subprocess.check_output([crash.READER, path, sql], timeout=10)
    return typed(json.loads(line, object_hook=lambda blob: bytes.fromhex(blob["hex"]))
                 for line in output.splitlines())


def rows(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        result = [typed(db.execute(sql)) for sql in READS]
        crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], path)
        return result


def capture(folder, size, stage):
    seed = folder / "seed.db"
    with closing(sqlite3.connect(seed)) as db:
        db.executescript(f"""
            PRAGMA page_size={size};
            CREATE TABLE samples(id INTEGER PRIMARY KEY, label TEXT, payload BLOB);
            CREATE INDEX labels ON samples(label);
            CREATE TABLE totals(name TEXT PRIMARY KEY, amount REAL, note TEXT) WITHOUT ROWID;
            INSERT INTO samples VALUES (1,'first',x'ff00'), (2,'second',NULL);
            INSERT INTO totals VALUES ('net',1.25,'original');
        """)
    with subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", str(seed.stat().st_size)], cwd=folder,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        try:
            p.stdin.write(seed.read_bytes())
            p.stdin.flush()
            for name in ("one", "two", "growth"):
                crash.step(p, name)
                if name == stage:
                    crash.kill(p)
                    break
                crash.resume(p)
        finally:
            if p.poll() is None:
                p.kill()
    db = folder / "transfer.db"
    journal = folder / "transfer.db-journal"
    image, log = db.read_bytes(), journal.read_bytes()
    crash.require(image != seed.read_bytes() and log.startswith(MAGIC), "missing spill")
    crash.require(rows(db) == rows(seed) and not journal.exists(), "SQLite recovery failed")
    crash.require(db.read_bytes() == seed.read_bytes(), "SQLite changed original bytes")
    return image, log, db.read_bytes()


if __name__ == "__main__" and sys.argv[1:2] == ["--worker"]:
    worker()


class JournalImage(unittest.TestCase):
    def replay(self, data, error=None):
        result = crash.replay(data)
        if error:
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(error, result.stderr)
            self.assertEqual(result.stdout, b"")
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(result.stderr)
        return result.stdout

    def test_sizes_and_segments(self):
        for size in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
            for stage in ("one", "two", "growth"):
                with self.subTest(size=size, stage=stage), TemporaryDirectory() as tmp:
                    folder = Path(tmp)
                    db, log, expected = capture(folder, size, stage)
                    self.assertEqual(log.count(MAGIC), 1 if stage == "one" else 2)
                    self.assertEqual(len(db) > len(expected), stage == "growth")
                    actual = self.replay(frame(db, log))
                    self.assertTrue(actual == expected, "replay differed from SQLite")
                    path = folder / "restored.db"
                    path.write_bytes(actual)
                    self.assertEqual([reader(path, sql) for sql in READS], rows(folder / "seed.db"))

    def test_repacked_sectors(self):
        # Vary header alignment independently of the page size and local VFS.
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            image, log, original = capture(folder, 4096, "two")
            unit = int.from_bytes(log[20:24], "big")
            for sector in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
                with self.subTest(sector=sector):
                    data = bytearray()
                    for pos in (0, log.index(MAGIC, 8)):
                        count = int.from_bytes(log[pos+8:pos+12], "big")
                        data += bytes(-len(data) % sector)
                        data += log[pos:pos+20] + struct.pack(">I", sector) + log[pos+24:pos+28]
                        data += bytes(sector - 28)
                        data += log[pos+unit:pos+unit + count * 4104]
                    path = folder / "aligned.db"
                    path.write_bytes(image)
                    (folder / "aligned.db-journal").write_bytes(data)
                    self.assertEqual(rows(path), rows(folder / "seed.db"))
                    self.assertTrue(path.read_bytes() == self.replay(frame(image, data)) == original)
                    data[data.index(MAGIC, 8) - 1] = 1
                    self.replay(frame(image, data), b"segment padding")

    def test_restart_partial_undo(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            db, log, expected = capture(folder, 4096, "two")
            # Restore the first leaf only. Keep the index and other table dirty.
            partial = db[:4096] + expected[4096:8192] + db[8192:]
            self.assertTrue(partial != db and partial != expected)
            path = folder / "restart.db"
            path.write_bytes(partial)
            (folder / "restart.db-journal").write_bytes(log)
            self.assertEqual(rows(path), rows(folder / "seed.db"))
            self.assertTrue(path.read_bytes() == self.replay(frame(partial, log)) == expected)
            self.assertTrue(self.replay(frame(expected, log)) == expected)

    def test_short_database(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            db, log, expected = capture(folder, 4096, "two")
            # All three leaves are backed up. Take just page one as a
            # simulated truncation and let SQLite independently extend it.
            short = db[:4096]
            path = folder / "short.db"
            path.write_bytes(short)
            (folder / "short.db-journal").write_bytes(log)
            self.assertEqual(rows(path), rows(folder / "seed.db"))
            self.assertTrue(path.read_bytes() == expected)
            self.assertTrue(self.replay(frame(short, log)) == expected)
            self.replay(frame(b"", log), b"missing original page")
            self.replay(frame(db[:-1], log), b"partial SQLite database page")

    def test_refuse_before_output(self):
        with TemporaryDirectory() as tmp:
            db, log, _ = capture(Path(tmp), 4096, "growth")
        sector = int.from_bytes(log[20:24], "big")
        second = log.index(MAGIC, 8)
        record = second + sector
        draft = ((record + 4104 + sector - 1) // sector) * sector
        self.assertEqual(log[draft:draft + 12], bytes(12))
        self.assertEqual(len(log), draft + sector + 4104)

        def change(offset, value):
            return log[:offset] + struct.pack(">I", value) + log[offset + 4:]

        for offset, value, error in (
            (8, 0xffffffff, b"record count"),
            (16, 0xffffffff, b"dimensions"),
            (20, 0, b"sector size"),
            (24, 513, b"dimensions"),
            (second, 0, b"magic"),
            (second + 12, int.from_bytes(log[second + 12:second + 16], "big") ^ 1, b"checksum"),
            (second + 16, 5, b"header"),
            (second + 20, sector * 2, b"header"),
            (second + 24, 8192, b"header"),
            (record, 0, b"journal page"),
            (record, 5, b"journal page"),
            (record, int.from_bytes(log[sector:sector + 4], "big"), b"journal page"),
        ):
            with self.subTest(offset=offset, value=value):
                self.replay(frame(db, change(offset, value)), error)
        for offset in (sector + 4103, record + 4103, len(log) - 1):
            bad = bytearray(log)
            bad[offset] ^= 1
            self.replay(frame(db, bad), b"checksum")
        self.replay(frame(db, log[:record + 4103]), b"short SQLite journal record")
        self.replay(frame(db, log[:-1]), b"partial final SQLite segment")
        self.replay(frame(db, log[draft:]), b"published SQLite journal")
        self.replay(frame(db, log)[:-1], b"short journal input")
        self.replay(frame(db, log) + b"x", b"trailing journal input")
        self.replay(frame(db[:18] + b"\2\2" + db[20:], log), b"WAL database")
        self.replay(frame(db[:16] + b"\x08\0" + db[18:], log), b"restored database header")
        self.replay(struct.pack(">II", 0xffffffff, 0), b"input limit")
        self.replay(struct.pack(">II", 64*1024*1024 + 1, 0), b"input limit")
        self.replay(struct.pack(">II", 0, 4096 + 16384*4104 + 1), b"input limit")
