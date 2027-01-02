"""Enqueue a description on new pages or on the chain from a completed job."""
from contextlib import closing
import sqlite3
from struct import unpack_from

import batches
import test_delete_overflow as finish
import test_index_insert as insert
import test_index_reuse as reuse
import test_index_update as index
import test_update as update
from test_split_chain import BASE, PAGE

# The local prefix and the first overflow page both end inside a UTF-8 character.
BODY = "worker's " + "雪"*2999 + "🧰"
APPEND = (1, 2, 3, 4, 5)
REUSE = (1, 3, 4, 5, 6, 9)
TABLE = "CREATE TABLE tasks(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, body TEXT NOT NULL)"


def contents(db, hint):
    # A good covering index alone cannot tell us if the body survived.
    return index.ordered(db, hint), db.execute(finish.TABLE).fetchall()


def statement(body=BODY, ticket=BASE, priority=BASE):
    quoted = "'" + body.replace("'", "''") + "'" if body is not None else "NULL"
    return f"INSERT INTO tasks VALUES({ticket},{priority},{quoted})"


def build_append(path, direction="ASC"):
    update.build(path, f'{TABLE}; CREATE INDEX "by priority" ON tasks(priority {direction});'
                 "INSERT INTO tasks VALUES(1,1,'keep')")
    return statement()


def build_reuse(path, direction="ASC"):
    # Return pages 3 and 5 to trunk 4 using the same writer as the next job.
    sql = finish.build_finish(path, direction)
    batches.complete(path.parent, "commit", ["delete", sql])
    return statement()


class InsertOverflow(insert.InsertCase):
    scans = finish.DeleteOverflow.scans
    readers = finish.DeleteOverflow.readers

    def test_enqueue(self):
        for build, writes, chain, header in (
            (build_append, APPEND, (4, 5), (5, 0, 0)),
            (build_reuse, REUSE, (3, 5), (10, 4, 1)),
        ):
            for order in ("ASC", "DESC"):
                with self.subTest(build=build.__name__, order=order):
                    self.path.unlink(missing_ok=True)
                    sql = build(self.path, order)
                    before = self.path.read_bytes()
                    original = self.scans(self.path)
                    reference = self.root / "control.db"
                    reference.write_bytes(self.sqlite_does(sql))
                    updated = self.scans(reference)
                    self.assertEqual(updated, sorted([*original, (BASE, BASE, BODY)]))
                    args = ["insert", sql]
                    label = f"{build.__name__}-{order}"
                    folder = update.batches_copy(self.root, label)
                    steps = batches.complete(folder, "commit", args)
                    self.assertEqual(steps[6:-3], [f"write-{n}" for n in writes])
                    path = folder / "transfer.db"
                    self.readers(path, reference)
                    after = path.read_bytes()
                    self.assertEqual(len(after), header[0]*PAGE)
                    self.assertEqual(unpack_from(">III", after, 28), header)
                    tail = BODY.encode()[-2*(PAGE-4):]
                    for page, link in zip(chain, (chain[1], 0)):
                        start = (page-1)*PAGE
                        self.assertEqual(unpack_from(">I", after, start), (link,))
                        self.assertEqual(after[start+4:start+PAGE], tail[:PAGE-4])
                        tail = tail[PAGE-4:]
                    reuse.check_cuts(self, label, args, before, after, original, updated, writes, self.scans)
