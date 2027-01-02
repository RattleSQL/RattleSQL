"""Grow, reprioritize, drain and refill one disposable queue with both engines."""
from contextlib import closing
from pathlib import Path
from random import Random
import sqlite3
from struct import unpack_from
from tempfile import TemporaryDirectory

import batches
from crash import require
import experimental
import test_delete_overflow
import test_insert_overflow
import test_overflow_priority as long_job
from update_demo import check, counter, queue_schema, queue_scripts

BASE, MAX = 1 << 49, (1 << 63) - 1
INSERT = 'INSERT INTO "work list" VALUES(?,?)'
UPDATE = 'UPDATE "work list" SET priority=? WHERE ticket=?'
DELETE = 'DELETE FROM "work list" WHERE ticket=?'
TIES = 'SELECT ticket FROM "work list" INDEXED BY "pick next" WHERE priority=? ORDER BY ticket'


def statement(sql, values):
    # The preview takes literals. The independent SQLite control binds
    # the original strings, including quotes and multi-byte characters.
    def literal(v):
        if v is None:
            return "NULL"
        if isinstance(v, str):
            return "'" + v.replace("'", "''") + "'"
        return str(v)

    return sql.replace("?", "{}").format(*(literal(v) for v in values))


class Run:
    def __init__(self, folder, reads):
        self.path = folder / "transfer.db"
        self.control = folder / "control.db"
        self.reads = reads
        self.inode = self.path.stat().st_ino
        self.token = counter(self.path)
        self.native = self.peer = self.reopens = 0

    def batch(self, edit, sql, rows):
        # Each native call commits one job. Use independent parameter binding
        # in the SQLite control, with one transaction per group of edits.
        with closing(sqlite3.connect(self.control)) as db, db:
            for values in rows:
                require(db.execute(sql, values).rowcount == 1, (sql, values))
                if edit:
                    query = statement(sql, values)
                    require(edit(self.path, query, expected_counter=self.token, experimental=True), sql)
                    self.native += 1
                else:
                    with closing(sqlite3.connect(self.path)) as peer, peer:
                        require(peer.execute(sql, values).rowcount == 1, (sql, values))
                    self.peer += 1
                self.token += 1
        self.verify()

    def verify(self):
        require(self.path.stat().st_ino == self.inode, "database replaced")
        require(counter(self.path) == self.token, "unexpected change counter")
        require(not self.path.with_name("transfer.db-journal").exists(), "unexpected journal")
        # Compare names, types and values through SQLite and the Python SDK.
        # SQLite also runs a full integrity check on the shared file.
        check(self.path, self.control, self.reads)
        self.reopens += 1

    def size(self, jobs, children, free, overflow=0):
        with closing(sqlite3.connect(self.control)) as db:
            count, = db.execute('SELECT count(*) FROM "work list"').fetchone()
        data = self.path.read_bytes()
        # The fresh image reserves page 1 for the schema and pages 2 and 3
        # for the roots. Both trees grow and collapse on the same file.
        pages = 3 + 2*children + free + overflow
        actual = unpack_from(">I4xI", data, 28)
        require(count == jobs and actual == (pages, free) and len(data) == 4096*pages,
                (count, actual, jobs, pages, free))
        roots = [unpack_from(">B2xH", data, n*4096) for n in (1, 2)]
        expected = [(5, children-1), (2, children-1)] if children else [(13, jobs), (10, jobs)]
        require(roots == expected, (roots, expected))
        print(f"{jobs} jobs · {pages} pages · {free} free")

    def refuse(self, ticket, priority, code, reason, *, update=False):
        edit, sql, args = ((experimental.update, UPDATE, (priority, ticket)) if update
                           else (experimental.insert, INSERT, (ticket, priority)))
        self.reject(edit, sql, args, code, reason)

    def reject(self, edit, sql, args, code, reason):
        before = self.path.read_bytes()
        with closing(sqlite3.connect(self.control)) as db:
            try:
                db.execute(sql, args)
            except sqlite3.IntegrityError as error:
                require(error.sqlite_errorcode == code, error)
            else:
                raise AssertionError("SQLite accepted an invalid job")
        try:
            edit(self.path, statement(sql, args), expected_counter=self.token, experimental=True)
        except experimental.Refused as error:
            require(str(error) == reason, error)
        else:
            raise AssertionError("writer accepted an invalid job")
        require(self.path.read_bytes() == before, "refusal changed the file")
        self.verify()


def queue(folder):
    initial, insert, table, index = queue_scripts()
    batches.complete(folder, "commit", ["sql", initial, insert])
    run = Run(folder, [(table, ()), (index, ()), (TIES, (0,)), (TIES, (MAX,))])
    with closing(sqlite3.connect(run.control)) as db:
        db.executescript(initial + insert)
    run.verify()
    run.size(186, children=2, free=0)
    run.batch(None, UPDATE, [(BASE+6, BASE+5)])

    # Full-width jobs force three leaves in each tree. There are many
    # priority ties, so the ticket suffix matters across page boundaries.
    def jobs(first):
        return ((BASE+i, BASE+i%17) for i in range(first, 372))

    run.batch(experimental.insert, INSERT, jobs(186))
    run.size(372, children=3, free=0)
    run.batch(None, UPDATE, [(BASE+8, BASE+7)])
    run.batch(experimental.update, UPDATE, [(0, BASE+1), (0, BASE+2), (0, BASE+3),
                                            (MAX, BASE+3), (MAX, BASE+4)])
    with closing(sqlite3.connect(run.control)) as db:
        require(db.execute(TIES, (0,)).fetchall() == [(BASE+1,), (BASE+2,)], "missing zero tie")
        require(db.execute(TIES, (MAX,)).fetchall() == [(BASE+3,), (BASE+4,)], "missing maximum tie")
    run.refuse(BASE, 0, sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY, "duplicate rowid")
    # The native parser accepts only integers. It refuses NULL before
    # SQLite's NOT NULL constraint would run.
    run.refuse(BASE+372, None, sqlite3.SQLITE_CONSTRAINT_NOTNULL, "expected an integer or a string")
    run.batch(None, UPDATE, [(0, BASE+10)])

    run.batch(experimental.delete, DELETE, ((BASE+i,) for i in range(372)))
    run.size(0, children=0, free=6)
    run.batch(None, INSERT, [(BASE, BASE)])
    run.batch(experimental.insert, INSERT, jobs(1))
    run.size(372, children=3, free=0)
    run.batch(None, UPDATE, [(MAX, BASE)])
    print(f"{run.native} native edits after creation · {run.peer} SQLite edits · {run.reopens} reopen checks")
    print("2 refusals · duplicate ticket and unsupported NULL priority")


def unique(folder):
    # Reserve a priority for one worker. The next insert has to split
    # both full roots on a RattleSQL-created file after a failed attempt.
    schema, table, index = queue_schema(unique=True)
    rows = [(BASE+i, BASE+i) for i in range(185)]
    seed = 'INSERT INTO "work list" VALUES' + ",".join(f"({k},{v})" for k, v in rows)
    batches.complete(folder, "commit", ["sql", schema, seed])
    run = Run(folder, [(table, ()), (index, ()), (TIES, (BASE+93,))])
    with closing(sqlite3.connect(run.control)) as db, db:
        db.executescript(schema)
        db.executemany(INSERT, rows)
    run.verify()
    run.size(185, children=0, free=0)
    conflict = (sqlite3.SQLITE_CONSTRAINT_UNIQUE, "UNIQUE constraint failed on indexed column")
    run.refuse(BASE+185, BASE+93, *conflict)
    run.batch(experimental.insert, INSERT, [(BASE+185, BASE+185)])
    run.size(186, children=2, free=0)

    # The owner of the promoted key is still visible to both engines.
    run.refuse(BASE, BASE+93, *conflict, update=True)
    run.batch(None, UPDATE, [(MAX, BASE+93)])
    run.batch(experimental.update, UPDATE, [(BASE+93, BASE)])
    run.batch(experimental.delete, DELETE, [(BASE,)])
    run.batch(None, INSERT, [(BASE+186, BASE+93)])
    run.refuse(BASE, BASE+93, *conflict)
    run.batch(experimental.insert, INSERT, [(BASE, BASE)])
    print(f"Unique queue · 3 conflicts · {run.native} native and {run.peer} SQLite edits · "
          f"{run.reopens} reopen checks")


DESCRIPTIONS = [
    (test_delete_overflow.TABLE, ()),
    ('SELECT priority,id FROM tasks INDEXED BY "by priority" WHERE priority IS NOT NULL ORDER BY priority,id', ()),
]


def overflow(folder):
    # A separate SQLite-created table adds a description on two
    # nonconsecutive overflow pages, with a live labels page between.
    reads = [*DESCRIPTIONS, ("SELECT * FROM labels", ())]
    for name in ("transfer.db", "control.db"):
        long_job.build_overflow(folder / name)
    run = Run(folder, reads)
    run.verify()
    key, body = long_job.BASE, long_job.LONG
    move = "UPDATE tasks SET priority=? WHERE id=?"
    run.batch(experimental.update, move, [(key+299*3, key)])
    run.batch(None, "UPDATE tasks SET body=? WHERE id=?", [(body*2, key)])
    run.batch(experimental.update, move, [(key, key)])
    run.batch(None, move, [(key+3, key)])
    print(f"Separate SQLite queue · {len(body.encode())} → {len((body*2).encode())} UTF-8 bytes · "
          f"{run.reopens} reopen checks")


def finish(folder):
    # DELETE requires one table. Here page 4 is a free trunk between
    # the two pages holding the first description.
    for name in ("transfer.db", "control.db"):
        test_delete_overflow.build_finish(folder / name)
    run = Run(folder, DESCRIPTIONS)
    run.verify()
    key = long_job.BASE
    remove = (experimental.delete, "DELETE FROM tasks WHERE id=?", [(key,)], 3)
    add = "INSERT INTO tasks VALUES(?,?,?)"
    refill = (None, add, [(key, key+3, long_job.LONG[::-1])], 1)
    native = (experimental.insert, add, [(key, key, long_job.LONG)], 1)
    for edit, sql, rows, free in (remove, refill, remove, native):
        run.batch(edit, sql, rows)
        data = run.path.read_bytes()
        require(len(data) == 10*4096 and unpack_from(">III", data, 28) == (10, 4, free), "unexpected free pages")
    print(f"Both writers reused the same two overflow pages in 40 KiB · {run.reopens} reopen checks")


def described(folder):
    # Seven-byte tickets take eight bytes in the index. Job 186 needs
    # two table leaves, two index leaves and two overflow pages.
    schema = """CREATE TABLE "work list"(ticket INTEGER PRIMARY KEY, priority INTEGER NOT NULL, body TEXT NOT NULL);
                CREATE UNIQUE INDEX "pick next" ON "work list"(priority);"""
    add = 'INSERT INTO "work list" VALUES(?,?,?)'
    first = 1 << 48
    rows = [(first+i, BASE+i, "") for i in range(185)]
    seed = 'INSERT INTO "work list" VALUES' + ",".join(f"({k},{v},'')" for k, v, _ in rows)
    batches.complete(folder, "commit", ["sql", schema, seed])
    table = 'SELECT * FROM "work list" NOT INDEXED ORDER BY ticket'
    _, _, index = queue_schema(unique=True)
    run = Run(folder, [(table, ()), (index, ()), (TIES, (BASE-1,))])
    with closing(sqlite3.connect(run.control)) as db, db:
        db.executescript(schema)
        db.executemany(add, rows)
    run.verify()
    run.size(185, children=0, free=0)
    body = test_insert_overflow.BODY
    ticket = first+185
    run.reject(experimental.insert, add, (ticket, BASE, body),
               sqlite3.SQLITE_CONSTRAINT_UNIQUE, "UNIQUE constraint failed on indexed column")
    run.batch(experimental.insert, add, [(ticket, BASE-1, body)])
    run.size(186, children=2, free=0, overflow=2)
    run.batch(None, UPDATE, [(MAX, ticket)])
    run.batch(experimental.update, UPDATE, [(BASE-1, ticket)])
    run.batch(experimental.delete, DELETE, [(ticket,)])
    run.size(185, children=2, free=2)
    run.batch(experimental.insert, add, [(ticket, BASE-1, body[::-1])])
    run.size(186, children=2, free=0, overflow=2)
    run.batch(None, UPDATE, [(MAX, ticket)])

    # Collapse both trees and return the description. SQLite claims
    # its two pages, then the native writer grows both roots again.
    run.batch(experimental.delete, DELETE, ((first+i,) for i in range(186)))
    run.size(0, children=0, free=6)
    run.batch(None, add, [(ticket, BASE-1, body)])
    run.size(1, children=0, free=4, overflow=2)
    run.batch(experimental.insert, add, rows)
    run.size(186, children=2, free=0, overflow=2)
    print(f"Unique queue with text · {run.native} native and {run.peer} SQLite edits · {run.reopens} reopen checks")


def mixed(folder, order):
    # Keep a growing set of descriptions alive. Hand every ninth edit
    # to SQLite, then reopen for both a full scan and a covered read.
    schema = f"""CREATE TABLE "work list"(ticket INTEGER PRIMARY KEY, priority INTEGER NOT NULL, body TEXT);
                 CREATE UNIQUE INDEX "pick next" ON "work list"(priority {order});"""
    add = 'INSERT INTO "work list" VALUES(?,?,?)'
    tickets = set(range(0, 380, 2))
    for name in ("transfer.db", "control.db"):
        with closing(sqlite3.connect(folder / name)) as db, db:
            db.executescript(schema)
            db.executemany(add, ((k, (1 << 50)+k, "") for k in sorted(tickets)))
    table = 'SELECT * FROM "work list" NOT INDEXED ORDER BY ticket'
    index = ('SELECT priority,ticket FROM "work list" INDEXED BY "pick next" '
             f'WHERE priority IS NOT NULL ORDER BY priority {order}')
    run = Run(folder, [(table, ()), (index, ())])
    run.verify()
    rng = Random(670)
    for step in range(540):
        ticket = rng.randrange(-80, 460)
        priority = (1 << 52)+step
        if ticket not in tickets:
            body = rng.choice([None, "☘️"*rng.randint(0, 1500), "🧱"*rng.choice([1011, 1012, 1013, 2040, 3088]),
                               "a''?\n-"])
            edit, sql, values = experimental.insert, add, (ticket, priority, body)
            tickets.add(ticket)
        elif rng.randint(0, 3):
            edit, sql, values = experimental.delete, DELETE, (ticket,)
            tickets.remove(ticket)
        else:
            edit, sql, values = experimental.update, UPDATE, (priority, ticket)
        run.batch(edit if step % 9 else None, sql, [values])
    print(f"Mixed {order} · {run.native} native and {run.peer} SQLite edits · {run.reopens} reopen checks")


if __name__ == "__main__":
    print(f"SQLite {sqlite3.sqlite_version} · experimental queue on disposable files")
    for experiment in (queue, overflow, finish, unique, described):
        with TemporaryDirectory(prefix="rattlesql-cycle-") as tmp:
            experiment(Path(tmp))
    for direction in ("ASC", "DESC"):
        with TemporaryDirectory(prefix="rattlesql-cycle-") as tmp:
            mixed(Path(tmp), direction)
