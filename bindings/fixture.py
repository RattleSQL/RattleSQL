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


def pending_snapshot(root, compare, refuse):
    """A failed SQLite commit can leave a cold journal beside unchanged rows."""
    import sys
    import batches
    import crash

    folder = root / "pending"
    folder.mkdir()
    path = folder / "transfer.db"
    log = folder / "transfer.db-journal"
    batches.complete(folder, "commit", batches.encode([], [("insert", *row) for row in batches.START]))
    original = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0)) as reader:
        reader.execute("BEGIN")
        before = reader.execute(batches.TABLE).fetchall()
        crash.require(before == sorted(batches.START), "unexpected seed")
        with crash.child(folder, "-c", batches.PENDING_WRITER, "kill", "1", writer=sys.executable) as writer:
            crash.step(writer, "opened")
            crash.resume(writer)
            crash.step(writer, "reserved")
            crash.resume(writer)
            crash.step(writer, "pending")
            crash.kill(writer)
        crash.require(reader.execute(batches.TABLE).fetchall() == before, "failed commit became visible")

    journal = log.read_bytes()
    crash.require(journal[:8] == bytes(8) and path.read_bytes() == original, "expected cold journal")
    refuse(path, batches.TABLE)
    crash.require((path.read_bytes(), log.read_bytes()) == (original, journal), "refusal changed files")

    edits = [("update", 1, 51, "Aa")]
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        crash.require(db.execute(batches.TABLE).fetchall() == before, "wrong rows on reopen")
        batches.apply(db, edits)
        db.commit()
    crash.require(not log.exists(), "SQLite left the journal after retry")
    committed = path.read_bytes()
    with closing(sqlite3.connect(":memory:")) as ref:
        batches.initialize(ref, batches.START)
        batches.apply(ref, edits)
        for sql, params in ((batches.TABLE, ()), (batches.KEYS, ()), (batches.CUTOFF, (50, 0))):
            compare(path, sql, ref, params)
    crash.require(path.read_bytes() == committed, "consumer changed retried commit")


def cursor_snapshots(root, compare_batch):
    """Query closed copies only, after the live SQLite cursor and writer have exited."""
    import batches
    import cursor_resize

    for release in cursor_resize.RELEASES:
        folder = root / f"cursor-{release}"
        folder.mkdir()
        for snapshot, rows in cursor_resize.run(folder, release):
            path = snapshot / "transfer.db"
            before = path.read_bytes()
            with closing(sqlite3.connect(":memory:")) as db:
                batches.initialize(db, rows)
                cases = [(batches.TABLE, ()), (batches.KEYS, ()), (cursor_resize.WINNER, (0,))]
                # Check neighbors across the promoted key and the changing last page.
                for offset in (90, 183):
                    cases.append((batches.KEYS + " LIMIT ? OFFSET ?", (5, offset)))
                    cases.append(("SELECT id,rank,lag(rank) OVER w AS prev,lead(rank) OVER w AS following_rank "
                                  "FROM items WINDOW w AS (ORDER BY rank) ORDER BY rank LIMIT ? OFFSET ?", (5, offset)))
                for hint in ("", " INDEXED BY by_rank"):
                    cases.append(("SELECT count(*),min(rank),max(rank) FROM items" + hint + " WHERE rank>=?", (0,)))
                cases.append(("SELECT id,max(rank) FROM items INDEXED BY by_rank WHERE rank>=?", (0,)))
                cases.append(("SELECT count(*),min(id),max(id) FROM items INDEXED BY by_rank WHERE rank>=?", (0,)))
                compare_batch(path, db, cases)
            if before != path.read_bytes():
                raise AssertionError(f"consumer changed {snapshot}")


def rank_snapshots(root, compare, refuse):
    """Keep hot journals attached until the isolated child completes replay."""
    import batches
    import crash
    import rank_race

    seed = root / "rank-race"
    seed.mkdir()
    batches.complete(seed, "commit", batches.encode([], [("insert", *row) for row in batches.START]))
    for mode in rank_race.MODES:
        for folder, rows in rank_race.snapshots(crash.fork(seed, mode), mode, refuse):
            path = folder / "transfer.db"
            before = path.read_bytes()
            with closing(sqlite3.connect(":memory:")) as reference:
                batches.initialize(reference, rows)
                for sql, params in ((batches.TABLE, ()), (batches.KEYS, ()), (batches.CUTOFF, (50, 0))):
                    compare(path, sql, reference, params)
            crash.require(path.read_bytes() == before, "consumer changed race snapshot")


def mixed_snapshots(root, compare):
    """SQLite moves the top entry above the cutoff. Only a commit brings it back."""
    import batches
    import crash
    import sequence

    seed = root / "mixed"
    seed.mkdir()
    batches.complete(seed, "commit", batches.encode([], [("insert", *row) for row in batches.START]))
    native = [("update", 1, 51, "Aa")]
    with closing(sqlite3.connect((seed / "transfer.db").as_uri() + "?mode=rw", uri=True)) as db:
        batches.apply(db, native)
        db.commit()
    edits = [("update", 1, 50, "Bb"), ("insert", 4, 5, "q" * 18000)]
    args = batches.edit(3, edits)
    for cut in ("write-1", "write-3", "synced", "commit"):
        folder = crash.fork(seed, cut)
        receipt = sequence.stop(folder, "commit", args, cut)
        peer = crash.fork(folder, "sqlite")
        batches.complete(folder, "recover", batches.restart(args, receipt))
        rows = batches.reference(batches.START, native + (edits if cut == "commit" else []))
        replica = peer / "transfer.db"
        with closing(sqlite3.connect(replica.as_uri() + "?mode=rw", uri=True)) as db:
            crash.require(db.execute(batches.TABLE).fetchall() == rows, "wrong mixed rows")
            crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "damaged mixed index")
        expected = replica.read_bytes()
        path = folder / "transfer.db"
        crash.require(path.read_bytes() == expected, "mixed recovery differs")
        with closing(sqlite3.connect(":memory:")) as reference:
            batches.initialize(reference, rows)
            compare(path, batches.CUTOFF, reference, (50, 0))
        crash.require(path.read_bytes() == expected, "consumer changed mixed snapshot")


def recovered_queue(root, compare, refuse):
    """Compare interrupted splits and a root collapse with independent SQLite executions."""
    for descending in (False, True):
        _queue_split(root, compare, refuse, descending)


def _queue_split(root, compare, refuse, descending):
    from sql_crash import queue_edits

    priority, seed, edit, delete = queue_edits(descending)
    queries = [("SELECT * FROM jobs ORDER BY pk", ()),
               ("SELECT priority,pk FROM jobs INDEXED BY queue WHERE priority>=0 ORDER BY priority,pk LIMIT ? OFFSET ?",
                (5, 90)),
               ("SELECT priority,count(*) FROM jobs GROUP BY priority ORDER BY priority", ())]
    if descending:
        grouped = "SELECT priority,count(*) FROM jobs INDEXED BY queue WHERE priority>=? GROUP BY priority ORDER BY priority"
        page = "SELECT priority,pk FROM jobs INDEXED BY queue WHERE "
        # Keep the full-width boundary in SQL. The Node test transport uses
        # JSON numbers for small offsets, and tags result integers as strings.
        queries = [queries[0], (grouped, (0,)), (grouped + " DESC", (0,)),
                   ("SELECT count(*) FROM jobs a INDEXED BY queue WHERE a.pk NOT IN "
                    "(SELECT priority FROM jobs INDEXED BY queue)", ()),
                   ("SELECT count(*) FROM jobs a INDEXED BY queue WHERE a.pk NOT IN "
                    "(SELECT priority FROM jobs INDEXED BY queue WHERE priority IS NOT NULL)", ()),
                   ("SELECT count(*) FROM jobs a INDEXED BY queue WHERE NOT EXISTS "
                    "(SELECT 1 FROM jobs b INDEXED BY queue WHERE b.priority=a.pk)", ()),
                   ("SELECT count(DISTINCT priority),min(pk),max(pk) FROM jobs INDEXED BY queue "
                    "WHERE priority>=?", (0,)),
                   (page + "priority>=? ORDER BY priority DESC,pk LIMIT ? OFFSET ?", (0, 7, 89)),
                   (page + f"priority>{priority} ORDER BY priority,pk DESC LIMIT ? OFFSET ?", (9, 58)),
                   (page + f"priority IN ({priority+2},{priority},{priority}) "
                    "ORDER BY priority DESC,pk LIMIT ? OFFSET ?", (7, 58)),
                   (f"SELECT title,pk FROM jobs INDEXED BY queue WHERE priority={priority} "
                    "ORDER BY pk DESC LIMIT ?", (3,)),
                   (f"SELECT pk FROM jobs INDEXED BY queue WHERE priority={priority} AND title=? "
                    "ORDER BY pk DESC LIMIT ? OFFSET ?", ("雪", 3, 1)),
                   (f"SELECT pk,title FROM jobs INDEXED BY queue WHERE priority={priority} "
                    "ORDER BY title,pk LIMIT ?", (4,))]
    # Only the late insert has a positive ID. After rollback the filtered
    # maximum is NULL, but the bare ID still comes from the first entry.
    queries.append(("SELECT pk,count(*),max(priority) FILTER (WHERE pk>?) "
                    "FROM jobs INDEXED BY queue WHERE priority>=?", (0, 0)))
    if descending:
        # Start at the middle priority's promoted row. After its deletion
        # the next tie is three signed IDs later, now on the root leaf.
        promoted = -(1 << 63) + 94
        queries.append((f"SELECT pk,max(priority) FILTER (WHERE pk>={promoted}) "
                        f"FROM jobs INDEXED BY queue WHERE priority<={priority + 1}", ()))
    _queue_replay(root, compare, refuse, seed, edit, queries, "descending" if descending else "queue")
    if descending:
        _queue_replay(root, compare, refuse, seed + edit, delete, queries, "merge", shrinking=True)


def _queue_stops(root, label, args, shrinking):
    """Fork each recovery cut from the same synced, uncommitted database and journal."""
    import batches
    import crash
    import sequence

    from sql_crash import partial_queue_leaves

    for cut in ("write-3", "synced", "commit"):
        folder = root / f"{label}-{cut}"
        folder.mkdir()
        sequence.stop(folder, "commit", args, cut)
        if cut == "synced" and label != "queue":
            control = crash.fork(folder, "control")
            steps = batches.complete(control, "recover", args)
            original = (control / "transfer.db").read_bytes()
            pages = range(1, 8) if shrinking else (1, 3, 5)
            expected = ["recover-locked", "verified", *(f"undo-{n}" for n in pages),
                        "undo-size", "undo-synced", "undo-delete", "recovered"]
            crash.require(steps == expected, (label, steps))
            for step in steps:
                interrupted = crash.fork(folder, step)
                sequence.stop(interrupted, "recover", args, step)
                if shrinking and step == "undo-3":
                    # The old interior root is back, but both leaf pages are still missing.
                    data = (interrupted / "transfer.db").read_bytes()
                    crash.require(len(data) == 5 * 4096 and data[8192] == 2, "expected incomplete index")
                    for prefix in partial_queue_leaves(interrupted, args, original):
                        yield prefix, prefix.name, original
                yield interrupted, step, original
        yield folder, cut, None


def _queue_replay(root, compare, refuse, seed, edit, queries, label, *, shrinking=False):
    import batches
    import crash

    args = ["sql", seed, edit]
    for folder, cut, original in _queue_stops(root, label, args, shrinking):
        path = folder / "transfer.db"
        journal = folder / "transfer.db-journal"
        hot = cut not in ("commit", "undo-delete", "recovered")
        crash.require(journal.exists() == hot, (label, cut, "unexpected journal state"))
        peer = crash.fork(folder, "sqlite")
        if hot:
            # Only paths have sidecars. Never offer a detached, half-restored image to a driver.
            refuse(path, queries[0][0])
            for file in (path, journal):
                crash.require(file.read_bytes() == (peer / file.name).read_bytes(), (cut, file.name, "modified"))
        elif original is not None:
            crash.require(path.read_bytes() == original, (label, cut, "journal removed too early"))
        batches.complete(folder, "recover", args)
        crash.require(not journal.exists(), (label, cut, "journal survived replay"))
        with closing(sqlite3.connect((peer / "transfer.db").as_uri() + "?mode=rw", uri=True)) as db:
            crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "damaged queue")
        before = path.read_bytes()
        crash.require(before == (peer / "transfer.db").read_bytes(), "queue recovery differs")
        if original is not None:
            crash.require(before == original, (label, cut, "restart differs from uninterrupted recovery"))
        # Page 3 is the queue root. Check the actual transition, even if a table
        # scan would return the same rows from a file that never resized.
        interior = (cut == "commit") != shrinking
        crash.require(before[8192] == (2 if interior else 10), (label, cut, "unexpected index root"))
        with closing(sqlite3.connect(":memory:")) as reference:
            reference.executescript(seed)
            if cut == "commit":
                reference.executescript(edit)
            for sql, params in queries:
                compare(path, sql, reference, params)
        crash.require(before == path.read_bytes(), "consumer changed the queue")


def batch_cases(path):
    """Cross row, field and byte limits, including oversized rows between small ones."""
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""PRAGMA page_size=512;
            CREATE TABLE samples(id INTEGER PRIMARY KEY, s TEXT, b BLOB);""")
        for i in range(513):
            size = {127: 32768, 256: 32769, 257: 65536, 402: 32767}.get(i, i % 39)
            db.execute("INSERT INTO samples VALUES(?,?,?)", (i, f"雪\0{i}", bytes([i % 256]) * size))
        db.commit()


def parameter_cases(path):
    """Run the same bound statements against SQLite, Python and installed Node."""
    values = [None, "", b"", "a\0b", "a\0c", b"a\0b", b"\0\xff", "雪🪐", "é", "e\u0301",
              "0 OR 1=1", "' OR ? --", "7", b"7", 7, "a\0b", "雪"*1500, b"\0\xff"*3000]
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""PRAGMA page_size=512;
            CREATE TABLE sample(id INTEGER PRIMARY KEY, raw, s VARCHAR(40) COLLATE "binary", b BLOB,
                                insensitive TEXT COLLATE NOCASE, trimmed TEXT COLLATE RTRIM, n INTEGER);
            CREATE INDEX bytes ON sample(raw);
            CREATE INDEX words ON sample(s COLLATE BINARY);
            CREATE INDEX blobs ON sample(b);
            CREATE TABLE edge(parent INTEGER, child INTEGER);
            INSERT INTO edge VALUES (1,2),(1,3),(2,4),(3,4),(4,5),(5,1),(1,2),(5,5);
            CREATE TABLE routes(id INTEGER PRIMARY KEY, dst INTEGER, info BLOB, src INTEGER);
            INSERT INTO routes(dst,info,src) SELECT child,zeroblob(4096),parent FROM edge;
            CREATE TABLE folders(name TEXT, parent INTEGER, id INTEGER PRIMARY KEY);
            INSERT INTO folders VALUES('root',NULL,-9),('child',-9,0),('leaf',0,9223372036854775807),
                ('sibling',-9,-1),('cycle',5,6),('cycle',6,5);
            CREATE TABLE broken_edge(label TEXT, parent INTEGER, child INTEGER, payload REAL);
            INSERT INTO broken_edge(parent,child) VALUES (1,2),(2,3),(3,'bad');
            CREATE TABLE notes(id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, body TEXT NOT NULL);
            CREATE INDEX by_owner ON notes(owner_id);
            CREATE TABLE note_sizes(id integer primary key, twice int AS (id*2),
                body text NOT NULL DEFAULT ('it''s'), size integer GENERATED ALWAYS AS (length(body)) STORED,
                raw blob DEFAULT x'01ff', n integer DEFAULT ((-3)), other text DEFAULT NULL);
            CREATE TABLE note_keys(a TEXT,b INTEGER,c BLOB,PRIMARY KEY(c,a)) WITHOUT ROWID;
            INSERT INTO notes VALUES(1,7,'first'),(2,-7,'draft'),(3,7,'latest'),(4,7,'雪');
            CREATE TABLE names(id INTEGER PRIMARY KEY, label TEXT);
            CREATE VIEW named AS SELECT ID, LABEL FROM names WHERE id<9;
            CREATE VIEW visible(key,title) AS SELECT id,label FROM names WHERE id>=1;
            CREATE VIEW visible_again AS SELECT * FROM visible;
            CREATE TABLE regions(id INTEGER PRIMARY KEY, state TEXT, city TEXT);
            CREATE INDEX region_key ON regions(state);
            CREATE TABLE mixed_states(state TEXT);
            INSERT INTO mixed_states VALUES (NULL),(''),('CA'),(x'4341');
            CREATE TABLE dates(id INTEGER PRIMARY KEY,stamp TEXT);
            INSERT INTO dates VALUES(1,'2024-03-01T00:30+01:00'),(2,'2023-12-31 23:30-02:00'),
                (3,'2024-02-29'),(4,NULL),(5,'2024-01-32'),(6,'2024-01-28 24:00'),(7,'2024-01-29 24:00');
            CREATE TABLE imported(id INTEGER PRIMARY KEY,stamp TEXT);
            INSERT INTO imported(stamp) VALUES('-1'),('0'),('+02440588'),('5373484'),('5373485'),
                (' 1743379200 '),('9223372036854775808'),(NULL);
            CREATE TABLE epochs(id INTEGER PRIMARY KEY, stamp INTEGER);
            INSERT INTO epochs(stamp) VALUES(-210866760001),(-210866760000),(-1),(0),(1),(2460083),
                (1709164800),(253402300799),(253402300800),(NULL);
            CREATE TABLE day_values(id INTEGER PRIMARY KEY, stamp REAL);
            INSERT INTO day_values(stamp) VALUES(0.0),(2440587.49999999),(2440587.499999999),
                (2460765.5),(2460765.75),(5373484.49999999),(5373484.5),(-0.25),(1743379200.25),(NULL);
            CREATE TABLE clocks(id INTEGER PRIMARY KEY, stamp);
            INSERT INTO clocks VALUES(1,'23:30:45-03:00'),(2,'01:30:45+03:00'),(3,'2026-11-19'),
                (4,NULL),(5,'invalid'),(6,2460082),(7,2460082.2),(8,'12:00:00.123Z'),(9,'24:00');
            CREATE TABLE documents(id INTEGER PRIMARY KEY, doc TEXT);
            INSERT INTO documents VALUES(1, NULL), (2, 'null'), (3, '{"a":[0,"雪",null]}'),
                (4, '{"a":[]}'), (5, '{"a":false}'), (6, '[0,1,2]'), (7, '{}');
            CREATE TABLE pairs(x INTEGER,y INTEGER,r REAL,id INTEGER PRIMARY KEY);
            CREATE INDEX pair_key ON pairs(y);
            INSERT INTO pairs VALUES (9223372036854775807,1,2,1),(-9223372036854775808,-1,3,2),
                (0,0,0,3),(3,2,1.5,4),(1,NULL,3,5),(NULL,2,-2,6),(7,2,NULL,7);
            CREATE TABLE jobs(pk INTEGER PRIMARY KEY,priority INTEGER,title TEXT);
            CREATE INDEX queue ON jobs(priority DESC);
            INSERT INTO jobs VALUES(-7,2,'雪'),(1,2,'x'),(2,NULL,'a'),(3,2,'雪'),(4,2,NULL),(5,3,'x');
            CREATE TABLE ties(k);
            CREATE INDEX descending_keys ON ties(k DESC);
            INSERT INTO ties VALUES (NULL),(3.0),(3),(4),(4.0),('a');
            CREATE TABLE mixed_groups(k INTEGER);
            INSERT INTO mixed_groups VALUES (NULL),(1),('unknown'),(x'3132');
            CREATE TABLE cutoffs(id INTEGER PRIMARY KEY, x INTEGER, r REAL);
            INSERT INTO cutoffs VALUES(1,NULL,NULL),(2,0,0),(3,1,1.5),(4,-1,-1.5),
                (5,9007199254740992,9007199254740992),(6,9007199254740993,9007199254740993),
                (7,-9223372036854775808,-9223372036854775808),(8,9223372036854775807,9223372036854775807);
            CREATE TABLE prices(id INTEGER PRIMARY KEY, k INTEGER, amount NUMERIC(10,2), r REAL);
            INSERT INTO prices VALUES(1,1,2.50,1e16),(2,1,2,1),(3,1,2.50,-1e16),(4,2,NULL,NULL),
                                     (5,3,7,3),(6,3,1,3),(7,4,'free',1e999);
            CREATE TABLE readings(id INTEGER PRIMARY KEY, k INTEGER, v TEXT);
            INSERT INTO readings VALUES(1,1,'01'),(2,1,'1'),(3,1,NULL),(4,1,'01'),(5,2,'3.5 kg'),(6,2,'n/a'),
                (7,2,'2e2'),(8,2,x'2d37ff'),(9,3,'9223372036854775807'),(10,3,'1'),
                (11,4,'1e500'),(12,4,'42'||char(0)||'x'),(13,4,'1.234567890123456789');
            CREATE TABLE totals(i INTEGER PRIMARY KEY, v);
            INSERT INTO totals VALUES (1,-9223372036854775808),(2,9223372036854775807),(3,1),(4,0.5),
                (5,-9223372036854775808),(6,9223372036854775807),(7,1),(8,NULL);
            CREATE TABLE keyed(value TEXT, k INTEGER PRIMARY KEY DESC) WITHOUT ROWID;""")
        db.executemany("INSERT INTO sample VALUES(?,?,?,?,?,?,?)",
                       [(i, v, v, v, v, v, i) for i, v in enumerate(values)])
        db.executemany("INSERT INTO keyed VALUES(?,?)", [(v, i) for i, v in enumerate(values)])
        places = [None, "", "0", "A", "a", "a ", "a\0b", "a\0c", "CA", "SP", "É", "é", "雪🪐", "甲"*800]
        db.executemany("INSERT INTO regions VALUES(?,?,?)",
                       [(i, state, places[(i*i)%len(places)]) for i, state in enumerate(places*3 + places[2:8])])
        db.executemany("INSERT INTO names VALUES(?,?)",
                       list(enumerate([None, "", "A", "a\0b", "a\0c", "É", "é", "雪🪐", "Snow", "Snowball"])))
        db.commit()
        # SQLAlchemy 2.0.41 SQLite dialect, select(notes).order_by(owner_id, id).offset(2).
        offset_only = ("SELECT notes.id, notes.owner_id, notes.body \n"
                       "FROM notes ORDER BY notes.owner_id, notes.id\n LIMIT ? OFFSET ?")
        cases = [("SELECT id FROM names WHERE label LIKE ? ORDER BY id", [pattern])
                 for pattern in ("_", "A\0b", "é", "雪_", "%ow%", "", None)]
        cases.extend([
            ("PRAGMA table_info(notes)", []),
            ("PRAGMA main.table_xinfo('NOTES')", []),
            ("PRAGMA table_info([note_sizes])", []),
            ('PRAGMA table_xinfo("note_sizes")', []),
            ("PRAGMA table_info(note_keys)", []),
            ("PRAGMA table_xinfo(note_keys)", []),
            ("PRAGMA table_info(no_such_table)", []),
            ("PRAGMA table_xinfo(no_such_table)", []),
            ("PRAGMA table_info(sample)", []),
            ("PRAGMA table_xinfo(sample)", []),
            ("SELECT ?1,id FROM sample ORDER BY id LIMIT 2", ["x"]),
            ("SELECT ?2,?1,?2,?,?001", [b"\0x", "雪", None]),
            ("SELECT ?3,?1,?", [2**63-1, None, -2**63, b""]),
            ("SELECT ?,?1,?2,?", [1, 2, 3]),
            ("SELECT '?999''?0' AS [??1],?01 AS [?2]", ["ok"]),
            ("SELECT id,body FROM notes WHERE owner_id=?1 OR id=?1 ORDER BY id LIMIT ?2", [7, 2]),
            ("SELECT id FROM notes WHERE owner_id=?2 AND id>?1 ORDER BY id LIMIT ?", [1, 7, 2]),
            ("SELECT id FROM notes WHERE owner_id=?2 AND id>?1 ORDER BY id LIMIT ?", [4, 7, 2]),
            ("SELECT id FROM (SELECT id FROM notes WHERE owner_id=?2) AS n WHERE id>?1 ORDER BY id", [1, 7]),
            ("SELECT id FROM notes WHERE id=?2 UNION ALL SELECT id FROM notes WHERE id=?1 LIMIT ?2", [1, 2]),
            (offset_only, [-1, 2]),
            (offset_only, [-1, 4]),
            (offset_only, [-2**63, 2**63-1]),
            ("SELECT id FROM notes ORDER BY id DESC LIMIT ?, ?", [1, -1]),
            ("SELECT id FROM notes ORDER BY id LIMIT ?, -1", [1]),
            ("SELECT id FROM notes ORDER BY id LIMIT -1 OFFSET ?", [2]),
            ("SELECT count(*) FROM notes LIMIT ? OFFSET ?", [-1, 1]),
            ("SELECT id FROM notes ORDER BY id LIMIT ?", [-2]),
            ("SELECT id FROM notes UNION ALL SELECT id FROM notes ORDER BY id LIMIT ?", [-1]),
            ("WITH RECURSIVE seq(x) AS (VALUES(?) UNION ALL SELECT x+1 FROM seq WHERE x<?), "
             "scaled(y) AS (SELECT x*? FROM seq), labeled(z) AS (SELECT printf('v=%d',y) FROM scaled) "
             "SELECT z FROM labeled", [1, 3, 10]),
            ("WITH q AS MATERIALIZED (SELECT id,x,r FROM pairs WHERE id>? ORDER BY id LIMIT ?) "
             "SELECT x*? AS scaled,?-r AS diff,?/x AS ratio FROM q ORDER BY id", [0, 7, 2, 10, 4]),
            ("SELECT ?-n AS delta,n%? AS rem FROM (SELECT id AS n FROM pairs WHERE id>?) q "
             "ORDER BY delta LIMIT ? OFFSET ?", [100, 3, 1, 4, 1]),
            ("WITH q AS (SELECT r,id FROM pairs) SELECT r*? AS product,?/r AS ratio FROM q ORDER BY id",
             [None, 0]),
            ("WITH seq(x) AS (VALUES(?) UNION ALL SELECT x+? FROM seq WHERE x<? "
             "UNION ALL SELECT x+? FROM seq WHERE x<?) SELECT x FROM seq", [0, 1, 2, 10, 20]),
            ("WITH RECURSIVE q(n,d) AS (VALUES(?,0) UNION ALL SELECT child,d+1 FROM edge "
             "JOIN q ON edge.parent=q.n WHERE q.d<?), levels(depth,people) AS MATERIALIZED "
             "(SELECT d,count(*) FROM q GROUP BY d), large(level,size) AS NOT MATERIALIZED "
             "(SELECT depth,people FROM levels WHERE people>=? ORDER BY people DESC,depth LIMIT ?) "
             "SELECT level,size FROM large ORDER BY level LIMIT ? OFFSET ?", [1, 4, 2, 3, 2, 1]),
            ("WITH q AS (SELECT id,raw FROM sample ORDER BY id LIMIT ?), "
             "p AS MATERIALIZED (SELECT id,raw FROM q ORDER BY id DESC LIMIT ? OFFSET ?), "
             "r AS (SELECT id,raw FROM p WHERE id>=?) SELECT raw FROM r ORDER BY id", [10, 8, 1, 1]),
            ("WITH RECURSIVE q(n,d) AS (VALUES(?,0) UNION ALL SELECT child,d+1 FROM edge "
             "JOIN q ON edge.parent=q.n WHERE q.d<?), levels(depth,people) AS MATERIALIZED "
             "(SELECT d,count(*) FROM q GROUP BY d) SELECT depth,people FROM levels ORDER BY depth LIMIT ? OFFSET ?",
             [1, 4, 3, 1]),
            ("WITH q(n) AS MATERIALIZED (VALUES(?) UNION SELECT child FROM edge JOIN q ON edge.parent=q.n), "
             "page AS NOT MATERIALIZED (SELECT n FROM q ORDER BY n LIMIT ? OFFSET ?) "
             "SELECT n FROM page WHERE n>? ORDER BY n DESC", [1, 3, 1, 2]),
            ("WITH q(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM q WHERE n<?), "
             "summary(total) AS (SELECT count(*) FROM q) SELECT total FROM summary", [1, 100]),
            ("WITH q AS MATERIALIZED (SELECT id FROM sample WHERE id=?) SELECT * FROM q", [1]),
            ("WITH q AS MATERIALIZED (SELECT id,raw FROM sample ORDER BY id LIMIT ? OFFSET ?) "
             "SELECT raw FROM q ORDER BY id DESC", [10, 0]),
            ("WITH q AS NOT MATERIALIZED (SELECT id,state FROM regions ORDER BY id LIMIT ? OFFSET ?), "
             "p AS MATERIALIZED (SELECT id FROM q WHERE state=? LIMIT ?) SELECT id FROM p ORDER BY id",
             [35, 1, "a\0b", 3]),
            ("WITH RECURSIVE seq(n) AS MATERIALIZED (VALUES(?) UNION ALL SELECT n+1 FROM seq WHERE n<?) "
             "SELECT n FROM seq WHERE n>=? LIMIT ? OFFSET ?", [-4, 6, 0, 3, 1]),
            ("WITH q AS MATERIALIZED (SELECT id,state FROM regions ORDER BY id LIMIT ? OFFSET ?), "
             "p AS NOT MATERIALIZED (SELECT id,city FROM regions ORDER BY id DESC LIMIT ?) "
             "SELECT p.id,q.state FROM p LEFT JOIN q ON p.id=q.id WHERE p.id>? ORDER BY p.id", [30, 14, 8, 41]),
            ("WITH RECURSIVE q(n) AS MATERIALIZED (VALUES(?) UNION ALL SELECT n+1 FROM q WHERE n<?) "
             "SELECT q.n,f.name FROM q LEFT JOIN folders f ON q.n=f.id ORDER BY q.n", [-2, 1]),
            ("WITH page AS NOT MATERIALIZED (SELECT id,state FROM regions WHERE state=? ORDER BY id LIMIT ?) "
             "SELECT a.id,b.id FROM page a JOIN page b USING(state) ORDER BY a.id,b.id", ["a\0b", 3]),
            ("WITH page AS (SELECT id,state,city FROM regions ORDER BY id LIMIT ? OFFSET ?) "
             "SELECT a.id,b.city FROM page a LEFT JOIN page b ON a.state IS b.state AND b.id>? "
             "WHERE a.id<? ORDER BY a.id,b.id", [32, 0, 5, 16]),
            ("WITH page AS (SELECT id,state FROM regions WHERE state=? ORDER BY id LIMIT ?) "
             "SELECT a.id,b.id FROM page a JOIN page b USING(state) ORDER BY a.id,b.id", ["a\0b", 3]),
            # SQLAlchemy's nested relationship load. The first edge repeats
            # (1,2), so the returned label for node 4 must appear three times.
            ("SELECT t.id AS tag,t.label AS label,q.k AS item FROM "
             "(SELECT i.id AS k FROM names i,edge o WHERE ?=o.parent AND i.id=o.child) AS q "
             "JOIN edge l ON q.k=l.parent JOIN names t ON t.id=l.child ORDER BY t.id,q.k", [1]),
            ("WITH x AS (SELECT id FROM sample WHERE id=?) SELECT * FROM x a JOIN x b USING(id)", [2]),
            ("WITH q(k) AS (VALUES(?),(?),(?)) SELECT count(*) FROM q a JOIN q b USING(k)", [1, 1, None]),
            ("WITH tree(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT f.id,t.d+1 FROM tree t "
             "JOIN folders f ON t.n=f.parent WHERE t.d<=?) SELECT a.n,b.d FROM tree a "
             "JOIN tree b ON a.n=b.n WHERE a.d=? ORDER BY a.n,b.d LIMIT ? OFFSET ?", [-9, 0, 1, 1, 5, 0]),
            ("WITH seq(n) AS (VALUES(?) UNION ALL SELECT (n+1)%3 FROM seq LIMIT ?) "
             "SELECT a.n,count(*) FROM seq a JOIN seq b ON a.n=b.n GROUP BY a.n ORDER BY a.n", [0, 10]),
            ("WITH RECURSIVE tree(n,d) AS (VALUES(?,0) UNION ALL SELECT f.id,t.d+1 FROM tree t "
             "JOIN folders f ON t.n=f.parent WHERE t.d<=?) SELECT f.name,t.d FROM tree t "
             "JOIN folders f ON t.n=f.id ORDER BY t.d,f.id LIMIT ? OFFSET ?", [-9, 1, 3, 1]),
            ("WITH tree(n,d) AS (VALUES(?,0),(?,0) UNION SELECT f.id,t.d+1 FROM folders f "
             "JOIN tree t ON t.n=f.parent WHERE t.d<?) SELECT f.name,t.d FROM folders f "
             "LEFT JOIN tree t ON t.n=f.id ORDER BY f.id,t.d", [-9, 0, 2]),
            ("WITH seq(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM seq WHERE n<?) "
             "SELECT seq.n,f.name FROM seq LEFT JOIN folders f ON f.id=seq.n ORDER BY seq.n", [-2, 1]),
            ("WITH p(n,d) AS (VALUES(?,0) UNION SELECT child,d+1 FROM edge JOIN p ON edge.parent=p.n "
             "WHERE ?>=p.d ORDER BY 2,1 LIMIT ? OFFSET ?) SELECT n,d FROM p", [1, 2**63 - 1, 6, 2]),
            ("WITH p(n,d) AS (VALUES(?,0) UNION ALL SELECT child,d+1 FROM edge JOIN p ON edge.parent=p.n "
             "WHERE d<=? ORDER BY 2,1) SELECT n,d FROM p", [1, -2**63]),
            ("WITH p(n,d) AS (VALUES(?,0) UNION SELECT f.parent,p.d+1 FROM folders f JOIN p ON f.id=p.n "
             "WHERE ?>d AND f.parent IS NOT NULL ORDER BY 2,1) SELECT n,d FROM p", [0, 2]),
            ("WITH p(n,d) AS (VALUES(?,0),(?,0) UNION SELECT child,d+1 FROM edge JOIN p "
             "ON edge.parent=p.n WHERE p.d<? ORDER BY 2,1) SELECT n,d FROM p", [1, 1, 5]),
            ("WITH p(n,d) AS (VALUES(?,0),(?,0) UNION SELECT child,d+1 FROM edge JOIN p "
             "ON edge.parent=p.n ORDER BY 2 DESC,1 LIMIT ? OFFSET ?) SELECT * FROM p", [1, 4, 6, 1]),
            ("WITH p(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT child,d+1 FROM edge JOIN p "
             "ON edge.parent=p.n ORDER BY 1 LIMIT ? OFFSET ?) SELECT n,d FROM p", [1, 2, 4, 1]),
            ("WITH p(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT child,d+1 FROM edge JOIN p "
             "ON edge.parent=p.n ORDER BY 1,2 DESC LIMIT ? OFFSET ?) SELECT n,d FROM p", [1, 2, 4, 1]),
            ("WITH p(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT child,d+1 FROM edge JOIN p "
             "ON edge.parent=p.n LIMIT ? OFFSET ?) SELECT n,d FROM p", [3, 2, 10, 1]),
            ("WITH p(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT child,d+1 FROM edge JOIN p "
             "ON edge.parent=p.n WHERE p.d<? ORDER BY 2 DESC) SELECT * FROM p", [3, 2, 3]),
            ("WITH p(n,d) AS (VALUES(?,0),(?,0) UNION ALL SELECT child,d+1 FROM edge JOIN p "
             "ON edge.parent=p.n ORDER BY 2 LIMIT ?) SELECT n,d FROM p", [2, 2, 7]),
            ("WITH p(n,d) AS (VALUES(?,0) UNION ALL SELECT e.child,t.d+1 FROM p t JOIN edge e ON t.n=e.parent "
             "WHERE t.d<? ORDER BY 2,1) SELECT n,d FROM p", [1, 3]),
            ("WITH p(n,d) AS (VALUES(?,0) UNION ALL SELECT child,d+1 FROM edge JOIN p ON edge.parent=p.n "
             "ORDER BY 2 DESC,1 DESC LIMIT ? OFFSET ?) SELECT * FROM p", [1, 9, 3]),
            ("WITH p(n) AS (VALUES(?) UNION ALL SELECT e.child FROM p AS t JOIN edge e ON t.n=e.parent "
             "ORDER BY 1 DESC LIMIT ? OFFSET ?) SELECT n FROM p", [1, 12, 2]),
            ("WITH p(n) AS (VALUES(?) UNION SELECT e.child FROM p t INNER JOIN edge AS e ON e.parent=t.n) "
             "SELECT n FROM p ORDER BY n", [1]),
            ("WITH path(node) AS (VALUES(?) UNION SELECT child FROM edge JOIN path ON edge.parent=path.node) "
             "SELECT node FROM path", [1]),
            ("SELECT id,state,city FROM (SELECT id,state,city FROM regions) q "
             "WHERE NOT (q.state<city OR city IS NULL) ORDER BY id LIMIT ?", [12]),
            ("WITH q AS (SELECT id,raw FROM sample ORDER BY id LIMIT ?) "
             "SELECT id,raw FROM q WHERE typeof(q.raw) IN (?,?) ORDER BY id", [18, "blob", "null"]),
            ("SELECT id,r FROM (SELECT id,r FROM pairs) q WHERE typeof(r)=? ORDER BY id", ["real"]),
            ("SELECT id,raw FROM sample WHERE typeof(raw)<>? ORDER BY id", ["text"]),
            ("WITH q AS (SELECT id,raw FROM sample ORDER BY id LIMIT ?) "
             "SELECT id,raw FROM q WHERE length(raw)<=? AND octet_length(raw)>? ORDER BY id", [18, 2, 2]),
            ("SELECT id,b FROM (SELECT id,b FROM sample) q WHERE NOT (octet_length(q.b) BETWEEN ? AND ?) "
             "ORDER BY id LIMIT ?", [2, 5, 6]),
            ("SELECT id,length(raw),octet_length(raw) FROM sample WHERE octet_length(raw)>=? ORDER BY id", [1]),
            ("WITH q AS (SELECT id,state,city FROM regions ORDER BY id LIMIT ?) "
             "SELECT id,state FROM q WHERE like(q.city,state) IS NULL OR glob(?,state)=? ORDER BY id", [48, "a*", 1]),
            ("SELECT id,city FROM (SELECT id,state,city FROM regions) q "
             "WHERE NOT like(concat(?,state,?),city) ORDER BY id LIMIT ?", ["%", "%", 12]),
            ("WITH q AS (SELECT id,state,city FROM regions ORDER BY id LIMIT ?) "
             "SELECT id,state FROM q WHERE state LIKE concat(?,q.city,?) ORDER BY id LIMIT ?", [48, "%", "%", 12]),
            ("SELECT id,city FROM (SELECT id,state,city FROM regions) q "
             "WHERE city NOT GLOB concat(NULL,state,?) ORDER BY id LIMIT ?", ["*", 12]),
            ("WITH q AS (SELECT id,state,city FROM regions ORDER BY id LIMIT ?) "
             "SELECT id,state FROM q WHERE state LIKE q.city ORDER BY id", [48]),
            ("SELECT id FROM (SELECT id,state,city FROM regions) q "
             "WHERE city NOT GLOB state ORDER BY id LIMIT ?", [12]),
            ("WITH q AS (SELECT id,x,y,r FROM pairs ORDER BY id LIMIT ?) "
             "SELECT id,x FROM q WHERE x IN (NULL,y,q.r,?) ORDER BY id", [7, 1]),
            ("SELECT id,city FROM (SELECT id,state,city FROM regions) q "
             "WHERE city IN (?,q.state,NULL) ORDER BY id LIMIT ?", ["a\0b", 12]),
            ("WITH q AS (SELECT id,parent FROM folders) SELECT id FROM q "
             "WHERE id NOT IN (parent,?) ORDER BY id", [0]),
            ("WITH q AS (SELECT id,state,city FROM regions ORDER BY id LIMIT ?) "
             "SELECT id FROM q WHERE state BETWEEN city AND ? ORDER BY id", [48, "a\0c"]),
            ("SELECT id,city FROM (SELECT id,state,city FROM regions) q "
             "WHERE city NOT BETWEEN ? AND state ORDER BY id LIMIT ?", [None, 10]),
            ("WITH q AS (SELECT id,x,y,r FROM pairs ORDER BY id LIMIT ?) "
             "SELECT id,x FROM q WHERE x BETWEEN y AND q.r ORDER BY id", [7]),
            ("SELECT id,r FROM (SELECT id,x,y,r FROM pairs) q WHERE r NOT BETWEEN ? AND x ORDER BY id", [None]),
            ("WITH q AS (SELECT id,parent,name FROM folders) SELECT name FROM q "
             "WHERE id BETWEEN parent AND ? ORDER BY id", [5]),
            ("WITH q AS (SELECT id,parent,name FROM folders ORDER BY id LIMIT ?) "
             "SELECT name FROM q WHERE parent<q.id AND id>=? ORDER BY id", [6, -1]),
            ("SELECT id,r FROM (SELECT id,x,r FROM pairs) q WHERE NOT (x<r OR x IS NULL) ORDER BY id LIMIT ?", [7]),
            ("WITH q AS (SELECT id,x,y FROM pairs) SELECT id FROM q WHERE x IS DISTINCT FROM y ORDER BY id LIMIT ?", [7]),
            ("WITH q AS (SELECT id,parent,name FROM folders ORDER BY id LIMIT ?) "
             "SELECT name FROM q WHERE NOT (parent=? OR id BETWEEN ? AND ?) ORDER BY id",
             [6, -9, 0, 5]),
            ("SELECT id,r FROM (SELECT id,x,r FROM pairs) q WHERE NOT (x IN (?,NULL) AND NOT r>?) "
             "ORDER BY id", [1, 1]),
            ("WITH q AS (SELECT id,parent,name FROM folders ORDER BY id LIMIT ?) "
             "SELECT name FROM q WHERE (parent IS NULL OR id BETWEEN ? AND ?) AND parent<? ORDER BY id",
             [6, -1, 5, 0]),
            ("SELECT id,r FROM (SELECT id,x,r FROM pairs) q WHERE ((x%?)=? AND r>? OR r IS NULL) "
             "AND (id<? OR r>?) ORDER BY id", [2, 1, 1, 4, 0]),
            ("WITH q AS (SELECT id,parent,name FROM folders ORDER BY id LIMIT ?) "
             "SELECT name FROM q WHERE parent IS NULL OR id BETWEEN ? AND ? AND parent<? ORDER BY id",
             [6, -1, 5, 0]),
            ("SELECT id,r FROM (SELECT id,x,r FROM pairs) q WHERE x%?=? AND r>? OR r IS NULL ORDER BY id",
             [2, 1, 1]),
            ("WITH q AS (SELECT id,parent,name FROM folders ORDER BY id LIMIT ?) "
             "SELECT name FROM q WHERE ?-parent>? ORDER BY id/? DESC,id LIMIT ?", [6, 1, 0, 2, 3]),
            ("SELECT id,r FROM (SELECT id,x,r FROM pairs) q WHERE q.x/q.r IS NULL ORDER BY id LIMIT ?", [7]),
            ("WITH q AS (SELECT id,parent,name FROM folders ORDER BY id LIMIT ?) "
             "SELECT name FROM q WHERE id>? ORDER BY ?-q.parent NULLS LAST,id LIMIT ?", [6, -10, 2, 5]),
            ("SELECT name,id/? AS k FROM (SELECT name,id,parent FROM folders) q "
             "ORDER BY id/? DESC,parent-id,id", [2, -3]),
            ("WITH q(n) AS (VALUES(?) UNION SELECT f.id FROM folders f JOIN q ON f.parent=q.n) "
             "SELECT n FROM q ORDER BY n", [-9]),
            ("WITH q(n) AS (VALUES(?) UNION SELECT f.parent FROM folders f JOIN q ON f.id=q.n "
             "WHERE f.parent IS NOT NULL) SELECT n FROM q ORDER BY n", [2**63 - 1]),
            ("WITH q(n) AS (VALUES(?) UNION SELECT f.id FROM folders f JOIN q ON f.parent=q.n "
             "ORDER BY 1 LIMIT ? OFFSET ?) SELECT n FROM q", [5, 2, 1]),
            ("WITH q(n) AS (VALUES(?) UNION SELECT dst FROM routes JOIN q ON routes.src=q.n) "
             "SELECT n FROM q ORDER BY n", [1]),
            ("WITH q(n) AS (VALUES(?) UNION SELECT src FROM routes JOIN q ON routes.dst=q.n ORDER BY 1 DESC "
             "LIMIT ? OFFSET ?) SELECT n FROM q", [4, 3, 1]),
            ("WITH RECURSIVE path(node) AS (VALUES(?) UNION SELECT e.parent FROM edge e JOIN path p "
             "ON p.node=e.child ORDER BY 1 DESC LIMIT ? OFFSET ?) SELECT * FROM path", [4, 3, 1]),
            ("WITH path(node) AS (VALUES(?),(?) UNION SELECT child FROM edge JOIN path ON edge.parent=path.node) "
             "SELECT count(*),min(node),max(node) FROM path", [1, 2**63 - 1]),
            ("WITH path(node) AS (VALUES(?) UNION SELECT child FROM edge JOIN path ON edge.parent=path.node) "
             "SELECT node FROM path WHERE node>? ORDER BY node LIMIT ?", [1, 2, 2]),
            ("WITH q(n) AS (VALUES(?) UNION SELECT (n+?)%? FROM q UNION SELECT (n-?)%? FROM q "
             "ORDER BY 1 DESC LIMIT ? OFFSET ?) SELECT * FROM q", [0, 2, 9, 3, 7, 8, 2]),
            ("WITH q AS (SELECT ? AS n UNION ALL SELECT a.n+? FROM q a UNION ALL SELECT b.n-? AS other "
             "FROM q b ORDER BY other LIMIT ?) SELECT count(*),min(n),max(n),sum(n) FROM q", [5, 1, 1, 7]),
            ("WITH q(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM q UNION ALL SELECT n+2 FROM q LIMIT ?) "
             "SELECT n FROM q", [2**63 - 2, 1]),
            ("WITH q(n) AS (VALUES(?) UNION SELECT (n+?)%? FROM q) SELECT n FROM q", [1, 1, 10]),
            ("WITH q AS (SELECT ? AS n UNION SELECT (n-?)%? FROM q) SELECT * FROM q", [-7, 2, -9]),
            ("WITH q(n) AS (VALUES(?),(?),(?) UNION SELECT (n+?)%? FROM q ORDER BY 1 DESC "
             "LIMIT ? OFFSET ?) SELECT n FROM q", [3, 1, 3, 1, 6, 4, 1]),
            ("WITH q(n) AS (VALUES(?) UNION ALL SELECT (n+?)%? FROM q LIMIT ?) SELECT n FROM q", [1, 1, 3, 10]),
            ("WITH q(n) AS (VALUES(?) UNION SELECT (n+0)%? FROM q) SELECT n FROM q", [-2**63, -1]),
            ("WITH q(n) AS (VALUES(0),(?) UNION ALL SELECT n+1 FROM q ORDER BY 1 LIMIT 2) SELECT n FROM q", [1]),
            ("WITH seq(x) AS (VALUES(?),(?) UNION ALL SELECT x+? FROM seq WHERE x<?) "
             "SELECT count(*),min(x),max(x),sum(x) FROM seq", [0, 1, 2, 999998]),
            ("WITH seq(x) AS (VALUES(?),(?) UNION ALL SELECT x+1 FROM seq WHERE x<? ORDER BY 1 DESC "
             "LIMIT ? OFFSET ?) SELECT x FROM seq", [5, 1, 7, 6, 2]),
            ("WITH seq(x) AS (VALUES(?),(?) UNION ALL SELECT x-1 FROM seq ORDER BY 1 LIMIT ?) "
             "SELECT count(*),min(x),max(x),sum(x) FROM seq", [-2**63, 2, 1]),
            ("WITH seq(x) AS (VALUES(?),(?),(?) UNION ALL SELECT x+? FROM seq WHERE x<? LIMIT ? OFFSET ?) "
             "SELECT x FROM seq", [1, 10, 1, 1, 5, 5, 2]),
            ("WITH seq AS (SELECT ? AS tick UNION ALL SELECT ? UNION ALL SELECT tick-? FROM seq WHERE tick>?) "
             "SELECT * FROM seq", [7, 4, 2, 0]),
            ("WITH seq(x) AS (VALUES(?),(?) UNION ALL SELECT x+1 FROM seq LIMIT ?) "
             "SELECT x FROM seq", [0, 2**63 - 1, 3]),
            ("WITH seq(x) AS (VALUES(?),(?) UNION ALL SELECT x+1 FROM seq LIMIT ?) "
             "SELECT x FROM seq", [0, 2**63 - 1, 0]),
            ("WITH seq(x) AS (SELECT ? UNION ALL SELECT seq.x+1 FROM seq WHERE seq.x<? "
             "ORDER BY seq.x+1 DESC) SELECT * FROM seq", [1, 5]),
            ("WITH seq(x) AS (VALUES(?) UNION ALL SELECT s.x+? FROM seq AS s WHERE s.x<? "
             "LIMIT ? OFFSET ?) SELECT x FROM seq ORDER BY x DESC", [-10, 3, 5, 3, 1]),
            ("WITH seq AS (SELECT ? AS n UNION ALL SELECT s.n-2 FROM seq s WHERE s.n>? "
             "ORDER BY s.n-2) SELECT n FROM seq", [2**63 - 1, 2**63 - 6]),
            ("WITH seq AS (SELECT ? AS tick UNION ALL SELECT tick+? FROM seq WHERE tick<?) "
             "SELECT * FROM seq", [-3, 2, 5]),
            ("WITH RECURSIVE seq(x) AS (SELECT ? AS seed UNION ALL SELECT x-? AS delta FROM seq "
             "WHERE x>=? ORDER BY delta LIMIT ? OFFSET ?) SELECT x FROM seq WHERE x>? ORDER BY x",
             [15, 2, 0, 6, 1, 4]),
            ("WITH seq(x) AS (SELECT ? AS seed UNION ALL SELECT x+1 FROM seq ORDER BY seed LIMIT ?) "
             "SELECT * FROM seq", [2**63 - 1, 1]),
            ("WITH seq(x) AS (SELECT ? UNION ALL SELECT x+1 FROM seq LIMIT ?) SELECT * FROM seq", [0, 0]),
            ("WITH seq(x) AS (VALUES(?) UNION ALL SELECT x+? FROM seq LIMIT ? OFFSET ?) "
             "SELECT x FROM seq", [1, 1, 5, 5]),
            ("WITH RECURSIVE seq(x) AS (VALUES(?) UNION ALL SELECT x-? FROM seq WHERE x>=? LIMIT ?,?) "
             "SELECT x FROM seq WHERE x>=? ORDER BY x LIMIT ? OFFSET ?", [15, 2, 0, 1, 6, 3, 2, 1]),
            ("WITH seq(x) AS (VALUES(?) UNION ALL SELECT x+1 FROM seq LIMIT ? OFFSET ?) "
             "SELECT x AS tick FROM seq", [1, 0, 3]),
            ("WITH seq(x) AS (VALUES(?) UNION ALL SELECT x+1 FROM seq LIMIT ? OFFSET ?) "
             "SELECT x FROM seq", [1, 1, 999999]),
            ("WITH RECURSIVE q(n) AS (VALUES(?) UNION ALL SELECT n+? FROM q WHERE n<?) "
             "SELECT n AS tick FROM q WHERE n>=? ORDER BY tick DESC LIMIT ? OFFSET ?", [-7, 3, 9, 0, 3, 1]),
            ("WITH q(n) AS (VALUES(?) UNION ALL SELECT n-? FROM q WHERE n>=?) SELECT n FROM q", [7, 2, -3]),
            ("WITH RECURSIVE q(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM q WHERE n<?) "
             "SELECT count(*) AS total FROM q", [1, 65537]),
            ("WITH RECURSIVE q(n) AS (VALUES(?) UNION ALL SELECT n+? FROM q WHERE n<?) SELECT * FROM q",
             [-(2**63), 2**63-1, 0]),
            ("SELECT * FROM named WHERE id>=? ORDER BY id", [0]),
            ("SELECT v.title,v.key FROM visible AS v WHERE v.key>=? ORDER BY v.key LIMIT ?", [3, 5]),
            ("SELECT title FROM visible WHERE key>? ORDER BY key", [99]),
            ("SELECT count(*) AS total FROM named WHERE id<?", [5]),
            ("SELECT id,label FROM names WHERE label IN (SELECT s FROM sample WHERE id>=?) ORDER BY id", [1]),
            ("SELECT id,label FROM names WHERE label NOT IN (SELECT s FROM sample WHERE id>=?) ORDER BY id", [0]),
            ("SELECT id,label FROM names WHERE label NOT IN (SELECT s FROM sample WHERE id>?) ORDER BY id", [80]),
            ("SELECT id,b FROM sample WHERE b IN (SELECT raw FROM sample WHERE id>=?) ORDER BY id", [1]),
            ("SELECT id,raw FROM sample WHERE raw NOT IN (SELECT b FROM sample WHERE id>=?) ORDER BY id", [4]),
            ("SELECT id,s FROM sample WHERE insensitive IN (SELECT label FROM names WHERE id>=?) ORDER BY id", [1]),
            ("SELECT id,s FROM sample WHERE trimmed IN (SELECT label FROM names WHERE label=?) ORDER BY id", ["a\0b"]),
            ("SELECT count(*) FROM sample WHERE s IN (SELECT label FROM names WHERE label=?)", ["a\0b"]),
            ("SELECT id FROM names WHERE label IN (SELECT s FROM sample WHERE b=?) ORDER BY id LIMIT ?", [b"a\0b", 2]),
            # SQLite can scan the words index in text order. Define the ID
            # order inside each input before taking a page across both.
            ("SELECT ? AS src,id,s FROM (SELECT id,s FROM sample WHERE s IN "
             "(SELECT label FROM names WHERE id>?) ORDER BY id) a UNION ALL "
             "SELECT ?,id,label FROM (SELECT id,label FROM names WHERE label IN "
             "(SELECT s FROM sample WHERE id>?) ORDER BY id) b LIMIT ? OFFSET ?",
             ["sample", 0, "names", 1, 5, 4]),
            ("SELECT ? AS source,id,raw,? AS batch FROM sample WHERE id<=? UNION ALL "
             "SELECT ?,id,label,? FROM names WHERE id>=? LIMIT ? OFFSET ?",
             ["a\0b", b"\0\xff", 2, b"", "雪", 7, 4, 1]),
            ("SELECT ? AS tag,id FROM sample WHERE id>? UNION ALL SELECT ?,id FROM names WHERE id<?",
             ["invisible", 90, None, 0]),
            ("SELECT ?,?,NULL,x'ff',x'',-9223372036854775808,1.0,? FROM sample WHERE id=?",
             [b"", "it'\0s", 2**63-1, 2]),
            ("SELECT ? AS tag,id,? AS tag FROM names ORDER BY tag,id DESC LIMIT ?", [b"", None, 4]),
            ("SELECT DISTINCT ? AS tag,k,?,? FROM prices ORDER BY 1,k", [b"\0x", "hi", b"hi"]),
            ("SELECT ? AS kind,k,count(*) FROM prices GROUP BY k ORDER BY k", ["total"]),
            ("SELECT ? AS kind,count(*),?,sum(n) FROM sample WHERE id>?", ["empty", -2**63, 90]),
            ("SELECT ? AS kind,count(*),? FROM sample WHERE s=?", ["hit", b"\0"*9, "a\0b"]),
            ("SELECT ? AS tag,count(*) AS n,?,count(*)+? FROM sample ORDER BY n,tag",
             ["雪\0𐐀", b"\xff\0", 8]),
            ("SELECT ?,count(*),?,? FROM sample WHERE id>? LIMIT ? OFFSET ?", [None, -2**63, b"", 999, 1, 0]),
            ("SELECT ? AS tag,count(*) FROM sample LIMIT ?,?", [b"A"*8192, 1, 2]),
            ("SELECT ?,count(*),? FROM sample WHERE id>=? UNION ALL SELECT ?,count(*),? FROM names "
             "ORDER BY 2,1 LIMIT ?", [b"\0", "first", 0, 2**63-1, None, 2]),
            ("SELECT y,sum(id>?) AS hits,count(id>?) AS known FROM pairs INDEXED BY pair_key "
             "GROUP BY y ORDER BY y", [3, 3]),
            ("SELECT y,sum(id>?),count(id>?) FROM pairs NOT INDEXED GROUP BY y ORDER BY y DESC", [None, None]),
            ("SELECT y,sum(id>=?) FILTER (WHERE id<?),count(y=?) FILTER (WHERE id>?) FROM pairs "
             "WHERE y IN (?,?,?) AND id>? GROUP BY y ORDER BY y", [5, 6, 2, 4, 1, 2, 1, 0]),
            ("SELECT y,count(id=?)-sum(id=?),sum(y=id) FROM pairs GROUP BY y "
             "HAVING count(y>?)>=? ORDER BY sum(id>?) DESC,y", [2, 2, 0, 1, 2]),
            ("SELECT sum(x>?),count(x<=?),sum(r>?) FROM cutoffs", [2**53, -2**63, 2**53]),
            ("SELECT sum(x BETWEEN ? AND ?),count(x IN (?,NULL)),sum(x IS ?) "
             "FROM (SELECT x FROM cutoffs WHERE id>?) q", [-1, 1, 0, None, 1]),
            ("SELECT sum(label LIKE ?),count(label GLOB ?) FROM names", ["a%", "Sn*"]),
            ("SELECT count(raw=?),sum(raw IS ?) FROM sample", [b"7", b"7"]),
            ("SELECT sum(id>?) FILTER (WHERE id>?),count(id>?) FROM pairs WHERE id<?", [0, 8, 2, 0]),
            ("SELECT y,avg(id>?),total(id>?) FROM pairs INDEXED BY pair_key GROUP BY y ORDER BY y", [4, 4]),
            ("SELECT y,avg(id>?),total(id>?) FROM pairs NOT INDEXED GROUP BY y ORDER BY y", [None, None]),
            ("SELECT y,avg(y=id) FILTER (WHERE id<=?),total(y=id) FILTER (WHERE id>?) "
             "FROM pairs GROUP BY y HAVING total(id>?)>=? ORDER BY avg(id>?),y", [4, 6, 2, 0, 4]),
            ("SELECT avg(x IN (?,NULL)),total(x IN (?,NULL)) FROM (SELECT x FROM cutoffs) q", [1, 1]),
            ("SELECT avg(id<?),total(id<?) FROM cutoffs WHERE id>?", [3, 3, 100]),
            ("SELECT y,count(DISTINCT id>?),avg(DISTINCT id>?) FROM pairs INDEXED BY pair_key "
             "GROUP BY y ORDER BY y", [4, 4]),
            ("SELECT y,count(DISTINCT id>?),avg(DISTINCT id>?) FROM pairs NOT INDEXED "
             "GROUP BY y ORDER BY y", [None, None]),
            ("SELECT y,sum(DISTINCT id>?) FILTER (WHERE id<=?),total(DISTINCT id>?) FILTER (WHERE id>?) "
             "FROM pairs GROUP BY y HAVING count(DISTINCT id>?)>0 ORDER BY avg(DISTINCT id>?),y", [1, 4, 1, 4, 2, 4]),
            ("SELECT x>?,sum(DISTINCT id>?),count(DISTINCT x IN (?,NULL)) FROM cutoffs GROUP BY 1 ORDER BY 1",
             [0, 2, 1]),
            ("SELECT count(DISTINCT label GLOB ?),avg(DISTINCT label LIKE ?) FROM names", ["Sn*", "a%"]),
            ("SELECT sum(DISTINCT raw=?),total(DISTINCT raw IS ?) FROM sample", [b"7", None]),
            ("SELECT count(DISTINCT y),count(*),count(y) FROM pairs INDEXED BY pair_key WHERE y BETWEEN ? AND ?",
             [-1, 2]),
            ("SELECT count(DISTINCT y),count(*) FROM pairs WHERE y IN (?,?,?,?) AND id>?", [2, 1, 2, None, 4]),
            ("SELECT count(DISTINCT y),count(y),count(id) FROM pairs WHERE y IS ?", [None]),
            ("SELECT count(DISTINCT y),count(DISTINCT id) FROM pairs WHERE y BETWEEN ? AND ?", [-1, 4]),
            ("SELECT count(DISTINCT _rowid_) FROM pairs INDEXED BY pair_key WHERE y IN (?,2,?,NULL) AND id>?",
             [2, 2, 4]),
            ("SELECT count(DISTINCT id),count(DISTINCT y) FROM pairs NOT INDEXED WHERE y IS ?", [None]),
            ("SELECT y,count(DISTINCT id) FILTER (WHERE id<=?) FROM pairs GROUP BY y "
             "HAVING count(DISTINCT oid)>? ORDER BY count(DISTINCT rowid) DESC,y", [4, 0]),
            ("SELECT id>? AS flag,count(DISTINCT id) FROM pairs GROUP BY flag ORDER BY flag", [4]),
            ("SELECT y,count(DISTINCT y),count(DISTINCT y) FILTER (WHERE id>?),count(DISTINCT id) "
             "FROM pairs INDEXED BY pair_key GROUP BY y ORDER BY y DESC", [4]),
            ("SELECT y,count(*) FROM pairs GROUP BY y HAVING count(DISTINCT y)=? ORDER BY y", [0]),
            ("SELECT y,count(DISTINCT id) AS n FROM pairs GROUP BY y HAVING n>=? ORDER BY y", [None]),
            ("SELECT y,count(*) AS n FROM pairs INDEXED BY pair_key GROUP BY y "
             "HAVING n BETWEEN ? AND ? AND min(id)>? ORDER BY n DESC,y LIMIT ?", [1, 4, 0, 2]),
            ("SELECT y,count(*) AS n FROM pairs GROUP BY y HAVING n NOT BETWEEN ? AND ? ORDER BY y", [2, None]),
            ("SELECT y,count(*) AS n FROM pairs GROUP BY y HAVING n NOT BETWEEN ? AND ? ORDER BY y", [None, 1]),
            ("SELECT count(*) FROM pairs HAVING count(*) BETWEEN ? AND ?", [None, None]),
            ("SELECT state BETWEEN ? AND ? AS inside,count(*) AS n FROM regions GROUP BY 1 ORDER BY 1",
             ["a\0b", "雪🪐"]),
            ("SELECT state NOT BETWEEN ? AND ? AS outside,count(*) FROM regions GROUP BY 1 ORDER BY 1",
             [None, "a"]),
            ("SELECT state BETWEEN ? AND ? AS inside,state>? AS later,count(*) FROM regions "
             "GROUP BY 1,2 ORDER BY 1,2", ["", "é", "a\0b"]),
            ("SELECT min(id) FROM regions GROUP BY state BETWEEN ? AND ? ORDER BY 1", ["A", None]),
            ("SELECT state<? AS f,state>=? AS g FROM regions ORDER BY id", ["a\0b", "a\0c"]),
            ("SELECT state<=? AS f FROM regions WHERE state=? ORDER BY id", ["CA", "CA"]),
            ("SELECT sum(state BETWEEN ? AND ?),count(state>=?),sum(DISTINCT state>?) FROM regions",
             ["", "é", "", "A"]),
            ("SELECT DISTINCT state BETWEEN ? AND ? FROM regions ORDER BY 1", [None, None]),
            ("SELECT state BETWEEN ? AND ? FROM regions ORDER BY id LIMIT ? OFFSET ?", ["甲"*800, "甲"*800, 5, 11]),
            ("SELECT state FROM regions ORDER BY state NOT BETWEEN ? AND ? DESC,id LIMIT ?", ["é", "A", 5]),
            ("SELECT q.s<=?,q.s NOT BETWEEN ? AND ? FROM (SELECT id,state AS s FROM regions) q ORDER BY id",
             [None, "", "A"]),
            ("SELECT s BETWEEN ? AND ? AS f,count(*) FROM (SELECT state AS s FROM regions) q GROUP BY f ORDER BY f",
             ["a\0b", None]),
            ("SELECT a.id,b.state>=? AS f FROM regions a LEFT JOIN regions b ON a.id=b.id AND b.id>=? ORDER BY a.id",
             ["a", 3]),
            ("SELECT state,id FROM regions INDEXED BY region_key WHERE state BETWEEN ? AND ? "
             "ORDER BY state DESC,id DESC LIMIT ? OFFSET ?", ["a\0b", "a\0c", 4, 2]),
            ("SELECT state,id FROM regions INDEXED BY region_key WHERE state BETWEEN ? AND ? "
             "ORDER BY state,id", ["甲"*799, "甲"*800]),
            ("SELECT state,count(*) FROM regions INDEXED BY region_key WHERE state BETWEEN ? AND ? AND id>? "
             "GROUP BY state ORDER BY state", ["", "雪🪐", 4]),
            ("SELECT count(*) FROM regions INDEXED BY region_key WHERE state BETWEEN ? AND ?", ["a", "A"]),
            ("SELECT state,id FROM regions INDEXED BY region_key WHERE state>=? AND state<? "
             "ORDER BY state,id LIMIT ? OFFSET ?", ["a\0b", "a\0c", 5, 2]),
            ("SELECT state,id FROM regions INDEXED BY region_key WHERE state<=? AND state>? "
             "ORDER BY state DESC,id DESC LIMIT ? OFFSET ?", ["甲"*800, "甲"*799, 5, 3]),
            ("SELECT count(*) FROM regions INDEXED BY region_key WHERE state>? AND state<?", ["é", "é"]),
            ("SELECT state,id FROM regions INDEXED BY region_key WHERE state>=? AND state<? "
             "AND id IN (?,?,?,?,?) ORDER BY state,id", ["", "雪🪐", 4, None, 3, 4, 9]),
            ("SELECT count(*) FROM regions INDEXED BY region_key WHERE (id=? OR id=?) AND state>? AND state<=?",
             [4, 9, "A", "甲"*800]),
            ("SELECT state,id FROM regions INDEXED BY region_key WHERE state>=? AND state<? "
             "AND NOT (id=? AND id>?) ORDER BY state DESC,id DESC LIMIT ? OFFSET ?", ["", "雪🪐", 9, 1, 5, 2]),
            ("SELECT state,count(*) FROM regions WHERE state>=? AND state<=? AND id>? "
             "GROUP BY state ORDER BY state DESC", ["", "雪🪐", 4]),
            ("SELECT state,id FROM regions WHERE state>=? AND state<? ORDER BY id", [None, "Z"]),
            ("SELECT state,id FROM regions INDEXED BY region_key WHERE state<? ORDER BY state DESC,id DESC "
             "LIMIT ? OFFSET ?", ["a\0c", 6, 2]),
            ("SELECT state,id FROM regions INDEXED BY region_key WHERE state<=? ORDER BY state DESC,id DESC "
             "LIMIT ? OFFSET ?", ["a\0c", 6, 2]),
            ("SELECT state,count(*) FROM regions INDEXED BY region_key WHERE state<=? AND id>? "
             "GROUP BY state ORDER BY state DESC LIMIT ?", ["甲"*800, 4, 3]),
            ("SELECT count(*) FROM regions INDEXED BY region_key WHERE state<?", [""]),
            ("SELECT state,count(*) FROM regions WHERE state BETWEEN ? AND ? GROUP BY state ORDER BY state",
             ["a\0b", "é"]),
            ("SELECT state,count(*) FROM regions GROUP BY state HAVING state BETWEEN ? AND ? ORDER BY state",
             ["a\0b", "é"]),
            ("SELECT state AS s,count(*) AS n FROM regions GROUP BY s HAVING s>? AND s<=? AND n>=? ORDER BY s",
             ["", "a\0c", 4]),
            ("SELECT min(id) FROM regions INDEXED BY region_key GROUP BY state "
             "HAVING state NOT BETWEEN ? AND ? OR state IS NULL ORDER BY state DESC LIMIT ? OFFSET ?",
             ["A", "雪🪐", 4, 1]),
            ("SELECT min(id) FROM regions NOT INDEXED GROUP BY state HAVING NOT (state BETWEEN ? AND ?) "
             "ORDER BY state", [None, "a"]),
            ("SELECT state,count(*) OVER () AS kept FROM regions GROUP BY state HAVING state NOT BETWEEN ? AND ? "
             "ORDER BY state LIMIT ? OFFSET ?", ["CA", None, 3, 1]),
            ("SELECT state FROM regions GROUP BY state HAVING state<? ORDER BY state", [None]),
            ("SELECT id FROM regions WHERE state>=? AND state<? ORDER BY id", ["a\0b", "a\0c"]),
            ("SELECT count(*) FILTER (WHERE state NOT BETWEEN ? AND ?) FROM regions", [None, "A"]),
            ("SELECT state FROM regions GROUP BY state HAVING state BETWEEN ? AND ? ORDER BY state", ["é", "A"]),
            ("SELECT state,count(*) AS n FROM regions GROUP BY state HAVING state IN (?,NULL,?) AND n>=? "
             "ORDER BY state", ["CA", "SP", 3]),
            ("SELECT state AS s,count(*) AS n FROM regions GROUP BY s HAVING s IS ? ORDER BY s", [None]),
            ("SELECT state AS s,count(*) AS n FROM regions GROUP BY s HAVING s=? ORDER BY s", [None]),
            ("SELECT state FROM regions GROUP BY state HAVING state IS NOT ? ORDER BY state LIMIT ?", ["CA", 5]),
            ("SELECT min(id) FROM regions INDEXED BY region_key GROUP BY state "
             "HAVING state NOT IN (?,?) ORDER BY state", ["CA", None]),
            ("SELECT count(*) FROM regions NOT INDEXED GROUP BY state HAVING state IN (?,?) ORDER BY state",
             ["a\0b", "a\0c"]),
            ("SELECT state FROM regions GROUP BY 1 HAVING state IS DISTINCT FROM ? ORDER BY state", [""]),
            ("SELECT state FROM regions GROUP BY state HAVING state<>? OR state IS NULL ORDER BY state", ["a"]),
            ("SELECT state,count(*) OVER () AS kept FROM regions GROUP BY state "
             "HAVING NOT (state GLOB ? OR state=?) ORDER BY state LIMIT ? OFFSET ?", ["a*", "A", 4, 1]),
            ("SELECT state FROM regions GROUP BY state HAVING state LIKE ? ORDER BY state", ["雪_"]),
            ("SELECT state,city,count(*) FROM regions GROUP BY state,city "
             "HAVING state IS city AND count(*)>=? ORDER BY state,city", [1]),
            ("SELECT count(*) FROM regions GROUP BY city,state HAVING state>city ORDER BY state,city LIMIT ?", [3]),
            ("SELECT y FROM pairs GROUP BY y HAVING NOT y ORDER BY y LIMIT ?", [1]),
            ("SELECT y FROM pairs GROUP BY y HAVING count(*)>? OR y=? ORDER BY y", [0, 2]),
            ("SELECT y FROM pairs GROUP BY y HAVING count(*)>y ORDER BY y LIMIT ?", [3]),
            ("SELECT y AS k,count(*) AS n FROM pairs GROUP BY k HAVING k>? AND n>? ORDER BY k", [-1, 1]),
            ("SELECT count(*) FROM pairs INDEXED BY pair_key GROUP BY y "
             "HAVING y NOT BETWEEN ? AND ? OR y IS NULL ORDER BY y", [0, 1]),
            ("SELECT min(id) FROM pairs NOT INDEXED GROUP BY y HAVING y IN (?,NULL,?) ORDER BY y", [2, 0]),
            ("SELECT y,count(*) OVER () AS kept FROM pairs GROUP BY 1 HAVING y IS ? ORDER BY y", [None]),
            ("SELECT y,count(*) AS n FROM pairs GROUP BY y HAVING NOT (n<? OR y=?) ORDER BY y", [1, -1]),
            ("SELECT x FROM cutoffs GROUP BY x HAVING x>? ORDER BY x LIMIT ? OFFSET ?", [2**53, 1, 0]),
            ("SELECT count(*) AS y FROM pairs GROUP BY pairs.y HAVING y>? ORDER BY pairs.y", [1]),
            ("SELECT y,count(x) AS n FROM pairs GROUP BY y HAVING n AND n<? ORDER BY y", [2]),
            ("SELECT y FROM pairs INDEXED BY pair_key GROUP BY y "
             "HAVING NOT count(*) FILTER (WHERE id>?) ORDER BY y", [3]),
            ("SELECT y FROM pairs NOT INDEXED GROUP BY y "
             "HAVING min(id) FILTER (WHERE id>?) IS NOT TRUE ORDER BY y", [3]),
            ("SELECT y FROM pairs GROUP BY y HAVING NOT min(id) FILTER (WHERE id>?) ORDER BY y", [3]),
            ("SELECT y,count(*) OVER () AS kept FROM pairs GROUP BY y "
             "HAVING count(*) FILTER (WHERE id>?) IS TRUE ORDER BY y LIMIT ? OFFSET ?", [3, 3, 1]),
            ("SELECT y FROM pairs GROUP BY y HAVING count(*) FILTER (WHERE id>?)=TRUE ORDER BY y", [3]),
            ("SELECT y FROM pairs GROUP BY y HAVING count(*) FILTER (WHERE id>?) IS ? ORDER BY y", [3, 1]),
            ("SELECT y FROM pairs GROUP BY y HAVING count(*) FILTER (WHERE id>?) IS DISTINCT FROM FALSE "
             "AND NOT (count(*)=TRUE OR count(*)-?) ORDER BY y", [2, 3]),
            ("SELECT y FROM pairs GROUP BY y HAVING count(*)-? BETWEEN FALSE AND TRUE ORDER BY y", [1]),
            ("SELECT count(*) FROM (SELECT x AS true FROM pairs) q HAVING count(*) IS TRUE LIMIT ?", [0]),
            ("SELECT count(*) FROM (SELECT x AS true FROM pairs) q HAVING count(*) IS TRUE LIMIT ?", [1]),
            ("SELECT count(*) FROM pairs WHERE id>? HAVING sum(r) IS NOT FALSE", [7]),
            ("SELECT count(*) AS n FROM pairs HAVING (n>? OR n<?) AND n=? LIMIT 0", [1, 2, 3]),
            ("SELECT count(*) AS n FROM pairs HAVING (n>? OR n<?) AND n=?", [1, 2, 7]),
            ("SELECT y,count(*) AS n,count(x) AS m FROM pairs GROUP BY y "
             "HAVING NOT (n=m OR m=?) ORDER BY y", [0]),
            ("SELECT y,count(*) OVER () AS kept,count(*) AS n FROM pairs INDEXED BY pair_key GROUP BY y "
             "HAVING (max(id) FILTER (WHERE id<=?)>=? OR min(id) FILTER (WHERE id>?) BETWEEN ? AND ?) "
             "AND n>=? ORDER BY y LIMIT ? OFFSET ?", [3, 2, 3, 4, 7, 2, 2, 0]),
            ("SELECT y FROM pairs NOT INDEXED GROUP BY y HAVING NOT (count(*) IN (?,NULL) "
             "AND (min(id)<? OR count(y)=?)) ORDER BY y", [3, 4, 0]),
            ("SELECT y FROM pairs GROUP BY y HAVING NOT (count(*) FILTER (WHERE id>?) "
             "BETWEEN ? AND ? OR count(y)=?) ORDER BY y", [1, 1, None, 0]),
            ("SELECT count(*) FROM pairs WHERE id>? HAVING NOT (min(id)=max(id) OR count(*)>?)", [7, 2]),
            ("SELECT count(*) FROM pairs WHERE id>? HAVING NOT (min(id)=max(id) AND count(*)>?)", [7, 2]),
            ("SELECT k FROM prices GROUP BY k HAVING (k || ? || sum(id) GLOB ? OR count(*)=?) ORDER BY k",
             ["_", "1_*", 1]),
            ("SELECT k FROM prices GROUP BY k HAVING NOT ((k || ? || sum(id)) LIKE ? AND count(*)>?) ORDER BY k",
             ["/", None, 1]),
            ("SELECT total(id) FROM sample HAVING total(id)>? OR count(*)>?", [0, 0]),
            ("SELECT y,count(*) AS n,count(x) AS present FROM pairs GROUP BY y "
             "HAVING n=present OR present=? ORDER BY y", [0]),
            ("SELECT y,count(*) OVER () AS kept FROM pairs INDEXED BY pair_key GROUP BY y "
             "HAVING max(id) FILTER (WHERE id<=?)>=? OR min(id) FILTER (WHERE id>?) BETWEEN ? AND ? "
             "AND count(*)>=? ORDER BY y LIMIT ? OFFSET ?", [3, 2, 3, 4, 7, 2, 2, 1]),
            ("SELECT y FROM pairs NOT INDEXED GROUP BY y HAVING count(*) IN (?,NULL) OR count(y)=? "
             "OR count(*) FILTER (WHERE id<=?)>count(*) FILTER (WHERE id>?) ORDER BY y", [3, 0, 2, 2]),
            ("SELECT count(*) FROM pairs WHERE id>? HAVING sum(y)>? OR count(*)=?", [7, None, 0]),
            ("SELECT y,count(*) AS total,count(x) AS present FROM pairs GROUP BY y "
             "HAVING total>present AND present>? ORDER BY y", [0]),
            ("SELECT y,count(*) OVER () AS kept,count(*) FILTER (WHERE id<=?) AS done "
             "FROM pairs INDEXED BY pair_key GROUP BY y HAVING done>count(*) FILTER (WHERE id>?) "
             "ORDER BY y LIMIT ? OFFSET ?", [4, 4, 2, 1]),
            ("SELECT y FROM pairs NOT INDEXED GROUP BY y HAVING count(*) FILTER (WHERE id>?)"
             ">=count(*) FILTER (WHERE id<=?) ORDER BY y", [4, 4]),
            ("SELECT y FROM pairs GROUP BY y HAVING min(id) FILTER (WHERE id>?) IS NOT DISTINCT FROM "
             "max(id) FILTER (WHERE id<=?) ORDER BY y", [3, 4]),
            ("SELECT y FROM pairs GROUP BY y HAVING count(*)*?>count(DISTINCT y)+? ORDER BY y", [2, 1]),
            ("SELECT count(*) AS n FROM pairs WHERE id>? HAVING min(id) IS max(id)", [7]),
            ("SELECT sum(x) AS exact,avg(r) AS rounded FROM cutoffs WHERE id=? HAVING exact>rounded", [6]),
            ("SELECT y FROM pairs GROUP BY y HAVING min(id) FILTER (WHERE id>?) IS ? ORDER BY y", [3, None]),
            ("SELECT y FROM pairs INDEXED BY pair_key GROUP BY y HAVING count(*) FILTER (WHERE id<=?)>0 "
             "AND count(*) FILTER (WHERE id>?)>0 ORDER BY y", [4, 4]),
            ("SELECT y,count(*) AS n FROM pairs GROUP BY y ORDER BY count(*) FILTER (WHERE id>?) DESC,y LIMIT ?",
             [4, 2]),
            ("SELECT y FROM pairs NOT INDEXED GROUP BY y HAVING count(*) FILTER (WHERE id>?)>0 "
             "ORDER BY min(id) FILTER (WHERE id>?),y", [1, 3]),
            ("SELECT count(*) FROM pairs WHERE id>? HAVING sum(id) FILTER (WHERE id>?) IS NULL", [10, 3]),
            ("SELECT y FROM pairs GROUP BY y HAVING count(DISTINCT y) FILTER (WHERE id>?) IN (?,?) "
             "ORDER BY y", [2, 0, None]),
            ("SELECT count(*) FROM pairs HAVING max(id) IS ?", [None]),
            ("SELECT min(id) AS lo FROM pairs HAVING lo IS NOT ?", [1]),
            ("SELECT y,min(id) FILTER (WHERE id>?) AS lo FROM pairs INDEXED BY pair_key "
             "GROUP BY y HAVING lo IS ? ORDER BY y", [4, None]),
            ("SELECT y,min(id) FILTER (WHERE id>?) AS lo FROM pairs NOT INDEXED "
             "GROUP BY y HAVING lo IS NOT ? ORDER BY y", [4, None]),
            ("SELECT y,count(*) AS n FROM pairs GROUP BY y HAVING n IS DISTINCT FROM ? ORDER BY y", [1]),
            ("SELECT avg(x) AS a FROM pairs WHERE id>? HAVING a IS NOT DISTINCT FROM ?", [2**63-1, None]),
            ("SELECT y,count(*) AS n FROM pairs GROUP BY y HAVING n IN (?,?,?,?) ORDER BY n,y", [None, 1, 1, 2]),
            ("SELECT y,count(*) AS n FROM pairs GROUP BY y HAVING n NOT IN (?,?,?) ORDER BY n,y", [2, None, 1]),
            ("SELECT y,min(id) FILTER (WHERE id>?) AS next_id FROM pairs INDEXED BY pair_key "
             "GROUP BY y HAVING next_id NOT IN () ORDER BY y LIMIT ?", [4, 6]),
            ("SELECT y,count(*) FROM pairs GROUP BY y HAVING count(DISTINCT y) IN (0,?) ORDER BY y", [1]),
            ("SELECT avg(x) FROM pairs WHERE id>? HAVING avg(x) IN ()", [2**63-1]),
            ("SELECT y,count(*) AS n FROM pairs GROUP BY y HAVING n IN (" + ",".join(["?"]*64) +
             ") ORDER BY y", [None]*63 + [1]),
            ("SELECT count(DISTINCT y),min(id),max(id) FROM pairs INDEXED BY pair_key WHERE y BETWEEN ? AND ?",
             [-2**63, 2**63-1]),
            ("SELECT count(DISTINCT y),max(id) FILTER (WHERE id<=?),min(id) FILTER (WHERE id>?) "
             "FROM pairs WHERE y IN (?,2,NULL,?)", [4, 4, 1, 2]),
            ("SELECT count(*),min(rowid),max(_rowid_) FROM pairs INDEXED BY pair_key WHERE y BETWEEN ? AND ?", [3, 1]),
            ("SELECT min(id) FILTER (WHERE id>?),max(id) FROM pairs NOT INDEXED WHERE y IS ?", [None, 2]),
            ("SELECT y,min(id) FILTER (WHERE id>?) AS next_id FROM pairs INDEXED BY pair_key "
             "GROUP BY y HAVING next_id>? ORDER BY y", [2, 2]),
            ("SELECT y>? AS bucket,count(*),min(id),max(id) FROM pairs GROUP BY bucket "
             "HAVING min(id)<? ORDER BY bucket", [1, 4]),
            ("SELECT count(DISTINCT y) FROM pairs HAVING max(rowid)>?", [2**63-1]),
            ("SELECT y,min(id) FILTER (WHERE id>?) AS lo FROM pairs INDEXED BY pair_key "
             "GROUP BY y HAVING lo IS NULL ORDER BY y", [4]),
            ("SELECT avg(id) FILTER (WHERE id>?) AS n FROM pairs HAVING n NOTNULL", [None]),
            ("SELECT count(*) FROM pairs HAVING count(*) / ? IS NULL", [0]),
            ("SELECT id>? AS flag,max(id) FILTER (WHERE id<=?) AS hi FROM pairs GROUP BY flag "
             "HAVING max(id)>? ORDER BY flag", [2, None, 1]),
            ("SELECT count(DISTINCT y),sum(id>?),avg(id>?),avg(DISTINCT id>?) FROM pairs INDEXED BY pair_key",
             [4, 4, 4]),
            ("SELECT count(DISTINCT y),sum(id>?),avg(id>?),avg(DISTINCT id>?) FROM pairs NOT INDEXED",
             [4, 4, 4]),
            ("SELECT count(DISTINCT y),sum(id>?),avg(y=?),total(id>?) FROM pairs INDEXED BY pair_key",
             [None, None, None]),
            ("SELECT avg(DISTINCT id>?) FILTER (WHERE id<=?),count(DISTINCT y) FILTER (WHERE id>?),"
             "avg(DISTINCT id>?) FILTER (WHERE id>?) FROM pairs INDEXED BY pair_key WHERE y IN (?,?,?,?)",
             [4, 4, 4, 4, 4, 2, None, 1, 2]),
            ("SELECT count(DISTINCT s),sum(s LIKE ?),avg(DISTINCT s GLOB ?) FROM sample INDEXED BY words "
             "WHERE s IN (?,?,?)", ["a%", "A*", "a\0b", "é", "a\0c"]),
            ("SELECT count(DISTINCT y) FILTER (WHERE id>?),count(DISTINCT y) FILTER (WHERE id<=?) "
             "FROM pairs NOT INDEXED HAVING count(DISTINCT y)>?", [4, 4, 0]),
            ("SELECT count(DISTINCT raw) FILTER (WHERE id>?),count(DISTINCT raw),count(*) FROM sample "
             "INDEXED BY bytes", [3]),
            ("SELECT count(DISTINCT s),count(*) FROM sample INDEXED BY words WHERE s IN (?,?,?)",
             ["a\0b", "a\0b", "雪"*1500]),
            ("SELECT count(DISTINCT b),count(*) FROM sample INDEXED BY blobs WHERE b=?", [b"\0\xff"*3000]),
            ("SELECT ? AS tag,label,row_number() OVER (ORDER BY id) FROM names ORDER BY id", ["雪"]),
            ("SELECT ? AS kind,id,label FROM (SELECT id,label FROM names WHERE id<? ORDER BY id DESC) q "
             "ORDER BY kind,id", ["name", 4]),
            ("SELECT ? AS tag,count(*) FROM (SELECT id FROM names WHERE id>?) q", [b"missing", 80]),
            ("SELECT ? AS tag,k,value FROM keyed WHERE k>=? ORDER BY k DESC", ["key", 9]),
            ("SELECT ? AS tag,s,id FROM sample INDEXED BY words WHERE s=? ORDER BY id", [b"\0", "a\0b"]),
            ("SELECT ? AS tag,a.id,b.label FROM sample a LEFT JOIN names b ON a.id=b.id "
             "WHERE a.id>=? ORDER BY a.id", [None, 8]),
            ("SELECT DISTINCT ? AS tag,?,? FROM sample LIMIT ?", [None, b"\0\xff"*3000, "雪"*1500, 1]),
            ("SELECT label AS k,id FROM names WHERE id<? UNION SELECT s,id FROM sample "
             "WHERE id>=? ORDER BY sample.s DESC,2 LIMIT ? OFFSET ?", [7, 2, 7, 1]),
            ("SELECT upper(label) AS k,id FROM names x WHERE id<=? UNION ALL SELECT upper(s),id FROM sample y "
             "WHERE id=? ORDER BY upper(y.s),x.id", [7, 3]),
            ("SELECT length(raw) AS n,id FROM sample WHERE id<=? UNION SELECT length(label),id FROM names "
             "ORDER BY length(sample.raw) DESC NULLS FIRST,names.id LIMIT ?", [6, 9]),
            ("SELECT ? AS x UNION SELECT ? UNION ALL SELECT ?", [1, 1, 1]),
            ("SELECT ? AS x UNION ALL SELECT ? EXCEPT SELECT ? ORDER BY 1", ["a", b"a", "a"]),
            ("SELECT ? AS x INTERSECT SELECT ? UNION ALL SELECT ? ORDER BY 1 LIMIT ? OFFSET ?",
             [None, None, None, 1, 1]),
            ("SELECT id,raw FROM sample WHERE id<? UNION SELECT id,raw FROM sample WHERE id>=? "
             "UNION ALL SELECT id,raw FROM sample WHERE id=? ORDER BY 1 DESC LIMIT ? OFFSET ?", [5, 4, 8, 4, 8]),
            ("SELECT q.t AS item FROM (SELECT ? AS k,? AS t UNION SELECT ?,? ORDER BY k) q LIMIT ? OFFSET ?",
             [2, b"a\0b", 1, "雪", 1, 1]),
            ("SELECT count(*) AS n FROM (SELECT ? AS k UNION SELECT ? LIMIT ? OFFSET ?)", [1, 1, 5, 1]),
            ("SELECT q.* FROM (SELECT ? AS k INTERSECT SELECT ? UNION ALL SELECT ? LIMIT ?) q LIMIT ?,?",
             [None, None, b"\0", 2, 1, 1]),
            ("SELECT count(*) FROM (SELECT ? UNION ALL SELECT ?) LIMIT ? OFFSET ?", [0, None, 1, 1]),
            (" UNION ALL ".join(f"SELECT ? AS k{i}, {i} AS pos" for i in range(16)) +
             " ORDER BY k15,pos LIMIT ? OFFSET ?", [None, "雪", b"a\0b", 2**63-1] * 4 + [6, 8]),
            ("SELECT id,x>=?,r<? FROM cutoffs WHERE id>=? ORDER BY id", [2**53+1, 2**53, 1]),
            ("SELECT id,x IN (NULL,?,?),r NOT IN (?,?) FROM cutoffs ORDER BY id",
             [2**53, 2**53+1, -2**63, 2**63-1]),
            ("SELECT raw IN (?,?,?) AS hit,raw NOT IN (?,?,?) AS miss,count(*) FROM sample GROUP BY 1,2 ORDER BY 1,2",
             ["a\0b", b"a\0b", 1, b"", "", None]),
            ("SELECT id FROM sample ORDER BY raw IN (?,?) DESC,id LIMIT ? OFFSET ?", [b"", None, 5, 1]),
            ("SELECT x NOT IN (?,?) AS f,sum(id),count(*) FROM (SELECT x,id FROM cutoffs WHERE id>?) q "
             "GROUP BY f ORDER BY f", [None, 1, 0]),
            ("SELECT id,x BETWEEN ? AND ?,r NOT BETWEEN ? AND ? FROM cutoffs ORDER BY id",
             [2**53, 2**53+1, None, 2**53]),
            ("SELECT x BETWEEN ? AND ? AS f,count(*) FROM (SELECT x FROM cutoffs WHERE id>?) q "
             "GROUP BY f HAVING count(*)>=? ORDER BY 1 LIMIT ?", [-1, None, 0, 1, 2]),
            ("SELECT id,q.x>=?,q.r NOT BETWEEN ? AND ? AS f FROM (SELECT id,x,r FROM cutoffs) q "
             "ORDER BY f,id LIMIT ? OFFSET ?", [0, 1, -1, 5, 1]),
            ("SELECT x BETWEEN ? AND ? AS a,x BETWEEN ? AND ? AS b,count(*) FROM cutoffs GROUP BY 1,2 "
             "ORDER BY 1,2", [0, 2**53, 0, 2**53+1]),
            ("SELECT id,y=?,rowid<>? FROM pairs INDEXED BY pair_key WHERE y=? ORDER BY id", [None, 2, 2]),
            ("SELECT x<=? AS fits,x>? AS big,count(*) FROM pairs GROUP BY fits,big ORDER BY 1,2", [0, 2]),
            ("SELECT id FROM pairs ORDER BY x>?,x>? DESC,id LIMIT ? OFFSET ?", [2, -1, 4, 1]),
            ("SELECT x+y,x-y,x*y,x/y,x%y,x&y,x|y,x<<y,x>>y FROM pairs WHERE id>=? ORDER BY id", [1]),
            ("SELECT x+r AS n,r+x,x/r,r%y FROM pairs WHERE id<=? ORDER BY n,id", [7]),
            ("SELECT id+y,y-rowid FROM pairs INDEXED BY pair_key WHERE y=? ORDER BY id", [2]),
            ("SELECT y/x FROM pairs INDEXED BY pair_key WHERE y=? ORDER BY id", [2]),
            ("SELECT id,r-y AS gap FROM pairs WHERE id<=? UNION ALL SELECT id,x+y FROM pairs p "
             "WHERE p.id>? ORDER BY p.x+p.y,id LIMIT ?", [4, 4, 5]),
            ("SELECT q.x-q.r AS v,id FROM (SELECT id,x,r FROM pairs WHERE id>?) q ORDER BY v,id", [0]),
            ("SELECT a.id,a.y+b.r FROM pairs a LEFT JOIN pairs b ON a.y=b.id WHERE a.id>=? ORDER BY a.id", [1]),
            ("SELECT k*amount AS price,id FROM prices WHERE id<? ORDER BY 1 DESC,id", [7]),
            ("SELECT x+y,count(*) FROM pairs WHERE id>=? GROUP BY x+y ORDER BY 1", [1]),
            ("SELECT x/? AS k,x/2.0,id FROM pairs ORDER BY k,2,id", [2]),
            ("SELECT ?-x AS k,x-?,id FROM pairs ORDER BY ?-x,2,id", [2, 2, 3]),
            ("SELECT ?/r AS ratio,id FROM pairs WHERE id>? ORDER BY ratio,id", [50, 1]),
            ("SELECT ?*x AS k,count(*) FROM pairs GROUP BY k ORDER BY ?*x", [-1, -1]),
            ("SELECT id FROM pairs WHERE id>=? ORDER BY x*?,r/?,id LIMIT ? OFFSET ?", [1, -1, 2, 4, 1]),
            ("SELECT id,x+?,x+? FROM pairs ORDER BY x+?,id", [None, 1, -2]),
            ("SELECT DISTINCT x%? AS k FROM pairs ORDER BY k DESC NULLS FIRST", [3]),
            ("SELECT r/? AS bucket,count(*) FROM pairs GROUP BY bucket ORDER BY 1", [2]),
            ("SELECT x/? AS v,id FROM pairs UNION ALL SELECT r/? AS v,id FROM pairs "
             "ORDER BY v,id LIMIT ?", [3, 2, 9]),
            ("SELECT x*-1 AS x,id FROM pairs WHERE id>=? ORDER BY x,id", [0]),
            ("SELECT id,x/y FROM pairs WHERE x/y>=? ORDER BY x/y,id", [1]),
            ("SELECT id,r-x AS diff FROM pairs WHERE r-x BETWEEN ? AND ? ORDER BY diff,id", [-5, 5]),
            ("SELECT id,x FROM pairs WHERE x/? IS NULL OR NOT r%? ORDER BY id", [0, 2]),
            ("SELECT id FROM pairs WHERE (? - x) BETWEEN ? AND ? ORDER BY id", [3, -10, 7]),
            ("SELECT id FROM pairs WHERE ((y+?>?) OR r/y IS NULL) AND id>? ORDER BY id", [3, 4, 2]),
            ("SELECT count(*) FILTER(WHERE ?/x),count(*) FILTER(WHERE NOT ?/x),"
             "count(*) FILTER(WHERE ?/x IS NULL) FROM pairs", [5, 5, 5]),
            ("SELECT count(*) FILTER(WHERE id-y>?),count(*) FILTER(WHERE rowid%?) "
             "FROM pairs INDEXED BY pair_key WHERE y=?", [3, 2, 2]),
            ("SELECT id FROM pairs INDEXED BY pair_key WHERE y=? AND r/y<? ORDER BY id", [2, 1]),
            ("SELECT a.id,b.id FROM pairs a LEFT JOIN pairs b ON b.id=a.y AND a.r-b.y>? ORDER BY a.id", [-1]),
            ("SELECT id FROM documents WHERE doc->'a'->0 IS NULL AND id-?>? ORDER BY id", [1, 1]),
            ("SELECT ? AS x UNION SELECT ? ORDER BY 1", ["a\0b", b"a\0b"]),
            ("SELECT ?,? AS x UNION SELECT ?,? UNION SELECT ?,? ORDER BY 1,2",
             [2**53, None, 2**53+1, None, 2**53, None]),
            ("SELECT ? AS x INTERSECT SELECT ? ORDER BY 1 NULLS LAST", [None, None]),
            ("SELECT ? INTERSECT SELECT ? UNION SELECT ?", [b"", "", -2**63]),
            ("SELECT ? EXCEPT SELECT ? ORDER BY 1", [b"\0", b"\0"]),
            ("SELECT id,s FROM sample WHERE id>=? INTERSECT SELECT id,label FROM names WHERE id<=?",
             [0, 8]),
            ("SELECT ? AS x EXCEPT SELECT trimmed FROM sample WHERE id=?", ["a\0b ", 3]),
            ("SELECT raw FROM sample WHERE id<? UNION SELECT label FROM names WHERE id>? "
             "ORDER BY label DESC NULLS FIRST LIMIT ? OFFSET ?", [12, 0, 7, 2]),
            ("SELECT s FROM sample WHERE id<=? INTERSECT SELECT label FROM names WHERE id>=? "
             "EXCEPT SELECT ? ORDER BY 1", [8, 0, "a\0b"]),
            ("SELECT count(*) AS n FROM sample WHERE id=? UNION SELECT count(*) FROM names WHERE id=?",
             [-1, 99]),
            ("SELECT ? AS n UNION SELECT ? ORDER BY 1 LIMIT ?", ["a", b"b", 0]),
            ("SELECT ? AS number UNION ALL SELECT ? UNION ALL SELECT ? ORDER BY number DESC",
             [2**53+1, -2**63, 2**53]),
            ("SELECT ? AS x UNION ALL SELECT ? ORDER BY 1 NULLS LAST", [None, b"\0\xff"]),
            ("SELECT ? AS x,? AS data UNION ALL SELECT ?,? ORDER BY data COLLATE NOCASE,x",
             [b"\x01", "A\0z", b"", "a\0a"]),
            ("SELECT ?,id FROM sample WHERE id<=? UNION ALL SELECT ? AS tag,id FROM names WHERE id<=? "
             "ORDER BY tag,id DESC LIMIT ? OFFSET ?", [b"a", 4, "a", 3, 5, 2]),
            ("SELECT id,insensitive FROM sample WHERE id>=? UNION ALL SELECT id,label FROM names "
             "WHERE id>=? ORDER BY insensitive,1 DESC LIMIT ?", [1, 1, 5]),
            ("SELECT id,raw FROM sample WHERE id<? UNION ALL SELECT id,label FROM names "
             "WHERE id<? ORDER BY 2 DESC NULLS FIRST,id LIMIT ? OFFSET ?", [15, 8, 8, 2]),
            ("SELECT ? AS label,count(*) AS n FROM sample WHERE id=? UNION ALL "
             "SELECT ?,count(*) FROM names WHERE id=? ORDER BY n DESC LIMIT ?", ["sample", 0, "names", 2, 1]),
            ("SELECT ? AS item UNION ALL SELECT id FROM sample ORDER BY item LIMIT ?", [b"\0", 0]),
            ("SELECT ? AS first,? AS first UNION ALL SELECT ?,? UNION ALL SELECT ?,?",
             [None, b"\0\xff", -2**63, 2**63-1, "a\0b", "雪"]),
            ("SELECT id AS k,s FROM sample WHERE id<? UNION ALL SELECT id,label FROM names WHERE id>=? "
             "LIMIT ? OFFSET ?", [0, 3, 4, 1]),
            ("SELECT id,raw FROM sample WHERE id<=? UNION ALL SELECT id,raw FROM sample WHERE id>=? "
             "LIMIT ?,?", [3, 3, 1, 5]),
            ("SELECT count(*) AS n FROM sample WHERE id=? UNION ALL SELECT count(*) FROM names WHERE id>=? "
             "UNION ALL SELECT ? LIMIT ? OFFSET ?", [-1, 5, "tail", 2, 1]),
            ("SELECT id AS item,raw FROM sample WHERE id=? UNION ALL SELECT id,label FROM names WHERE id=?",
             [30, 31]),
            ("SELECT id,raw FROM (SELECT id,raw FROM sample WHERE raw=? ORDER BY id DESC LIMIT ?) q "
             "UNION ALL SELECT id,b FROM sample WHERE b=?", ["a\0b", 2, b"\0\xff"]),
            ("SELECT '?' AS label,? UNION ALL SELECT 'UNION ALL',? UNION ALL SELECT 'then ?',? LIMIT ?",
             [b"", "", None, 3]),
            ("SELECT id,lag(label,?,?) OVER (ORDER BY id) AS prev FROM names WHERE id<=? UNION ALL "
             "SELECT id,s FROM sample WHERE id=? LIMIT ?", [1, b"first", 4, 7, 6]),
            ("SELECT id AS hidden FROM names UNION ALL SELECT n FROM sample WHERE id=? LIMIT ?", [5, 0]),
            ("SELECT id,raw IS NULL,raw IS NOT NULL,b ISNULL,n NOT NULL,s NOTNULL FROM sample WHERE id<=? "
             "ORDER BY id", [17]),
            ("SELECT id,(insensitive IS NULL) AS missing,trimmed IS NOT NULL AS present FROM sample "
             "WHERE id>? ORDER BY id", [90]),
            ("SELECT r IS NULL, r IS NOT NULL FROM prices WHERE k<=? ORDER BY id", [3]),
            ("SELECT id,raw FROM sample ORDER BY raw DESC NULLS FIRST LIMIT ? OFFSET ?", [5, 3]),
            ("SELECT row_number() OVER (ORDER BY label COLLATE nocase) FROM names WHERE id>? "
             "ORDER BY label COLLATE nocase", [1]),
            ("SELECT id FROM sample WHERE id>=? ORDER BY insensitive NULLS LAST", [0]),
            ("SELECT id FROM (SELECT * FROM sample WHERE id>=?) ORDER BY trimmed", [1]),
            ("SELECT * FROM (SELECT insensitive AS label FROM (SELECT * FROM sample ORDER BY id LIMIT ?)) "
             "ORDER BY label", [11]),
            ("SELECT id,insensitive AS name FROM sample ORDER BY name COLLATE BINARY DESC,id LIMIT ?,?", [3, 7]),
            ("SELECT id,raw FROM sample WHERE id>=? ORDER BY 2 COLLATE NOCASE NULLS LAST,id DESC LIMIT ?", [0, 12]),
            ("WITH q(i,s) AS (SELECT id,insensitive FROM sample WHERE n>?) "
             "SELECT i,s FROM q ORDER BY 2 COLLATE RTRIM,i", [0]),
            ("SELECT id,s FROM sample WHERE s IN (?,?,?) ORDER BY s COLLATE NOCASE,id", ["a\0b", "7", "é"]),
            ("SELECT k,value FROM keyed ORDER BY value COLLATE NOCASE,k DESC LIMIT ?", [7]),
            ("SELECT id,label FROM names WHERE id>=? ORDER BY label COLLATE NOCASE,label,id", [0]),
            ("SELECT label,count(*) FROM names WHERE id>=? GROUP BY label ORDER BY label COLLATE NOCASE,label", [0]),
            ("SELECT id,r FROM prices ORDER BY r NULLS LAST,id DESC LIMIT ?,?", [2, 3]),
            ("SELECT id,label,length(label) AS n FROM names ORDER BY n DESC NULLS FIRST LIMIT ? OFFSET ?", [4, 2]),
            ("SELECT id,label IS NULL AS gap FROM names ORDER BY gap DESC,id LIMIT ? OFFSET ?", [3, 0]),
            ("SELECT id,raw FROM sample ORDER BY raw IS NULL DESC,id DESC LIMIT ? OFFSET ?", [3, 1]),
            ("SELECT id,raw IS NOT NULL AS present FROM sample ORDER BY 2 DESC,id LIMIT ?,?", [3, 4]),
            ("SELECT k,value FROM keyed ORDER BY value IS NULL DESC,k LIMIT ?", [4]),
            ("SELECT id,raw FROM sample WHERE raw=? ORDER BY s IS NULL DESC,id DESC LIMIT ?", ["a\0b", 1]),
            ("SELECT id,raw IS NULL AS gap,s IS NOT NULL AS stored FROM sample WHERE n>=? "
             "ORDER BY gap DESC,3,id LIMIT ? OFFSET ?", [0, 5, 0]),
            ("SELECT DISTINCT insensitive IS NULL AS gap,trimmed NOTNULL FROM sample WHERE id>=? "
             "ORDER BY gap DESC,2", [0]),
            ("SELECT k,value FROM keyed WHERE k>=? ORDER BY value ISNULL DESC,k LIMIT ?", [0, 6]),
            ("SELECT id,amount,r FROM prices WHERE k<=? ORDER BY amount IS NULL DESC,r,id", [3]),
            ("SELECT id,label IS NULL AS label FROM names WHERE id>=? ORDER BY label DESC,id", [0]),
            ("SELECT id,label ISNULL AS label FROM names WHERE id>=? ORDER BY names.label,id", [0]),
            ("SELECT id FROM (SELECT id,label FROM names WHERE id>=?) q ORDER BY q.label ISNULL,id", [0]),
            ("SELECT id,raw=?,raw=?,raw IS NULL FROM sample ORDER BY raw=?,raw=?,id",
             ["a\0b", b"a\0b", b"a\0b", "a\0b"]),
            ("SELECT DISTINCT length(label) AS size FROM names WHERE id>=? ORDER BY 1 DESC NULLS FIRST", [0]),
            ("SELECT id,label LIKE ? AS hit FROM names ORDER BY like(?,label) DESC NULLS LAST,id", ["a%", "a%"]),
            ("SELECT id,substr(label,?,?) AS prefix FROM names ORDER BY 2,id", [1, 2]),
            ("SELECT mod(?,?),mod(?,?),mod(?,?),typeof(mod(?,?))", [7, 3, -7, 3, 7, -3, 5, 2]),
            ("SELECT mod(?,?),mod(?,?),mod(?,?)", [1, 0, None, 3, 1, None]),
            ("SELECT mod(?,?),mod(?,?),mod(?,?)", [2**53+1, 2, 2**63-1, 3, -2**63, -1]),
            ("SELECT mod(5.25,?),mod(?,0.75),mod(?,mod(?,?))", [-2, 5, 13, 7, 4]),
            ("SELECT mod(?,?),?%?", [7, 3, 7, 3]),
            ("SELECT CASE WHEN ? THEN mod('bad',?) ELSE mod(?,?) END", [0, 3, 7, 2]),
            ("SELECT id,mod(id,?),mod(?,id) FROM names ORDER BY id", [3, 21]),
            ("SELECT mod(count(*),?) AS residue FROM names", [3]),
            ("SELECT mod(count(*),sum(v) FILTER (WHERE i<=?)) AS residue FROM totals", [2]),
            ("SELECT mod(?,count(*)) FROM names WHERE id>?", [11, 9]),
            ("SELECT mod(count(*),?) FROM names WHERE id>?", [0, 3]),
            ("SELECT mod(?,sum(id)),mod(count(label),?) FROM names", [None, None]),
            ("SELECT k,mod(sum(amount),?) AS tail,mod(?,avg(r)) FROM prices WHERE id<=? "
             "GROUP BY k ORDER BY tail,k", [3, 19, 6]),
            ("SELECT mod(sum(r) FILTER (WHERE k=?),?),mod(?,count(*) FILTER (WHERE id>?)) "
             "FROM prices WHERE id<=?", [1, 3, 8, 2, 6]),
            ("SELECT k,mod(sum(id) FILTER (WHERE id>?),count(*) FILTER (WHERE mod(id,?)=?)) AS extra "
             "FROM prices WHERE k<=? GROUP BY k ORDER BY extra,k", [1, 2, 1, 3]),
            ("SELECT k,mod(sum(amount),count(*)) AS rem FROM prices WHERE id<=? GROUP BY k "
             "HAVING rem<? ORDER BY rem,k", [6, 2]),
            ("SELECT mod(sum(k),count(*) FILTER (WHERE k<?)),mod(max(k),min(k)) FROM keyed WHERE k>=?", [9, 2]),
            ("SELECT mod(sum(n),count(*)) FROM sample WHERE id>=?", [3]),
            ("SELECT mod(?,count(*)) FROM (SELECT id FROM names WHERE id>=? LIMIT ?)", [10, 1, 6]),
            ("WITH x AS (SELECT id,n FROM sample LIMIT ?) SELECT mod(sum(n) FILTER (WHERE id>=?),"
             "count(*) FILTER (WHERE id<?)) FROM x", [10, 3, 5]),
            ("SELECT mod(sum(a.id),count(b.id) FILTER (WHERE b.k=?)) AS missing "
             "FROM names a LEFT JOIN prices b ON b.id=a.id WHERE a.id>=?", [3, 1]),
            ("SELECT id FROM names WHERE mod(id,?)=? ORDER BY id", [3, 2]),
            ("SELECT id FROM names WHERE mod(?,id) IS NULL ORDER BY id", [7]),
            ("SELECT id FROM names WHERE NOT mod(?,id) OR mod(id,?) IS NULL ORDER BY id", [9, 0]),
            ("SELECT count(*) FROM names WHERE mod(id,?) NOT IN (?,NULL)", [2, 1]),
            ("SELECT count(*) FROM names WHERE mod(?,?) IS NULL AND mod(id,?)", [1, 0, 3]),
            ("SELECT id FROM prices WHERE rowid<=? AND mod(r,amount) BETWEEN ? AND ? ORDER BY id", [6, -1, 1]),
            ("SELECT count(*) FILTER (WHERE mod(id,?)<?),count(*) FILTER (WHERE mod(?,id)) FROM names", [3, 2, 7]),
            ("SELECT k,count(*) FILTER (WHERE mod(amount,r) IS NULL) AS n FROM prices WHERE k<=? "
             "GROUP BY k ORDER BY n,k", [3]),
            ("SELECT id,count(*) FILTER (WHERE mod(id,?)=?) OVER (ORDER BY id ROWS 2 PRECEDING) "
             "FROM names ORDER BY id", [2, 1]),
            ("SELECT a.id,b.id FROM names a LEFT JOIN prices b ON b.id=a.id AND mod(a.id,b.k)=? "
             "WHERE a.id>=? ORDER BY a.id", [0, 0]),
            ("SELECT a.id FROM names a LEFT JOIN prices b ON b.id=a.id WHERE mod(b.k,a.id) IS NULL "
             "AND a.id>=? ORDER BY a.id", [0]),
            ("SELECT mod(x.n,?) AS part FROM (SELECT id,n FROM sample WHERE id>=?) x WHERE mod(x.n,x.id)=? "
             "ORDER BY x.id LIMIT ?", [4, 0, 0, 3]),
            ("WITH q(i) AS (SELECT id FROM names LIMIT ?) SELECT count(*) FROM q WHERE mod(?,i)<?", [8, 12, 2]),
            ("SELECT k FROM keyed WHERE mod(k,?) IN (?,?) ORDER BY k", [4, 1, 3]),
            ("SELECT count(*) FILTER (WHERE k>=? AND mod(k,?)=?),count(*) FILTER (WHERE value IS NULL) "
             "FROM keyed", [3, 2, 1]),
            ("SELECT sum(k) FILTER (WHERE k<?),min(k) FILTER (WHERE mod(?,k) IS NULL) FROM keyed", [7, 2]),
            ("SELECT mod(id,?) AS bucket,count(*) AS n FROM names GROUP BY bucket ORDER BY bucket", [3]),
            ("SELECT DISTINCT mod(id,?) FROM names ORDER BY 1 DESC", [3]),
            ("SELECT id FROM names ORDER BY mod(id,?),id LIMIT ?", [3, 5]),
            ("SELECT id,mod(n,id),mod(id,n) FROM sample WHERE id>=? ORDER BY id", [1]),
            ("SELECT mod(p.r,p.id) AS part,mod(p.amount,p.k) FROM prices p WHERE p.k<=? ORDER BY part,p.id", [3]),
            ("SELECT k,mod(k,?) FROM keyed WHERE k>=? ORDER BY 2,k", [4, 0]),
            ("SELECT id,mod(r,?) AS tail,mod(r,k) AS part FROM prices WHERE k<=? ORDER BY part,tail,id", [7, 3]),
            ("SELECT mod(x.r,x.k) AS part FROM (SELECT r,k FROM prices WHERE id<=?) x ORDER BY part", [6]),
            ("SELECT mod(a.id,b.id) AS part FROM names a LEFT JOIN prices b ON b.id=a.id "
             "WHERE a.id>=? ORDER BY a.id", [0]),
            ("SELECT id,time(stamp) AS utc FROM clocks WHERE id>=? ORDER BY utc,id", [1]),
            ("SELECT DISTINCT json_extract(doc,?) AS item FROM documents ORDER BY 1", ["$.a"]),
            ("SELECT id FROM documents ORDER BY json_array_length(doc,?) DESC NULLS FIRST,id", ["$.a"]),
            ("SELECT fullkey FROM json_tree(?) ORDER BY parent IS NULL DESC,id", ['{"a":[null,42]}']),
            ("SELECT j.value,n.id IS NULL AS absent,n.label IS NULL AS blank "
             "FROM (SELECT key,value FROM json_each(?)) j LEFT JOIN names n ON n.id=j.value "
             "ORDER BY absent,blank DESC,j.key", ["[2,0,99,8]"]),
            ("SELECT label IS NULL AS missing,count(*) AS n FROM names WHERE id>=? GROUP BY missing "
             "ORDER BY missing", [0]),
            ("SELECT value IS NULL AS missing,count(*) AS n FROM keyed WHERE k>=? GROUP BY value ISNULL "
             "ORDER BY 1 DESC", [0]),
            ("SELECT (key IS NULL),fullkey,path,(atom IS NULL),type FROM json_each(?)", ["null"]),
            ("SELECT key ISNULL AS blank FROM json_each(?)", [None]),
            ("SELECT fullkey,parent IS NULL AS top,atom NOTNULL AS scalar FROM json_tree(?) ORDER BY id",
             ['{"a":0,"b":[false,null]}']),
            ("SELECT id,raw IS NULL AS missing FROM (SELECT id,raw FROM sample ORDER BY id LIMIT ?) "
             "ORDER BY missing,id", [4]),
            ("WITH q AS (SELECT id,label FROM names WHERE id>=?) SELECT label IS NOT NULL AS present,"
             "count(*) AS n FROM q GROUP BY (label IS NOT NULL) ORDER BY present", [0]),
            ("SELECT j.value,n.id IS NULL AS absent,n.label IS NULL AS missing "
             "FROM (SELECT key,value FROM json_each(?)) j LEFT JOIN names n ON n.id=j.value ORDER BY j.key",
             ["[0,1,99]"]),
            ("WITH c AS (SELECT * FROM json_tree(?)), p AS (SELECT * FROM json_tree(?)) "
             "SELECT c.id,c.fullkey,p.id,p.fullkey FROM c LEFT JOIN p ON c.parent=p.id ORDER BY c.id",
             ['{"a":[1,2],"a":[3]}']*2),
            ("SELECT count(*),count(DISTINCT id) FROM json_each(?)", ['[{},[[],1],null]']),
            ("SELECT count(DISTINCT id)=count(*) FROM json_tree(?)", ['{"k":1,"k":2}']),
            ("SELECT count(*)-count(atom) AS n,count(*)=count(atom) AS complete FROM json_tree(?)", ["[1,null,2]"]),
            ("SELECT count(*)=count(atom) AS complete FROM json_tree(?,?)", ['{"a":1}', "$.gone"]),
            ("SELECT ? - count(*) AS left_over FROM (SELECT id FROM sample WHERE id>=? LIMIT ?)", [5, 2, 3]),
            ("SELECT -count(*)<=? AS enough FROM (SELECT id FROM sample WHERE id>=? LIMIT ?)", [-2, 2, 3]),
            ("SELECT count(DISTINCT n)=count(*) AS unique_n FROM (SELECT n FROM sample LIMIT ?)", [8]),
            ("SELECT k,count(*)=count(amount) AS complete, -min(amount) < +max(amount) AS ok "
             "FROM (SELECT k,amount FROM prices WHERE k<=?) q GROUP BY k ORDER BY complete,k", [3]),
            ("SELECT min(id)>=max(id),max(id)-min(id) FROM (SELECT id FROM names WHERE id>?)", [90]),
            ("SELECT count(*) FILTER (WHERE id>? ) = count(label) AS yes FROM names", [0]),
            ("SELECT count(*)=count(q.id) AS complete,count(*)-count(q.id) AS missing "
             "FROM (SELECT id,atom FROM json_tree(?)) j LEFT JOIN names q ON q.id=j.atom WHERE j.atom IS NOT NULL",
             ['[[1,1],[2,99]]']),
            ("SELECT * FROM json_tree(?)", [None]),
            ("SELECT j.* FROM json_tree(?,?) j", ['{"a":[]}', "$.gone"]),
            ("SELECT j.* FROM json_each(?) j", ["[]"]),
            ("SELECT * FROM json_each(?)", [r'[3,"雪",true,false,null,{"\u0061":4}]']),
            ("SELECT id,parent,fullkey FROM json_tree(?,?) ORDER BY id DESC",
             ['{"before":[1,2],"after":[true,"x",{"x":[2,3]}]}', "$.after"]),
            ("SELECT * FROM json_tree(?) ORDER BY id", [r'{"x":null,"x":{"y":true},"a\u0000b":[1,2]}']),
            ("SELECT id,parent FROM json_tree(?) ORDER BY id", ['["' + "x"*65536 + '",[0,1]]']),
            ("SELECT id,parent,key FROM json_each(?,?) ORDER BY id",
             ['["' + "x"*65536 + '",[0,1]]', "$[1]"]),
            ("WITH t AS (SELECT * FROM json_tree(?)) SELECT fullkey,parent FROM t ORDER BY id",
             ['{"a":[1,2],"b":{"k":"v"}}']),
            ("SELECT key,value,type,atom,fullkey,path FROM json_tree(?)",
             [r' {"a":[1,true,null,[],{}],"a":{"b.c":2.5,"x\u0000k":"雪","\"":"\u0061"}} ']),
            ("SELECT key,atom,type FROM json_tree(?)", [None]),
            ("SELECT key,atom,type FROM json_tree(?)", ["null"]),
            ("SELECT key,atom,type FROM json_tree(?)", [-2**63]),
            ("SELECT key,atom FROM json_tree(?,?)", ["[0]", None]),
            ("SELECT key,value FROM json_tree(?,?)", ["[1]", "$[1]"]),
            ("SELECT key,value,type,atom,fullkey,path FROM json_tree(?,?)",
             ['{"x":{"a":[3,{"b":[0,true]}]}}', '$.x.a[1]']),
            ("SELECT j.key,j.fullkey,j.path,j.atom FROM json_tree(?,?) j WHERE j.type=? ORDER BY j.fullkey",
             ['{"x":[[0,2],1,{"a":4}]}', "$.x", "integer"]),
            ("SELECT fullkey,atom FROM json_tree(?) WHERE atom IS NOT NULL", ["["*1000+"4"+"]"*1000]),
            ("SELECT count(*) AS n FROM json_tree(?)", ['[' + '0,'*65534 + '0]']),
            ("SELECT count(*) AS n FROM json_tree(?)", ['['*200+' '*100000+']'*200]),
            ("SELECT j.fullkey,j.atom,d.doc FROM (SELECT fullkey,atom FROM json_tree(?)) j "
             "LEFT JOIN documents d ON d.id=j.atom WHERE j.atom IS NOT NULL ORDER BY j.fullkey",
             ['{"ids":[1,[2,1],[],[99]]}']),
            ("SELECT key,value,type,atom,parent,fullkey,path FROM json_each(?)",
             ['[1,"x",true,false,null,2.5,{},[0]]']),
            ("SELECT key,value,atom,type,fullkey,path FROM json_each(?,?)",
             [r'{"a":{"b":null,"b":true,"c":[1],"\u0061":1,"x.y":"雪"}}', "$.a"]),
            ("SELECT j.key,j.value,typeof(j.key) AS k FROM json_each(?) j ORDER BY j.key", ['{"0":1,"1":"2"}']),
            ("SELECT key,atom FROM json_each(?)", [None]),
            ("SELECT key,atom FROM json_each(?)", ["null"]),
            ("SELECT key,value,type FROM json_each(?)", [-2**63]),
            ("SELECT key,value FROM json_each(?,?)", ["[]", "$"]),
            ("SELECT key,atom FROM json_each(?,?)", ["[1]", "$[1]"]),
            ("SELECT key,atom FROM json_each(?,?)", ["[1]", None]),
            ("SELECT key,value,fullkey FROM json_each(?,?)", ['[[],{"k":0}]', "$[#-1]"]),
            ("SELECT key,value,atom FROM json_each(?)", [r'{"a\u0000b":"x\u0000y"}']),
            ("SELECT key,value FROM json_each(?) WHERE key>=? ORDER BY key LIMIT ?", ['[1,2,3]', 1, 1]),
            ("SELECT json_extract(value,?) AS n FROM json_each(?,?) WHERE key>=? ORDER BY key",
             ["$.n", '{"items":[{"n":1},{"n":2}]}', "$.items", 1]),
            ("SELECT count(*) AS n FROM json_each(?)", ['[' + '0,'*65535 + '0]']),
            ("SELECT value,count(*) AS n FROM json_each(?) GROUP BY value ORDER BY value", ['[2,1,2,1,null]']),
            ("SELECT pos,id FROM (SELECT key AS pos,value AS id FROM json_each(?)) ORDER BY pos", ['[]']),
            ("WITH q(pos,k) AS (SELECT key,value FROM json_each(?)) "
             "SELECT q.pos,q.k,d.doc FROM q LEFT JOIN documents d ON d.id=q.k ORDER BY q.pos",
             ["[4,3,4,null,0,8]"]),
            ("SELECT q.key,q.value,d.doc FROM (SELECT key,value FROM json_each(?)) q "
             "LEFT JOIN documents d ON d.id=q.value ORDER BY q.key", ["[3,1,3,99]"]),
        ])
        cases.extend([
            ("SELECT json_patch(?,?) AS merged", [None, "bad"]),
            ("SELECT json_patch(?,?)", ["null", None]),
            ("SELECT json_patch(?,?)", ["[1,2]", 2**63-1]),
            ("SELECT json_patch(?,?)", [-2**63, '{"n":null,"o":{"k":null}}']),
            ("SELECT json_patch(?,?)", ['{"a":1,"a":2}', '{"a":null,"a":3}']),
            ("SELECT json_patch(?,?)", [r'{"e\u0000x":1}', '{"e":0}']),
            ("SELECT json_patch(?,?)", [r'{"\u00e9":0}', '{"é":[true,"雪"]}']),
            ("SELECT json_patch(?,?)", ['{"name":"ok"}', '{"new":3}\0bad']),
            ("SELECT json_patch(?,json_object(?,json_array(?),?,?))", ['{"a":1}', "x", 1, "a", None]),
            ("SELECT json_array(json_patch(?,?),json_patch(?,?))", ['{}', 'null', '{}', '[1]']),
            ("SELECT json_patch(?,json_patch(?,?))", ['{"a":1}', '{"x":1}', '{"b":2}']),
            ("SELECT json_patch(doc,?) AS k,count(*) FROM documents GROUP BY k ORDER BY k", ['{"a":null}']),
            ("SELECT id FROM documents WHERE json_patch(doc,?)=? ORDER BY id", ['{"a":null}', '{}']),
            ("SELECT json_patch(doc,?) FROM (SELECT doc FROM documents WHERE id=?)", ['{"a":2}', 3]),
            ("SELECT json_group_array(json_patch(doc,?)) FROM documents WHERE id<?", ['{"x":[]}', 4]),
            ("SELECT json_patch(json_group_object(id,doc),?) FROM documents WHERE id<=?", ['{"1":null}', 4]),
        ])
        for op in ("json_set", "json_insert", "json_replace"):
            cases.extend([
                (f"SELECT {op}(?,?,?) AS doc", [None, "$", 0]),
                (f"SELECT {op}(?,?,?)", ["{}", "$", '{"a":1}']),
                (f"SELECT {op}(?,?,json(?))", ["{}", "$", '{"a":1}']),
                (f"SELECT {op}(?,?,?)", [1, "$", None]),
                (f"SELECT {op}(?,?,?)", ['{"a":0,"a":1}', "$.a", -2**63]),
                (f"SELECT {op}(?,?,?,?,?)", ["[]", "$[0]", 2**63-1, "$[#]", "A\0雪"]),
                (f"SELECT {op}(?,?,?,?,?)", ["{}", None, "a", '$."x.y"[0].z', None]),
                (f"SELECT {op}(?,?,json_array(?),?,?)", ['{"a":[]}', "$.a", 1, "$.a[#-1]", 2]),
                (f"SELECT json_array({op}(?,?,?),{op}(?,?,?))", ["[1]", "$[0]", None, "[]", "$[#]", "[1]"]),
                (f"SELECT {op}(doc,?,?) AS result FROM documents ORDER BY id", ["$.a[#]", "🪐"]),
                (f"SELECT id FROM documents WHERE {op}(doc,?,?)=? ORDER BY id", ["$.a", 1, '{"a":1}']),
                (f"SELECT {op}(doc,?,?) AS k,count(*) FROM documents GROUP BY k ORDER BY k", ["$.a", 1]),
                (f"SELECT json_group_array({op}(doc,?,json(?))) FROM documents", ["$.a", "[0]"]),
                (f"SELECT {op}(json_group_array(id) FILTER (WHERE id<?),?,json_object(?,?)) FROM documents",
                 [4, "$[#-1]", "id", 3]),
                (f"SELECT {op}(doc,?,?) FROM (SELECT doc FROM documents WHERE id=?)", ["$.a[1]", 4, 3]),
                (f"WITH q AS (SELECT doc FROM documents WHERE id=?) SELECT {op}(doc,?,?) FROM q",
                 [3, "$.a[1]", 4]),
            ])
        cases.extend([
            ("SELECT json_remove(?) AS compact,json_remove(?,?) AS root", [' [ 1 ] ', '{}', '$']),
            ("SELECT json_remove(?,?,?,?)", ["[1,2,3,4,5]", "$[#-1]", "$[#-3]", "$[#-1]"]),
            ("SELECT json_remove(?,?,?) AS after", ['{"a":[1],"a":[2,3]}', '$.a', '$.a[0]']),
            ("SELECT json_remove(?,?)", [r'{"a\u0000x":0,"a":1}', '$.a']),
            ("SELECT json_remove(?,?)", ['{"a.b":[1,2],"a":[8]}', '$."a.b"[#-1]']),
            ("SELECT json_remove(?,?,?)", [r'{"a":[],"a":1}', '$.a', None]),
            ("SELECT json_remove(?,?)", [None, '$.a']),
            ("SELECT json_remove(?,?)", [9223372036854775807, '$[#-1]']),
            ("SELECT json_remove(?,?,?)", ['[1,2,3]\0bad', '$[0]', '$[0]']),
            ("SELECT json_array(json_remove(?,?),json_remove(?,?))", ['[true,null]', '$[0]', '1', '$']),
            ("SELECT json_type(?,?),json_extract(?,?,?)", ['[1,2]', '$[#-1]', '[1,2,3]', '$[#-2]', '$[1]']),
            ("SELECT doc->?,doc->>? FROM documents WHERE id=?", ["$.a[#-1]", "$.a[#-1]", 3]),
            ("SELECT id,json_remove(doc,?) AS trimmed FROM documents ORDER BY id", ["$.a[#-1]"]),
            ("SELECT id FROM documents WHERE json_remove(doc,?)=? ORDER BY id", ["$.a", "{}"]),
            ("SELECT json_remove(doc,?) AS k,count(*) FROM documents GROUP BY k ORDER BY k", ["$.a"]),
            ("SELECT json_remove(doc,?,?) FROM (SELECT doc FROM documents WHERE id=?)", ["$.a[0]", "$.a[0]", 3]),
            ("WITH q AS (SELECT doc FROM documents WHERE id>?) SELECT json_remove(doc,?) FROM q ORDER BY doc",
             [1, "$[0]"]),
            ("SELECT json_remove(json_group_array(json_extract(doc,?)) FILTER (WHERE id<=?),?,?) AS result "
             "FROM documents", ["$.a", 4, "$[0]", "$[#-1]"]),
            ("SELECT json_group_array(json_remove(doc,?)) FROM documents WHERE id<=?", ["$.a[#-1]", 4]),
            ("SELECT json_group_array(DISTINCT json_remove(doc,?)) FROM documents", ["$.a"]),
            ("SELECT date(?) AS utc,date(?,?) AS shifted", ["2024-03-01T00:30+01:00", "2023-12-31 23:30-02:00", "-1 day"]),
            ("SELECT id,date(stamp) AS day FROM dates WHERE date(stamp)>=? ORDER BY id", ["2024-02-01"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp) AS day FROM q "
             "WHERE date(stamp) BETWEEN ? AND ? ORDER BY id", [7, "2024-01-01", "2024-02-29"]),
            ("SELECT date(?,?,?) AS due", ["2024-01-01", "+1 day", "weekday 1"]),
            ("SELECT date(stamp,?,?) AS due,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1",
             ["+14 days", "weekday 1"]),
            ("SELECT id,date(stamp,?,?),date(stamp,?,?) FROM dates ORDER BY id",
             [None, "weekday 1", "1 day", None]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp,?,?) AS due FROM q "
             "WHERE date(q.stamp,?,?)=? ORDER BY id LIMIT ?",
             [7, "+14 days", "weekday 1", "-1 day", "weekday 3", "2024-02-28", 2]),
            ("SELECT date(?,?) AS monday,date(?,?) AS sunday",
             ["2024-01-01", "weekday 1", "2024-01-01T00:01+01:00", "WEEKDAY 0"]),
            ("SELECT date(stamp,?) AS monday,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1", ["weekday 1"]),
            ("SELECT id,date(stamp,?) AS sat,date(stamp,?) AS sun FROM dates ORDER BY id",
             ["weekday 6", "weekday 0"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp,?) AS monday FROM q "
             "WHERE date(q.stamp,?)=? ORDER BY id", [7, "weekday 1", "weekday 4", "2024-02-29"]),
            ("SELECT date(?,?,?) AS prior", ["2024-01-31", "start of month", "-13 months"]),
            ("SELECT date(stamp,?,?) AS following,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1",
             ["start of month", "+1 month"]),
            ("SELECT id,date(stamp,?,?),date(stamp,?,?) FROM dates ORDER BY id",
             ["start of month", "-1 month", "start of month", "+1 month"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp,?,?,?) AS closing FROM q "
             "WHERE date(q.stamp,?,?)=? ORDER BY id LIMIT ?",
             [7, "start of month", "+2 months", "-1 day", "start of month", "-1 month", "2024-01-01", 2]),
            ("SELECT id,date(stamp,?) AS day,date(stamp,?) AS month,date(stamp,?) AS year FROM clocks ORDER BY id",
             ["start of day", "start of month", "start of year"]),
            ("SELECT date(stamp,?) AS period,count(*) FROM clocks GROUP BY 1 ORDER BY 1", ["start of month"]),
            ("SELECT id FROM clocks WHERE date(stamp,?)=date(?,?) ORDER BY id",
             ["start of year", 2460082, "start of year"]),
            ("SELECT date(?,?) AS early,date(?,?) AS evening,date(?,?) AS month",
             [0, "start of day", "24:00-01:00", "start of day", "2440587.5", "start of month"]),
            ("SELECT id,date(stamp,?,?,?) AS closing FROM clocks ORDER BY id",
             ["start of month", "+1 month", "-1 day"]),
            ("SELECT id,date(stamp,?) AS tomorrow,date(stamp,?) AS monday FROM clocks ORDER BY id",
             ["+1 day", "weekday 1"]),
            ("SELECT date(stamp,?) AS friday,count(*) FROM clocks GROUP BY 1 ORDER BY 1", ["weekday 5"]),
            ("SELECT id FROM clocks WHERE date(stamp,?)=date(?,?) ORDER BY id", ["weekday 1", 2460082, "weekday 1"]),
            ("SELECT date(?,?) AS direct,date(?,?,?) AS normalized,date(?,?) AS prior",
             ["00:30+01:00", "weekday 5", "00:30+01:00", "0 days", "weekday 5", "2440587.5", "-1 day"]),
            ("SELECT date(?) AS day,date(?) AS noon,date(?) AS midnight,date(?,?,?) AS missing",
             ["24:00", 2440587, "2440587.5", "23:30", "1 hour", None]),
            ("SELECT date(?,?) AS day,date(?,?) AS prior", ["2024-03-01", "-1 second", "0000-01-01", "-1 hour"]),
            ("SELECT id,date(stamp,?) AS day FROM clocks ORDER BY date(stamp,?),id", ["+1 hour", "-90 minutes"]),
            ("SELECT date(stamp,?) AS day,count(*) FROM dates GROUP BY date(stamp,?) ORDER BY 1",
             ["+1 hour", "+60 minutes"]),
            ("SELECT id FROM dates WHERE date(stamp,?)=date(?,?) ORDER BY id",
             ["-1 hour", "2024-03-01", "-1 second"]),
            ("SELECT id,date(lag(stamp,?) OVER (ORDER BY id),?) FROM dates ORDER BY id", [1, "-1 minute"]),
            ("SELECT id,date(stamp,?,?) AS monday FROM dates ORDER BY id", ["+30 minutes", "weekday 1"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp,?) AS day "
             "FROM q WHERE date(stamp,?)>=? ORDER BY id LIMIT ?", [7, "-1 hour", "+1 second", "2024-01-01", 4]),
            ("SELECT id,strftime(?,stamp,?) AS day FROM dates ORDER BY strftime(?,stamp,?),id",
             ["%Y-%m-%d", "-1 minute", "%Y-%j", "+1 day"]),
            ("SELECT strftime(?,stamp,?) AS month,count(*) FROM dates GROUP BY strftime(?,stamp,?) ORDER BY 1",
             ["%Y-%m", "+1 day", "%Y-%m", "24 hours"]),
            ("SELECT id FROM dates WHERE strftime(?,stamp,?)=strftime(?,?,?) ORDER BY id",
             ["%m", "+1 day", "%m", "2024-03-02", "-1 day"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp,?) AS year "
             "FROM q WHERE strftime(?,stamp,?)>=? ORDER BY id LIMIT ?",
             [7, "%Y", "+1 day", "%Y-%m", "-1 hour", "2024-01", 4]),
            ("SELECT strftime(?,stamp,?) AS missing FROM dates ORDER BY id", ["%d", None]),
            ("SELECT strftime(?,?,?) AS midnight,strftime(?,?,?) AS prior",
             ["%H:%M", "24:00", "+0 seconds", "%s", "1970-01-01", "-1 second"]),
            ("SELECT id,strftime(?,stamp,?) AS shifted FROM clocks ORDER BY strftime(?,stamp,?),id",
             ["%T", "-90 minutes", "%s", "+1 second"]),
            ("SELECT strftime(?,stamp,?) AS hour,count(*) FROM dates GROUP BY strftime(?,stamp,?) ORDER BY 1",
             ["%H", "+1 hour", "%H", "60 minutes"]),
            ("SELECT id FROM dates WHERE strftime(?,stamp,?)=strftime(?,?,?) ORDER BY id",
             ["%H:%M", "+1 minute", "%R", "00:02", "-1 minute"]),
            ("SELECT id,strftime(?,lag(stamp,?) OVER (ORDER BY id),?) FROM dates ORDER BY id",
             ["%Y-%m-%dT%H:%M:%S", 1, "-1 day"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp,?) AS shifted "
             "FROM q WHERE strftime(?,stamp,?)>=? ORDER BY id LIMIT ?",
             [7, "%Y-%m-%d %H:%M", "-1 minute", "%H", "+1 hour", "01", 4]),
            ("SELECT strftime(?,stamp,?) AS missing FROM clocks ORDER BY id", ["%H", None]),
            ("SELECT date(?,?,?) AS issued,strftime(?,?,?,?) AS month",
             [-1, "unixepoch", "+1 second", "%Y-%m", 1709251200, "unixepoch", "-1 second"]),
            ("SELECT id,date(stamp,?,?),strftime(?,stamp,?,?) FROM epochs ORDER BY id",
             ["unixepoch", "+1 hour", "%H:%M", "unixepoch", "-1 second"]),
            ("SELECT date(stamp,?,?) AS day,count(*) FROM epochs GROUP BY date(stamp,?,?) ORDER BY 1",
             ["unixepoch", "-1 day", "unixepoch", "-24 hours"]),
            ("SELECT id FROM epochs WHERE date(stamp,?,?)=date(?,?,?) ORDER BY id",
             ["unixepoch", "+1 minute", 0, "unixepoch", "+1 hour"]),
            ("SELECT id,date(lag(stamp,?) OVER (ORDER BY id),?,?) FROM epochs ORDER BY id",
             [1, "unixepoch", "-1 second"]),
            ("SELECT strftime(?,stamp,?,?) AS month,count(*) FROM epochs GROUP BY 1 ORDER BY 1",
             ["%Y-%m", "unixepoch", "+1 day"]),
            ("WITH q AS (SELECT id,stamp FROM epochs ORDER BY id LIMIT ?) "
             "SELECT id FROM q WHERE date(stamp,?,?)>=? ORDER BY id LIMIT ?", [9, "unixepoch", "+1 day", "1970-01-01", 4]),
            ("SELECT date(?,?,?),strftime(?,?,?,?)", [0, "unixepoch", None, "%s", 0, "unixepoch", None]),
            ("SELECT datetime(?,?),datetime(?,?),date(?,?),julianday(?,?)",
             ["1711065600", "auto", "123", "unixepoch", "0", "unixepoch", "0", "unixepoch"]),
            ("SELECT strftime(?,?,?),strftime(?,?,?)", ["%Y", "0", "unixepoch", "%H", "0", "unixepoch"]),
            ("SELECT datetime(?,?),datetime(?,?),unixepoch(?,?)",
             [" +005373484 ", "auto", "5373485", "auto", "-0", "unixepoch"]),
            ("SELECT id,date(stamp,?),datetime(stamp,?,?),time(stamp,?) FROM imported ORDER BY id",
             ["auto", "unixepoch", "-1 second", "auto"]),
            ("SELECT id,julianday(stamp,?),unixepoch(stamp,?,?) FROM imported ORDER BY id",
             ["unixepoch", "auto", "subsec"]),
            ("SELECT date(stamp,?) AS day,count(*) FROM imported GROUP BY 1 ORDER BY 1", ["auto"]),
            ("SELECT id,time(lag(stamp,?) OVER (ORDER BY id),?,?) FROM imported ORDER BY id",
             [1, "unixepoch", "+1 hour"]),
            ("SELECT id FROM imported WHERE datetime(stamp,?)=datetime(?,?) ORDER BY id",
             ["auto", "2025-03-31", "auto"]),
            ("WITH q AS (SELECT id,stamp FROM clocks WHERE id=7) SELECT id FROM q WHERE time(stamp,?) IS NULL",
             ["auto"]),
            ("SELECT id FROM clocks WHERE id=7 AND date(stamp,?) IS NULL", ["auto"]),
            ("SELECT datetime(stamp,?) AS instant FROM clocks WHERE id=7", ["auto"]),
            ("SELECT id,date(stamp,?),time(stamp,?,?),datetime(stamp,?,?) FROM day_values WHERE id<=? ORDER BY id",
             ["auto", "auto", "+12 hours", "auto", "subsec", 6]),
            ("SELECT id,julianday(stamp,?),unixepoch(stamp,?,?) FROM day_values WHERE id<=? ORDER BY id",
             ["auto", "auto", "subsec", 6]),
            ("SELECT date(stamp,?) AS day,count(*) FROM day_values WHERE id<=? GROUP BY 1 ORDER BY 1", ["auto", 6]),
            ("SELECT id,datetime(lag(stamp,?) OVER (ORDER BY id),?) FROM day_values WHERE id<=? ORDER BY id",
             [1, "auto", 6]),
            ("SELECT id,datetime(stamp,?) FROM clocks ORDER BY id", ["auto"]),
            ("SELECT datetime(?,?) AS written,datetime(?,?,?) AS shifted,time(?,?) AS clock",
             ["2023-12-31 24:00", "auto", "2023-12-31 24:00", "auto", "+0 days", "00:30+01:00", "auto"]),
            ("SELECT id,date(stamp,?),time(stamp,?),datetime(stamp,?,?) FROM dates ORDER BY id",
             ["Auto", "auto", "auto", "subsec"]),
            ("SELECT id,julianday(stamp,?),unixepoch(stamp,?,?) FROM dates ORDER BY id",
             ["auto", "auto", "subsecond"]),
            ("SELECT id,strftime(?,stamp,?),strftime(?,stamp,?,?) FROM dates ORDER BY id",
             ["%Y-%j", "auto", "%Y-%m-%dT%H:%M:%fZ", "auto", "-1 hour"]),
            ("SELECT date(stamp,?) AS day,count(*) FROM dates GROUP BY 1 ORDER BY 1", ["auto"]),
            ("SELECT id FROM dates WHERE date(stamp,?) IS NULL ORDER BY id", ["auto"]),
            ("SELECT id,datetime(lag(stamp,?) OVER (ORDER BY id),?) FROM dates ORDER BY id", [1, "auto"]),
            ("WITH q AS (SELECT id,stamp FROM clocks WHERE id<>?) "
             "SELECT id FROM q WHERE time(stamp,?) IS NULL ORDER BY id", [7, "auto"]),
            ("SELECT datetime(?,?) AS last_day,datetime(?,?) AS first_second,datetime(?,?) AS zero",
             [5373484, "auto", 5373485, "AUTO", 0, "auto"]),
            ("SELECT id,date(stamp,?),time(stamp,?),datetime(stamp,?,?) FROM epochs ORDER BY id",
             ["auto", "auto", "auto", "subsec"]),
            ("SELECT id,julianday(stamp,?),unixepoch(stamp,?,?) FROM epochs ORDER BY id",
             ["auto", "auto", "subsecond"]),
            ("SELECT id,strftime(?,stamp,?,?),strftime(?,stamp,?) FROM epochs ORDER BY id",
             ["%Y-%m-%d", "auto", "-1 second", "%H:%M:%f", "auto"]),
            ("SELECT date(stamp,?) AS day,count(*) FROM epochs GROUP BY 1 ORDER BY 1", ["auto"]),
            ("SELECT id FROM epochs WHERE unixepoch(stamp,?)>=? ORDER BY unixepoch(stamp,?),id", ["auto", 0, "auto"]),
            ("SELECT id,time(lag(stamp,?) OVER (ORDER BY id),?,?) FROM epochs ORDER BY id",
             [1, "auto", "+12 hours"]),
            ("WITH q AS (SELECT id,stamp FROM epochs) SELECT id FROM q WHERE time(stamp,?) IS NULL ORDER BY id",
             ["auto"]),
            ("SELECT date(?,?) AS day,datetime(?,?,?) AS instant,unixepoch(?,?) AS seconds",
             [" 2460400.5 ", "JulianDay", "24405875e-1", "julianday", "+1 second", "2440587.5", "julianday"]),
            ("SELECT id,date(stamp,?),time(stamp,?),datetime(stamp,?,?) FROM clocks ORDER BY id",
             ["julianday", "julianday", "julianday", "subsec"]),
            ("SELECT id,julianday(stamp,?),unixepoch(stamp,?,?) FROM clocks ORDER BY id",
             ["julianday", "julianday", "subsecond"]),
            ("SELECT id,strftime(?,stamp,?,?),strftime(?,stamp,?) FROM clocks ORDER BY id",
             ["%Y-%m-%d", "julianday", "-12 hours", "%H:%M:%f", "julianday"]),
            ("SELECT date(stamp,?) AS day,count(*) FROM clocks GROUP BY 1 ORDER BY 1", ["julianday"]),
            ("SELECT id FROM clocks WHERE julianday(stamp,?) IS NULL ORDER BY id", ["julianday"]),
            ("SELECT id,time(lag(stamp,?) OVER (ORDER BY id),?,?) FROM clocks ORDER BY id",
             [1, "julianday", "+1 minute"]),
            ("SELECT julianday(?) AS noon,julianday(?,?) AS midnight,typeof(julianday(?))",
             ["1970-01-01 12:00", 0, "unixepoch", 0]),
            ("SELECT id,julianday(stamp),julianday(stamp,?) FROM clocks ORDER BY id", ["+1 minute"]),
            ("SELECT julianday(stamp,?) AS jd,count(*) FROM clocks GROUP BY 1 ORDER BY 1", ["-1 hour"]),
            ("SELECT id FROM dates WHERE julianday(stamp)>=julianday(?) ORDER BY julianday(stamp),id",
             ["1970-01-01"]),
            ("SELECT id,julianday(lag(stamp,?) OVER (ORDER BY id),?) FROM clocks ORDER BY id", [1, "-1 second"]),
            ("SELECT id,julianday(stamp,?),julianday(stamp,?,?) FROM epochs ORDER BY id",
             ["unixepoch", "unixepoch", "+12 hours"]),
            ("WITH q AS (SELECT id,stamp FROM clocks WHERE id<?) "
             "SELECT id FROM q WHERE julianday(stamp,?)<? ORDER BY id", [9, "+1 hour", 2460766]),
            ("SELECT julianday(max(stamp),?) AS latest FROM dates WHERE id<?", ["+1 day", 3]),
            ("SELECT unixepoch(?,?) AS seconds,strftime(?,?,?) AS label,typeof(unixepoch(?,?))",
             ["1969-12-31 23:59:59.999", "subsec", "%s", "1969-12-31 23:59:59.999", "subsecond", 0, "SUBSEC"]),
            ("SELECT id,unixepoch(stamp,?),strftime(?,stamp,?) FROM clocks ORDER BY id",
             ["subsec", "%s", "subsecond"]),
            ("SELECT unixepoch(stamp,?) AS seconds,count(*) FROM clocks GROUP BY 1 ORDER BY 1", ["subsecond"]),
            ("SELECT id FROM dates WHERE unixepoch(stamp,?) BETWEEN ? AND ? ORDER BY id",
             ["subsecond", 0, 1709164800]),
            ("SELECT id,unixepoch(lag(stamp,?) OVER (ORDER BY id),?,?) FROM clocks ORDER BY id",
             [1, "subsec", "-1 second"]),
            ("SELECT id,unixepoch(stamp,?,?),strftime(?,stamp,?,?) FROM epochs ORDER BY id",
             ["unixepoch", "subsec", "%s", "unixepoch", "subsecond"]),
            ("SELECT id,unixepoch(stamp,?,?),strftime(?,stamp,?,?) FROM clocks ORDER BY id",
             ["+1 minute", "subsec", "%s", "subsec", "-1 hour"]),
            ("SELECT unixepoch(?,?,?) AS shifted,datetime(?,?,?) AS midnight,time(?,?,?) AS prior",
             [-1, "unixepoch", "+1 second", -1, "UNIXEPOCH", "+1 second", 0, "unixepoch", "-1 second"]),
            ("SELECT id,unixepoch(stamp,?,?),datetime(stamp,?,?),time(stamp,?,?) FROM epochs ORDER BY id",
             ["unixepoch", "-1 second", "unixepoch", "+1 hour", "unixepoch", "-1 day"]),
            ("SELECT id FROM epochs WHERE unixepoch(stamp,?,?) BETWEEN ? AND ? ORDER BY unixepoch(stamp,?,?),id",
             ["unixepoch", "+1 hour", 3599, 3601, "unixepoch", "-1 minute"]),
            ("SELECT time(stamp,?,?) AS next,count(*) FROM epochs GROUP BY time(stamp,?,?) ORDER BY 1",
             ["unixepoch", "+1 hour", "unixepoch", "+60 minutes"]),
            ("SELECT id,unixepoch(lag(stamp,?) OVER (ORDER BY id),?,?) FROM epochs ORDER BY id",
             [1, "unixepoch", "-1 day"]),
            ("WITH q AS (SELECT id,stamp FROM epochs ORDER BY id LIMIT ?) "
             "SELECT id FROM q WHERE unixepoch(stamp,?,?)>=? ORDER BY id LIMIT ?", [9, "unixepoch", "+1 second", 0, 4]),
            ("SELECT id FROM epochs WHERE datetime(stamp,?,?)=datetime(?,?,?) ORDER BY id",
             ["unixepoch", "+1 minute", 0, "unixepoch", "+59 seconds"]),
            ("SELECT unixepoch(?,?,?),time(?,?,?)", [0, "unixepoch", None, 0, "unixepoch", None]),
            ("SELECT unixepoch(?,?) AS due,unixepoch(?,?) AS original",
             ["1969-12-31 23:59:59.999", "+1 second", -1, "unixepoch"]),
            ("SELECT id,unixepoch(stamp,?) AS due FROM clocks ORDER BY unixepoch(stamp,?),id",
             ["+1 hour", "-1 minute"]),
            ("SELECT id FROM dates WHERE unixepoch(stamp,?) BETWEEN ? AND ? ORDER BY id",
             ["+1 day", 1709164800, 1709251200]),
            ("SELECT unixepoch(stamp,?) AS due,count(*) FROM dates GROUP BY unixepoch(stamp,?) ORDER BY 1",
             ["+1 day", "+24 hours"]),
            ("SELECT id,unixepoch(stamp,?) AS seconds FROM epochs ORDER BY id", ["unixepoch"]),
            ("SELECT id,unixepoch(stamp,?) AS missing FROM clocks ORDER BY id", [None]),
            ("SELECT id,unixepoch(lag(stamp,?) OVER (ORDER BY id),?) FROM dates ORDER BY id", [1, "-1 hour"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) "
             "SELECT id FROM q WHERE unixepoch(stamp,?)>=? ORDER BY id LIMIT ?", [7, "+1 minute", 1709164800, 3]),
            ("SELECT id FROM dates WHERE unixepoch(stamp,?)=unixepoch(?,?) ORDER BY id",
             ["-1 day", "2024-02-28", "+0 days"]),
            ("SELECT unixepoch(?) AS seconds,typeof(unixepoch(?))",
             ["1969-12-31T23:59:59.999", "1969-12-31T23:59:59.999"]),
            ("SELECT id,unixepoch(stamp) AS seconds FROM clocks ORDER BY unixepoch(stamp),id LIMIT ?", [20]),
            ("SELECT id FROM dates WHERE unixepoch(stamp) BETWEEN ? AND ? ORDER BY id", [0, 1709164800]),
            ("SELECT unixepoch(stamp) AS seconds,count(*) FROM dates WHERE id>=? GROUP BY 1 ORDER BY 1", [1]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) "
             "SELECT id,unixepoch(stamp) AS issued FROM q WHERE unixepoch(q.stamp)>=? ORDER BY id LIMIT ?",
             [7, 1709164800, 3]),
            ("SELECT id,unixepoch(lag(stamp,?) OVER (ORDER BY id)) FROM dates ORDER BY id", [1]),
            ("SELECT id FROM dates WHERE unixepoch(stamp)=unixepoch(?) ORDER BY id", ["2024-02-29"]),
            ("SELECT strftime(?,?) AS seconds", ["%s", "1969-12-31T23:59:59.999"]),
            ("SELECT strftime(?,?),strftime(?,?)", ["%s", 0, "%s", "1970-01-01 00:59:59.999+01:00"]),
            ("SELECT id,strftime(?,stamp) AS day,strftime(?,stamp) AS ordinal FROM clocks ORDER BY id",
             ["%Y-%m-%d", "%j"]),
            ("SELECT strftime(?,stamp) AS period,count(*) FROM clocks GROUP BY 1 ORDER BY 1", ["%Y-%m"]),
            ("SELECT id FROM clocks WHERE strftime(?,stamp)=strftime(?,?) ORDER BY id", ["%Y", "%Y", 2460082]),
            ("SELECT strftime(?,?) AS year,strftime(?,?) AS month,strftime(?,?) AS prior",
             ["%Y", 1721059, "%m", "2023-02-28 24:00", "%Y-%m-%d", "00:30+01:00"]),
            ("SELECT id,strftime(?,lag(stamp,?) OVER (ORDER BY id)) AS prior FROM clocks ORDER BY id", ["%Y-%j", 1]),
            ("SELECT id,time(stamp,?) AS clock,datetime(stamp,?,?) AS prior FROM clocks ORDER BY id",
             ["SubSec", "-90 minutes", "subsecond"]),
            ("SELECT datetime(stamp,?) AS issued,count(*) FROM clocks GROUP BY 1 ORDER BY 1", ["subsecond"]),
            ("SELECT id FROM clocks WHERE time(stamp,?)=? ORDER BY id", ["subsec", "12:00:00.123"]),
            ("SELECT id,datetime(stamp,?,?) AS issued FROM epochs ORDER BY id", ["unixepoch", "subsec"]),
            ("SELECT id,time(lag(stamp,?) OVER (ORDER BY id),?,?) AS prior FROM clocks ORDER BY id",
             [1, "subsec", "+1 second"]),
            ("SELECT datetime(?,?) AS early,datetime(?,?) AS late,time(?,?,?) AS prior",
             ["-0001-01-01", "subsec", "2024-02-29 24:00", "subsecond", -1, "unixepoch", "subsec"]),
            ("SELECT id,strftime(?,stamp) AS fraction,strftime(?,stamp,?) AS shifted FROM clocks ORDER BY id",
             ["%f", "%H:%M:%f", "+1 second"]),
            ("SELECT strftime(?,stamp) AS label,count(*) FROM clocks GROUP BY 1 ORDER BY 1", ["%f"]),
            ("SELECT id FROM clocks WHERE strftime(?,stamp)=? ORDER BY id", ["%f", "00.123"]),
            ("SELECT id,strftime(?,lag(stamp,?) OVER (ORDER BY id)) AS prior FROM clocks ORDER BY id",
             ["%Y-%m-%d %H:%M:%f", 1]),
            ("SELECT strftime(?,?) AS issued,strftime(?,?,?) AS shifted",
             ["%Y-%m-%d %H:%M:%fZ", "2459717.08070103", "%Y-%m-%dT%H:%M:%f", "23:59:59.999", "+1 second"]),
            ("SELECT id,strftime(?,stamp,?) AS issued FROM epochs ORDER BY id", ["%Y-%m-%dT%H:%M:%fZ", "unixepoch"]),
            ("SELECT id,strftime(?,stamp) AS seconds FROM clocks ORDER BY id", ["%s"]),
            ("SELECT id,strftime(?,stamp,?) AS seconds FROM epochs ORDER BY id", ["%s", "unixepoch"]),
            ("SELECT strftime(?,stamp) AS seconds,count(*) FROM dates GROUP BY 1 ORDER BY 1", ["%s"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp) AS issued "
             "FROM q WHERE strftime(?,q.stamp)=? ORDER BY id LIMIT ?", [7, "%s", "%s", "1709164800", 3]),
            ("SELECT id,strftime(?,lag(stamp,?) OVER (ORDER BY id)) FROM dates ORDER BY id", ["%s", 1]),
            ("SELECT strftime(?,?,?) AS day", ["%Y-%m-%d", -62167219201, "UNIXEPOCH"]),
            ("SELECT id,strftime(?,stamp,?) AS month FROM epochs ORDER BY id", ["%m", "unixepoch"]),
            ("SELECT strftime(?,stamp,?) AS weekday,count(*) FROM epochs GROUP BY 1 ORDER BY 1", ["%w", "unixepoch"]),
            ("WITH q AS (SELECT id,stamp FROM epochs ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp,?) AS issued "
             "FROM q WHERE strftime(?,q.stamp,?)=? ORDER BY id LIMIT ?",
             [9, "%Y-%m", "unixepoch", "%w", "unixepoch", "4", 3]),
            ("SELECT id,strftime(?,lag(stamp,?) OVER (ORDER BY id),?) FROM epochs ORDER BY id",
             ["%j", 1, "unixepoch"]),
            ("SELECT strftime(?,?,?) AS issued", ["%Y-%m-%dT%H:%M:%S", -1, "UNIXEPOCH"]),
            ("SELECT strftime(?,?,?),strftime(?,?,?)", ["%H", -(2**63), "unixepoch", "%S", 2**63-1, "unixepoch"]),
            ("SELECT id,strftime(?,stamp,?) AS clock FROM epochs ORDER BY id", ["%H:%M:%S", "unixepoch"]),
            ("SELECT strftime(?,stamp,?) AS hour,count(*) FROM epochs GROUP BY 1 ORDER BY 1", ["%H", "unixepoch"]),
            ("WITH q AS (SELECT id,stamp FROM epochs ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp,?) AS issued "
             "FROM q WHERE strftime(?,q.stamp,?)=? ORDER BY id LIMIT ?",
             [9, "%H:%M", "unixepoch", "%H", "unixepoch", "00", 3]),
            ("SELECT id,strftime(?,lag(stamp,?) OVER (ORDER BY id),?) FROM epochs ORDER BY id",
             ["%S", 1, "unixepoch"]),
            ("SELECT date(?,?) AS day,date(?,?) AS next", [-1, "unixepoch", 0, "UNIXEPOCH"]),
            ("SELECT date(?,?),date(?,?)", [-(2**63), "unixepoch", 2**63-1, "unixepoch"]),
            ("SELECT id,date(stamp,?) AS day FROM epochs ORDER BY id", ["unixepoch"]),
            ("SELECT date(stamp,?) AS day,count(*) FROM epochs GROUP BY 1 ORDER BY 1", ["unixepoch"]),
            ("WITH q AS (SELECT id,stamp FROM epochs ORDER BY id LIMIT ?) SELECT id,date(stamp,?) AS day FROM q "
             "WHERE date(q.stamp,?)=? ORDER BY id LIMIT ?", [9, "unixepoch", "unixepoch", "1970-01-01", 3]),
            ("SELECT id,date(lag(stamp,?) OVER (ORDER BY id),?) FROM epochs ORDER BY id", [1, "unixepoch"]),
            ("SELECT datetime(?,?) AS issued,time(?,?) AS clock", [-1, "unixepoch", 1, "UNIXEPOCH"]),
            ("SELECT datetime(?,?),datetime(?,?)", [-(2**63), "unixepoch", 2**63-1, "unixepoch"]),
            ("SELECT id,datetime(stamp,?),time(stamp,?) FROM epochs ORDER BY id", ["unixepoch", "unixepoch"]),
            ("SELECT time(stamp,?) AS clock,count(*) FROM epochs GROUP BY 1 ORDER BY 1", ["unixepoch"]),
            ("WITH q AS (SELECT id,stamp FROM epochs ORDER BY id LIMIT ?) SELECT id,datetime(stamp,?) AS issued FROM q "
             "WHERE time(q.stamp,?)=? ORDER BY id LIMIT ?", [9, "unixepoch", "unixepoch", "00:00:00", 3]),
            ("SELECT id,datetime(lag(stamp,?) OVER (ORDER BY id),?) FROM epochs ORDER BY id", [1, "unixepoch"]),
            ("SELECT time(?,?) AS reminder", ["10:00", "+1 hour"]),
            ("SELECT time(?,?),time(?,?)", ["24:00", "0 days", "12:00", None]),
            ("SELECT id,time(stamp,?),time(stamp,?) FROM clocks ORDER BY id", ["+90 minutes", "-2 hours"]),
            ("SELECT time(stamp,?) AS reminder,count(*) FROM dates GROUP BY 1 ORDER BY 1", ["-1 hour"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,time(stamp,?) AS due FROM q "
             "WHERE time(q.stamp,?)>=? ORDER BY id LIMIT ?", [7, "+1 hour", "-30 minutes", "23:00:00", 3]),
            ("SELECT id,time(lag(stamp,?) OVER (ORDER BY id),?) FROM clocks ORDER BY id", [1, "+30 seconds"]),
            ("SELECT datetime(?,?) AS due", ["2024-03-01T00:30+01:00", "+1800 seconds"]),
            ("SELECT datetime(?,?),datetime(?,?)", [None, "-2 hours", "12:00", None]),
            ("SELECT id,datetime(stamp,?),datetime(stamp,?) FROM clocks ORDER BY id", ["+90 minutes", "-2 hours"]),
            ("SELECT datetime(stamp,?) AS due,count(*) FROM dates GROUP BY 1 ORDER BY 1", ["+1 hour"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,datetime(stamp,?) AS due FROM q "
             "WHERE datetime(q.stamp,?)>=? ORDER BY id LIMIT ?", [7, "+1 hour", "-30 minutes", "2024-02-29 23:00:00", 3]),
            ("SELECT datetime(?,?) AS due", ["2024-02-28 12:30:45.999", "+1 day"]),
            ("SELECT datetime(?,?) AS due", ["9999-12-31 24:00", "-1 day"]),
            ("SELECT datetime(?,?) AS due", [0, "1 day"]),
            ("SELECT id,datetime(stamp,?),datetime(stamp,?) FROM clocks ORDER BY id", ["-7 days", None]),
            ("SELECT datetime(stamp,?) AS due,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1", ["0 days"]),
            ("SELECT id FROM dates WHERE datetime(stamp,?)=datetime(?,?) ORDER BY id",
             ["1 day", "2024-03-02 23:30", "-1 day"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,datetime(stamp,?) AS due "
             "FROM q WHERE datetime(q.stamp,?)>=? ORDER BY id LIMIT ?",
             [7, "+14 days", "-1 day", "2024-02-28 00:00:00", 3]),
            ("SELECT datetime(?) AS issued", ["-0001-06-15 12:30:45"]),
            ("SELECT datetime(?) AS issued", [None]),
            ("SELECT id,datetime(stamp) AS issued FROM clocks ORDER BY id LIMIT ?", [9]),
            ("SELECT datetime(stamp) AS issued,count(*) AS n FROM dates GROUP BY datetime(stamp) ORDER BY 1 LIMIT ?", [8]),
            ("SELECT id FROM dates WHERE datetime(stamp)=datetime(?) ORDER BY id", ["2024-02-29 23:30:00"]),
            ("WITH q AS (SELECT id,stamp FROM clocks ORDER BY id LIMIT ?) SELECT id,datetime(stamp) AS issued "
             "FROM q WHERE datetime(q.stamp)>=datetime(?) ORDER BY id LIMIT ?", [9, "2000-01-01", 3]),
            ("SELECT strftime(?,?) AS issued", ["%Y-%m-%d %H:%M:%S", "2024-12-31 23:45-01:00"]),
            ("SELECT strftime(?,?) AS issued", ["%Y-%m-%d %H:%M", None]),
            ("SELECT id,strftime(?,stamp),strftime(?,stamp) FROM clocks ORDER BY id",
             ["%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"]),
            ("SELECT strftime(?,stamp) AS issued,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1", ["%Y-%m-%d %H:%M"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp) AS issued "
             "FROM q WHERE strftime(?,q.stamp)=? ORDER BY id LIMIT ?",
             [7, "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "2024-02-29 23:30", 3]),
            ("SELECT strftime(?,?) AS clock", ["%H:%M:%S", "23:59:59.999-01:00"]),
            ("SELECT strftime(?,?) AS clock", ["%H:%M", None]),
            ("SELECT id,strftime(?,stamp),strftime(?,stamp),strftime(?,stamp) FROM clocks ORDER BY id",
             ["%H", "%M", "%S"]),
            ("SELECT strftime(?,stamp) AS clock,count(*) AS n FROM clocks GROUP BY 1 ORDER BY 1", ["%H:%M"]),
            ("WITH q AS (SELECT id,stamp FROM clocks ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp) AS clock "
             "FROM q WHERE strftime(?,q.stamp)=? ORDER BY id LIMIT ?", [9, "%H:%M:%S", "%M", "30", 3]),
            ("SELECT strftime(?,?) AS ordinal", ["%Y-%j", "2023-12-31 24:59"]),
            ("SELECT strftime(?,?) AS ordinal", ["%j", None]),
            ("SELECT id,strftime(?,stamp),strftime(?,stamp) FROM dates ORDER BY id", ["%Y-%j", "%W"]),
            ("SELECT strftime(?,stamp) AS ordinal,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1", ["%j"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp) AS week FROM q "
             "WHERE strftime(?,q.stamp)=? ORDER BY id LIMIT ?", [7, "%W", "%j", "060", 3]),
            ("SELECT strftime(?,?) AS day", ["%Y-%m-%d", "2024-02-31"]),
            ("SELECT strftime(?,stamp) AS day,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1", ["%Y-%m-%d"]),
            ("SELECT id,strftime(?,stamp) AS day FROM dates WHERE strftime(?,stamp)=? ORDER BY id",
             ["%Y-%m-%d", "%d", "29"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp) AS day FROM q "
             "WHERE strftime(?,q.stamp)=? ORDER BY id LIMIT ?", [7, "%d", "%w", "1", 3]),
            ("SELECT strftime(?,?) AS period", ["%Y-%m", "2024-03-01 00:30+01:00"]),
            ("SELECT strftime(?,?) AS period", [None, "2024-03-01"]),
            ("SELECT id,strftime(?,stamp),strftime(?,stamp),strftime(?,stamp) FROM dates ORDER BY id",
             ["%Y", "%m", None]),
            ("SELECT strftime(?,stamp) AS period,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1", ["%Y-%m"]),
            ("SELECT id FROM dates WHERE strftime(?,stamp)=strftime(?,?) ORDER BY id", ["%m", "%m", "2024-02-01"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp) AS y FROM q "
             "WHERE strftime(?,q.stamp)=? ORDER BY id LIMIT ?", [7, "%Y", "%Y-%m", "2024-02", 2]),
            ("SELECT date(?,?,?,?) AS annual", ["2024-02-29", "start of year", "+1 year", "-1 day"]),
            ("SELECT date(stamp,?,?) AS prior,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1",
             ["start of year", "-1 year"]),
            ("SELECT id,date(stamp,?,?),date(stamp,?,?,?) FROM dates ORDER BY id",
             ["start of year", None, "start of year", "1 year", None]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp,?,?,?) AS closing FROM q "
             "WHERE date(q.stamp,?,?)=? ORDER BY id LIMIT ?",
             [7, "start of year", "+1 year", "-1 day", "start of year", "-1 year", "2023-01-01", 3]),
            ("SELECT date(?,?,?,?) AS closing", ["2024-02-01", "start of month", "+1 month", "-1 day"]),
            ("SELECT date(stamp,?,?,?) AS closing,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1",
             ["start of month", "+1 month", "-1 day"]),
            ("SELECT id,date(stamp,?,?,?),date(stamp,?,?,?) FROM dates ORDER BY id",
             ["start of month", None, "-1 day", "start of month", "+1 month", None]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp,?,?,?) AS closing FROM q "
             "WHERE date(q.stamp,?,?,?)=? ORDER BY id LIMIT ?",
             [7, "start of month", "+1 month", "-1 day", "start of month", "+1 month", "-1 day", "2024-02-29", 2]),
            ("SELECT date(?,?,?) AS prior", ["2024-03-01", "start of month", "-1 day"]),
            ("SELECT date(stamp,?,?) AS prior,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1",
             ["start of month", "-1 day"]),
            ("SELECT id,date(stamp,?,?),date(stamp,?,?) FROM dates ORDER BY id",
             ["start of month", None, None, "1 day"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp,?,?) AS prior FROM q "
             "WHERE date(q.stamp,?,?)=? ORDER BY id LIMIT ?",
             [7, "start of month", "-1 day", "start of month", "1 day", "2024-02-02", 2]),
            ("SELECT date(?,?) AS period", ["2024-01-01T00:15+01:00", "start of year"]),
            ("SELECT date(stamp,?) AS period,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1", ["start of month"]),
            ("SELECT id,date(stamp,?) AS day,date(stamp,?) AS year FROM dates ORDER BY id",
             ["START OF DAY", "start of year"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp,?) AS day FROM q "
             "WHERE date(q.stamp,?)=? ORDER BY id", [7, "start of day", "start of month", "2024-02-01"]),
            ("SELECT id,date(stamp,?) AS due,date(stamp,?) AS prior FROM dates ORDER BY id", ["+14 days", "-1 day"]),
            ("SELECT id,date(stamp,?) AS day,date(stamp,?) AS absent FROM dates ORDER BY id", ["0 days", None]),
            ("SELECT id FROM dates WHERE date(stamp,?) BETWEEN ? AND ? ORDER BY id",
             ["+1 day", "2024-02-01", "2024-03-01"]),
            ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,date(stamp,?) AS due FROM q "
             "WHERE date(q.stamp,?)=? ORDER BY id LIMIT ?", [7, "+14 days", "-1 day", "2024-02-28", 2]),
            ("SELECT date(?,?) AS leap,date(?,?) AS century", ["2024-02-28", "+1 day", "1900-03-01", "-1 DAY"]),
            ("SELECT date(?,?),date(?),date(?,?)", ["1999-12-31", "1 day", None, "9999-12-31", "+1 day"]),
            ("SELECT time(?) AS stamp,typeof(time(?)),time(?) IS NULL", ["2023-05-19T01:30:45+03:00", None, "bad"]),
            ("SELECT time(?),time(?),time(?),time(?)", [2460082, "2460082.2", "12:00\0bad", "24:01+12:30"]),
            ("SELECT time(?),time(?),time(?)", ["01:30:00.998-12:34", "not a time", "23:59:59.999"]),
            ("SELECT time(?) AS clock WHERE time(?)", ["04:00", "02:00"]),
            ("SELECT time(?) AS clock WHERE time(?)", ["04:00", "00:15"]),
            ("SELECT id,time(stamp) AS utc FROM clocks WHERE id>=? ORDER BY id", [1]),
            ("SELECT time(stamp) AS utc,count(*) FROM clocks WHERE id>? GROUP BY time(stamp) ORDER BY utc", [0]),
            ("WITH q AS (SELECT id,stamp FROM clocks ORDER BY id LIMIT ?) "
             "SELECT id,stamp FROM q WHERE time(q.stamp) BETWEEN ? AND ? ORDER BY id", [9, "00:00:00", "02:30:45"]),
            ("SELECT id FROM (SELECT id,stamp FROM clocks) q WHERE time(stamp)=time(?) "
             "OR time(stamp) IS NULL ORDER BY id", ["01:30:45+03:00"]),
            ("SELECT id FROM clocks WHERE time(stamp)>=? ORDER BY id", ["12:00:00"]),
            ("SELECT id FROM clocks WHERE time(stamp)=time(?) ORDER BY id", ["15:00+03:00"]),
            ("SELECT id FROM clocks WHERE time(stamp) LIKE ? ORDER BY id", ["%:30:45"]),
            ("SELECT id FROM clocks WHERE time(stamp) IS NULL OR time(stamp) IN (?,?) ORDER BY id", ["12:00:00", None]),
            ("SELECT count(*) FROM names a FULL JOIN clocks b ON a.id=b.id RIGHT JOIN clocks c "
             "WHERE time(?)", ["not a time"]),
            ("SELECT count(*) FROM names a FULL JOIN clocks b ON a.id=b.id RIGHT JOIN clocks c "
             "WHERE time(?)", ["23:00-03:00"]),
            ("SELECT a.id,b.id FROM names a RIGHT JOIN clocks b ON a.id=b.id AND time(b.stamp) "
             "WHERE a.id IS NULL AND b.id>=? ORDER BY b.id", [0]),
            ("SELECT a.id,b.id FROM sample a RIGHT JOIN names b ON a.id=b.id AND b.label LIKE ? "
             "WHERE a.id IS NULL ORDER BY b.id", ["a%"]),
            ("SELECT a.id,b.id FROM sample a FULL JOIN names b ON a.id=b.id AND a.id>=? ORDER BY 1,2", [7]),
            ("SELECT a.id,b.id FROM sample a FULL JOIN names b ON a.id=b.id AND a.id>=? "
             "WHERE b.id IS NULL ORDER BY 1,2 LIMIT ? OFFSET ?", [7, 2, 1]),
            ("SELECT n.id,x.raw FROM names n RIGHT OUTER JOIN (SELECT id,raw FROM sample WHERE id>?) x "
             "ON n.id=x.id AND x.raw=? ORDER BY x.id", [0, b"a\\0b"]),
            ("SELECT a.id,b.id FROM names a FULL OUTER JOIN names b ON a.id=b.id+? ORDER BY 1,2", [-1]),
            ("SELECT count(*),count(a.id),count(b.id) FROM sample a FULL JOIN names b ON a.id=b.id AND a.id>?",
             [None]),
            ("SELECT a.id,b.id,c.id FROM names a JOIN sample b ON 0 RIGHT JOIN names c ON c.id=b.id "
             "WHERE c.id>? ORDER BY c.id", [1]),
            ("SELECT a.id,b.id,c.id FROM names a FULL JOIN sample b ON a.id=b.id AND a.id<? "
             "RIGHT JOIN sample c ON b.id=c.id WHERE a.id IS NULL ORDER BY c.id", [3]),
            ("SELECT k || ? || count(*) AS label FROM prices GROUP BY k ORDER BY label", [" × "]),
            ("SELECT k,min(id) || ? || k AS label FROM prices GROUP BY k ORDER BY label,k", ["\0"]),
            ("SELECT k,k || ? || max(id) AS label FROM prices GROUP BY k ORDER BY k", [None]),
            ("SELECT k || ' / ' || count(*) FILTER (WHERE id>?) AS label FROM prices GROUP BY k "
             "HAVING label LIKE ? AND count(*)>=? ORDER BY k", [2, "1%", 1]),
            ("SELECT k FROM prices GROUP BY k HAVING (k || ? || sum(id)) GLOB ? ORDER BY k", ["_", "1_*"]),
            ("SELECT k FROM prices GROUP BY k ORDER BY (sum(id) || ? || k) DESC,k LIMIT ?", [" · ", 3]),
            ("SELECT k FROM prices GROUP BY k HAVING (k || sum(id)) LIKE ? ORDER BY k", [None]),
            ("SELECT k || ? || avg(id) AS title FROM prices WHERE k>=? GROUP BY k ORDER BY 1", ["=", 2]),
            ("SELECT label || ' / ' || count(*) AS title FROM names WHERE id>? GROUP BY label "
             "HAVING title NOT GLOB ? ORDER BY title", [0, "a*"]),
            ("SELECT k || ? || group_concat(id,',') FROM prices WHERE id>=? GROUP BY k ORDER BY k", [": ", 1]),
            ("SELECT id || ? || max(s) FROM sample WHERE id=? GROUP BY id", ["🌕", 3]),
            ("SELECT min(id) || ? || id FROM sample WHERE id=? GROUP BY id", ["", 2]),
            ("SELECT k || ? || count(*) FROM (SELECT k FROM prices WHERE id>=?) GROUP BY k ORDER BY 1", ["/", 4]),
            ("WITH q AS (SELECT k FROM prices WHERE id>=?) SELECT k || ? || count(*) FROM q GROUP BY k ORDER BY k",
             [4, "/"]),
            ("SELECT k,k || ? || min(id) FROM prices WHERE k>? GROUP BY k HAVING count(*)>=? "
             "ORDER BY k || ? || count(*)", ["->", 0, 1, "/"]),
            ("SELECT printf(?,?) AS title,format('%d',?),format('%+03i',?)", ["Track %04d", 7, None, -1]),
            ("SELECT printf('%d',?),format('%x',?),printf('%04X',?)", [b" +34\xff", -1, 42]),
            ("SELECT printf(?,?),format(?,?)", ["%+ 04i", 7, "% +04d", 7]),
            ("SELECT format(?,?),format('%u',?)", ["[%+024i]", -(2**63), -1]),
            ("SELECT printf('%d',?),printf('%d',?),format('%d',?)", ["3.9", "3e2", b" -3\0x"]),
            ("SELECT format(?,id),printf('%03d',raw) FROM sample WHERE id>=? ORDER BY id", ["T-%04d", 0]),
            ("SELECT k,format(?,count(*)) AS label FROM prices WHERE id>? GROUP BY k ORDER BY label,k",
             ["%d item(s)", 1]),
            ("SELECT printf('%d',avg(amount)) FROM prices WHERE k=?", [1]),
            ("SELECT format('%04d',min(id) FILTER (WHERE k=?)) AS first FROM prices", [5]),
            ("SELECT format('item %% %o',id) FROM sample WHERE id>?", [999]),
            ("SELECT label,count(*) FROM (SELECT * FROM names) GROUP BY id LIMIT ?", [2]),
            ("SELECT sum(k),amount FROM (SELECT * FROM prices LIMIT ?)", [4]),
            ("SELECT k,id,amount,count(*) FROM prices WHERE id>=? GROUP BY k ORDER BY k", [2]),
            ("SELECT k,id,max(amount) AS price FROM prices WHERE id<=? GROUP BY k ORDER BY price,k", [7]),
            ("SELECT id,amount,min(k) FILTER (WHERE id>?) FROM prices", [5]),
            ("SELECT id,amount,max(k) FROM prices WHERE id>?", [7]),
            ("SELECT k,id,amount,min(id) FROM prices WHERE id<=? GROUP BY k ORDER BY k", [7]),
            ("SELECT id,s,raw,max(id) FROM sample WHERE id<=?", [4]),
            ("SELECT rowid,b,max(id) FROM sample WHERE id<=?", [5]),
            ("SELECT k,id FROM prices WHERE k>=? GROUP BY k ORDER BY k", [1]),
            ("SELECT sum(amount) FILTER (WHERE k>=?) OVER () AS s FROM prices", [4]),
            ("SELECT avg(amount) OVER (ORDER BY id ROWS ? PRECEDING) AS a FROM prices", [1]),
            ("SELECT sum(s) OVER () FROM sample WHERE id=?", [0]),
            ("SELECT id,v,sum(v) OVER w,avg(v) OVER w,total(v) OVER w FROM readings WHERE k<=? "
             "WINDOW w AS (PARTITION BY k ORDER BY id ROWS ? PRECEDING) ORDER BY id", [2, 2]),
            ("SELECT id,sum(v) OVER (ORDER BY id ROWS BETWEEN ? FOLLOWING AND ? FOLLOWING) "
             "FROM readings WHERE k<=? ORDER BY id", [1, 2, 2]),
            ("SELECT id,sum(v) FILTER (WHERE k<?) OVER (ORDER BY id ROWS ? PRECEDING) "
             "FROM readings ORDER BY id", [3, 1]),
            ("SELECT id,sum(v) OVER (ORDER BY id DESC ROWS CURRENT ROW) FROM readings WHERE k=? ORDER BY id", [2]),
            ("SELECT id,sum(b) OVER w,total(b) OVER w,avg(b) OVER w FROM sample WHERE id>=? "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY id", [0, 3]),
            ("WITH q(i,v) AS (VALUES(1,?),(2,?),(3,?),(4,?)) SELECT i,sum(v) OVER "
             "(ORDER BY i ROWS CURRENT ROW) FROM q ORDER BY i", ["01", b"2", None, "3"]),
            ("SELECT id FROM readings WHERE k<=? ORDER BY sum(v) OVER (ORDER BY id ROWS ? PRECEDING),id", [2, 1]),
            ("SELECT sum(amount) FILTER (WHERE r>=?) AS paid FROM prices", [2]),
            ("SELECT lag(sum(amount)) OVER (ORDER BY k) AS prev FROM prices WHERE k>=? GROUP BY k", [1]),
            ("SELECT sum(amount) FROM prices WHERE k=?", [4]),
            ("SELECT total(raw) FROM sample WHERE id<?", [6]),
            ("SELECT total(label) FROM names WHERE id>=?", [2]),
            ("SELECT sum(v),typeof(sum(v)),total(v),avg(v) FROM readings WHERE k=?", [1]),
            ("SELECT sum(v),typeof(sum(v)),total(v),avg(v) FROM readings WHERE k=?", [2]),
            ("SELECT sum(v),total(v),avg(v) FROM readings WHERE k=?", [0]),
            ("SELECT k,sum(DISTINCT v),avg(DISTINCT v),total(DISTINCT v) FROM readings WHERE k<=? "
             "GROUP BY k ORDER BY k", [2]),
            ("SELECT sum(v) FILTER (WHERE id<=?),avg(v) FILTER (WHERE id BETWEEN ? AND ?) FROM readings", [9, 5, 7]),
            ("SELECT sum(v),count(v) FROM readings WHERE id=?", [9]),
            ("SELECT sum(v),avg(v),total(v) FROM (SELECT v FROM readings ORDER BY id LIMIT ?)", [8]),
            ("WITH q(v) AS (VALUES (?),(?),(?),(?)) SELECT sum(v),avg(v),total(v) FROM q",
             [" +002", "3.25 seconds", b"6\xff", None]),
            ("SELECT sum(DISTINCT raw),total(raw),avg(raw) FROM sample WHERE id>=?", [0]),
            ("SELECT sum(b),total(b),avg(b) FROM sample WHERE id BETWEEN ? AND ?", [3, 12]),
            ("SELECT k FROM readings WHERE k<=? GROUP BY k HAVING sum(v)>? ORDER BY avg(v),k", [2, 1]),
            ("SELECT x.k,sum(y.v) FROM readings x LEFT JOIN readings y ON x.id=y.id WHERE x.id<=? "
             "GROUP BY x.k ORDER BY x.k", [8]),
            ("SELECT id,upper(substring(label,?,?)),lower(substr(label,?,?)) AS small FROM names ORDER BY id",
             [1, 3, 1, 3]),
            ("SELECT upper(substr(label,?,?)) AS initial,count(*) FROM names GROUP BY 1 "
             "ORDER BY -1 * count(1),initial LIMIT ?", [1, 1, 5]),
            ("SELECT upper(substr(label,1,?)),lower(substr(label,1,?)),count(*) FROM names "
             "GROUP BY 1,2 ORDER BY 1,2", [1, 1]),
            ("SELECT upper(substr(label,?)) FROM names WHERE id=?", [2, 7]),
            ("SELECT a.id,b.id FROM names a JOIN names b ON upper(substr(a.label,1,?))=upper(substr(b.label,1,?)) "
             "ORDER BY a.id,b.id", [1, 1]),
            ("SELECT a.id,b.id FROM names a LEFT JOIN names b ON "
             "lower(substr(b.label,1,?))=upper(substr(a.label,1,?)) ORDER BY a.id,b.id", [2, 2]),
            ("SELECT id,substr(label,?,?),lower(substring(label,?,?)) AS folded FROM names WHERE id>=? "
             "ORDER BY id", [1, 2, 2, 3, 0]),
            ("SELECT substr(label,?) AS tail FROM names ORDER BY id", [2**31-1]),
            ("SELECT substr(label,1,?) AS wide FROM names ORDER BY id", [2**31-1]),
            ("SELECT lower(substr(label,?,?)) AS prefix,count(*) FROM names GROUP BY 1 ORDER BY 1", [1, 1]),
            ("SELECT substr(label,?,?) AS prefix,count(*) FROM names GROUP BY substr(label,?,?) ORDER BY 1",
             [2, 0, 2, 0]),
            ("SELECT a.id,b.id FROM names a JOIN names b ON substr(a.label,1,?)=lower(substr(b.label,?,?)) "
             "WHERE a.id>=? ORDER BY a.id,b.id", [2, 1, 2, 0]),
            ("SELECT a.id,substr(a.label,1,?) AS title,b.id FROM names a LEFT JOIN names b ON "
             "lower(substr(b.label,?,?))=substr(a.label,?,?) WHERE b.id IS NULL ORDER BY a.id LIMIT ?",
             [3, 1, 2, 2, 2, 6]),
            ("SELECT count(*) FROM names a LEFT JOIN names b ON "
             "lower(substr(a.label,?,?))=lower(substr(b.label,?,?)) WHERE a.id>=?", [1, 2, 1, 2, 1]),
            ("SELECT substr(label,?,?) AS part FROM (SELECT label FROM names WHERE id>? ORDER BY id LIMIT ?) AS q",
             [2, 1, 2, 4]),
            ("SELECT id,amount FROM prices WHERE amount BETWEEN .99 AND ? ORDER BY id", [3]),
            ("SELECT id FROM prices WHERE id BETWEEN -1.25 AND ? ORDER BY id", [2]),
            ("SELECT k,sum(amount) FROM prices WHERE k<? GROUP BY k HAVING sum(amount)>=4.25 ORDER BY k", [4]),
            ("SELECT id FROM prices WHERE id=2.25 LIMIT ?", [3]),
            ("SELECT id FROM prices WHERE amount > 2.5e0 AND id>=? ORDER BY id", [2]),
            ("SELECT id FROM prices WHERE amount IN (2.5,?,NULL) ORDER BY id", [7]),
            ("SELECT count(*) FROM prices WHERE id>? AND id<5.25", [2]),
            ("SELECT id,amount FROM (SELECT id,amount FROM prices WHERE id<?) q WHERE amount>1.50 ORDER BY id", [7]),
            ("SELECT id FROM names WHERE label LIKE label AND id>=? ORDER BY id", [0]),
            ("SELECT id FROM names WHERE label NOT GLOB concat(label,?) ORDER BY id", ["?"]),
            ("SELECT id FROM names WHERE glob(label,label) IS NULL ORDER BY id LIMIT ?", [5]),
            ("SELECT id FROM names WHERE label LIKE concat(?,label,?) ORDER BY id", ["%", None]),
            ("SELECT id FROM names WHERE glob(concat(?,label),label)=? ORDER BY id", ["*", 1]),
            ("SELECT a.id,b.label FROM names a LEFT JOIN names b ON a.id=b.id AND b.label GLOB concat(a.label,?) "
             "WHERE a.id>=? ORDER BY a.id", ["*", 0]),
            ("SELECT count(*) FROM names a JOIN names b ON a.id=b.id WHERE like(b.label,a.label)=?", [1]),
            ("SELECT id FROM names WHERE NOT (label GLOB label OR id=?) ORDER BY id", [0]),
            ("SELECT json_extract(?,?),json_extract(?,?)", [r'"a\u0000b"', "$", '["雪"]', "$[0]"]),
            ("SELECT json_extract(?,?),json_extract(?,?)", [r'"\uD83E\uDE90"', "$", '{"a":null}', "$.a"]),
            ("SELECT json_extract(?,?),json_extract(?,?)", ["9223372036854775807", "$", "-9223372036854775808", "$"]),
            ("SELECT json_extract(?,?),json_extract(?,?)", ["9223372036854775808", "$", "-1.25", "$"]),
            ("SELECT json_extract(?,?),json_extract(?,?)", ['{"a":3,"a":4}', "$.a", "true", None]),
            ("SELECT json_extract(?,?),json_extract(?,?)", [None, "$", '{"a":false}', "$.a"]),
            ("SELECT json(?),json_valid(?),json_valid(json(?))", ['{a:5,b:6,}']*3),
            ("SELECT json(?),json_extract(json(?),?)", ['{a:5,a:3}', '{a:5,a:3}', "$.a"]),
            ("SELECT json(?) AS body", ['{ MNO_123$xyz : 789, _:[1,2,], $:3, }']),
            ("SELECT json(?)", [r'{x:1.2340e-08,"雪":"a,] ,} \" \u0000",}']),
            ("SELECT json(?)", ['{a:1,}\0x']),
            ("SELECT json(?)", ['{null0:1,True:2,inf0:3}']),
            ("SELECT json(?),json_valid(?)", ["{/*x*/'a':'/*tag*/',}"]*2),
            ("SELECT json(?)", [r"""{'x"y': 'he\'s "here"', c:'\x41\0x\u00ff',}"""]),
            ("SELECT json_quote(json(?))", ["[// hi\u2028'雪\\\r\n💿',]"]),
            ("SELECT json(?)", ["[+0x36,-0X0,0Xffffffffffffffff,-0x10000000000000000]"]),
            ("SELECT json(?)", ["[+4., -.2e+03, 0.E-1, +Inf, -infinity, NaN, snan, QNaN]"]),
            ("SELECT json_valid(json(?))", ["\ufeff[1,\u3000'2',]"]),
            ("SELECT json_extract(json(?),?)", ["{'name': 'O\\'Brien', name: 1,}", "$.name"]),
            ("SELECT fullkey,atom FROM json_tree(json(?)) ORDER BY id", ["{ids:[0x36,+2,/*x*/54.,NaN,]}"]),
            ("SELECT json_quote(json(?)),json_array(json(?))", ['[1,2,]', '{q:"hi",}']),
            ("SELECT json_object(?,json(?))", ["tracks", "{ids:[54,2,54,9999,],}"]),
            ("SELECT json_replace(doc,?,json(?)) FROM documents", ["$.a", "[1,2,]"]),
            ("SELECT json_set(?,?,json(?))", ['{}', "$.tracks", '[54,2,]']),
            ("SELECT json(?)", ["["*1000+"2,"+"]"*1000]),
            ("SELECT key,value,type FROM json_each(json(?),?)", ["{ids:[54,2,null,54,9999,],}", "$.ids"]),
            ("SELECT fullkey,atom FROM json_tree(json(?)) ORDER BY id", ["{a:[1,null,],a:2,}"]),
            ("SELECT j.key,j.value,n.label FROM (SELECT key,value FROM json_each(json(?),?)) j "
             "LEFT JOIN names n ON n.id=j.value ORDER BY j.key", ["{ids:[1,7,7,99,],}", "$.ids"]),
            ("SELECT json(?),json_extract(?,?)", [' [ true, " a b " ] ', '{"d":{"a": 2, "a": null}}', "$.d"]),
            ("SELECT ? -> ?,? ->> ?", ['{"1":0}', "$.1", '[3,4]', 1]),
            ("SELECT ? -> ?,? ->> ?", ['{"a":null}', "a", '{"a":null}', "a"]),
            ("SELECT ? -> ?,? ->> ?", ['"a\\u0000b"', "$", '"a\\u0000b"', "$"]),
            ("SELECT ? -> ?,? ->> ?", ['["雪"]', None, None, 0]),
            ("SELECT ? ->> 0,typeof(? ->> 0)", ["[9223372036854775807]", "[9223372036854775807]"]),
            ("SELECT ? -> 0,? ->> 1,? ->> 2", ["[false]", "[1,2.25]", "[3]"]),
            ("SELECT ? -> ? -> ? ->> ?", ['{"x":[{"k":"☾"}]}', "x", 0, "k"]),
            ("SELECT id,doc->?,doc->>? FROM documents ORDER BY id", ["a", "a"]),
            ("SELECT id FROM documents WHERE doc -> ? ->> ?=? ORDER BY id", ["a", 1, "雪"]),
            ("SELECT doc ->> ? AS v,count(*) FROM documents GROUP BY v ORDER BY v", ["a"]),
            ("SELECT doc ->> ? FROM (SELECT doc FROM documents WHERE id=?)", ["$.a[1]", 3]),
            ("WITH q AS (SELECT doc FROM documents WHERE id=?) SELECT doc -> ? ->> ? FROM q", [3, "a", 0]),
            ("SELECT json_extract(?,?,?,?)", ['{"a":1,"b":2}', "$.b", "$.a", "$.b"]),
            ("SELECT json_extract(?,?,?,?)", ['{"a":[]}', "$.a", "$.b", None]),
            ("SELECT json_extract(?,?,?)", [None, "$[0]", "$"]),
            ("SELECT json_extract(?,?,?)", ['{"a":1,"a":2}', "$.a", "$"]),
            ("SELECT json_extract(?,?,?)", [r'["雪","\u0000"]', "$[1]", "$[0]"]),
            ("SELECT json_extract(?),json_extract()", ["bad"]),
            ("SELECT json_extract(?,?,?)", ['[9223372036854775808,2.5000]', "$[1]", "$[0]"]),
            ("SELECT json_object(?,json_array(?,?),?,json(?)) AS doc", ["id", 0, None, "items", "[1,2]"]),
            ("SELECT json_object(?,?,?,?)", ["a\0b", 'a"\n\tb', "a\0b", "雪\0"]),
            ("SELECT json_quote(?),json_quote(?),json_quote(?)", [None, -2**63, 2**63-1]),
            ("SELECT json_quote(?),json_array(?,?)", ["".join(map(chr, range(32))), "🍒", ""]),
            ("SELECT json_array(?,json(?),json_quote(?))", ["[1]", "[1]", "[1]"]),
            ("SELECT json_array(? -> ?,? ->> ?)", ['{"a":[1]}', "a", '{"a":[1]}', "a"]),
            ("SELECT json_array(CASE WHEN ? THEN json_array(?) ELSE json(?) END,?)", [1, 2, "bad", 3]),
            ("SELECT json_array(coalesce(?,json_object(?,?)),ifnull(?,json_quote(?)))", [None, "id", 1, "[]", b""]),
            ("SELECT json_extract(json_object(?,json_array(?,?)),?)", ["a", None, -42, "$.a[1]"]),
            ("SELECT json_type(json_array(?),?),typeof(json_quote(?))", [None, "$[0]", None]),
            ("VALUES(json_array(?)),(json_object(?,?))", [1, "id", 2]),
            ("SELECT json_group_array(v) FROM (SELECT json_array(?,?) AS v)", [1, None]),
            ("SELECT json_group_array(json_object(?,?,'tags',json_array(?,?))) AS row", ["id", 7, None, "雪"]),
            ("SELECT json_group_array(json_object(?,?)),? AS extra WHERE ?", [None, b"", "extra", 0]),
            ("SELECT json_group_array(json_quote(?)),? AS txt,json_group_array(json_array(?))", ["[]", 2, 3]),
            ("SELECT json_group_array(json_extract(?,?)) AS names", ['{"name":"Alice"}', "$.name"]),
            ("SELECT json_group_array(? ->> ?),json_group_array(? -> ?) AS fragments",
             ['{"a":[1]}', "a", '{"a":[1]}', "a"]),
            ("SELECT json_group_array(json_extract(?,?)),json_group_array(?) WHERE ?", [None, "$", b"", 0]),
            ("SELECT json_group_array(json_extract(?,?)) WHERE ?", ["bad", "$", 0]),
            ("SELECT json_extract(json_group_array(json_extract(doc,?)) FILTER (WHERE id>=?),?) AS answer "
             "FROM documents WHERE id<?", ["$.a", 3, "$[0][0]", 5]),
            ("SELECT json_extract(json_group_array(doc -> ?),?,?) AS pair FROM documents WHERE id>=?",
             ["a", "$[0]", "$[1]", 3]),
            ("SELECT json_array_length(json_group_array(DISTINCT label)) AS n FROM names WHERE id>?", [4]),
            ("SELECT json_valid(json_group_object(id,label)),json_type(json_group_array(label),?) "
             "FROM names WHERE id<=?", ["$[1]", 3]),
            ("SELECT json_extract(json_group_object(id,label),?) AS title FROM names", ["$.3"]),
            ("SELECT json_extract(json_group_array(v),?) AS x FROM totals WHERE i=?", ["$[0]", 1]),
            ("SELECT json_type(json_group_array(v),?) FROM totals WHERE i>?", [None, 11]),
            ("SELECT k,json_array_length(json_group_array(v) FILTER (WHERE id>?)) AS n FROM readings "
             "WHERE id<>8 GROUP BY k HAVING n>=? ORDER BY n DESC,k", [4, 1]),
            ("SELECT k FROM readings WHERE id<>8 GROUP BY k ORDER BY json_extract(json_group_array(v),?),k LIMIT ?", ["$[0]", 3]),
            ("SELECT json_type(json_group_array(label),?) AS kind FROM (SELECT label FROM names WHERE id>=?)",
             ["$[1]", 3]),
            ("WITH q AS (SELECT label FROM names WHERE id>=?) SELECT json_extract(json_group_array(label),?) "
             "FROM q", [3, "$[0]"]),
            ("SELECT json_group_array(json_extract(doc,?)),json_group_array(doc ->> ?),"
             "json_group_array(doc -> ?) FROM documents WHERE id>=?", ["$.a", "a", "a", 1]),
            ("SELECT json_group_array(json_extract(doc,?,?)) FILTER (WHERE id>=?) AS data "
             "FROM documents WHERE id<=?", ["$.a", "$.a[1]", 2, 6]),
            ("SELECT json_group_array(json_object('id',id,'label',label)) AS records FROM names WHERE id<=?", [7]),
            ("SELECT json_group_array(json_object('v',value,'id',k)) FROM keyed WHERE k=?", [3]),
            ("SELECT json_group_array(json_object('id',id,'v',doc -> ?,'plain',doc ->> ?)) "
             "FILTER (WHERE id>?) AS items FROM documents WHERE id<?", ["a", "a", 0, 7]),
            ("SELECT json_group_array(json_object('id',id,'pair',json_extract(doc,?,?),'more',json(doc))) "
             "FROM documents WHERE id=?", ["$.a", "$.b", 3]),
            ("SELECT json_group_array(json_object('id',id,'value',label)) FROM names WHERE id>?", [10]),
            ("SELECT json_group_array(json_object('id',n.id,'tag',n.label,'value',d.doc -> ?)) "
             "FROM names n LEFT JOIN documents d ON n.id=d.id WHERE n.id<=?", ["a", 8]),
            ("SELECT json_group_array(json_object('entry',doc -> ?)) FILTER (WHERE id<=?) FROM documents", ["a", 5]),
            ("SELECT json_group_object(id,json_extract(doc,?)) AS keyed FROM documents WHERE id<=?", ["$.a", 6]),
            ("SELECT json_group_array(DISTINCT doc ->> ?) FROM documents WHERE id>=?", ["a", 1]),
            ("SELECT json_group_array(json_extract(doc,?)) FROM documents WHERE id>?", [None, 1]),
            ("SELECT json_group_array(json_extract(doc,?)) FROM (SELECT doc FROM documents "
             "WHERE id>=? ORDER BY id LIMIT ?) q", ["$.a", 1, 5]),
            ("WITH q AS (SELECT doc FROM documents WHERE id>=? ORDER BY id LIMIT ?) "
             "SELECT json_group_array(doc -> ? ->> ?) AS second FROM q", [1, 5, "a", 1]),
            ("SELECT json_group_array(json_extract(doc,?)) FROM documents WHERE id>?", ["$.a", 20]),
            ("SELECT json_group_array(json_extract(?,?)) AS result", [r'{"v":"a\u0000b"}', "$.v"]),
            ("SELECT id,json_extract(doc,?,?,?) FROM documents ORDER BY id", ["$.a", "$.a[0]", "$.a[1]"]),
            ("SELECT json_extract(doc,?,?) AS k,count(*) FROM documents GROUP BY k ORDER BY k", ["$.a", "$.b"]),
            ("SELECT id FROM documents WHERE json_extract(doc,?,?)=? ORDER BY id", ["$.a", "$.x", "[false,null]"]),
            ("SELECT json_extract(j,?,?,?) FROM (SELECT json_group_array(id) AS j FROM names WHERE id=?)",
             ["$[0]", "$[1]", "$", 3]),
            ("WITH q AS (SELECT doc FROM documents WHERE id=?) SELECT json_extract(doc,?,?,?) FROM q",
             [3, "$.a[0]", "$.a[2]", "$.a[1]"]),
            ("SELECT id,json_extract(doc,?),json_extract(doc,?) FROM documents ORDER BY id", ["$.a", "$.a[1]"]),
            ("SELECT id FROM documents WHERE json_extract(doc,?)=? ORDER BY id", ["$.a[1]", "雪"]),
            ("SELECT count(*) FROM documents WHERE json_extract(doc,?) BETWEEN ? AND ?", ["$[0]", -1, 1]),
            ("SELECT json_extract(doc,?) AS v,count(*) FROM documents GROUP BY v ORDER BY v", ["$.a"]),
            ("SELECT json_extract(j,?) FROM (SELECT json_group_array(label) AS j FROM names WHERE id=?)",
             ["$[0]", 3]),
            ("SELECT json_extract(j,?) FROM (SELECT json_group_object(CAST(id AS TEXT),label) AS j FROM names "
             "WHERE id<=?)", ["$.7", 8]),
            ("WITH q AS (SELECT doc FROM documents WHERE id=?) SELECT json_extract(doc,?) FROM q", [3, "$.a[0]"]),
            ("SELECT id,json(doc) FROM documents WHERE id>=? ORDER BY id", [0]),
            ("SELECT json_extract(json_extract(?,?),?)", ['{"a":["3"]}', "$.a", "$[0]"]),
            ("SELECT json_type(?,?),json_array_length(?,?)", ['{"a":[true]}', "$.a[0]", "[]", "$"]),
            ("SELECT json_valid(?),json_valid(?),json_valid(?),json_valid(?)", ["{x:1}", '["雪"]', None, 42]),
            ("SELECT json_type(?),json_type(?),json_type(?,?)", [None, "null", "{}", "$.x"]),
            ("SELECT id,json_type(doc,?),json_array_length(doc,?) FROM documents ORDER BY id", ["$.a", "$.a"]),
            ("SELECT count(*) FROM documents WHERE json_type(doc,?)=?", ["$.a", "array"]),
            ("SELECT id FROM documents WHERE json_array_length(doc,?)>? ORDER BY id", ["$.a", 0]),
            ("SELECT json_type(doc,?) AS kind,count(*) FROM documents GROUP BY kind ORDER BY kind", ["$.a"]),
            ("SELECT json_type(d,?) AS kind FROM (SELECT doc AS d FROM documents WHERE id=?)", ["$.a[1]", 3]),
            ("SELECT json_type(doc,?) FROM (SELECT doc FROM (SELECT doc FROM documents WHERE id>=?) "
             "ORDER BY doc LIMIT ?) LIMIT ?", ["$.a", 3, 3, 2]),
            ("WITH q AS (SELECT doc FROM documents WHERE id=?), r AS (SELECT json_type(doc,?) AS k FROM q) "
             "SELECT k FROM r WHERE k=?", [3, "$.a", "array"]),
            ("SELECT json_array_length(j),json_type(j,?) FROM "
             "(SELECT json_group_array(label) AS j FROM names WHERE id<?)", ["$[0]", 1]),
            ("SELECT glob(?,s) FROM (SELECT label AS s FROM names WHERE id=?)", ["S*", 8]),
            ("SELECT id,glob(?,label),like(?,label) AS folded FROM names WHERE id>=? ORDER BY id", ["S*", "s%", 0]),
            ("SELECT glob(?,?),like(?,?),glob(?,?)", ["a?", "a\0b", "é%", "Éclair", None, "anything"]),
            ("SELECT label GLOB ?,label NOT LIKE ? FROM names ORDER BY id", ["[A-Z]*", "_%"]),
            ("SELECT label LIKE ? ESCAPE ?,like(?,label,?) FROM names ORDER BY id",
             ["雪~🪐", "~", "S雪now%", "雪"]),
            ("SELECT id FROM names WHERE label NOT LIKE ?2 ESCAPE ?1 ORDER BY id", ["!\0tail", "S!n%"]),
            ("SELECT label NOT LIKE ? ESCAPE ?,like(?,label,?) FROM names ORDER BY id",
             ["%", None, None, "~"]),
            ("SELECT label LIKE ? ESCAPE ? AS hit,count(*) FROM names GROUP BY like(?,label,?) ORDER BY 1",
             ["A~\0tail", "~", "A~\0tail", "~"]),
            ("WITH q AS (SELECT id,city FROM regions) SELECT id FROM q WHERE like(?,city,'!') ORDER BY id", ["!A%"]),
            ("SELECT id FROM names WHERE like(?,label,?) ORDER BY id", ["%", "!"]),
            ("SELECT label FROM names WHERE glob(?,label)=? ORDER BY id LIMIT ?", ["S?*", 1, 5]),
            ("SELECT id FROM names WHERE NOT glob(?,label) OR like(?,label) IS NULL ORDER BY id", ["[", None]),
            ("SELECT id FROM names WHERE like(?,label)=? ORDER BY id", ["missing", 1]),
            ("SELECT glob(?,label) AS hit,count(*) FROM names GROUP BY hit ORDER BY hit", ["?*"]),
            ("SELECT label LIKE ? AS hit,count(*) FROM names GROUP BY like(?,label) ORDER BY 1", ["a%", "a%"]),
            ("SELECT x.id,glob(?,y.label) FROM sample x LEFT JOIN names y ON x.id=y.id AND like(?,y.label) "
             "WHERE x.id<? ORDER BY x.id", ["Snow*", "S%", 12]),
            ("SELECT id,ifnull(label,?) AS credit,coalesce(?,label,?) FROM names WHERE id<? ORDER BY id",
             ["uncredited", None, b"missing", 5]),
            ("SELECT coalesce(?,raw,?,?),ifnull(raw,?) FROM sample WHERE id<=? ORDER BY id",
             [None, "empty", 0, b"x\0y", 17]),
            ("SELECT coalesce(?,raw,?),coalesce(?,?) FROM sample WHERE id<? ORDER BY id LIMIT ?",
             [b"\xff", "unused", None, -1, 8, 5]),
            ("SELECT ifnull(value,?) AS v,coalesce(NULL,?) FROM keyed WHERE k>=? ORDER BY k LIMIT ?",
             ["empty", b"\x00", 0, 3]),
            ("SELECT ifnull(r,?),coalesce(NULL,amount,?) FROM prices WHERE id<=? ORDER BY id", [0, "free", 5]),
            ("SELECT coalesce(raw,?) AS value FROM sample WHERE id<?", [b"n/a", 0]),
            ("SELECT coalesce(b,?) AS value FROM sample WHERE id<=? ORDER BY id", [b"\x00"*8000, 3]),
            ("SELECT x.id,ifnull(y.label,?) AS who FROM sample x LEFT JOIN names y ON x.id=y.id "
             "WHERE x.id>? ORDER BY x.id", ["unknown", 6]),
            ("SELECT typeof(count(*)) FROM (SELECT id FROM names WHERE id>?)", [0]),
            ("SELECT concat(count(*),' titles') AS label FROM (SELECT label FROM names WHERE id>?)", [100]),
            ("SELECT sum(amount),total(amount),avg(amount),count(*) FROM "
             "(SELECT amount FROM prices ORDER BY id LIMIT ? OFFSET ?) q", [3, 0]),
            ("WITH q AS (SELECT k,sum(amount) AS s FROM prices WHERE k<? GROUP BY k ORDER BY k LIMIT ?) "
             "SELECT sum(s) AS grand FROM q HAVING grand>? LIMIT ? OFFSET ?", [4, 3, 2, 1, 0]),
            ("SELECT total(n),count(*),sum(n) FROM (SELECT n FROM sample ORDER BY id LIMIT ?) "
             "WHERE n>? HAVING count(*)=?", [5, 10, 0]),
            ("SELECT min(label),max(label),count(DISTINCT label) FROM "
             "(SELECT label FROM names ORDER BY id LIMIT ? OFFSET ?) q", [0, 4]),
            ("SELECT s FROM (SELECT sum(n) AS s FROM (SELECT n FROM sample WHERE id>?) q) LIMIT ?", [10, 1]),
            ("SELECT round(avg(n)) FROM (SELECT n FROM sample WHERE id>?) LIMIT ? OFFSET ?", [2, 1, 1]),
            ("SELECT sum(r),total(r),avg(r) FROM prices WHERE k=?", [1]),
            ("SELECT k,sum(amount),typeof(sum(amount)),avg(amount),total(amount) FROM prices "
             "WHERE k<? GROUP BY k ORDER BY k", [4]),
            ("SELECT sum(amount),avg(amount),total(amount) FROM prices WHERE k>?", [9]),
            ("SELECT k,sum(DISTINCT amount) AS s,avg(DISTINCT r) FROM prices WHERE k<? "
             "GROUP BY k HAVING s>? ORDER BY s,k LIMIT ?", [4, 0, 2]),
            ("SELECT ?-sum(amount),round(avg(amount)),sum(r) FROM prices WHERE k=?", [15, 1]),
            ("SELECT k,avg(x),total(x),sum(x) FROM (SELECT k,amount AS x FROM prices WHERE k<?) "
             "GROUP BY k ORDER BY k", [4]),
        ])
        cases.append(("SELECT id FROM names WHERE label NOT LIKE ? AND id>? ORDER BY id LIMIT ? OFFSET ?",
                      ["s%", 1, 3, 1]))
        for value in values:
            for sql in ("SELECT id,raw FROM sample WHERE raw=? ORDER BY id",
                        "SELECT id FROM sample WHERE s=? ORDER BY id DESC LIMIT ?",
                        "SELECT count(*) FROM sample WHERE b=?",
                        "SELECT k FROM keyed WHERE value=? ORDER BY k"):
                if type(value) is int and "raw=?" not in sql:
                    continue
                cases.append((sql, [value, 1] if "LIMIT" in sql else [value]))
        cases.extend([("SELECT ? + 3 * ?, ? AS tag, ?, ?, ?", [2, -1, "hi", b"\x00\xff", None, "a\0b"]),
                      ("SELECT ? WHERE ?", [b"empty", 0]),
                      ("WITH q AS (SELECT rowid, RAW, b FROM sample WHERE raw=? ORDER BY id) SELECT q.* FROM q",
                       ["a\0b"]),
                      ("SELECT x.b,x.raw,x.r FROM (SELECT b,raw,id AS r FROM sample WHERE raw=?) x",
                       [b"\0\xff"*3000]),
                      ("WITH q AS (SELECT DISTINCT n FROM sample WHERE id<?) SELECT count(*) FROM q", [6]),
                      ("SELECT s FROM (SELECT s FROM sample WHERE id=?)", [-1]),
                      ("SELECT * FROM (SELECT ? AS x, ? AS b, ? AS n)", ["a\0b", b"\x00", None]),
                      ("SELECT n FROM sample WHERE id IN (SELECT id FROM names WHERE label LIKE ?) ORDER BY id",
                       ["S%"]),
                      ("SELECT a.id FROM sample a WHERE a.n IN (SELECT b.id FROM names b "
                       "WHERE b.id=a.id AND b.label LIKE ?) ORDER BY a.id", ["S%"]),
                      ("SELECT a.id FROM sample a WHERE a.n NOT IN (SELECT b.id FROM names b "
                       "WHERE b.label=? AND b.id=a.id) ORDER BY a.id LIMIT ?", ["a\0b", 8]),
                      ("SELECT count(*) FROM names a WHERE a.id IN (SELECT b.n FROM sample b "
                       "WHERE a.id=b.n AND b.raw=?)", [b"a\0b"]),
                      ("SELECT x.id+? AS step,y.label FROM sample x LEFT JOIN names y ON y.id=x.id+? "
                       "WHERE x.id>=? ORDER BY x.id LIMIT ?", [100, 1, 0, 4]),
                      ("SELECT x.id,y.id FROM sample x LEFT JOIN names y ON y.id-?=x.id "
                       "WHERE y.id IS NULL ORDER BY x.id LIMIT ?", [-1, 3]),
                      ("SELECT count(*) FROM names x JOIN names y ON x.id=y.id+?", [2**63-1]),
                      ("SELECT x.id,x.raw FROM sample x WHERE EXISTS (SELECT 1 FROM names y WHERE "
                       "x.id=y.id AND y.label LIKE ?) ORDER BY x.id LIMIT ? OFFSET ?", ["S%", 3, 0]),
                      ("SELECT x.n,x.id FROM sample x WHERE NOT EXISTS (SELECT NULL FROM names y WHERE "
                       "y.label=? AND x.n=y.id) ORDER BY x.id", ["a\0b"]),
                      ("SELECT count(*) FROM names x WHERE EXISTS (SELECT y.b FROM sample y WHERE y.raw=?)",
                       [b"\x00\xff"*3000]),
                      ("SELECT x.id FROM sample x WHERE NOT EXISTS (SELECT * FROM names y WHERE y.id=?) "
                       "ORDER BY x.id LIMIT ?", [None, 2]),
                      ("SELECT q.id FROM (SELECT id,raw FROM sample WHERE id>=? ORDER BY id LIMIT ?) q "
                       "WHERE q.raw=? LIMIT ?", [1, 18, b"\x00\xff"*3000, 1]),
                      ("WITH q AS (SELECT id,concat(label,'?') AS s FROM names WHERE id>=? ORDER BY id) "
                       "SELECT id,s FROM q WHERE s=? LIMIT ? OFFSET ?", [0, "Snow?", 2, 0]),
                      ("SELECT k,label FROM (SELECT id AS k,label FROM names ORDER BY id LIMIT ? OFFSET ?) "
                       "WHERE label LIKE ? LIMIT ?,?", [4, 2, "S%", 0, 4]),
                      ("SELECT count(*) AS n FROM (SELECT n FROM sample WHERE n>=? LIMIT ?) q "
                       "WHERE q.n BETWEEN ? AND ? LIMIT ?", [2, 9, 3, 7, 1]),
                      ("SELECT * FROM (SELECT ? AS tag, ? AS data) WHERE tag=? LIMIT ?", ["a", b"\x00", "a", 1]),
                      ("WITH q AS (SELECT * FROM keyed) SELECT k FROM q WHERE value IN (?,?) LIMIT ?",
                       ["雪", b"a\0b", 4]),
                      ("SELECT id FROM (SELECT id,n FROM sample ORDER BY id LIMIT ? OFFSET ?) q LIMIT ? OFFSET ?",
                       [9, 5, 8, 4]),
                      ("SELECT x.id,y.label FROM sample x LEFT JOIN names y ON x.id=y.id AND y.label LIKE ? "
                       "WHERE x.n>=? ORDER BY x.id LIMIT ?", ["Snow%", 7, 5]),
                      ("SELECT x.id,y.label FROM sample x LEFT JOIN names y ON x.id=y.id AND y.label LIKE ? "
                       "WHERE y.id IS NULL AND x.n>=? ORDER BY x.id", [None, 7]),
                      ("SELECT x.id,y.id FROM names x LEFT JOIN names y ON x.id=y.id OR y.label=? "
                       "WHERE x.id>? ORDER BY x.id,y.id", ["a\0b", 2]),
                      ("SELECT x.id,count(y.id) FROM sample x LEFT JOIN sample y ON x.b=y.raw AND y.b<>? "
                       "GROUP BY x.id ORDER BY x.id", [b"a\0b"]),
                      ("SELECT count(*) FROM names x JOIN names y ON NOT x.label=y.label AND y.id>=?", [2]),
                      ("SELECT id FROM sample WHERE length(raw) BETWEEN ? AND ? ORDER BY id", [1,3]),
                      ("SELECT count(*) FROM sample WHERE NOT (length(b)=? OR id>?)", [None,5]),
                      ("SELECT length(s) AS size,count(*) FROM sample GROUP BY size HAVING count(*)>? "
                       "ORDER BY size LIMIT ?", [0,10]),
                      ("SELECT length(value),count(*) FROM keyed WHERE length(value)>=? "
                       "GROUP BY length(value) ORDER BY 1", [1]),
                      ("SELECT a.id,b.id FROM names a LEFT JOIN sample b ON a.id=b.id AND length(b.raw)>? "
                       "ORDER BY a.id", [2]),
                      ("SELECT id FROM names WHERE length(label) IN (?,?) ORDER BY id", [0, 2]),
                      ("SELECT id,raw=?,s=?,b<>? FROM sample WHERE id>=? ORDER BY id", [b"7", "7", "7", 0]),
                      ("SELECT label=? AS flag,count(*) FROM names GROUP BY flag ORDER BY flag", ["a\0b"]),
                      ("SELECT label=? AS flag,count(*) FROM names GROUP BY label=? ORDER BY label=?", ["A"]*3),
                      ("SELECT raw!=? AS flag,sum(n) FROM sample GROUP BY 1 ORDER BY 1", [b"a\0b"]),
                      ("SELECT raw==?,count(*) FROM sample GROUP BY 1 ORDER BY 1", [None]),
                      ("SELECT raw=?,count(*) FROM sample GROUP BY 1 ORDER BY 1", ["雪"*1500]),
                      ("SELECT raw=?,count(*) FROM sample GROUP BY 1 ORDER BY 1", [b"\0\xff"*3000]),
                      ("SELECT value=? AS flag,count(*) FROM keyed GROUP BY flag ORDER BY flag", ["é"]),
                      ("SELECT label = ?,id FROM names WHERE id>? ORDER BY id", ["", 100]),
                      ("WITH q AS (SELECT s=? AS flag,count(*) AS n FROM sample GROUP BY flag) "
                       "SELECT flag,n FROM q WHERE n>=? ORDER BY n,flag", ["7",1]),
                      ("SELECT pk,title FROM jobs WHERE pk NOT IN (SELECT priority FROM jobs INDEXED BY queue "
                       "WHERE priority IS NOT NULL) ORDER BY pk LIMIT ? OFFSET ?", [3, 1]),
                      ("SELECT count(*) FROM jobs INDEXED BY queue WHERE pk NOT IN "
                       "(SELECT priority FROM jobs INDEXED BY queue WHERE priority IS NOT NULL) LIMIT ?", [1]),
                      ("SELECT pk FROM jobs WHERE priority IN (SELECT priority FROM jobs INDEXED BY queue "
                       "WHERE priority IS NULL) ORDER BY pk LIMIT ?", [5]),
                      ("SELECT pk FROM jobs WHERE priority NOT IN (SELECT priority FROM jobs "
                       "WHERE priority IS NOT NULL) ORDER BY pk LIMIT ?", [5]),
                      ("SELECT pk,title FROM jobs WHERE pk IN (SELECT priority FROM jobs INDEXED BY queue) "
                       "ORDER BY pk DESC LIMIT ? OFFSET ?", [3, 1]),
                      ("SELECT count(*) FROM jobs INDEXED BY queue WHERE pk IN "
                       "(SELECT priority FROM jobs INDEXED BY queue) LIMIT ?", [1]),
                      ("SELECT pk FROM jobs WHERE priority NOT IN (SELECT y FROM pairs INDEXED BY pair_key) "
                       "ORDER BY pk LIMIT ?", [5]),
                      ("SELECT pk FROM jobs WHERE priority IN (SELECT y FROM pairs NOT INDEXED) "
                       "ORDER BY pk LIMIT ?", [4]),
                      ("SELECT count(*) FROM jobs a INDEXED BY queue WHERE EXISTS "
                       "(SELECT b.title FROM jobs b INDEXED BY queue WHERE b.priority=a.pk) LIMIT ?", [1]),
                      ("SELECT count(*) FROM jobs a WHERE NOT EXISTS "
                       "(SELECT NULL FROM jobs b WHERE b.priority=a.pk) LIMIT ? OFFSET ?", [1, 0]),
                      ("SELECT a.pk FROM jobs a WHERE NOT EXISTS (SELECT 1 FROM jobs b INDEXED BY queue "
                       "WHERE b.priority=a.priority) ORDER BY a.pk LIMIT ?", [4]),
                      ("SELECT a.pk,a.title FROM jobs a WHERE EXISTS (SELECT 1 FROM jobs b INDEXED BY queue "
                       "WHERE b.priority=a.pk) ORDER BY a.pk LIMIT ? OFFSET ?", [2, 1]),
                      ("SELECT pk FROM jobs INDEXED BY queue WHERE priority=? AND title=? "
                       "ORDER BY pk DESC LIMIT ? OFFSET ?", [2, "雪", 2, 1]),
                      ("SELECT pk,title FROM jobs INDEXED BY queue WHERE priority=? "
                       "ORDER BY title,pk LIMIT ? OFFSET ?", [2, 3, 1]),
                      ("SELECT pk FROM jobs INDEXED BY queue WHERE priority IS ? AND title IS NOT NULL "
                       "ORDER BY title,pk", [None]),
                      ("SELECT pk FROM jobs INDEXED BY queue WHERE priority=? "
                       "ORDER BY length(title) DESC,pk LIMIT ?", [2, 2]),
                      ("SELECT k,count(*) AS n FROM ties GROUP BY k ORDER BY k LIMIT ? OFFSET ?", [2, 1]),
                      ("SELECT k,count(*) AS n FROM ties WHERE k>=? GROUP BY k ORDER BY k", [3]),
                      ("SELECT k,count(*) AS n FROM ties WHERE k>? GROUP BY k ORDER BY k LIMIT ?", [3, 1]),
                      ("SELECT k,count(*) AS n FROM ties INDEXED BY descending_keys "
                       "WHERE k BETWEEN ? AND ? GROUP BY k ORDER BY k DESC LIMIT ? OFFSET ?", [3, 4, 1, 1]),
                      ("SELECT k,count(*) AS n FROM ties WHERE k IN (?,?,?) GROUP BY k ORDER BY k", [4, 3, 4]),
                      ("SELECT k,count(*) AS n FROM ties INDEXED BY descending_keys "
                       "GROUP BY k ORDER BY k DESC LIMIT ? OFFSET ?", [2, 1]),
                      ("SELECT count(*) FROM sample GROUP BY raw=? ORDER BY raw=?", ["a\0b"]*2),
                      ("SELECT name FROM (SELECT upper(s) AS name FROM (SELECT concat(label,'?') AS s,id "
                       "FROM names WHERE id>? ORDER BY id LIMIT ?) q WHERE id>=? LIMIT ?) z LIMIT ? OFFSET ?",
                       [1, 7, 3, 4, 2, 1]),
                      ("WITH q AS (SELECT id,raw FROM sample WHERE id>?), s AS (SELECT raw AS v FROM q "
                       "WHERE id<? ORDER BY id LIMIT ?) SELECT v FROM s WHERE v=? LIMIT ?", [1, 9, 7, b"a\0b", 2]),
                      ("WITH unused AS (SELECT raw FROM sample WHERE raw=?), q AS (SELECT label FROM names WHERE id=?) "
                       "SELECT label FROM q LIMIT ?", [b"", 3, 1]),
                      ("WITH q AS (SELECT label FROM names WHERE id=?), unused AS (SELECT id FROM sample LIMIT ?) "
                       "SELECT label FROM q WHERE label=?", [3, 3, "a\0b"]),
                      ("SELECT count(*) FROM (SELECT count(*) AS n FROM (SELECT id FROM names WHERE id>?) q) "
                       "WHERE n=?", [200, 0]),
                      ("SELECT * FROM (SELECT DISTINCT raw AS v FROM (SELECT raw FROM sample WHERE id>=?) "
                       "ORDER BY v LIMIT ?) WHERE v IS NOT NULL ORDER BY v DESC LIMIT ?", [0, 12, 6]),
                      ("WITH q AS (SELECT raw FROM sample WHERE id>=?), s AS (SELECT raw,count(*) AS n FROM q "
                       "GROUP BY raw ORDER BY n DESC,raw LIMIT ? OFFSET ?) SELECT * FROM s WHERE n>=?", [0, 4, 1, 1]),
                      ("SELECT value FROM (SELECT v AS value FROM (SELECT ? AS v))", [None]),
                      ("WITH q AS (SELECT ? AS value), s AS (SELECT length(value) AS n FROM q) "
                       "SELECT n FROM s WHERE n>=?", [b"\0\xff\0", 2]),
                      ("WITH x AS (SELECT raw FROM sample WHERE id=?), y AS (SELECT raw FROM x LIMIT ?) "
                       "SELECT * FROM y WHERE raw=?", [5, 1, b"a\0b"]),
                      ("SELECT q.id,q.s,n.label FROM (SELECT id,s FROM sample WHERE raw=?) q "
                       "LEFT JOIN names n USING(id) ORDER BY q.id", ["a\0b"]),
                      ("SELECT n.label,q.raw FROM names n JOIN (SELECT id,raw FROM sample INDEXED BY blobs "
                       "WHERE b=?) q USING(id) ORDER BY n.id", [b"\0\xff"]),
                      ("WITH x AS (SELECT id,raw FROM sample INDEXED BY words WHERE s=?), "
                       "y AS (SELECT id,b FROM sample INDEXED BY bytes WHERE raw=?) "
                       "SELECT y.id,y.b,x.raw FROM y LEFT JOIN x ON x.id=y.id ORDER BY y.id", ["a\0b", "a\0b"]),
                      ("SELECT n.label,q.raw FROM names n JOIN (SELECT id,raw FROM sample WHERE id>? "
                       "ORDER BY id LIMIT ?) q USING(id) WHERE n.id<? ORDER BY n.id", [0, 8, 7]),
                      ("SELECT q.raw,n.label FROM (SELECT id,raw FROM sample WHERE raw=?) q "
                       "LEFT JOIN names n ON n.id=q.id ORDER BY q.id", [b"\0\xff"]),
                      ("WITH x AS (SELECT id,label FROM names WHERE label=?), "
                       "y AS (SELECT id,raw FROM sample WHERE id<?) SELECT y.id,x.label FROM y "
                       "LEFT JOIN x USING(id) ORDER BY y.id LIMIT ? OFFSET ?", ["a\0b", 9, 4, 1]),
                      ("SELECT x.raw,y.label FROM (SELECT id,raw FROM sample WHERE raw=?) x "
                       "JOIN (SELECT id,label FROM names WHERE id>=?) y USING(id) ORDER BY x.id", ["a\0b", 3]),
                      ("SELECT q.raw,n.label FROM names n LEFT JOIN (SELECT id,raw FROM sample "
                       "WHERE raw=?) q USING(id) WHERE q.raw IS NULL ORDER BY n.id", [None]),
                      ("WITH q AS (SELECT id,raw FROM sample WHERE id>=?) SELECT count(*) "
                       "FROM names n LEFT JOIN q ON n.id=q.id AND q.raw=? WHERE q.id IS NULL", [1, b"a\0b"]),
                      ("SELECT n.id,q.v FROM names n JOIN (SELECT id,count(*) AS v FROM sample "
                       "GROUP BY id HAVING count(*)=? ORDER BY id LIMIT ?) q USING(id) ORDER BY n.id", [1, 3]),
                      ("SELECT q.id FROM names n JOIN (SELECT id FROM sample ORDER BY id LIMIT ?) q "
                       "USING(id) WHERE q.id>=?", [1, 2]),
                      ("SELECT q.id,count(n.label) AS c FROM (SELECT id FROM sample ORDER BY id LIMIT ?) q "
                       "LEFT JOIN names n USING(id) GROUP BY q.id ORDER BY c,q.id", [12]),
                      ("SELECT q.id,r.id FROM (SELECT id,raw FROM sample WHERE id>?) q JOIN "
                       "(SELECT id,raw FROM sample WHERE raw=?) r ON q.raw=r.raw ORDER BY q.id,r.id", [0, "a\0b"]),
                      ("SELECT flag,count(1) AS n FROM (SELECT raw=? AS flag FROM sample) "
                       "GROUP BY flag ORDER BY count(1),flag", [b"7"]),
                      ("WITH q AS (SELECT raw=? AS flag FROM sample WHERE id>?) "
                       "SELECT flag,count(*) FROM q GROUP BY 1 ORDER BY flag", ["a\0b", -1]),
                      ("SELECT raw,count(*) AS n FROM (SELECT raw,id FROM sample ORDER BY id LIMIT ? OFFSET ?) q "
                       "WHERE id>=? GROUP BY q.raw HAVING count(*)>? ORDER BY n DESC,raw LIMIT ? OFFSET ?",
                       [16, 1, 2, 0, 7, 2]),
                      ("SELECT count(*) FROM (SELECT label FROM names WHERE id>?) GROUP BY label", [99]),
                      ("SELECT n,count(*) FROM (SELECT raw,count(*) AS n FROM sample GROUP BY raw) "
                       "GROUP BY n HAVING count(*)>=? ORDER BY 1", [1]),
                      ("SELECT length(value) AS size,count(*) AS n FROM (SELECT value FROM keyed WHERE k>=?) q "
                       "GROUP BY size ORDER BY 1", [2]),
                      ("SELECT count(*) AS n FROM (SELECT label FROM names ORDER BY id LIMIT ?) "
                       "GROUP BY label ORDER BY label", [10]),
                      ("SELECT count(DISTINCT id),total(id),avg(id),min(label) FROM (SELECT * FROM names "
                       "WHERE id>?) GROUP BY length(label) ORDER BY length(label)", [0]),
                      ("WITH q AS (SELECT n,raw FROM sample WHERE id<?) SELECT raw,round(avg(n)) AS m "
                       "FROM q GROUP BY raw ORDER BY m,raw", [10]),
                      ("SELECT x,count(*) AS n FROM (SELECT ? AS x) GROUP BY x ORDER BY x", [b"\x00\xff"]),
                      ("SELECT n,raw<>? FROM sample INDEXED BY bytes WHERE raw=?", [b"7","7"]),
                      ("SELECT count(*) FROM sample GROUP BY length(b) ORDER BY length(b) LIMIT ?", [8]),
                      ("SELECT n AS [Track.Id], raw FROM sample WHERE [track.id]>? ORDER BY [Track.Id]", [1]),
                      ("SELECT id AS ident, s AS item FROM sample WHERE item=? ORDER BY ident", ["a\0b"]),
                      ("SELECT k AS number FROM keyed WHERE number>=? ORDER BY number", [7]),
                      ("SELECT id AS n FROM sample WHERE n>=? ORDER BY n DESC LIMIT ?", [2, 3]),
                      ("SELECT s AS name, count(1) AS total FROM sample WHERE name IN (?,?) "
                       "GROUP BY name HAVING total>=? ORDER BY total,name", ["a\0b", "é", 1]),
                      ("SELECT label AS word, count(1)>? AS present FROM names WHERE word LIKE ? "
                       "GROUP BY word HAVING present=? ORDER BY word", [0, "a%", 1]),
                      ("SELECT count(*)>? AS present FROM names WHERE label=? ORDER BY present", [0, "Snow"]),
                      ("SELECT count(*)-count(label) AS missing FROM names HAVING missing>=?", [1]),
                      ("SELECT count(*)-? AS remaining FROM sample WHERE n>=?", [3, 2]),
                      ("SELECT count()%?,sum(n)/count(*),avg(n)+? FROM sample WHERE n>=?", [3, 1, 8]),
                      ("SELECT min(n) + -max(n),+min(id),-max(id) FROM sample WHERE n>=?", [2]),
                      ("SELECT n FROM sample GROUP BY n ORDER BY ? * sum(id),n LIMIT ? OFFSET ?", [-1, 5, 1]),
                      ("SELECT n,count(*) AS size FROM sample GROUP BY n HAVING count(*)>=? "
                       "ORDER BY ? * length(group_concat(id)),n LIMIT ?", [1, -2, 5]),
                      ("SELECT id FROM names WHERE id>=? GROUP BY id ORDER BY length(group_concat(label)),id", [0]),
                      ("SELECT id FROM names GROUP BY id ORDER BY upper(min(label)),id LIMIT ?", [5]),
                      ("SELECT k FROM keyed GROUP BY k ORDER BY -max(k),k LIMIT ?", [6]),
                      ("SELECT n,avg(id) AS mean FROM sample GROUP BY n ORDER BY round(avg(id)),n LIMIT ?", [3]),
                      ("SELECT total(n),round(avg(n)) AS mean FROM sample WHERE n>=?", [8]),
                      ("SELECT total(n),round(avg(n)) AS mean FROM sample WHERE n>=?", [999]),
                      ("SELECT total(DISTINCT n),round(min(n)),round(max(id)) FROM sample WHERE n<?", [10]),
                      ("SELECT round(n) FROM sample WHERE id>=? ORDER BY id", [5]),
                      ("SELECT round(raw) FROM sample WHERE raw=?", [7]),
                      ("SELECT round(v) FROM (SELECT n*0.5 AS v FROM sample WHERE n<? ORDER BY id)", [10]),
                      ("SELECT n,total(id) AS subtotal FROM sample GROUP BY n HAVING subtotal>? AND count(*)=? ORDER BY subtotal LIMIT ?",
                       [2, 1, 3]),
                      ("SELECT n,round(avg(id)) AS m FROM sample GROUP BY n HAVING avg(id)+?>? "
                       "AND m<=? ORDER BY avg(id) DESC,n LIMIT ? OFFSET ?", [1, 2, 14, 4, 2]),
                      ("SELECT total(k) FROM keyed WHERE k>=? HAVING total(k)>? AND count(*)>?", [1, 30, 2]),
                      ("SELECT max(n)-min(n) AS span FROM sample WHERE n>=? HAVING span>=?", [4, 8]),
                      ("SELECT -count(*) FROM sample WHERE id BETWEEN ? AND ?", [3, 12]),
                      ("SELECT -avg(n), -sum(n) * ?, min(n) + +max(n) FROM sample WHERE n<?", [3, 0]),
                      ("SELECT +min(k),-max(k),-count(*) AS size FROM keyed WHERE k>=?", [0]),
                      ("SELECT n,-max(id) AS neg FROM sample GROUP BY n HAVING neg<=? ORDER BY max(id) LIMIT ?", [-2, 4]),
                      ("SELECT -min(n) AS neg FROM sample INDEXED BY words WHERE s=?", ["7"]),
                      ("SELECT sum(n)+count(*),count(*)-count(s),count(1)/? FROM sample WHERE id<?", [0, 7]),
                      ("SELECT sum(n)+?,avg(n)*?,count(*)+? FROM sample WHERE id<0", [None, 3, None]),
                      ("SELECT n,count(*)+? AS c FROM sample WHERE id>=? GROUP BY n "
                       "HAVING sum(n)+?>? ORDER BY c,n LIMIT ?", [4, 3, 6, 12, 5]),
                      ("SELECT b, count(*)-count(n) AS missing FROM sample GROUP BY b ORDER BY missing,b LIMIT ?", [6]),
                      ("SELECT count(*)+count(DISTINCT id) FROM sample INDEXED BY bytes WHERE raw=?", ["a\0b"]),
                      ("SELECT id,raw FROM sample WHERE raw=b AND id>=? ORDER BY id", [3]),
                      ("SELECT id FROM sample WHERE id=n AND n>? ORDER BY id LIMIT ?", [0, 7]),
                      ("SELECT count(*) FROM names x JOIN names y ON x.label=y.label "
                       "WHERE x.id<>y.id OR x.id>?", [5]),
                      ("SELECT x.id,y.label FROM sample x LEFT JOIN names y ON x.id=y.id "
                       "WHERE NOT (x.s=y.label) AND x.n>=? ORDER BY x.id", [1]),
                      ("SELECT id FROM names WHERE NOT (label LIKE ? OR id=?) ORDER BY id", ["S%", 2]),
                      ("SELECT id FROM names WHERE NOT (label=? AND id>?) ORDER BY id", [None, 3]),
                      ("SELECT count(*) FROM names WHERE NOT (id IN (?,?) OR label GLOB ?)", [3, None, "S*"]),
                      ("SELECT id FROM names WHERE id NOT BETWEEN ? AND ? ORDER BY id", [2, 7]),
                      ("SELECT id FROM names WHERE NOT (label NOT IN (?,?) AND id=?) ORDER BY id", ["", None, 0]),
                      ("SELECT id,label FROM names WHERE label GLOB ? ORDER BY id", ["[A-Z]*"]),
                      ("SELECT id FROM names WHERE label NOT GLOB ? ORDER BY id", ["a\0z"]),
                      ("SELECT ? GLOB ?, ? NOT GLOB ?, ? GLOB ?", ["雪🪐", "雪?", "abc", "[^a]*", "a", None]),
                      ("SELECT label FROM (SELECT label,id FROM names ORDER BY id) WHERE label GLOB ? LIMIT ?", ["S?*", 1]),
                      ("SELECT q.id,raw FROM (SELECT id,raw FROM sample ORDER BY id LIMIT ? OFFSET ?) q "
                       "ORDER BY raw DESC,id LIMIT ? OFFSET ?", [16, 1, 8, 2]),
                      ("WITH q AS (SELECT label,id FROM names ORDER BY id LIMIT ?) SELECT upper(q.label) AS title "
                       "FROM q WHERE q.id>=? ORDER BY title DESC,id LIMIT ?", [9, 2, 4]),
                      ("SELECT id FROM (SELECT id,raw FROM sample WHERE id>=?) q ORDER BY q.raw,id", [0]),
                      ("SELECT * FROM (SELECT label,id FROM names ORDER BY id LIMIT ?) ORDER BY 2 DESC", [0]),
                      ("SELECT DISTINCT raw FROM (SELECT raw FROM sample LIMIT ?) ORDER BY raw", [18]),
                      ("SELECT DISTINCT length(label) AS n FROM (SELECT label FROM names WHERE id>=?) "
                       "ORDER BY n DESC LIMIT ? OFFSET ?", [0, 3, 1]),
                      ("SELECT k FROM (SELECT * FROM keyed WHERE k>=?) ORDER BY value DESC,k", [1]),
                      ("SELECT id AS raw FROM (SELECT id,raw FROM sample WHERE id<?) q ORDER BY q.raw,id", [12]),
                      ("SELECT cast(? AS INTEGER), cast(? AS INT), cast(? AS INTEGER)", [" -42x", b"13\xff", None]),
                      ("SELECT id FROM names WHERE id BETWEEN TRUE AND ? ORDER BY id", [3]),
                      ("SELECT CASE ? WHEN ? THEN ? WHEN ? THEN ? ELSE ? END AS label, ?",
                       [1, 1, "a\0b", 1, 0, None, 4]),
                      ("SELECT CASE ? WHEN NULL THEN ? ELSE coalesce(?, ?, ?) END", [None, 9, None, b"\x00", 3]),
                      ("SELECT CASE WHEN ? THEN ? ELSE ? + 1 END, ifnull(?,?)", [1, None, b"bad", None, "雪"]),
                      ("SELECT coalesce(?, ?, ?), ifnull(?,?)", [None, 2**63-1, "skipped", b"\x00", 0]),
                      ("SELECT id FROM names WHERE CASE WHEN ? THEN 1 ELSE 0 END ORDER BY id "
                       "LIMIT coalesce(?,?) OFFSET ifnull(?,?)", [1, None, 4, 0, 1]),
                      ("SELECT ? / 2, ? / 0, -? AS flipped", [7, 1, -2]),
                      ("SELECT id FROM sample ORDER BY id LIMIT ?+1 OFFSET ?*2", [2, 1]),
                      ("SELECT DISTINCT s FROM sample WHERE id<? ORDER BY 1", [8]),
                      ("SELECT group_concat(label,'|') AS labels FROM names WHERE id<?", [8]),
                      ("SELECT group_concat(DISTINCT n) FROM sample WHERE id<=?", [7]),
                      ("SELECT count(DISTINCT n), avg(n) FROM sample WHERE id<?", [6]),
                      ("SELECT a.id, b.id FROM sample a LEFT JOIN sample b ON a.id=b.n WHERE a.id<? ORDER BY 1", [7]),
                      ("SELECT id FROM sample WHERE raw IN (?,?,?) ORDER BY id", [b"a\0b", "a\0b", 7]),
                      ("SELECT id FROM sample WHERE raw NOT IN (?,?) OR id=? ORDER BY id", ["7", None, 1]),
                      ("SELECT id FROM sample WHERE id IN (?,?,?) ORDER BY id DESC", [0, 7, 7]),
                      ("SELECT id FROM sample WHERE raw IN (" + ",".join("?"*164) + ") ORDER BY id",
                       [None]*160 + ["7", b"7", "a\0b", "7"]),
                      ("SELECT a.id,b.id FROM sample a JOIN sample b ON a.id=b.n WHERE b.id IN ("
                       + ",".join("?"*164) + ") ORDER BY a.id,b.id,1", list(range(164))),
                      ("SELECT id FROM sample WHERE raw<>? ORDER BY id", [b"7"]),
                      ("SELECT n FROM sample INDEXED BY bytes WHERE raw=? ORDER BY id", ["a\0b"]),
                      ("SELECT n,raw FROM sample WHERE raw=? ORDER BY id DESC", [b"\0\xff"*3000]),
                      ("SELECT count(*) FROM sample WHERE id=?", [None]),
                      ("SELECT count(*) FROM sample WHERE n=? LIMIT ?", [None, 0]),
                      ("SELECT count(*) FROM sample WHERE raw=?", ["a\0b"]),
                      ("SELECT id FROM sample WHERE raw=? ORDER BY id", ["missing"])])
        cases.extend([
            ("SELECT a.id,b.id FROM sample a JOIN sample b ON a.raw=b.raw WHERE a.id>=? ORDER BY a.id,b.id", [0]),
            ("SELECT x.id,y.id FROM names x LEFT JOIN sample y ON x.label=y.s WHERE y.id IS NULL AND x.id>=? ORDER BY x.id", [0]),
            ("SELECT * FROM names LEFT JOIN sample USING(id) WHERE id=? ORDER BY id", [3]),
            ("SELECT names.*,sample.id FROM names NATURAL JOIN sample WHERE names.id=? ORDER BY names.id", [7]),
            ("SELECT x.id,y.id FROM names x CROSS JOIN names y ORDER BY 1,2 LIMIT ? OFFSET ?", [3, 4]),
            ("SELECT count(*) FROM sample a JOIN sample b USING(n) WHERE a.id>?", [4]),
            ("SELECT ?-count(*),? / sum(n), ? % sum(n), ? * -count(*) FROM sample WHERE id<=?",
             [23, 1000, 21, -2, 8]),
            ("SELECT n,? - count(*) AS places FROM sample WHERE n>=? GROUP BY n "
             "HAVING places>? ORDER BY places,n LIMIT ?", [5, 4, 2, 3]),
            ("SELECT ? / sum(n),? * avg(n), ? % count(*) FROM sample WHERE id>?", [3, 2, 1, 50]),
            ("SELECT ? >> sum(n),? << count(*),? & sum(n),? | count(*),sum(n) & max(id) FROM sample "
             "WHERE id<=?", [-5, 17, 1, 8, 5]),
            ("SELECT id,n & ?,n << ?,n >> ? FROM sample WHERE id<=? ORDER BY id", [3, -1, -64, 5]),
            ("SELECT ? NOT NULL, ? NOT NULL, ? NOT NULL", [None, b"", 7]),
            ("SELECT a.id,b.label,c.raw FROM sample a LEFT JOIN names b ON a.id=b.id AND b.id>? "
             "LEFT JOIN sample c ON c.id=b.id AND c.raw=? WHERE a.id<=? ORDER BY a.id", [1, b"a\0b", 11]),
            ("SELECT a.id,b.label,c.raw FROM sample a LEFT JOIN names b USING(id) "
             "JOIN sample c USING(id) WHERE id=? ORDER BY a.id", [11]),
            ("SELECT a.id,b.label,c.raw FROM sample a JOIN names b USING(id) "
             "JOIN sample c USING(id) WHERE id=?", [90]),
            ("SELECT a.id,b.id,c.id,d.id FROM names a JOIN names b USING(id) "
             "LEFT JOIN names c ON b.id=c.id+? LEFT JOIN names d ON d.id=c.id-? "
             "WHERE a.id<? ORDER BY a.id", [1, 1, 4]),
            ("SELECT a.id,count(c.id),count(b.id) FROM names a LEFT JOIN sample b ON a.label=b.s "
             "LEFT JOIN sample c ON c.raw=b.raw WHERE a.id>=? GROUP BY a.id ORDER BY a.id", [0]),
            ("SELECT * FROM names a LEFT JOIN names b USING(id,label) LEFT JOIN sample c USING(id) "
             "WHERE id=? ORDER BY id", [3]),
            ("SELECT upper(label),lower(label) AS small,length(label),label FROM names WHERE id>=? ORDER BY id", [0]),
            ("SELECT typeof(raw),length(raw) FROM sample WHERE id<? ORDER BY id", [18]),
            ("SELECT typeof(id),length(id),upper(id) FROM sample WHERE raw=? ORDER BY id", [7]),
            ("SELECT length(label) AS size,upper(label) FROM names WHERE label=?", ["missing"]),
            ("WITH c AS (SELECT upper(label) AS n FROM names WHERE id<? ORDER BY id) SELECT lower(c.n), n FROM c", [9]),
            ("SELECT length(x.label),typeof(x.label) FROM (SELECT label FROM names ORDER BY id LIMIT ?) x", [10]),
        ])
        cases.extend([
            ("SELECT id FROM names WHERE CASE WHEN label=? THEN ? WHEN id>=? THEN ? ELSE ? END "
             "ORDER BY id LIMIT ?", ["a\0b", None, 2, 1, 0, 5]),
            ("SELECT count(*) FROM sample WHERE CASE raw WHEN ? THEN 1 WHEN ? THEN 1 ELSE 0 END",
             [b"a\0b", "a\0b"]),
            ("SELECT id FROM names WHERE NOT CASE label WHEN ? THEN 0 WHEN ? THEN NULL ELSE 1 END "
             "ORDER BY id", ["é", "A"]),
            ("SELECT id FROM names WHERE CASE label WHEN ? THEN 1 ELSE NULL END IS NULL ORDER BY id", [None]),
            ("SELECT id FROM names WHERE CASE WHEN id=? THEN NULL WHEN id>=? THEN ? ELSE ? END IN (?,?) "
             "ORDER BY id", [3, 2, 12, -2, 12, None]),
            ("SELECT k FROM keyed WHERE CASE WHEN k<? OR k>? THEN 1 ELSE 0 END ORDER BY k", [2, 14]),
            ("SELECT id FROM sample WHERE CASE WHEN id=? THEN ? WHEN id>? THEN ? END BETWEEN ? AND ? "
             "ORDER BY id LIMIT ?", [3, 2, 2, 3, 2, 3, 4]),
            ("SELECT count(*) FROM sample WHERE CASE id WHEN ? THEN 1 ELSE 0 END=?", [3, 1]),
            ("SELECT id FROM names WHERE CASE WHEN label LIKE ? THEN ? ELSE ? END AND id>=? ORDER BY id",
             ["s%", 1, 0, 2]),
            ("SELECT a.id,b.id FROM names a LEFT JOIN names b ON CASE WHEN a.id=b.id AND b.id>=? "
             "THEN 1 ELSE 0 END ORDER BY a.id", [3]),
            ("VALUES (?,?,?),(?,?,?),(?,?,?)", [1, "a\0b", b"\0", -2**63, None, "雪", 2**63-1, b"", ""]),
            ("SELECT column1 FROM (VALUES (?),(?),(?)) ORDER BY column1 LIMIT ?", ["é", "A", None, 2]),
            ("WITH q AS (VALUES (?,?),(?,?)) SELECT * FROM q WHERE column1=?",
             [b"a\0b", 1, "a\0b", 2, b"a\0b"]),
            ("WITH q AS (VALUES (?),(?),(?)) SELECT column1,count(*) FROM q "
             "GROUP BY column1 ORDER BY column1", [None, 7, 7]),
            ("SELECT DISTINCT column1 FROM (VALUES (?),(?),(?)) ORDER BY 1", [7, "7", b"7"]),
            ("SELECT id FROM names WHERE id=?; -- trailing ? and ;", [3]),
            ("SELECT ? AS k -- comment\n -- and another ?", [b"\0\xff"]),
            ("SELECT ? AS k WHERE 0 -- no row", [1]),
            ("VALUES (?), (?) -- extra ?", [7, None]),
            ("WITH wanted AS (VALUES (1,?),(2,?),(3,?),(4,?)) SELECT w.column1,n.label FROM wanted w "
             "LEFT JOIN names n ON n.id=w.column2 ORDER BY w.column1", [3, 2, 3, None]),
            ("SELECT w.column1,s.raw FROM (VALUES (?),(?),(?)) w LEFT JOIN sample s ON w.column1=s.id "
             "ORDER BY w.column1", [4, 5, 50]),
            ("SELECT count(*) FROM (VALUES (?),(?)) w LEFT JOIN sample s ON s.id=w.column1 "
             "WHERE s.id IS NULL", [1, 50]),
            ("SELECT id,raw FROM sample ORDER BY raw NULLS LAST,id LIMIT ?", [18]),
            ("SELECT id,label FROM names ORDER BY label DESC NULLS FIRST,id LIMIT ?", [4]),
            ("SELECT id FROM names ORDER BY NULL,id DESC LIMIT ?", [4]),
            ("SELECT DISTINCT raw FROM sample WHERE id>=? ORDER BY raw NULLS LAST", [0]),
            ("SELECT id FROM (SELECT id,raw FROM sample WHERE id<?) ORDER BY raw NULLS LAST,id", [16]),
            # SQLite can flatten an unordered inner LIMIT into the outer sort.
            # Contrast a fixed input window with a limit on the sorted output.
            ("WITH q AS (SELECT id,label FROM names ORDER BY id LIMIT ?) SELECT * FROM q "
             "ORDER BY NULL,label NULLS LAST,id", [8]),
            ("WITH q AS (SELECT id,label FROM names) SELECT * FROM q ORDER BY NULL,label NULLS LAST,id LIMIT ?", [8]),
            ("SELECT label,count(*) FROM names WHERE id>=? GROUP BY label ORDER BY 1 NULLS LAST", [0]),
            ("SELECT label,count(*) AS n FROM names WHERE id>=? GROUP BY label ORDER BY n,1 DESC NULLS FIRST", [0]),
            ("SELECT a.id,b.label FROM sample a LEFT JOIN names b USING(id) WHERE a.id<? "
             "ORDER BY b.label NULLS LAST,a.id", [13]),
            ("SELECT CASE WHEN rowid>=? THEN group_concat(label,',') ELSE ? END names "
             "FROM names WHERE id<? GROUP BY rowid ORDER BY rowid", [4, "a\0b", 8]),
            ("SELECT k,CASE WHEN k>=? THEN sum(amount) ELSE ? END AS total FROM prices "
             "WHERE k<=? GROUP BY k ORDER BY total,k", [2, b"\0\xff", 3]),
            ("SELECT CASE WHEN count(*)>=? THEN sum(amount) FILTER (WHERE id>?) ELSE ? END AS subtotal "
             "FROM prices WHERE k<? GROUP BY k ORDER BY k", [2, 1, "none", 4]),
            ("SELECT CASE WHEN count(DISTINCT label)>? THEN count(*) ELSE ? END FROM names WHERE id>?",
             [1, None, 50]),
            ("SELECT CASE WHEN sum(n)>? THEN count(*) ELSE ? END AS result FROM sample WHERE id<?",
             [100, 2**63 - 1, 0]),
            ("SELECT CASE WHEN k<=? THEN avg(amount) END,count(*) FROM prices WHERE id<? GROUP BY k ORDER BY 1,k",
             [2, 7]),
            ("SELECT group_concat(label,'?') FILTER (WHERE label LIKE ? OR label='?)') AS names,"
             "json_group_array(label) FILTER (WHERE id>=?) FROM names WHERE id<?", ["S%", 2, 9]),
            ("SELECT json_group_object(label,id) FILTER (WHERE label IS NOT NULL AND id>?) "
             "FROM names WHERE id<=?", [-1, 7]),
            ("SELECT group_concat(DISTINCT n) FILTER (WHERE b=?) FROM sample WHERE id>=?", [b"", 0]),
            ("SELECT typeof(group_concat(id) FILTER (WHERE id=?)),length(json_group_array(label) "
             "FILTER (WHERE label GLOB ?)) FROM names WHERE id>=?", [1, "S*", 0]),
            ("SELECT count(*) FILTER (WHERE id>?)+1 AS plus_one, sum(id) FILTER (WHERE id<=?) "
             "FROM names WHERE id>=?", [1, 6, 0]),
            ("SELECT json_group_array(label) FROM names WHERE id>=?", [0]),
            ("SELECT json_group_array(DISTINCT label) FROM names WHERE id>?", [0]),
            ("SELECT json_group_array(json_object('text',label)) FROM names WHERE id<?", [8]),
            ("SELECT json_group_object(CAST(id AS TEXT),label) FROM names WHERE id>=?", [0]),
            ("SELECT json_group_object(label,id) FROM names WHERE id>=?", [1]),
            ("SELECT json_group_object('title',label),json_group_array(id) FROM names WHERE id=?", [-1]),
            ("SELECT json_group_array(raw) FROM sample WHERE id=?", [0]),
            ("SELECT json_group_array(id) FROM sample INDEXED BY bytes WHERE raw=?", ["a\0b"]),
            ("SELECT json_group_object(CAST(id AS TEXT),raw) FROM sample INDEXED BY bytes WHERE raw=?", ["a\0b"]),
            ("SELECT json_group_array(value) FROM keyed WHERE k=?", [7]),
            ("SELECT json_group_array(tag) AS a FROM (SELECT ? AS tag) GROUP BY 'group'", ["\0\t\n雪"]),
            ("SELECT label,json_group_array(id) AS ids FROM names WHERE id>=? GROUP BY label ORDER BY label", [0]),
            ("SELECT count(DISTINCT id),group_concat(id,raw) FROM sample WHERE raw=? GROUP BY raw", ["a\0b"]),
            ("SELECT max(n),sum(id),count(*) FROM sample INDEXED BY words WHERE s=? GROUP BY s", ["7"]),
            ("SELECT min(n),max(id),count(*) FROM sample WHERE raw=?", [b"missing"]),
            ("SELECT group_concat(label,id),group_concat(label,'/' || '?') FROM names WHERE id>=?", [0]),
            ("SELECT group_concat(label,id) FROM names WHERE id<? GROUP BY 'all'", [-1]),
            ("SELECT length(group_concat(label, '/')) AS characters FROM names WHERE id>?", [4]),
            ("SELECT typeof(count(*)) FROM names WHERE id>?", [42]),
            ("SELECT upper(min(label)),lower(max(label)),length(count(1)) FROM names WHERE id>?", [1]),
            ("SELECT length(count(*)) FROM names WHERE id>=? LIMIT ? OFFSET ?", [3, 1, 1]),
            ("SELECT id,length(group_concat(label)) AS size FROM names GROUP BY id HAVING size>? ORDER BY size,id", [0]),
            ("SELECT typeof(avg(n)),length(sum(n)),typeof(max(raw)) FROM sample WHERE id>?", [0]),
        ])
        if sqlite3.sqlite_version_info >= (3, 46):
            cases.extend([
                ("SELECT strftime(?,?,?) AS month,strftime(?,?,?) AS week",
                 ["%Y-%m", "2024-03-01", "-1 second", "%G-W%V", "2021-01-03 23:59:59", "+1 second"]),
                ("SELECT id,strftime(?,lag(stamp,?) OVER (ORDER BY id),?) FROM dates ORDER BY id",
                 ["%G-W%V-%u", 1, "-1 day"]),
                ("SELECT id,strftime(?,stamp) AS issued,strftime(?,stamp) AS day FROM dates ORDER BY id",
                 ["%F", "%e"]),
                ("SELECT id,strftime(?,stamp) AS hour,strftime(?,stamp) AS period FROM clocks ORDER BY id",
                 ["%I", "%p"]),
                ("SELECT id,strftime(?,stamp,?) AS hour,strftime(?,stamp,?) AS period FROM clocks ORDER BY id",
                 ["%l", "+1 hour", "%P", "+1 hour"]),
                ("SELECT strftime(?,stamp) AS hour,count(*) FROM clocks GROUP BY 1 ORDER BY 1", ["%k"]),
                ("SELECT id FROM dates WHERE strftime(?,stamp)=? ORDER BY id", ["%e", " 1"]),
                ("SELECT id FROM dates WHERE strftime(?,stamp)=? ORDER BY id", ["%I", "00"]),
                ("SELECT id,strftime(?,stamp,?) AS day,strftime(?,stamp,?) AS hour FROM epochs ORDER BY id",
                 ["%F", "unixepoch", "%I", "unixepoch"]),
                ("SELECT strftime(?,?) AS prior,strftime(?,?) AS late,strftime(?,?,?) AS early",
                 ["%F", 1721059, "%p", "24:00", "%p", "24:00", "0 days"]),
                ("SELECT id,strftime(?,stamp) AS week FROM clocks ORDER BY id", ["%G-W%V-%u"]),
                ("SELECT id,strftime(?,stamp),strftime(?,stamp) FROM clocks ORDER BY id", ["%R", "%T"]),
                ("SELECT strftime(?,?,?) AS week", ["%G-W%V-%u", 1609459200, "unixepoch"]),
                ("SELECT strftime(?,stamp,?) AS week,count(*) FROM epochs GROUP BY 1 ORDER BY 1",
                 ["%G-W%V", "unixepoch"]),
                ("SELECT strftime(?,?) AS week", ["%G-W%V", "2021-01-01"]),
                ("SELECT strftime(?,?) AS week", ["%G-W%V-%u", "2024-12-29 23:30-01:00"]),
                ("SELECT id,strftime(?,stamp),strftime(?,stamp),strftime(?,stamp) FROM dates ORDER BY id",
                 ["%G", "%g", "%V"]),
                ("SELECT strftime(?,stamp) AS week,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1", ["%G-W%V"]),
                ("WITH q AS (SELECT id,stamp FROM dates ORDER BY id LIMIT ?) SELECT id,strftime(?,stamp) AS issued "
                 "FROM q WHERE strftime(?,q.stamp)=? ORDER BY id LIMIT ?", [7, "%G-W%V-%u", "%G-W%V", "2024-W09", 3]),
                ("SELECT strftime(?,stamp) AS week,count(*) AS n FROM dates GROUP BY 1 ORDER BY 1", ["%U"]),
                ("SELECT id,strftime(?,stamp),strftime(?,stamp),strftime(?,stamp),strftime(?,stamp) FROM dates ORDER BY id",
                 ["%d", "%Y-%m-%d", "%w", "%u"]),
                ("SELECT json_pretty(jsonb(?),?)", ["{x:[54,2,]}", "\t"]),
                ("SELECT json_array(json_pretty(jsonb(?),?),json(jsonb(?)))", ["[2]", " ", "[2]"]),
                ("SELECT json_pretty(jsonb(doc),?) AS body FROM documents ORDER BY id", [""]),
                ("SELECT json_pretty(?)", ["{a:1,a:['雪',0x36,],b:NaN,c:+Inf}"]),
                ("SELECT json_pretty(?,?)", ["[[],{},[1]]", None]),
                ("SELECT json_pretty(?,?)", ["[1,2]", ""]),
                ("SELECT json_pretty(?,?)", ["[1,2]", "\t"]),
                ("SELECT json_pretty(?,?)", ["{a:2}", "·\0x"]),
                ("SELECT json_pretty(?,?)", ["{a:2}", 11]),
                ("SELECT json_pretty(?,?)", ["{a:2}", b"33"]),
                ("SELECT json_pretty(?,?)", [None, "  "]),
                ("SELECT json_quote(json_pretty(?)),json_array(json_pretty(?))", ["[2]", "/*hi*/{'id':1}"]),
                ("SELECT json_pretty(doc,?) AS body FROM documents ORDER BY id", ["  "]),
                ("SELECT json_pretty(json_group_array(id ORDER BY id),?) FROM names", [" "]),
                ("SELECT json_group_array(json_pretty(doc,?) ORDER BY id) FROM documents", ["\t"]),
                ("SELECT key,value FROM json_each(json_pretty(?,?))", ["[0x36,2,54,9999]", " "]),
            ])
        if sqlite3.sqlite_version_info >= (3, 45):
            cases.extend([
                ("SELECT json(jsonb(?)),json(jsonb(?))", ["{a:1,a:2,}", None]),
                ("SELECT json(jsonb(?))", ["{a:1,}\0bad"]),
                ("SELECT json_quote(json(jsonb(?)))", [r"""/*x*/{'n':0x36, b:'\x00\x41',}"""]),
                ("SELECT json_object(?,json(jsonb(?)))", ["ids", "[54,2,54,9999,]"]),
                ("SELECT json(jsonb(?))", [-9223372036854775808]),
                ("SELECT json(jsonb(doc)) AS body FROM documents WHERE id>=? ORDER BY id", [0]),
                ("SELECT json_group_array(json(jsonb(doc)) ORDER BY id) FROM documents WHERE id>=?", [0]),
                ("SELECT json(jsonb(json_group_array(id ORDER BY id))) FROM names WHERE id>=?", [0]),
                ("SELECT json(jsonb(?)) AS body", ['{"x":"' + "雪"*21846 + '"}']),
                ("SELECT key,value FROM json_each(json(jsonb(?)),?)", ["{ids:[54,2,54,9999,]}", "$.ids"]),
                ("SELECT json(jsonb_group_array(label)),json(jsonb_group_object('k',label)) FROM names WHERE id<?",
                 [0]),
                ("SELECT json(jsonb_group_array(json_object('id',id,'v',doc -> ?) ORDER BY id DESC)) AS docs "
                 "FROM documents WHERE id>?", ["a", 0]),
                ("SELECT json(jsonb_group_object(id,label ORDER BY id DESC) FILTER (WHERE id>?)) FROM names", [2]),
                ("SELECT json_extract(json_group_array(json_object('id',id,'title',label) ORDER BY id),?,?) "
                 "AS ends FROM names WHERE id>?", ["$[0].title", "$[1].id", 0]),
                ("SELECT json_group_array(json_object('id',id,'title',label) ORDER BY id DESC) "
                 "AS details FROM names WHERE id>?", [2]),
                ("SELECT json_group_array(json_object('id',id,'n',json_array_length(doc,?)) ORDER BY id) "
                 "FILTER (WHERE id>?) AS items FROM documents WHERE id<?", ["$.a", 0, 7]),
                ("SELECT json_group_array(DISTINCT json_extract(doc,?) ORDER BY id DESC) FILTER (WHERE id>=?) "
                 "AS elements FROM documents WHERE id<=?", ["$.a", 2, 6]),
                ("SELECT json_group_object(x.id,y.doc -> ? ORDER BY x.id) AS objects FROM names x LEFT JOIN "
                 "documents y ON y.id=x.id AND y.id>=? WHERE x.id<?", ["a", 2, 9]),
                ("SELECT CASE WHEN count(*)>? THEN json_group_array(doc -> ? ORDER BY id) "
                 "FILTER (WHERE id>=?) ELSE ? END AS docs FROM documents WHERE id<=?", [2, "a", 2, "none", 7]),
            ])
        if sqlite3.sqlite_version_info >= (3, 44):
            cases.extend([
                ("SELECT CASE WHEN count(*)>=? THEN json_group_array(id ORDER BY id DESC) "
                 "FILTER (WHERE label GLOB ?) ELSE ? END AS picks FROM names WHERE id>=? GROUP BY label ORDER BY label",
                 [2, "S*", "[]", 0]),
                ("SELECT group_concat(label,':' ORDER BY id DESC) FILTER (WHERE label LIKE ?),"
                 "json_group_array(DISTINCT label ORDER BY id) FILTER (WHERE id>=?) FROM names WHERE id<?",
                 ["S%", 2, 10]),
                ("SELECT string_agg(label,id ORDER BY id DESC) FILTER (WHERE id BETWEEN ? AND ?) AS titles "
                 "FROM names WHERE id>?", [3, 7, 0]),
                ("SELECT json_group_array(id ORDER BY id) FILTER (WHERE raw=?) AS ids "
                 "FROM sample INDEXED BY bytes WHERE raw=?", ["a\0b", "a\0b"]),
                ("SELECT x.id,json_group_array(y.id ORDER BY y.id) FILTER (WHERE y.id IS NOT NULL) AS ids "
                 "FROM names x LEFT JOIN sample y ON x.label=y.s AND y.id>=? WHERE x.id>? "
                 "GROUP BY x.id ORDER BY x.id LIMIT ?", [1, 0, 6]),
                ("SELECT json_group_object(id,label ORDER BY id) FILTER (WHERE id>?) AS labels FROM "
                 "(SELECT id,label FROM names WHERE id>=? ORDER BY id LIMIT ?) AS input", [3, 2, 5]),
                ("SELECT json_group_array(id ORDER BY label DESC NULLS FIRST,id) FROM names WHERE id>=?", [0]),
                ("SELECT group_concat(id ORDER BY NULL,raw NULLS LAST,id) FROM sample WHERE id>=?", [0]),
                ("SELECT json_group_array(label ORDER BY id DESC) FROM names WHERE id>=?", [0]),
                ("SELECT json_group_object(id,label ORDER BY id DESC) FROM names WHERE id>=?", [0]),
                ("SELECT concat('total ',count(1),' names'),length(string_agg(label,',' ORDER BY id)) "
                 "FROM names WHERE id<?", [10]),
                ("SELECT group_concat(label,'|' ORDER BY id DESC),group_concat(label ORDER BY id) "
                 "FROM names WHERE id>?", [-1]),
                ("SELECT string_agg(label,id ORDER BY label DESC,id) AS summary FROM names WHERE id<?", [10]),
                ("SELECT group_concat(id,raw ORDER BY id DESC) FROM sample WHERE raw=?", ["a\0b"]),
                ("SELECT group_concat(id,s ORDER BY n) FROM sample WHERE raw=?", ["a\0b"]),
                ("SELECT group_concat(DISTINCT label ORDER BY id) FROM names WHERE id>?", [1]),
                ("SELECT x.label,group_concat(y.id ORDER BY y.id) FROM names x LEFT JOIN sample y ON x.label=y.s "
                 "WHERE x.id>=? GROUP BY x.label ORDER BY x.label", [0]),
            ])
            cases.append(("SELECT upper(v),v FROM (SELECT concat('[',label,']') AS v FROM names "
                          "WHERE id>=? ORDER BY id)", [0]))
        cases.extend([
            ("SELECT id, row_number() OVER (ORDER BY label DESC, id) FROM names "
             "WHERE id>=? ORDER BY id", [1]),
            ("SELECT row_number() OVER (PARTITION BY raw ORDER BY n DESC) AS pos, id FROM sample "
             "WHERE id>=? ORDER BY pos, id LIMIT ? OFFSET ?", [0, 16, 1]),
            ("SELECT k,id,row_number() OVER (PARTITION BY k ORDER BY r DESC NULLS FIRST, id) AS n "
             "FROM prices WHERE id<=? ORDER BY 3,id", [6]),
            ("SELECT id, row_number() OVER (ORDER BY label NULLS LAST,id) AS pos FROM names "
             "WHERE label=? ORDER BY id", ["Snow"]),
            ("SELECT id, row_number() OVER (ORDER BY n DESC, id) AS pos FROM sample WHERE raw=? "
             "ORDER BY pos", ["a\0b"]),
            ("SELECT id, row_number() OVER (ORDER BY n, id) AS pos FROM sample WHERE raw=? "
             "ORDER BY pos", [b"a\0b"]),
            ("SELECT id, row_number() OVER (ORDER BY n) AS pos FROM sample WHERE n=? ORDER BY pos", [99]),
            ("SELECT k, id, pos FROM (SELECT k,id,row_number() OVER "
             "(PARTITION BY k ORDER BY r DESC, id) AS pos FROM prices WHERE id<=?) "
             "WHERE pos<=? ORDER BY k,pos", [6, 2]),
        ])
        cases.extend([
            ("SELECT id, sum(n) OVER (ORDER BY raw) AS total FROM sample WHERE id>=? ORDER BY id", [1]),
            ("SELECT id, max(s) OVER (PARTITION BY raw) AS best FROM sample "
             "WHERE id>=? ORDER BY best,id", [0]),
            ("SELECT id, min(b) OVER (ORDER BY n) FROM sample WHERE id>=? ORDER BY id DESC LIMIT ?", [2, 5]),
            ("SELECT id, count(*) OVER (ORDER BY k) AS amount FROM prices WHERE k<=? ORDER BY id", [4]),
            ("SELECT id, count(label) OVER () FROM names WHERE id<=? ORDER BY id", [3]),
            ("SELECT id, sum(r) OVER (PARTITION BY k ORDER BY id) AS total FROM prices "
             "WHERE id<=? ORDER BY 2,id", [6]),
            ("SELECT id, avg(r) OVER (PARTITION BY k) FROM prices WHERE id<=? ORDER BY id", [6]),
            ("SELECT id, total(r) OVER (PARTITION BY k) FROM prices WHERE id<=? ORDER BY id", [6]),
            ("SELECT id, max(b) OVER () AS best FROM sample WHERE raw=? ORDER BY id", ["a\0b"]),
            ("SELECT id, n FROM (SELECT id, count(*) OVER (PARTITION BY k) AS n FROM prices) "
             "WHERE n>=? ORDER BY id", [2]),
        ])
        cases.extend([
            ("SELECT id,count(*) OVER (),max(n) OVER () FROM sample WHERE id=?", [0]),
            ("SELECT id,rank() OVER (ORDER BY raw) AS r,dense_rank() OVER (ORDER BY raw) AS d,"
             "count(*) OVER (ORDER BY raw) AS c FROM sample WHERE id>=? ORDER BY d,id", [0]),
            ("SELECT id,max(b) OVER (PARTITION BY raw),min(s) OVER (PARTITION BY raw),"
             "count(n) OVER (PARTITION BY raw) FROM sample WHERE id>=? ORDER BY id", [0]),
            ("SELECT id,sum(r) OVER (PARTITION BY k ORDER BY id),row_number() OVER "
             "(PARTITION BY k ORDER BY rowid),avg(r) OVER (PARTITION BY k ORDER BY id) "
             "FROM prices WHERE id<=? ORDER BY 3,id", [6]),
            ("SELECT id,min(label) OVER (),max(label) OVER () FROM names WHERE id>?", [99]),
            ("SELECT id,count(*) OVER (PARTITION BY raw,s),max(b) OVER (PARTITION BY raw,s) "
             "FROM sample WHERE raw=? ORDER BY id", ["a\0b"]),
            ("SELECT id,rank() OVER (ORDER BY k DESC),dense_rank() OVER (ORDER BY k DESC) "
             "FROM prices WHERE k<=? ORDER BY id LIMIT ? OFFSET ?", [4, 4, 1]),
            ("SELECT id,r,c FROM (SELECT id,rank() OVER (ORDER BY raw) AS r,"
             "count(*) OVER (ORDER BY raw) AS c FROM sample WHERE id>=?) WHERE r<=? ORDER BY c,id", [0, 9]),
        ])
        cases.extend([
            ("SELECT id,row_number() OVER w AS pos,count(*) OVER w AS c FROM sample WHERE id>=? "
             "WINDOW w AS (PARTITION BY raw ORDER BY id DESC) ORDER BY pos,id LIMIT ?", [0, 8]),
            ('SELECT id,rank() OVER "my window",dense_rank() OVER "my window" FROM sample '
             'WHERE id>=? WINDOW "MY WINDOW" AS (ORDER BY raw) ORDER BY id', [0]),
            ("SELECT id, min(b) OVER [x],max(b) OVER [x] FROM sample WHERE raw=? "
             "WINDOW [x] AS (ORDER BY n) ORDER BY id", [b"a\0b"]),
            ("SELECT id,max(n) OVER x,min(n) OVER y FROM sample WHERE id<=? "
             "WINDOW y AS (PARTITION BY s), x AS (PARTITION BY s) ORDER BY id", [10]),
            ("SELECT id,count(*) OVER w FROM sample WHERE id>=? "
             "WINDOW w AS (ORDER BY id), W AS (PARTITION BY raw) ORDER BY id", [0]),
            ("SELECT id,sum(r) OVER w,avg(r) OVER w FROM prices WHERE id<=? "
             "WINDOW w AS (PARTITION BY k ORDER BY id) ORDER BY id", [6]),
            ("WITH q AS (SELECT id,rank() OVER w AS pos FROM sample WHERE id>=? WINDOW w AS (ORDER BY s)) "
             "SELECT id,pos FROM q WHERE pos<=? ORDER BY pos,id", [0, 4]),
            ("SELECT id,count(*) OVER w AS c FROM names WHERE label=? WINDOW w AS () ORDER BY id", ["missing"]),
        ])
        cases.extend([
            ("WITH q(v) AS (VALUES (?),(?),(?)) SELECT v,row_number() OVER () FROM q ORDER BY 2", [3, 1, 2]),
            ("WITH q(v) AS (VALUES (?),(?),(?)) SELECT v,row_number() OVER (ORDER BY v) FROM q ORDER BY v",
             [-(2**63), 2**63-1, None]),
            ("WITH q(k,v) AS (VALUES (?,?),(?,?),(?,?)) SELECT k,v,rank() OVER w,count(*) OVER w FROM q "
             "WINDOW w AS (PARTITION BY k ORDER BY v) ORDER BY k,v", [1, b"a\0b", 1, "a\0b", 2, None]),
            ("WITH wanted(id,seq) AS (VALUES (?,1),(?,2),(?,3),(?,4)) SELECT seq,id,"
             "row_number() OVER (PARTITION BY id ORDER BY seq) AS occurrence FROM wanted ORDER BY seq",
             [1, 14, 1, 7]),
            ("WITH clip(i,txt) AS (SELECT id,label FROM names ORDER BY id DESC LIMIT ?) "
             "SELECT i,txt,row_number() OVER w AS n,count(*) OVER w AS c FROM clip WHERE i>? "
             "WINDOW w AS (ORDER BY i) ORDER BY n DESC LIMIT ?", [8, 3, 2]),
            ("SELECT id, max(s) OVER w AS best, count(*) OVER w AS n FROM "
             "(SELECT id,s,raw FROM sample WHERE id>=? ORDER BY id LIMIT ?) "
             "WINDOW w AS (PARTITION BY raw ORDER BY id) ORDER BY n,id", [0, 16]),
            ("WITH p(k,v) AS (SELECT k,r FROM prices WHERE id<=?), "
             "q(key,high) AS (SELECT k,max(v) OVER (PARTITION BY k) FROM p) "
             "SELECT key,high FROM q WHERE key>=? ORDER BY key,high", [6, 1]),
            ("WITH q(key,v) AS (SELECT k,count(*) FROM prices WHERE id>=? GROUP BY k) "
             "SELECT key,v,rank() OVER (ORDER BY v DESC) AS pos FROM q ORDER BY pos,key", [1]),
            ("WITH q(k) AS (VALUES (?)) SELECT q.k,names.label FROM q JOIN names ON q.k=names.id", [3]),
            ("WITH q(a,b) AS (VALUES (?,?)) SELECT *,sum(a) OVER () FROM q WHERE a>?", [2, "x", 4]),
            ("SELECT id,min(raw) OVER (ORDER BY id) FROM (SELECT id,raw FROM sample "
             "WHERE id>=? ORDER BY id LIMIT ?) ORDER BY id DESC", [0, 12]),
        ])
        cases.extend([
            ("SELECT id,s FROM sample WHERE id>=? ORDER BY count(*) OVER (PARTITION BY raw) DESC,id "
             "LIMIT ? OFFSET ?", [0, 8, 1]),
            ("SELECT id FROM sample WHERE raw=? WINDOW w AS (ORDER BY id DESC) "
             "ORDER BY max(n) OVER w,count(*) OVER w DESC", ["a\0b"]),
            ("SELECT id,rank() OVER w FROM prices WHERE id<? WINDOW w AS (PARTITION BY k ORDER BY amount) "
             "ORDER BY count(*) OVER w DESC,id", [7]),
            ("SELECT id FROM names WHERE id>? ORDER BY max(label) OVER () DESC,id", [99]),
            ("SELECT DISTINCT k,max(r) OVER (PARTITION BY k) AS hi FROM prices WHERE id<=? "
             "ORDER BY hi DESC,k LIMIT ? OFFSET ?", [6, 2, 1]),
            ("SELECT DISTINCT raw,count(*) OVER w FROM sample WHERE id>=? "
             "WINDOW w AS (PARTITION BY raw) ORDER BY 2 DESC,1", [0]),
            ("WITH q(i,k,v) AS (SELECT id,k,amount FROM prices WHERE id<?) "
             "SELECT i FROM q ORDER BY sum(v) OVER (PARTITION BY k) DESC,i", [7]),
            ("WITH q(i,k) AS (VALUES (1,?),(2,1.0),(3,?)) "
             "SELECT DISTINCT k,max(i) OVER (ORDER BY i DESC) AS hi FROM q ORDER BY k", [1, 2]),
        ])
        cases.extend([
            ("SELECT id,count(*) OVER r,count(*) OVER w FROM prices WHERE id<? WINDOW "
             "r AS (ORDER BY k ROWS UNBOUNDED PRECEDING),w AS (ORDER BY k RANGE UNBOUNDED PRECEDING) "
             "ORDER BY id LIMIT ? OFFSET ?", [7, 5, 1]),
            ("SELECT id,sum(n) OVER (PARTITION BY raw ORDER BY id ROWS UNBOUNDED PRECEDING),"
             "sum(n) OVER (PARTITION BY raw ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) "
             "FROM sample WHERE raw=? ORDER BY id", ["a\0b"]),
            ("SELECT id,min(raw) OVER w,max(raw) OVER w FROM sample WHERE id>=? "
             "WINDOW w AS (ORDER BY id DESC GROUPS UNBOUNDED PRECEDING) ORDER BY id", [0]),
            ("SELECT DISTINCT max(b) OVER (PARTITION BY raw ORDER BY id "
             "RANGE BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS last FROM sample "
             "WHERE id>=? ORDER BY last", [0]),
            ("SELECT id,rank() OVER w,dense_rank() OVER w,count(*) OVER w FROM prices WHERE id>=? "
             "WINDOW w AS (ORDER BY k ROWS UNBOUNDED PRECEDING) ORDER BY id", [0]),
            ("WITH q(i,k,v) AS (SELECT id,k,amount FROM prices WHERE id<?) "
             "SELECT i,avg(v) OVER w,total(v) OVER w FROM q WINDOW w AS "
             "(PARTITION BY k ORDER BY i ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) ORDER BY i", [7]),
            ("SELECT id FROM prices WHERE id<? ORDER BY sum(amount) OVER (PARTITION BY k ORDER BY id "
             "ROWS UNBOUNDED PRECEDING) DESC,id", [7]),
            ("SELECT id,sum(n) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING) FROM sample WHERE id>?", [99]),
        ])
        cases.extend([
            ("SELECT id,percent_rank() OVER w AS p,cume_dist() OVER w AS d FROM sample WHERE id>=? "
             "WINDOW w AS (ORDER BY raw NULLS LAST) ORDER BY p,id", [0]),
            ("SELECT id,ntile(4) OVER w,ntile(20) OVER w,ntile(9223372036854775807) OVER w "
             "FROM sample WHERE id>=? WINDOW w AS (ORDER BY raw,id) ORDER BY 2,id", [0]),
            ("SELECT id,ntile(3) OVER w,cume_dist() OVER w FROM sample WHERE raw=? "
             "WINDOW w AS (ORDER BY id DESC) ORDER BY id", [b"a\0b"]),
            ("SELECT DISTINCT percent_rank() OVER w,cume_dist() OVER w FROM prices WHERE id<? "
             "WINDOW w AS (PARTITION BY k ORDER BY amount) ORDER BY 1,2", [7]),
            ("SELECT id FROM prices WHERE id>=? "
             "ORDER BY cume_dist() OVER (PARTITION BY k ORDER BY amount) DESC,id", [0]),
            ("WITH q(i,k) AS (SELECT id,k FROM prices WHERE id<=?) SELECT i,ntile(2) OVER w AS half,"
             "percent_rank() OVER w FROM q WINDOW w AS (PARTITION BY k ORDER BY i) ORDER BY half,i", [6]),
            ("WITH q(v) AS (VALUES (?),(?),(?)) SELECT v,cume_dist() OVER (),percent_rank() OVER (),"
             "ntile(2) OVER () FROM q ORDER BY v", [None, 2, 1]),
            ("SELECT id,percent_rank() OVER (ORDER BY id) FROM names WHERE label=?", ["missing"]),
        ])
        cases.extend([
            ("SELECT id FROM sample WHERE id=? ORDER BY sum(n) OVER (),max(n) OVER (ORDER BY id)", [0]),
            ("SELECT min(n) OVER w,max(n) OVER v FROM sample WHERE id=? "
             "WINDOW w AS (ORDER BY n),v AS (ORDER BY id)", [0]),
            ("SELECT count(*) OVER (),max(n) OVER (ORDER BY id) FROM sample WHERE id=?", [0]),
            ("SELECT rank() OVER (ORDER BY n),count(*) OVER (ORDER BY n DESC) FROM sample WHERE id=?", [0]),
            ("SELECT id,rank() OVER a AS pos,rank() OVER z AS overall FROM sample WHERE id>=? "
             "WINDOW a AS (PARTITION BY raw ORDER BY id),z AS (ORDER BY raw) "
             "ORDER BY overall,pos,id LIMIT ? OFFSET ?", [0, 9, 2]),
            ("SELECT id,row_number() OVER (ORDER BY k) AS seq,row_number() OVER (ORDER BY amount) "
             "FROM prices WHERE id<? ORDER BY seq,cume_dist() OVER (ORDER BY r)", [7]),
            ("WITH q(i,k,v) AS (SELECT id,k,amount FROM prices WHERE id<?) SELECT i,ntile(3) OVER w,"
             "sum(v) OVER z,cume_dist() OVER w FROM q WINDOW w AS (ORDER BY i),"
             "z AS (PARTITION BY k ORDER BY v DESC) ORDER BY 3,i LIMIT ? OFFSET ?", [7, 4, 1]),
            ("SELECT DISTINCT rank() OVER (ORDER BY k),row_number() OVER (ORDER BY id DESC) "
             "FROM prices WHERE id<? ORDER BY 1,2", [7]),
            ("SELECT id,sum(n) OVER a,max(b) OVER z FROM sample WHERE raw=? WINDOW "
             "a AS (ORDER BY id),z AS (ORDER BY id DESC) ORDER BY id", [b"a\0b"]),
            ("SELECT id,percent_rank() OVER (ORDER BY label),min(label) OVER (ORDER BY id) "
             "FROM names WHERE label=? ORDER BY id", ["missing"]),
        ])
        cases.extend([
            ("SELECT DISTINCT id,row_number() OVER (ORDER BY k) AS seq,row_number() OVER (ORDER BY amount) "
             "FROM prices WHERE id<? ORDER BY seq", [7]),
            ("SELECT DISTINCT id,rank() OVER (ORDER BY k),row_number() OVER (ORDER BY amount) "
             "FROM prices WHERE id<? ORDER BY 3 DESC,2", [7]),
        ])
        cases.extend([
            ("SELECT row_number() OVER (PARTITION BY raw ORDER BY n ROWS ? PRECEDING) FROM sample", [1]),
            ("SELECT lag(id,1) OVER w FROM sample WHERE id=? WINDOW w AS (ORDER BY n ROWS 2 PRECEDING)", [0]),
            ("SELECT id FROM sample WHERE id=? ORDER BY count(*) OVER (ORDER BY id ROWS CURRENT ROW)", [0]),
            ("SELECT id,count(raw) OVER w,count(*) OVER w,first_value(raw) OVER w,last_value(raw) OVER w "
             "FROM sample WHERE n>=? WINDOW w AS (ORDER BY id ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) "
             "ORDER BY id", [0, 2, 1]),
            ("SELECT id,first_value(n*?) OVER w,nth_value(n+id,?) OVER w,last_value(?-n) OVER w FROM sample "
             "WHERE id>=? WINDOW w AS (ORDER BY id ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY id",
             [2, 2, 5, 1, 1, 3]),
            ("SELECT id,nth_value(id-n,n) OVER w FROM sample WHERE n>? WINDOW w AS (ORDER BY id)", [0]),
            ("SELECT id,first_value(?) OVER w,nth_value(?,?) OVER w,last_value(?) OVER w FROM sample "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY id", [b"\x00\xff", "é\0a", 2, None, 2]),
            ("WITH q(i,r) AS (SELECT id,r FROM prices WHERE id<?) "
             "SELECT i,nth_value(r/?,?) OVER (ORDER BY i) FROM q ORDER BY i", [7, 2, 1]),
            ("SELECT k,first_value(count(*)*?) OVER (ORDER BY k) FROM prices GROUP BY k ORDER BY k", [3]),
            ("SELECT id FROM sample ORDER BY nth_value(n+?,?) OVER (ORDER BY id),id", [5, 2]),
            ("SELECT id,nth_value(b,?) OVER (ORDER BY id ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) "
             "FROM sample WHERE id>=? ORDER BY id DESC LIMIT ?", [2, 1, 2, 1, 6]),
            ("SELECT id,nth_value(r,?) OVER w FROM prices WHERE k<? WINDOW w AS "
             "(PARTITION BY k ORDER BY id ROWS ? PRECEDING) ORDER BY id", [1, 4, 1]),
            ("SELECT id,first_value(label) OVER w,last_value(label) OVER w FROM names WINDOW w AS "
             "(ORDER BY id ROWS BETWEEN ? FOLLOWING AND ? FOLLOWING) ORDER BY id", [2, 1]),
            ("SELECT id,count(label) OVER w FROM names WINDOW w AS "
             "(ORDER BY id ROWS BETWEEN ? PRECEDING AND UNBOUNDED FOLLOWING) ORDER BY id", [2**63-1]),
            ("SELECT id,first_value(label) OVER w FROM names WINDOW w AS "
             "(ORDER BY id ROWS BETWEEN ? FOLLOWING AND UNBOUNDED FOLLOWING) ORDER BY id", [2**63-1]),
            ("SELECT id FROM names WHERE id>=? ORDER BY count(label) OVER (ORDER BY id ROWS ? PRECEDING),id",
             [0, 2]),
            ("WITH q(i,v) AS (SELECT id,raw FROM sample WHERE id>? LIMIT ?) "
             "SELECT i,nth_value(v,?) OVER w FROM q WINDOW w AS "
             "(ORDER BY i ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY i", [0, 7, 2, 1, 1]),
            ("SELECT id,rank() OVER w,lead(label,?,?) OVER w FROM names WHERE id>=? "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY id", [1, "end", 4, 0]),
            ("SELECT id,count(*) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample WHERE id=?", [2, -1]),
            ("SELECT id,nth_value(raw,n) OVER (ORDER BY id DESC) FROM sample ORDER BY id DESC LIMIT ?", [17]),
            ("SELECT id,first_value(raw) OVER w,last_value(raw) OVER w,nth_value(raw,?) OVER w "
             "FROM sample WHERE id>=? WINDOW w AS (ORDER BY id) ORDER BY id", [3, 0]),
            ("SELECT id,first_value(b) OVER w,last_value(b) OVER w,nth_value(b,?) OVER w FROM sample "
             "WHERE id>=? WINDOW w AS (ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) "
             "ORDER BY id DESC", [2, 1]),
            ("SELECT id,nth_value(raw,n) OVER w FROM sample WHERE id>? WINDOW w AS (ORDER BY id)", [0]),
            ("SELECT id,nth_value(label,?) OVER w FROM names WHERE id>=? WINDOW w AS (ORDER BY id)",
             [" 2e0 ", 1]),
            ("SELECT id,nth_value(r,?) OVER w FROM prices WHERE k<? WINDOW w AS (ORDER BY k,id)", [2, 4]),
            ("SELECT id,nth_value(label,?) OVER () FROM names WHERE id>=?", [2**63-1, 1]),
            ("SELECT id,first_value(r) OVER w,last_value(amount) OVER w FROM prices WHERE k<? "
             "WINDOW w AS (ORDER BY k GROUPS UNBOUNDED PRECEDING) ORDER BY id", [4]),
            ("SELECT DISTINCT first_value(label) OVER (ORDER BY id) AS opener FROM names WHERE id>=?", [7]),
            ("SELECT id FROM sample WHERE n>=? ORDER BY nth_value(raw,?) OVER (ORDER BY n),id "
             "LIMIT ? OFFSET ?", [1, 3, 5, 1]),
            ("WITH q(i,v) AS (SELECT id,raw FROM sample WHERE id>=? ORDER BY id LIMIT ?) "
             "SELECT i,nth_value(v,?) OVER (ORDER BY i) AS pick FROM q ORDER BY pick,i", [1, 7, 2]),
            ("SELECT nth_value(raw,?) OVER () FROM sample WHERE id=?", [0, -1]),
            ("SELECT id,lag(raw) OVER w,lead(raw) OVER w FROM sample WHERE id>=? "
             "WINDOW w AS (ORDER BY id) ORDER BY id", [0]),
            ("SELECT id,lag(r,?,?) OVER w,lead(r,?,?) OVER w FROM prices WHERE id<=? "
             "WINDOW w AS (PARTITION BY k ORDER BY id) ORDER BY id", [1, "start", 1, b"end", 6]),
            ("SELECT id,lag(CASE WHEN raw=? THEN b ELSE ? END,?,?) OVER w,lead(CASE WHEN n>=? "
             "THEN NULL ELSE s END,?,?) OVER w FROM sample WHERE id<=? WINDOW w AS (ORDER BY id) ORDER BY id",
             ["a\0b", b"\0\xff", 1, None, 8, 2, "end", 15]),
            ("SELECT id,nth_value(CASE WHEN s=? OR n<? THEN n*? ELSE -id END,?) OVER w FROM sample "
             "WINDOW w AS (ORDER BY id ROWS BETWEEN ? PRECEDING AND CURRENT ROW) ORDER BY id",
             ["雪🪐", 2, 2**63-1, 2, 3]),
            ("SELECT first_value(CASE WHEN label='THEN ?' OR id=? THEN ? END) OVER w,"
             "last_value(CASE WHEN id>? THEN label ELSE ? END) OVER w FROM names "
             "WINDOW w AS (ORDER BY id) ORDER BY id", [0, b"a\0b", 3, "first"]),
            ("SELECT id,lag(CASE WHEN n=? THEN ? ELSE raw END,?) OVER (ORDER BY id) AS prev "
             "FROM sample WHERE id>=? ORDER BY prev,id LIMIT ?", [17, "雪", 1, 4, 9]),
            ("SELECT id,lag(b,?,?) OVER (ORDER BY id) FROM sample WHERE raw=? ORDER BY id",
             [2, b"\0\xff", "a\0b"]),
            ("SELECT id,lead(s,n,b) OVER w,lag(raw,n,raw) OVER w FROM sample WHERE id>=? "
             "WINDOW w AS (ORDER BY id) ORDER BY id", [0]),
            ("SELECT id,lag(rowid,?,?) OVER w,lead(id,?,?) OVER w FROM names WHERE id>? "
             "WINDOW w AS (ORDER BY id) ORDER BY id", [-(2**63), 2**63-1, 2**63-1, -(2**63), 1]),
            ("SELECT id,lead(label,?,?) OVER w FROM names WHERE id>=? WINDOW w AS "
             "(ORDER BY id ROWS UNBOUNDED PRECEDING) ORDER BY id", [None, "x\0y", 0]),
            ("SELECT id FROM sample WHERE id>=? ORDER BY lag(raw,?,?) OVER (ORDER BY id),id "
             "LIMIT ? OFFSET ?", [0, 1, "雪", 9, 1]),
            ("SELECT id,lag(label,?,?) OVER w,lead(label,?,?) OVER w FROM names WHERE id>? "
             "WINDOW w AS (ORDER BY id) ORDER BY id", [-2, None, -1, 0, 0]),
            ("WITH q(i,k) AS (SELECT id,raw FROM sample WHERE id>=? ORDER BY id LIMIT ?) "
             "SELECT i,lag(k,?,?) OVER (ORDER BY i) AS prev FROM q ORDER BY prev,i", [1, 9, 1, b"\0"]),
            ("SELECT id,lag(id,?,?) OVER (ORDER BY id) FROM names WHERE label=?", [1, 0, "missing"]),
            ("SELECT DISTINCT lead(k,?,k) OVER (ORDER BY id) AS after FROM prices WHERE id<? ORDER BY after",
             [0, 6]),
            ("SELECT id,lead(s,1,x'cafe') OVER (ORDER BY id),lag(b,1,'first') OVER (ORDER BY id DESC) "
             "FROM sample WHERE id>=? ORDER BY id LIMIT ?", [0, 4]),
        ])
        cases.extend([
            ("SELECT lag(id,1) OVER w FROM sample WHERE id=? WINDOW w AS (ORDER BY insensitive)", [0]),
            ("SELECT id,sum(n) OVER (),max(n) OVER (ORDER BY insensitive) FROM sample WHERE id=?", [0]),
            ("SELECT percent_rank() OVER (ORDER BY insensitive) FROM sample WHERE id=?", [1]),
            ("SELECT rank() OVER (ORDER BY insensitive) FROM (SELECT insensitive FROM sample WHERE id=?)", [0]),
            ("SELECT rank() OVER w FROM sample WHERE id=? WINDOW w AS (ORDER BY insensitive)", [0]),
            ("SELECT count(*) OVER (PARTITION BY raw,insensitive) FROM sample WHERE id=?", [0]),
            ("SELECT row_number() OVER (ORDER BY insensitive) FROM sample WHERE n>?", [0]),
            ("SELECT id,rank() OVER (ORDER BY insensitive),rank() OVER (ORDER BY insensitive COLLATE BINARY) "
             "FROM sample WHERE id>=? ORDER BY id", [0]),
            ("SELECT id,count(*) OVER (PARTITION BY trimmed),lag(insensitive,?,?) OVER (ORDER BY trimmed,id) "
             "FROM sample ORDER BY id", [1, "last"]),
            ("WITH q(i,k) AS (SELECT id,insensitive FROM sample ORDER BY id LIMIT ?) "
             "SELECT i,count(*) OVER (PARTITION BY k) FROM q ORDER BY i", [20]),
            ("SELECT id FROM sample WHERE id>=? ORDER BY row_number() OVER (ORDER BY trimmed,id) LIMIT ?", [0, 7]),
            ("SELECT id,rank() OVER (ORDER BY insensitive) FROM sample WHERE id<? ORDER BY id", [0]),
            ("SELECT id,label,rank() OVER w,count(*) OVER w,lag(label,?,?) OVER w FROM names WHERE id>=? "
             "WINDOW w AS (ORDER BY label COLLATE NoCase) ORDER BY id", [1, "end", 0]),
            ("SELECT id,row_number() OVER w,lead(label,?,?) OVER w FROM names "
             "WINDOW w AS (PARTITION BY label COLLATE NOCASE ORDER BY id DESC) ORDER BY id", [1, None]),
            ("SELECT id,rank() OVER (ORDER BY label COLLATE binary) - rank() OVER (ORDER BY label COLLATE nocase) "
             "AS diff FROM names WHERE id>=? ORDER BY diff,id", [0]),
            ("SELECT id,label FROM names WHERE id>? ORDER BY row_number() OVER (ORDER BY label COLLATE rtrim "
             "DESC NULLS FIRST,id) LIMIT ?", [-1, 8]),
            ("WITH q(i,x) AS (VALUES (1,?),(2,?),(3,?),(4,?)) SELECT i,x,count(*) OVER w,rank() OVER w FROM q "
             "WINDOW w AS (ORDER BY x COLLATE RTRIM) ORDER BY i", ["a", "a ", "a\t", "a  "]),
            ("WITH q(i,x) AS (VALUES (1,?),(2,?),(3,?),(4,?)) SELECT i,x,count(*) OVER w,rank() OVER w FROM q "
             "WINDOW w AS (ORDER BY x COLLATE NOCASE) ORDER BY i", ["A\0z", "a\0b", "a\0b🌿", "a"]),
            ("SELECT id,rank() OVER (ORDER BY raw COLLATE NOCASE),rank() OVER (ORDER BY raw COLLATE RTRIM) "
             "FROM sample WHERE id>=? ORDER BY id", [0]),
            ("SELECT id,lag(id,?,?) OVER w FROM sample WHERE id>=? "
             "WINDOW w AS (ORDER BY insensitive COLLATE BINARY,id) ORDER BY id", [1, None, 0]),
            ("SELECT id,(lag(id,?,?) OVER w) + (lead(id,?,?) OVER w) AS total FROM names "
             "WHERE id>? WINDOW w AS (ORDER BY id) ORDER BY total DESC,id LIMIT ?", [1, 0, 2, -1, 0, 6]),
            ("SELECT id,(lag(amount,1,?) OVER w - lead(amount,1,?) OVER w) FROM prices WHERE id<? "
             "WINDOW w AS (ORDER BY id) ORDER BY id", [None, 1, 7]),
            ("SELECT id,lag(id*?,id%?,?) OVER w / lead(id+?,1,?) OVER w FROM names "
             "WINDOW w AS (ORDER BY id) ORDER BY id", [7, 3, 4, -2, 0]),
            ("SELECT id,first_value(r) OVER w - last_value(r) OVER w FROM prices WHERE id<? WINDOW w AS "
             "(PARTITION BY k ORDER BY id ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY id", [7, 1, 2]),
            ("SELECT DISTINCT max(id) OVER () - min(id) OVER () AS v FROM names WHERE id>? ORDER BY v", [2]),
            ("SELECT id,rank() OVER (ORDER BY amount) - rank() OVER (ORDER BY id DESC) AS diff "
             "FROM prices WHERE id<? ORDER BY diff,id", [7]),
            ("SELECT id,count(*) OVER w - count(label) OVER w FROM names WINDOW w AS "
             "(ORDER BY id ROWS ? PRECEDING) ORDER BY id", [2]),
            ("SELECT id,sum(id>?) OVER w + sum(id<?) FILTER (WHERE id>?) OVER w FROM names "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY id", [3, 7, 1, 3]),
            ("SELECT k,lead(count(*),1,?) OVER w - lag(count(*),1,?) OVER w FROM prices WHERE id<? "
             "GROUP BY k HAVING count(*)>=? WINDOW w AS (ORDER BY k) ORDER BY 2,k", [0, 5, 7, 1]),
            ("SELECT id FROM names WHERE id>? ORDER BY lag(id,?,?) OVER (ORDER BY id) "
             "+ lead(id,?,?) OVER (ORDER BY id),id LIMIT ? OFFSET ?", [1, 1, 0, 2, 0, 4, 1]),
            ("WITH q AS (SELECT id,k FROM prices WHERE id<? ORDER BY id LIMIT ?) "
             "SELECT id,lag(k,1,?) OVER w | lead(k,1,?) OVER w FROM q WINDOW w AS (ORDER BY id) ORDER BY id",
             [7, 5, 0, 0]),
            ("SELECT i,lead(v,1,?) OVER w + lag(v,1,?) OVER w FROM totals WINDOW w AS (ORDER BY i) ORDER BY i",
             [-1, 2]),
            ("SELECT id,lag(id,?,?) OVER w + lead(id,?,?) OVER w FROM names WHERE id<? WINDOW w AS (ORDER BY id)",
             [2, 4, 1, 3, 0]),
            ("SELECT id,lag(id,?,id*?) OVER (ORDER BY id) FROM names ORDER BY id", [1, 10]),
            ("SELECT id,lead(id,id-?) OVER (ORDER BY id) FROM names ORDER BY id", [1]),
            ("SELECT id,lag(k,?,?) OVER (ORDER BY id),lead(amount*?) OVER (ORDER BY id DESC) "
             "FROM prices WHERE id<? ORDER BY id", [2, -99, 2, 7]),
            ("SELECT id,lag(amount*?,k-?,id+?) OVER w AS previous FROM prices WHERE id<? "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY previous,id LIMIT ?", [2, 1, 20, 7, 1, 6]),
            ("SELECT id,lead((?-amount),id%?,?+r) OVER (PARTITION BY k ORDER BY id) FROM prices "
             "WHERE id<? ORDER BY id", [100, 2, 3, 7]),
            ("SELECT id,? - lead(id*?,id/?,id+?) OVER (ORDER BY id) AS d FROM names ORDER BY d,id",
             [100, 3, 2, 1]),
            ("SELECT id,lead(?,?+?,?) OVER (ORDER BY id),lag(?,?*?,?) OVER (ORDER BY id) FROM names ORDER BY id",
             ["a\0雪", 1, 1, b"\x00", b"\xff", 1, 2, None]),
            ("SELECT id,lag(b,id%?,?) OVER (ORDER BY id) FROM sample ORDER BY id", [3, b"end"]),
            ("SELECT id,lead(?,0,?) OVER (ORDER BY id) FROM names ORDER BY id", [None, "unused"]),
            ("SELECT id,lead(label,id/?,id+?) OVER (ORDER BY id) FROM names ORDER BY id", [0, 1]),
            ("SELECT id,lead(id-?,?+?,?*id) OVER w,lag(?+id,id-?,id*?) OVER w FROM names "
             "WINDOW w AS (ORDER BY id DESC) ORDER BY id", [2, 1, -1, 5, 2, 3, 10]),
            ("SELECT id FROM names ORDER BY lag(id*?,id-?,id+?) OVER (ORDER BY id),id LIMIT ?", [2, 1, 4, 6]),
            ("WITH q AS (SELECT id,r FROM prices ORDER BY id LIMIT ?) "
             "SELECT id,lag(r/?,1,id*?) OVER (ORDER BY id) FROM q ORDER BY id", [6, 2, 3]),
            ("SELECT k,lag(count(*)*?,k-?,k+?) OVER w FROM prices WHERE id>? GROUP BY k HAVING count(*)>=? "
             "WINDOW w AS (ORDER BY k) ORDER BY k", [2, 1, 100, 0, 1]),
            ("SELECT id,lead(id+?,0,?) OVER (ORDER BY id) FROM names ORDER BY id", [2**63-1, -2**63]),
            ("SELECT id,lag(?-id,0,?) OVER (ORDER BY id) FROM names ORDER BY id", [-2**63, None]),
            ("SELECT id,lag(id*?,1,id+?) OVER (ORDER BY id) FROM names WHERE id<?", [2, 1, 0]),
            ("SELECT DISTINCT lead(id%?,1,?) OVER (ORDER BY id) AS segment FROM names ORDER BY segment", [3, 0]),
            ("SELECT a.id,lag(b.raw,?,?) OVER w AS previous,lead(a.raw,?,?) OVER w AS following "
             "FROM sample a JOIN sample b ON b.id=a.id WHERE a.n>=? WINDOW w AS (ORDER BY b.id) "
             "ORDER BY a.id", [1, b"\xca\xfe", 2, "a'\0b", 0]),
            ("SELECT a.id,b.id,lead(b.label,?,?) OVER w AS later,count(b.id) OVER w AS n "
             "FROM sample a LEFT JOIN names b ON a.id=b.id WHERE a.id>=? "
             "WINDOW w AS (ORDER BY a.id ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY a.id",
             [1, "end", 7, 1, 2]),
            ("SELECT a.id,b.id,lag(a.id) OVER w,lead(b.id) OVER w FROM sample a "
             "FULL JOIN names b ON a.id=b.id AND a.id>=? WINDOW w AS (ORDER BY a.id,b.id) ORDER BY a.id,b.id", [3]),
            ("SELECT p.k,count(n.id),lag(count(n.id),?,?) OVER (ORDER BY p.k) FROM prices p "
             "LEFT JOIN names n ON n.id=p.id WHERE p.id>=? GROUP BY p.k ORDER BY p.k", [1, 0, 1]),
            ("SELECT t.id,typeof(lag(t.r) OVER w),sum(t.id>?) FILTER (WHERE n.id<?) OVER w "
             "FROM prices t RIGHT JOIN names n ON t.id=n.id WINDOW w AS (ORDER BY n.id) ORDER BY n.id", [2, 8]),
            ("SELECT a.id FROM sample a JOIN names b ON a.id=b.id "
             "ORDER BY lead(b.label,?,?) OVER (ORDER BY b.id),a.id LIMIT ?", [1, "?", 4]),
            ("SELECT quote(?),hex(?),quote(?),hex(?),quote(?),hex(?)",
             ["a'\0b", "a'\0b", b"\0\xff", b"\0\xff", None, None]),
            ("SELECT quote(?),hex(?),quote(?),hex(?)", [-2**63, 2**63-1, "", b""]),
            ("SELECT id,quote(raw),hex(raw) FROM sample WHERE id>=? ORDER BY id", [0]),
            ("SELECT id,quote(lag(raw,?,?) OVER w),hex(lead(raw,?,?) OVER w) FROM sample "
             "WHERE id>=? WINDOW w AS (ORDER BY id) ORDER BY id", [1, b"\xca\xfe", 1, "a'\0b", 0]),
            ("SELECT DISTINCT quote(nth_value(raw,?) OVER w) AS q FROM sample "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY q", [2, 2]),
            ("SELECT hex(r) AS h,quote(r) AS q FROM prices WHERE id BETWEEN ? AND ? ORDER BY h,q,id", [4, 6]),
            ("SELECT quote(k),count(*),hex(min(id)) AS low FROM prices WHERE k>=? GROUP BY k ORDER BY low,k", [1]),
            ("SELECT id,lag(raw,?) OVER w ISNULL gap,lead(raw,?) OVER w IS NOT NULL AS later FROM sample "
             "WINDOW w AS (ORDER BY id) ORDER BY gap,id", [2, 1]),
            ("WITH q AS (SELECT id,row_number() OVER (ORDER BY id) rn FROM names WHERE id>=?) "
             "SELECT id,quote(last_value(rn) OVER (ORDER BY rn DESC)) FROM q ORDER BY id", [2]),
            ("SELECT id,typeof(lag(raw,?,?) OVER w),length(lead(raw,?,?) OVER w) AS n FROM sample "
             "WHERE id>=? WINDOW w AS (ORDER BY id) ORDER BY n,id LIMIT ?", [1, b"", 2, "雪", 0, 18]),
            ("SELECT DISTINCT typeof(nth_value(raw,?) OVER w) AS kind FROM sample "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY kind", [2, 1]),
            ("SELECT id,typeof(last_value(r) OVER w),round(lag(r,?) OVER w) AS n FROM prices "
             "WHERE id<=? WINDOW w AS (ORDER BY id) ORDER BY id", [1, 6]),
            ("SELECT lower(lead(label,?,?) OVER w),upper(lag(label,?,?) OVER w) FROM names "
             "WINDOW w AS (ORDER BY id) ORDER BY id", [1, "É", 2, "a\0x"]),
            ("SELECT id,time(first_value(stamp) OVER (ORDER BY id ROWS ? PRECEDING)) FROM clocks ORDER BY id", [1]),
            ("SELECT id FROM names ORDER BY length(lead(label,?,?) OVER (ORDER BY id)),id", [1, ""]),
            ("SELECT first_value(n) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample", ["2"]),
            ("SELECT id,sum(id) OVER (ORDER BY id ROWS (? - 1) PRECEDING) FROM names ORDER BY id", [3]),
            ("SELECT id,first_value(id) OVER w,last_value(id) OVER w FROM names WHERE id>? WINDOW w AS "
             "(ORDER BY id ROWS BETWEEN (?+1) PRECEDING AND (?*2) FOLLOWING) ORDER BY id LIMIT ?", [1, 1, 2, 5]),
            ("SELECT id,sum(id>?) FILTER (WHERE id<?) OVER (ORDER BY id ROWS (?/2) PRECEDING) AS n "
             "FROM names WHERE id>=? ORDER BY id", [2, 8, 5, 1]),
            ("SELECT id,avg(id) OVER (ORDER BY id ROWS ? PRECEDING) FROM names ORDER BY id", ["  +02 "]),
            ("SELECT id,count(*) OVER (ORDER BY id ROWS ? PRECEDING) FROM names ORDER BY id", [str(2**63-1)]),
            ("SELECT id,?-count(*) OVER (ORDER BY id ROWS (?/2.0) PRECEDING) FROM names ORDER BY id", [10, 6]),
            ("SELECT id,min(id) OVER (ORDER BY id ROWS (?+?) PRECEDING) FROM names ORDER BY id", [3, -2]),
            ("SELECT id,(k+max(id) OVER (PARTITION BY k)) FROM prices WHERE id>=? ORDER BY 2,id", [2]),
            ("SELECT id,amount-lag(amount,?,?) OVER w AS change FROM prices WHERE id<? "
             "WINDOW w AS (ORDER BY id) ORDER BY change,id", [1, 0, 7]),
            ("SELECT id,?-sum(id>=?) FILTER (WHERE k<>?) OVER (ORDER BY id ROWS ? PRECEDING) AS diff "
             "FROM prices WHERE id>? ORDER BY diff,id LIMIT ?", [5, 3, 2, 1, 0, 6]),
            ("SELECT id,max(r) OVER w-? AS delta FROM prices WHERE id<? "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY delta,id", [3, 7, 2]),
            ("SELECT id,(?-lead(id,?,?) OVER w) AS remaining FROM names WHERE id>=? "
             "WINDOW w AS (ORDER BY id) ORDER BY remaining,id", [100, 2, None, 3]),
            ("SELECT id,?*percent_rank() OVER (ORDER BY id) FROM names ORDER BY id", [100]),
            ("SELECT id,rank() OVER (ORDER BY id)+? FROM names ORDER BY id", [2**63-1]),
            ("SELECT id,? / row_number() OVER (ORDER BY id) FROM names ORDER BY id", [-2**63]),
            ("SELECT id,?+count(*) OVER () FROM names ORDER BY id", [None]),
            ("SELECT id,first_value(id) OVER (ORDER BY id) / ? FROM names ORDER BY id", [0]),
            ("SELECT DISTINCT row_number() OVER (ORDER BY id)%? AS segment FROM names ORDER BY segment", [3]),
            ("SELECT id FROM names ORDER BY ?-lag(id,?) OVER (ORDER BY id) NULLS LAST,id LIMIT ?", [30, 1, 5]),
            ("SELECT id FROM names ORDER BY lag(id,?) OVER (ORDER BY id)-?,id LIMIT ?", [2, 10, 4]),
            ("SELECT k,?-sum(count(*)) OVER (ORDER BY k) AS remaining FROM prices WHERE id>? "
             "GROUP BY k HAVING count(*)>=? ORDER BY remaining,k", [10, 0, 2]),
            ("WITH q AS (SELECT id,r FROM prices ORDER BY id LIMIT ?) "
             "SELECT id,r+row_number() OVER (ORDER BY id) FROM q ORDER BY id", [6]),
            ("SELECT id,? - lag(id,?) OVER (ORDER BY id) FROM names WHERE id<? ORDER BY id", [5, 1, -1]),
            ("SELECT id,sum(amount BETWEEN ? AND ?) OVER w,count(amount BETWEEN ? AND ?) OVER w "
             "FROM prices WHERE id<? WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY id", [2, 3, 2, 3, 7, 2]),
            ("SELECT id,min(amount NOT BETWEEN ? AND ?) OVER w,max(amount>=?) OVER w FROM prices WHERE id<? "
             "WINDOW w AS (PARTITION BY k ORDER BY id ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY id",
             [2, 3, 2, 7, 2, 1]),
            ("SELECT id,total(amount BETWEEN ? AND ?) OVER w,avg(amount BETWEEN ? AND ?) OVER w FROM prices "
             "WHERE id<? WINDOW w AS (ORDER BY id ROWS CURRENT ROW) ORDER BY id", [None, 2, 3, None, 7]),
            ("SELECT id,sum(k>?) FILTER (WHERE id>=?) OVER (ORDER BY id ROWS ? PRECEDING) AS hits "
             "FROM prices WHERE id<? ORDER BY hits,id LIMIT ? OFFSET ?", [1, 2, 3, 7, 4, 1]),
            ("SELECT id,count(k NOT IN (?,?,?)) OVER (),sum(k=? OR (id>? AND k<?)) OVER (ORDER BY k) "
             "FROM prices ORDER BY id", [3, None, 4, 1, 3, 4]),
            ("SELECT id,sum(k<id) OVER w,lag(id,?) OVER w FROM prices WINDOW w AS (ORDER BY id) ORDER BY id", [2]),
            ("SELECT id,sum(label LIKE ?) OVER w,sum(label GLOB ?) OVER w,count(label=?) OVER w "
             "FROM names WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY id", ["%雪%", "?", None, 1]),
            ("SELECT sum(label IS NULL) OVER (),count(label IS NOT NULL) OVER () FROM names LIMIT ?", [1]),
            ("SELECT id,sum(b=?) OVER (ORDER BY id) FROM sample ORDER BY id", [b"7"]),
            ("SELECT k,sum(k BETWEEN ? AND ?) OVER w,count(*) AS n FROM prices WHERE id>? GROUP BY k "
             "HAVING n>=? WINDOW w AS (ORDER BY k ROWS ? PRECEDING) ORDER BY k", [1, 2, 0, 2, 1]),
            ("WITH q AS (SELECT id,label FROM names ORDER BY id LIMIT ?) "
             "SELECT id,sum(label LIKE ?) OVER w FROM q WHERE id>? WINDOW w AS (ORDER BY id) ORDER BY id",
             [8, "%", 1]),
            ("SELECT id FROM names ORDER BY sum(id BETWEEN ? AND ?) OVER (ORDER BY id) DESC,id LIMIT ?", [2, 4, 5]),
            ("SELECT id FROM names WHERE id NOT BETWEEN ? AND ? ORDER BY id", [None, 3]),
            ("SELECT id FROM names WHERE rowid NOT BETWEEN ? AND ? ORDER BY id", [5, None]),
            ("SELECT id FROM sample WHERE n NOT BETWEEN ? AND ? ORDER BY id", [None, 4]),
            ("SELECT id FROM names WHERE id BETWEEN ? AND ? OR id=? ORDER BY id", [None, None, 3]),
            ("SELECT count(*) FILTER (WHERE id NOT BETWEEN ? AND ?) FROM names", [4, None]),
            ("SELECT id,count(*) FILTER (WHERE id NOT BETWEEN ? AND ?) OVER (ORDER BY id) FROM names ORDER BY id",
             [None, 3]),
            ("SELECT k,count(*) OVER (),sum(id)-count(*) FILTER (WHERE id>=?) AS diff,lag(count(*)) OVER w "
             "FROM prices GROUP BY k WINDOW w AS (ORDER BY k) ORDER BY diff,k", [3]),
            ("SELECT count(*) FILTER (WHERE id>=?) - count(*) FILTER (WHERE id>?) AS hits "
             "FROM names WHERE id<=? HAVING hits>=?", [2, 7, 8, 4]),
            ("SELECT count(*) FILTER (WHERE id<?) - count(*) FILTER (WHERE id<?) AS hits "
             "FROM names WHERE id<=? HAVING hits>=?", [2, 7, 8, 0]),
            ("SELECT ?-sum(id) FILTER (WHERE id>=?) AS remainder FROM names WHERE id<?", [150, 2, 6]),
            ("SELECT -sum(id) FILTER (WHERE id<?),avg(id) FILTER (WHERE id>?) FROM names", [6, 3]),
            ("SELECT k,-sum(id) FILTER (WHERE id>=?) + -sum(id) FILTER (WHERE id<=?) AS neg "
             "FROM prices GROUP BY k ORDER BY neg,k", [2, 5]),
            ("SELECT sum(id) FILTER (WHERE id>=?)>-count(*) FILTER (WHERE id>=?),count(*) OVER () FROM names", [9, 10]),
            ("SELECT sum(id)/count(*) FILTER (WHERE id<?),total(id),avg(id),count(*) FROM names WHERE id>?", [3, 7]),
            ("SELECT count(*)-count(*) FILTER (WHERE raw=?),count(*) OVER () FROM sample", [b"7"]),
            ("SELECT count(*)-count(*) FILTER (WHERE label LIKE ?),sum(id),avg(id),total(id) FROM names", ["%雪%"]),
            ("SELECT count(*)-count(*) FILTER (WHERE value=?) AS remaining FROM keyed WHERE k>=?", [b"7", 1]),
            ("SELECT sum(id)-sum(id) FILTER (WHERE id>=?),count(*) OVER () FROM (SELECT id FROM names "
             "ORDER BY id LIMIT ? OFFSET ?) q", [5, 5, 2]),
            ("SELECT count(*)-sum(v) FILTER (WHERE i BETWEEN ? AND ?) FROM totals", [1, 2]),
            ("SELECT count(*)-sum(v) FILTER (WHERE i BETWEEN ? AND ?) FROM totals WHERE i>?", [2, 3, 8]),
            ("SELECT count(*) OVER (),count(*) FILTER (WHERE id>?) AS hits,sum(count(*)) OVER () "
             "FROM names HAVING hits>=?", [2, 5]),
            ("SELECT count(*) FILTER (WHERE id>?),sum(count(*)) OVER () FROM names WHERE id<?", [0, -2]),
            ("SELECT k,count(*) OVER (),count(*) FILTER (WHERE amount>=?) AS hits,lag(count(*),1,?) OVER w "
             "FROM prices WHERE id<=? GROUP BY k HAVING hits>=? WINDOW w AS (ORDER BY k) ORDER BY k",
             [2, b"none", 6, 1]),
            ("SELECT k,lag(count(*)) OVER w,count(*) FILTER (WHERE id>=?),sum(count(*)) OVER w "
             "FROM prices GROUP BY k WINDOW w AS (ORDER BY k) ORDER BY k LIMIT ? OFFSET ?", [3, 2, 1]),
            ("SELECT k,rank() OVER (ORDER BY sum(id) DESC,k) AS r,sum(id) FILTER (WHERE id<?) AS part "
             "FROM prices GROUP BY k HAVING part>=? ORDER BY r", [6, 2]),
            ("SELECT k,min(id) FILTER (WHERE id>?),first_value(min(id)) OVER (ORDER BY k) "
             "FROM prices GROUP BY k ORDER BY k", [1]),
            ("SELECT k,lag(sum(id),?,?) OVER w,CASE WHEN count(*)>? THEN sum(id) ELSE ? END AS part,"
             "sum(sum(id)) OVER w FROM prices GROUP BY k WINDOW w AS (ORDER BY k) ORDER BY part,k",
             [1, "first", 1, -9]),
            ("SELECT k,-sum(id) AS debit,rank() OVER (ORDER BY sum(id),k) AS r FROM prices WHERE k>=? "
             "GROUP BY k ORDER BY r", [1]),
            ("SELECT k,rank() OVER (ORDER BY count(*),k),count(*)+? AS amount_plus,sum(count(*)) OVER () "
             "FROM prices GROUP BY k HAVING amount_plus>? ORDER BY k", [4, 5]),
            ("SELECT k,count(*) OVER (),sum(id) FILTER (WHERE id>=?)-count(*) AS diff,lag(count(*)) OVER w "
             "FROM prices GROUP BY k WINDOW w AS (ORDER BY k) ORDER BY diff,k", [3]),
            ("SELECT k,count(*) OVER (),sum(id)/? AS halves,lag(sum(id)) OVER (ORDER BY k) "
             "FROM prices GROUP BY k HAVING halves>=? ORDER BY k", [2, 2]),
            ("SELECT k,count(*) FILTER (WHERE id>=?) FROM prices GROUP BY k ORDER BY lag(count(*)) OVER (ORDER BY k),k",
             [6]),
            ("SELECT count(*) OVER (),mod(sum(id),count(*) FILTER (WHERE id>?)),sum(count(*)) OVER () "
             "FROM names WHERE id<?", [7, 5]),
            ("SELECT count(*) OVER (),count(*) FILTER (WHERE raw=?) AS hits,max(count(*)) OVER () FROM sample", [b"7"]),
            ("WITH q AS (SELECT id,k FROM prices ORDER BY id LIMIT ?) SELECT k,count(*) OVER (),"
             "count(*) FILTER (WHERE id>=?) AS hits,lag(count(*)) OVER (ORDER BY k) "
             "FROM q GROUP BY k HAVING hits>=? ORDER BY k", [6, 2, 1]),
            ("SELECT max(id),count(*) OVER () FROM names WHERE id>=?", [0]),
            ("SELECT max(id),count(*) OVER () FROM names WHERE id>=?", [99]),
            ("SELECT count(*) OVER (),sum(id),row_number() OVER () FROM names WHERE id=?", [0]),
            ("SELECT count(*) AS total,rank() OVER () AS r FROM sample WHERE id<? HAVING total>=? ORDER BY r", [4, 5]),
            ("SELECT count(*) AS total,rank() OVER () AS r FROM sample WHERE id<? HAVING total>=? ORDER BY r", [4, 4]),
            ("SELECT rank() OVER (ORDER BY sum(amount)) FROM prices WHERE id>?", [1]),
            ("SELECT count(*) OVER (),count(*) FROM names WHERE id>=? HAVING count(*)=?", [10, 0]),
            ("SELECT row_number() OVER (),count(DISTINCT label) FROM names WHERE id>? LIMIT ? OFFSET ?", [1, 1, 1]),
            ("SELECT lag(count(*),?,?) OVER w,lead(sum(id),?,?) OVER w FROM sample WHERE id>? "
             "WINDOW w AS (ORDER BY count(*))", [0, -7, 1, "none", 3]),
            ("SELECT nth_value(max(id),?) OVER w,first_value(min(id)) OVER w FROM names WHERE id>? "
             "WINDOW w AS (ORDER BY sum(id))", [2, -1]),
            ("SELECT max(sum(id)) OVER (),count(count(*)) OVER () FROM names WHERE id>?", [9]),
            ("SELECT count(*) OVER (PARTITION BY sum(id)),dense_rank() OVER (ORDER BY avg(n)) "
             "FROM sample WHERE n<?", [6]),
            ("SELECT count(*) OVER w FROM sample WHERE id>? WINDOW w AS (PARTITION BY count(*))", [6]),
            ("SELECT count(*) OVER w FROM sample WHERE id>? WINDOW w AS (ORDER BY count(*)), W AS ()", [12]),
            ("SELECT max(id),count(*) OVER (ROWS BETWEEN ? FOLLOWING AND ? FOLLOWING) FROM sample WHERE n>?", [1, 2, 3]),
            ("WITH q AS (SELECT id,n FROM sample LIMIT ?) SELECT max(id),row_number() OVER () FROM q", [0]),
            ("SELECT count(*) OVER () AS w,count(*) AS n FROM (SELECT id FROM names LIMIT ?) q "
             "WHERE id>=? HAVING n>? ORDER BY w", [6, 2, 0]),
            ("SELECT avg(amount),sum(count(*)) OVER () FROM prices WHERE id<=?", [6]),
            ("SELECT sum(id) FROM names WHERE id>=? ORDER BY row_number() OVER ()", [0]),
            ("SELECT k,count(*) AS n,lag(count(*),?,?) OVER (ORDER BY k) AS prev FROM prices "
             "WHERE id>=? GROUP BY k HAVING n>=? ORDER BY k DESC LIMIT ? OFFSET ?", [1, b"none", 1, 2, 2, 0]),
            ("SELECT lag(count(*)) OVER (ORDER BY k),k,count(*) FROM prices WHERE k>=? "
             "GROUP BY 2 HAVING count(*)>? ORDER BY 2", [1, 7]),
            ("SELECT k,avg(amount),lead(avg(amount),?,?) OVER w FROM prices WHERE k<? "
             "GROUP BY k WINDOW w AS (ORDER BY k) ORDER BY k", [1, "end", 4]),
            ("SELECT k,sum(count(*)) OVER w AS n,total(sum(amount)) OVER w FROM prices WHERE k<? "
             "GROUP BY k WINDOW w AS (ORDER BY k ROWS UNBOUNDED PRECEDING) ORDER BY n DESC", [4]),
            ("SELECT p.k,count(*) AS n,rank() OVER (ORDER BY sum(p.amount) DESC) AS place "
             "FROM prices AS p WHERE k<? GROUP BY p.k ORDER BY place,p.k", [4]),
            ("SELECT k,lag(count(DISTINCT amount),?) OVER (ORDER BY k) FROM prices "
             "WHERE k>=? GROUP BY k ORDER BY k", [1, 1]),
            ("SELECT k FROM prices WHERE id>? GROUP BY k ORDER BY rank() OVER (ORDER BY count(*) DESC),k", [0]),
            ("SELECT DISTINCT count(*) OVER (PARTITION BY count(*)) AS n FROM prices "
             "WHERE k>? GROUP BY k ORDER BY n", [0]),
            ("SELECT raw,count(*),lag(raw,?,?) OVER (ORDER BY raw) FROM sample WHERE n<? "
             "GROUP BY raw ORDER BY raw", [1, b"x\0y", 18]),
            ("SELECT b,first_value(min(raw)) OVER (ORDER BY b ROWS ? PRECEDING) FROM sample "
             "WHERE id>=? GROUP BY b ORDER BY b", [2, 0]),
            ("SELECT id,nth_value(max(s),?) OVER (ORDER BY id) AS chosen FROM sample WHERE n<? "
             "GROUP BY id ORDER BY id", [3, 9]),
            ("WITH p(i,v) AS (SELECT k,amount FROM prices WHERE k<?) SELECT i,max(sum(v)) OVER () AS top "
             "FROM p GROUP BY i HAVING count(*)>=? ORDER BY i", [4, 1]),
        ])
        cases.extend([
            ("SELECT avg(n) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample", [1]),
            ("SELECT sum(n) OVER (ORDER BY n ROWS BETWEEN ? PRECEDING AND CURRENT ROW) FROM sample", [1]),
            ("SELECT i,sum(v) OVER (ORDER BY i ROWS ? PRECEDING) AS s FROM totals ORDER BY i", [0]),
            ("SELECT i,sum(v) OVER w AS s,avg(v) OVER w AS mean,total(v) OVER w AS t FROM totals WHERE i>=? "
             "WINDOW w AS (ORDER BY i ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY i", [4, 2, 0]),
            ("SELECT id,sum(amount) OVER w AS s,total(amount) OVER w,avg(amount) OVER w FROM prices "
             "WHERE k<? WINDOW w AS (PARTITION BY k ORDER BY id ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) "
             "ORDER BY s DESC,id", [4, 1, 1]),
            ("SELECT id,sum(r) OVER w,avg(r) OVER w FROM prices WHERE k<? "
             "WINDOW w AS (ORDER BY id ROWS BETWEEN ? FOLLOWING AND ? FOLLOWING) ORDER BY id", [4, 1, 2]),
            ("SELECT id,avg(amount) OVER w,total(amount) OVER w FROM prices WHERE k<? "
             "WINDOW w AS (ORDER BY id ROWS BETWEEN ? PRECEDING AND ? PRECEDING)", [4, 1, 2]),
            ("SELECT k,sum(count(*)) OVER w,avg(count(*)) OVER w FROM prices GROUP BY k HAVING count(*)>=? "
             "WINDOW w AS (ORDER BY k ROWS ? PRECEDING) ORDER BY k", [1, 1]),
            ("SELECT id FROM sample WHERE id>=? ORDER BY sum(n) OVER (ORDER BY id ROWS ? PRECEDING),id "
             "LIMIT ? OFFSET ?", [1, 3, 5, 1]),
            ("SELECT sum(n) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample WHERE n>?", [3, 80]),
            ("SELECT id,total(n) OVER (ORDER BY id ROWS BETWEEN ? FOLLOWING AND UNBOUNDED FOLLOWING) "
             "FROM sample ORDER BY id", [2**63-1]),
            ("WITH q(i,v) AS (SELECT id,amount FROM prices WHERE k<? ORDER BY id LIMIT ?) "
             "SELECT i,avg(v) OVER (ORDER BY i ROWS ? PRECEDING) FROM q ORDER BY i", [4, 5, 2]),
        ])
        cases.extend([
            ("SELECT max(n) OVER w FROM sample WHERE id=? WINDOW w AS (ORDER BY n ROWS CURRENT ROW)", [0]),
            ("SELECT min(n) OVER w,max(n) OVER v FROM sample WHERE id=? WINDOW w AS (ORDER BY id),"
             "v AS (ORDER BY n ROWS CURRENT ROW)", [0]),
            ("SELECT id,min(raw) OVER w AS lo,max(raw) OVER w AS hi FROM sample "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY lo,hi,id", [3]),
            ("SELECT id,min(b) OVER w,max(b) OVER w FROM sample WHERE id<? "
             "WINDOW w AS (ORDER BY id ROWS BETWEEN ? FOLLOWING AND ? FOLLOWING) ORDER BY id", [10, 1, 3]),
            ("SELECT id,min(s) OVER w,max(s) OVER w FROM sample WHERE n<? "
             "WINDOW w AS (ORDER BY id ROWS BETWEEN ? PRECEDING AND ? PRECEDING) ORDER BY id", [16, 1, 2]),
            ("SELECT id,max(r) OVER w,min(r) OVER w FROM prices WHERE k<? "
             "WINDOW w AS (PARTITION BY k ORDER BY id ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY id",
             [4, 1, 1]),
            ("SELECT id FROM sample WHERE n>=? ORDER BY min(raw) OVER (ORDER BY id ROWS ? PRECEDING),id "
             "LIMIT ? OFFSET ?", [2, 3, 6, 1]),
            ("SELECT k,min(count(*)) OVER w,max(count(*)) OVER w FROM prices GROUP BY k HAVING count(*)>=? "
             "WINDOW w AS (ORDER BY k ROWS ? PRECEDING) ORDER BY k", [1, 1]),
            ("WITH q(a,b) AS (SELECT id,raw FROM sample WHERE id>=? ORDER BY id LIMIT ?) "
             "SELECT a,max(b) OVER (ORDER BY a ROWS BETWEEN CURRENT ROW AND ? FOLLOWING) FROM q ORDER BY a",
             [1, 15, 3]),
            ("SELECT i,min(v) OVER w,max(v) OVER w FROM totals WHERE i>=? "
             "WINDOW w AS (ORDER BY i ROWS BETWEEN ? PRECEDING AND ? FOLLOWING) ORDER BY i", [1, 1, 2]),
            ("SELECT DISTINCT max(s) OVER w AS last FROM sample WHERE n>=? "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY last", [0, 2]),
        ])
        cases.extend([
            ("SELECT a.k,count(*) FILTER (WHERE b.label IS NULL) AS missing,"
             "count(a.amount) FILTER (WHERE b.label LIKE '?(' OR b.label GLOB ?) AS hits "
             "FROM prices a LEFT JOIN names b ON a.id=b.id AND b.id>=? WHERE a.id>? "
             "GROUP BY a.k HAVING missing>=? ORDER BY a.k LIMIT ?", ["A*", 3, 1, 0, 4]),
            ("SELECT min(raw) FILTER (WHERE n>=?),max(s) FILTER (WHERE b=?) FROM sample", [2, b""]),
            ("SELECT count(*) FILTER (WHERE n BETWEEN ? AND ?) FROM sample WHERE id>?", [2, 7, 3]),
            ("SELECT count(*) FILTER (WHERE b=?) AS blobs,count(raw) FILTER (WHERE n<>?) AS present "
             "FROM sample WHERE id>?", [b"", 4, 0]),
            ("SELECT k,sum(amount) FILTER (WHERE r>=? AND k<?) AS paid,count(*) FILTER (WHERE r<?) AS cheap "
             "FROM prices WHERE id>? GROUP BY k HAVING cheap>? ORDER BY paid,k LIMIT ?", [2, 4, 4, 1, 0, 7]),
            ("SELECT avg(DISTINCT n) FILTER (WHERE id>?),total(DISTINCT n) FILTER (WHERE n<>?) "
             "FROM sample WHERE id>=?", [2, None, 0]),
            ("SELECT count(*) FILTER (WHERE label LIKE '?(' OR label GLOB ?) AS n FROM names WHERE id>?", ["a*", 0]),
            ("SELECT count(DISTINCT n) FILTER (WHERE x>=?) FROM "
             "(SELECT n,id AS x FROM sample WHERE id>? ORDER BY id LIMIT ?) AS t", [4, 1, 8]),
            ("SELECT id,count(*) FILTER (WHERE n BETWEEN ? AND ?) OVER w,"
             "count(raw) FILTER (WHERE n<>?) OVER w FROM sample WHERE id>? "
             "WINDOW w AS (ORDER BY id ROWS ? PRECEDING) ORDER BY id LIMIT ?", [2, 7, 4, 0, 3, 9]),
            ("SELECT id,min(raw) FILTER (WHERE b=?) OVER (ORDER BY id),"
             "max(s) FILTER (WHERE n IN (?,NULL)) OVER () FROM sample ORDER BY id", [b"", 8]),
            ("SELECT id,sum(n) FILTER (WHERE n<>?) OVER (ORDER BY id ROWS ? PRECEDING) "
             "FROM sample WHERE id>=? ORDER BY id DESC LIMIT ? OFFSET ?", [5, 3, 4, 8, 1]),
            ("SELECT id,avg(r) FILTER (WHERE k<?) OVER w,total(amount) FILTER (WHERE id<>?) OVER w "
             "FROM prices WINDOW w AS (PARTITION BY k ORDER BY id ROWS ? PRECEDING) ORDER BY id", [4, 7, 2]),
            ("SELECT id,count(*) FILTER (WHERE label LIKE '?(' OR label LIKE ?) OVER () "
             "FROM names WHERE id>=? ORDER BY id", [None, 0]),
            ("SELECT id FROM names WHERE id>=? ORDER BY count(*) FILTER (WHERE label GLOB ?) "
             "OVER (ORDER BY id ROWS ? PRECEDING) DESC,id LIMIT ?", [1, "S*", 2, 4]),
            ("SELECT k,sum(count(*)) FILTER (WHERE k<>?) OVER w FROM prices WHERE id>=? "
             "GROUP BY k HAVING count(*)>=? WINDOW w AS (ORDER BY k ROWS ? PRECEDING) ORDER BY k", [2, 1, 1, 1]),
            ("SELECT x,count(*) FILTER (WHERE x>?) OVER (ORDER BY x ROWS ? PRECEDING) FROM "
             "(SELECT id AS x FROM sample WHERE id>=? ORDER BY id LIMIT ?) WHERE x<? ORDER BY x", [4, 2, 3, 7, 9]),
            ("WITH q(i,k) AS (SELECT id,n FROM sample WHERE id>=?) "
             "SELECT i,sum(k) FILTER (WHERE k>=? AND i<>?) OVER (ORDER BY i) FROM q ORDER BY i", [1, 3, 4]),
            ("SELECT id,count(*) FILTER (WHERE json_extract(doc,?) IS NOT NULL) OVER () "
             "FROM documents WHERE id>? ORDER BY id", ["$.a", 0]),
        ])
        cases.extend([
            ("SELECT id,raw FROM sample INDEXED BY bytes WHERE raw=? AND n<>? ORDER BY id DESC", ["a\0b", 3]),
            ("SELECT count(*) FROM sample INDEXED BY blobs WHERE n>=? AND b=?", [3, b"a\0b"]),
            ("SELECT id FROM sample INDEXED BY blobs WHERE b=? AND s IS NOT NULL", [b""]),
            ("SELECT id,n FROM sample WHERE s=? AND n>? ORDER BY id LIMIT ? OFFSET ?", ["a\0b", 2, 1, 1]),
            ("SELECT count(*) FROM sample WHERE b=X'00ff' AND n>=?", [0]),
            ("SELECT id,raw FROM sample INDEXED BY bytes WHERE raw=? AND n IS NOT NULL ORDER BY id",
             [b"\0\xff"*3000]),
        ])
        for op in ("IS", "IS NOT", "IS DISTINCT FROM", "IS NOT DISTINCT FROM"):
            for val in (None, "", b"", "a\0b", b"\0\xff", "7", 7, 0):
                cases.append((f"SELECT id,raw FROM sample WHERE raw {op} ? ORDER BY id", [val]))
        cases.extend([
            ("SELECT id FROM sample INDEXED BY bytes WHERE raw IS ? ORDER BY id", ["a\0b"]),
            ("SELECT id FROM sample WHERE insensitive IS ? ORDER BY id", ["A\0c"]),
            ("SELECT id FROM sample WHERE trimmed IS NOT DISTINCT FROM ? ORDER BY id", ["7 "]),
            ("SELECT id FROM sample WHERE NOT (raw IS ?) OR n IS DISTINCT FROM ? ORDER BY id", [7, None]),
            ("SELECT count(*) FILTER (WHERE raw IS ?),count(*) FILTER (WHERE raw IS NOT ?) FROM sample",
             [None, None]),
            ("SELECT p.id,s.n FROM pairs p LEFT JOIN sample s ON s.id=p.x WHERE s.n IS ? ORDER BY p.id", [None]),
            ("SELECT p.id,s.n FROM pairs p LEFT JOIN sample s ON s.id=p.x AND s.n IS NOT ? ORDER BY p.id", [1]),
            ("SELECT id FROM pairs WHERE x IS TRUE AND y IS NOT FALSE AND id>? ORDER BY id", [0]),
        ])
        cases.extend([
            ("SELECT id FROM names ORDER BY label IS ?", [None]),
            ("SELECT n IS ? FROM sample", [None]),
            ("SELECT id IS NOT ? FROM sample", [0]),
            ("SELECT id,raw IS ?,raw IS NOT ?,raw IS TRUE,raw IS FALSE FROM sample ORDER BY id",
             ["a\0b", b"a\0b"]),
            ("SELECT raw IS ? AS x,raw IS ? AS y,count(*) FROM sample GROUP BY x,y ORDER BY x,y", [7, "7"]),
            ("SELECT id,raw IS ? AS a,raw IS ? AS b FROM sample ORDER BY b,a,id", ["7", b"7"]),
            ("SELECT id,insensitive IS ? AS a,trimmed IS DISTINCT FROM ? AS b FROM sample "
             "ORDER BY a,b,id LIMIT ? OFFSET ?", ["A\0c", "7 ", 9, 1]),
            ("SELECT id,raw IS NOT DISTINCT FROM ? FROM sample INDEXED BY bytes WHERE raw IS ? "
             "ORDER BY id", ["a\0b", "a\0b"]),
            ("SELECT id,raw IS ? FROM sample WHERE raw IS ? AND id>? ORDER BY id", [b"", b"", 0]),
            ("SELECT value IS ? AS flag,k FROM keyed ORDER BY flag DESC,k LIMIT ?", ["雪🪐", 4]),
            ("SELECT DISTINCT n IS ?,raw IS ? FROM sample ORDER BY 1,2", [7, None]),
            ("SELECT p.id,s.raw IS ? AS a,s.id IS DISTINCT FROM ? AS b FROM pairs p LEFT JOIN sample s "
             "ON p.x=s.id AND s.n IS NOT ? ORDER BY a,b,p.id", [None, 0, 1]),
        ])
        cases.extend([
            ("SELECT id,x,y FROM pairs WHERE x IS NOT y AND id>=? ORDER BY id", [1]),
            ("SELECT id,r FROM pairs WHERE NOT (r IS DISTINCT FROM y) OR y IS ? ORDER BY id", [None]),
            ("SELECT a.id,b.id FROM pairs a JOIN pairs b ON a.x IS NOT DISTINCT FROM b.y "
             "WHERE b.id>? ORDER BY a.id,b.id", [0]),
            ("SELECT a.id,b.id FROM pairs a LEFT JOIN pairs b ON a.id=b.y "
             "WHERE a.x IS b.r OR b.id IS ? ORDER BY a.id,b.id", [3]),
            ("SELECT count(*) FILTER(WHERE a.raw IS b.b),count(*) FILTER(WHERE a.raw=b.b) "
             "FROM sample a LEFT JOIN sample b ON a.id=b.id WHERE a.id>?", [0]),
            ("SELECT a.id,b.id,a.raw,b.raw FROM sample a JOIN sample b ON b.raw IS a.raw AND a.id<b.id "
             "ORDER BY a.id,b.id LIMIT ?", [20]),
        ])
        cases.extend([
            ("SELECT id,x=y,x IS y,r IS DISTINCT FROM x FROM pairs ORDER BY id LIMIT ?", [7]),
            ("SELECT id,y IS id,rowid=y FROM pairs INDEXED BY pair_key WHERE y IS ? ORDER BY id", [2]),
            ("SELECT x IS r AS same,r>=y AS bigger,count(*) FROM pairs WHERE id>? GROUP BY 1,2 ORDER BY 1,2", [0]),
            ("SELECT id,x IS y AS a,x IS r AS b FROM pairs ORDER BY a,b,id LIMIT ?", [5]),
            ("SELECT a.id,b.id,a.y=b.r,a.y IS b.r FROM pairs a FULL JOIN pairs b "
             "ON a.id=b.x ORDER BY a.id,b.id LIMIT ?", [12]),
            ("SELECT a.id,a.raw IS b.b AS f,a.raw!=b.b AS g FROM sample a LEFT JOIN sample b ON a.id=b.n "
             "ORDER BY f,g,a.id,b.id LIMIT ?", [15]),
            ("SELECT raw<b AS less,raw IS b AS same,count(*) FROM sample WHERE id>=? GROUP BY 1,2 ORDER BY 1,2", [1]),
        ])
        results = []
        for sql, params in cases:
            cursor = db.execute(sql, params)
            results.append((sql, params, [col[0] for col in cursor.description], cursor.fetchall()))
    return results


# The storage class is only known while scanning. These statements
# expose column names first and fail before delivering a single result row.
DATA_ERRORS = [
    ("WITH q AS (SELECT id,stamp FROM day_values WHERE id=7) SELECT id FROM q WHERE time(stamp,?) IS NULL", ["auto"], "id"),
    ("SELECT id FROM day_values WHERE id=8 AND date(stamp,?) IS NULL", ["auto"], "id"),
    ("SELECT datetime(stamp,?) AS instant FROM day_values WHERE id=9", ["auto"], "instant"),
    ("SELECT strftime(?,raw,?) AS day FROM sample WHERE id=2", ["%Y", "auto"], "day"),
    ("WITH q AS (SELECT id,stamp FROM clocks) SELECT id FROM q WHERE time(stamp,?) IS NULL", ["unixepoch"], "id"),
    ("SELECT id FROM dates WHERE date(stamp,?) IS NULL", ["unixepoch"], "id"),
    ("SELECT date(stamp,?,?) AS shifted FROM dates WHERE id=1", ["unixepoch", "+1 day"], "shifted"),
    ("SELECT unixepoch(stamp,?,?) AS shifted FROM dates WHERE id=1", ["unixepoch", "+1 day"], "shifted"),
    ("SELECT unixepoch(stamp,?) AS seconds FROM dates WHERE id=1", ["unixepoch"], "seconds"),
    ("SELECT date(raw,?) AS day FROM sample WHERE id=2", ["julianday"], "day"),
    ("SELECT strftime(?,raw,?) AS day FROM sample WHERE id=2", ["%Y", "julianday"], "day"),
    ("SELECT julianday(raw) AS jd FROM sample WHERE id=2", [], "jd"),
    ("SELECT julianday(stamp,?) AS jd FROM clocks WHERE id=7", ["unixepoch"], "jd"),
    ("SELECT unixepoch(raw,?) AS precise FROM sample WHERE id=2", ["subsec"], "precise"),
    ("SELECT strftime(?,raw,?) AS precise FROM sample WHERE id=2", ["%s", "subsecond"], "precise"),
    ("SELECT unixepoch(raw) AS seconds FROM sample WHERE id=?", [2], "seconds"),
    ("SELECT strftime(?,raw,?) AS month FROM sample WHERE id=2", ["%Y-%m", "+1 day"], "month"),
    ("SELECT date(raw,?) AS period FROM sample WHERE id=2", ["start of month"], "period"),
    ("SELECT date(raw,?) AS friday FROM sample WHERE id=2", ["weekday 5"], "friday"),
    ("SELECT date(raw,?) AS day FROM sample WHERE id=2", ["+1 hour"], "day"),
    ("SELECT strftime(?,raw,?) AS shifted FROM sample WHERE id=2", ["%H", "+1 minute"], "shifted"),
    ("SELECT datetime(raw,?) AS issued FROM sample WHERE id=2", ["subsec"], "issued"),
    ("SELECT time(raw,?,?) AS prior FROM sample WHERE id=2", ["-1 second", "subsecond"], "prior"),
    ("SELECT strftime(?,raw) AS fraction FROM sample WHERE id=2", ["%f"], "fraction"),
    ("SELECT strftime(?,raw) AS seconds FROM sample WHERE id=2", ["%s"], "seconds"),
    ("SELECT strftime(?,stamp,?) AS day FROM clocks WHERE id=7", ["%d", "unixepoch"], "day"),
    ("SELECT strftime(?,stamp,?) AS clock FROM clocks WHERE id=7", ["%H", "unixepoch"], "clock"),
    ("SELECT id FROM dates WHERE strftime(?,stamp,?) IS NULL", ["%M", "unixepoch"], "id"),
    ("SELECT date(stamp,?) AS day FROM clocks WHERE id=7", ["unixepoch"], "day"),
    ("SELECT datetime(stamp,?) AS issued FROM clocks WHERE id=7", ["unixepoch"], "issued"),
    ("WITH q AS (SELECT state FROM mixed_states WHERE state=?) "
     "SELECT state FROM q WHERE state LIKE concat('%',state,'%')", [b"CA"], "state"),
    ("WITH q(n) AS (VALUES(?)) SELECT n FROM q WHERE n*2>0", ["3"], "n"),
    ("WITH q(n) AS (VALUES(?)) SELECT n FROM q ORDER BY n/2", ["3"], "n"),
    ("WITH q(n) AS (VALUES(?)) SELECT n*2 AS product FROM q", ["3"], "product"),
    ("WITH p(n) AS (VALUES(?) UNION SELECT child FROM broken_edge e JOIN p ON e.parent=p.n) "
     "SELECT f.name FROM p JOIN folders f ON p.n=f.id LIMIT 1", [1], "name"),
    ("WITH p(n,d) AS (VALUES(?,0) UNION SELECT child,d+1 FROM edge JOIN p "
     "ON edge.parent=p.n) SELECT n FROM p LIMIT 1", [1], "n"),
    ("WITH p(n) AS (VALUES(?) UNION ALL SELECT child FROM edge JOIN p ON edge.parent=p.n) "
     "SELECT n FROM p LIMIT 1", [1], "n"),
    ("WITH q(n) AS (VALUES(?) UNION SELECT f.parent FROM folders f JOIN q ON f.id=q.n) "
     "SELECT n FROM q LIMIT 1", [0], "n"),
    ("WITH p(n) AS (VALUES(?) UNION SELECT child FROM broken_edge e JOIN p ON e.parent=p.n) "
     "SELECT n FROM p LIMIT 1", [1], "n"),
    ("SELECT count(*) AS n FROM (SELECT state FROM mixed_states) q WHERE state BETWEEN state AND ?", ["Z"], "n"),
    ("SELECT sum(state BETWEEN ? AND ?) AS n FROM mixed_states", ["", "Z"], "n"),
    ("SELECT DISTINCT state>? AS later FROM mixed_states ORDER BY 1", ["CA"], "later"),
    ("SELECT count(*) AS n FROM mixed_states WHERE state>=?", ["CA"], "n"),
    ("SELECT state FROM mixed_states GROUP BY state HAVING state BETWEEN ? AND ? ORDER BY state",
     ["", "Z"], "state"),
    ("SELECT state FROM mixed_states GROUP BY state HAVING state=? ORDER BY state LIMIT 1", ["CA"], "state"),
    ("SELECT count(*) AS n FROM mixed_states GROUP BY state HAVING state IS NULL ORDER BY state", [], "n"),
    ("SELECT k FROM mixed_groups GROUP BY k HAVING k>? ORDER BY k LIMIT 1", [0], "k"),
    ("SELECT count(*) AS n FROM mixed_groups GROUP BY k HAVING n<k ORDER BY k", [], "n"),
    ("SELECT count(*) AS n FROM readings WHERE id BETWEEN ? AND ? HAVING n OR NOT sum(v)", [9, 10], "n"),
    ("SELECT count(*) AS n FROM readings WHERE id BETWEEN ? AND ? "
     "HAVING NOT (n=0 AND (sum(v)>? OR n=?))", [9, 10, 0, 2], "n"),
    ("SELECT count(*) AS n FROM readings WHERE id BETWEEN ? AND ? HAVING n>0 OR sum(v)>?", [9, 10, 0], "n"),
    ("SELECT count(*) AS n FROM readings WHERE id BETWEEN ? AND ? HAVING n>sum(v)", [9, 10], "n"),
    ("SELECT sum(s LIKE ?) AS hits FROM sample INDEXED BY words HAVING count(DISTINCT s)>=0", ["a%"], "hits"),
    ("SELECT sum(s LIKE ?) AS hits FROM sample", ["a%"], "hits"),
    ("SELECT k+amount AS total FROM prices WHERE id=?", [7], "total"),
    ("SELECT amount-k AS total FROM prices WHERE id=?", [7], "total"),
    ("SELECT ? AS n UNION ALL SELECT amount*k FROM prices WHERE id=7 ORDER BY n", [1], "n"),
    ("SELECT upper(label) AS k FROM names UNION ALL SELECT upper(s) FROM sample y WHERE id=? "
     "ORDER BY upper(y.s)", [2], "k"),
    ("SELECT quote(r) AS q FROM prices WHERE id=?", [1], "q"),
    ("SELECT hex(lead(r,?) OVER (ORDER BY id)) AS h FROM prices", [1], "h"),
    ("SELECT length(lag(r,?) OVER (ORDER BY id)) AS bad FROM prices", [1], "bad"),
    ("SELECT time(lead(stamp,1,?) OVER (ORDER BY id)) AS bad FROM clocks", ["now"], "bad"),
    ("SELECT lag(id,?) OVER w + lead(id,1,?) OVER w AS total FROM names WINDOW w AS (ORDER BY id)",
     [1, b"x"], "total"),
    ("SELECT lag(amount*?,0) OVER (ORDER BY id) AS bad FROM prices", [2], "bad"),
    ("SELECT lead(id,k/2.0,?) OVER (ORDER BY id) AS bad FROM prices", [0], "bad"),
    ("SELECT lead(id,?,amount+?) OVER (ORDER BY id) AS bad FROM prices", [1, 1], "bad"),
    ("SELECT lag(label,?) OVER (ORDER BY id)+? AS bad FROM names", [1, 2], "bad"),
    ("SELECT amount+count(*) OVER () AS bad FROM prices WHERE id>=?", [5], "bad"),
    ("SELECT sum(s LIKE ?) OVER () AS bad FROM sample", ["%"], "bad"),
    ("SELECT count(*)-count(*) FILTER (WHERE s LIKE ?) AS bad FROM sample", ["%雪%"], "bad"),
    ("SELECT count(*)-sum(v) FILTER (WHERE i BETWEEN ? AND ?) AS bad FROM totals", [2, 3], "bad"),
    ("SELECT count(*)+sum(v) FILTER (WHERE i BETWEEN ? AND ?) AS bad FROM (SELECT i,v FROM totals)",
     [2, 3], "bad"),
    ("SELECT mod(?,max(label)) AS bad FROM names", [2], "bad"),
    ("SELECT mod(count(*),sum(v) FILTER (WHERE i BETWEEN ? AND ?)) AS bad FROM totals", [2, 3], "bad"),
    ("SELECT count(*) AS hits FROM prices WHERE mod(r,amount)<?", [1], "hits"),
    ("SELECT count(*) FILTER (WHERE mod(amount,?)) AS bad FROM prices", [2], "bad"),
    ("SELECT count(*)=max(label) AS ok FROM (SELECT label FROM names)", [], "ok"),
    ("SELECT json_remove(raw,?) AS removed FROM sample WHERE id=?", ["$", 2], "removed"),
    ("SELECT json_remove(label,?) AS removed FROM names WHERE id=?", [None, 2], "removed"),
    ("WITH q AS (SELECT id,raw FROM sample WHERE id=?) SELECT id FROM q WHERE time(raw) IS NULL", [2], "id"),
    ("SELECT date(stamp,?,?) AS due FROM dates WHERE id=3", ["-1849548 days", "weekday 6"], "due"),
    ("SELECT date(stamp,?,?) AS prior FROM dates WHERE id=3", ["start of month", "-25000 months"], "prior"),
    ("SELECT date(stamp,?,?) AS prior FROM dates WHERE id=3", ["start of year", "-2123 years"], "prior"),
    ("SELECT strftime('%Y',raw) AS year FROM sample WHERE id=?", [2], "year"),
    ("SELECT date(raw) AS day FROM sample WHERE id=?", [2], "day"),
    ("SELECT datetime(raw) AS issued FROM sample WHERE id=?", [2], "issued"),
    ("SELECT time(raw) AS clock FROM sample WHERE id=?", [2], "clock"),
    ("SELECT k || ? || min(r) AS amount FROM prices WHERE k=1 GROUP BY k", [" "], "amount"),
    ("SELECT id || ? || min(v) AS raw FROM readings WHERE id=8 GROUP BY id", [" "], "raw"),
    ("SELECT json_array_length(json_group_array(raw)) AS bad FROM sample WHERE id=?", [2], "bad"),
    ("SELECT json_extract(json_group_array(json(label)),?) AS bad FROM names WHERE id=?", ["$[0]", 3], "bad"),
    ("SELECT sum(v) OVER (ORDER BY id ROWS ? PRECEDING) AS bad FROM readings WHERE k=3", [1], "bad"),
    ("SELECT avg(v) OVER (ORDER BY id ROWS ? PRECEDING) AS bad FROM readings WHERE k=4", [1], "bad"),
    ("SELECT total(v) OVER () AS ambiguous FROM readings WHERE id=?", [12], "ambiguous"),
    ("SELECT sum(v) AS overflowed FROM readings WHERE k=?", [3], "overflowed"),
    ("SELECT avg(v) AS huge FROM readings WHERE id=?", [11], "huge"),
    ("SELECT sum(v) AS ambiguous FROM readings WHERE id=?", [12], "ambiguous"),
    ("SELECT total(v) AS precise FROM readings WHERE id=?", [13], "precise"),
    ("SELECT sum(v) FILTER (WHERE id>?) AS parsed FROM readings", [10], "parsed"),
    ("SELECT upper(substr(s,1,?)) AS title FROM sample WHERE id=?", [2, 2], "title"),
    ("SELECT json_group_array(json_object('id',id,'v',label->?)) AS list FROM names WHERE id>?", ["$", 1], "list"),
    ("SELECT json_group_array(json_object('id',id,'v',raw)) AS bad FROM sample WHERE id=?", [5], "bad"),
    ("SELECT json_group_array(json_extract(label,?)) AS elements FROM names WHERE id>?", ["$", 1], "elements"),
    ("SELECT json_group_array(DISTINCT raw -> ?) AS payload FROM sample WHERE id=?", ["$", 2], "payload"),
    ("SELECT json_group_object(id,raw ->> ?) AS items FROM sample WHERE id=?", ["$", 5], "items"),
    ("SELECT count(*) AS hits FROM sample a JOIN names b ON substr(a.s,1,?)=substr(b.label,1,?)", [1, 1], "hits"),
    ("SELECT CASE WHEN count(*)<? THEN sum(v) ELSE ? END AS total FROM totals WHERE i>=?", [0, "none", 2], "total"),
    ("SELECT json_group_array(raw) FILTER (WHERE id=?) AS elements FROM sample", [5], "elements"),
    ("SELECT json_group_object(label,id) FILTER (WHERE id=?) AS keyed FROM names", [0], "keyed"),
    ("SELECT count(*) FILTER (WHERE glob(?,raw)) OVER () AS n FROM sample", ["*"], "n"),
    ("SELECT sum(v) OVER (ORDER BY i ROWS ? PRECEDING) AS s FROM totals", [2], "s"),
    ("SELECT sum(v) OVER (ORDER BY i ROWS ? PRECEDING) AS s FROM totals WHERE i>=2", [1], "s"),
    ("SELECT total(r) OVER (ORDER BY id ROWS ? PRECEDING) AS t FROM prices", [1], "t"),
    ("SELECT nth_value(raw,?) OVER () AS pick FROM sample", [0], "pick"),
    ("SELECT nth_value(raw,?) OVER () AS pick FROM sample", [None], "pick"),
    ("SELECT nth_value(raw,?) OVER () AS pick FROM sample", [b"2"], "pick"),
    ("SELECT nth_value(raw,?) OVER () AS pick FROM sample", ["2oops"], "pick"),
    ("SELECT nth_value(raw,n) OVER (ORDER BY id) AS pick FROM sample WHERE n>=?", [0], "pick"),
    ("SELECT lag(id,raw) OVER (ORDER BY id) AS prev FROM sample WHERE id=?", [2], "prev"),
    ("SELECT lead(id,amount) OVER (ORDER BY id) AS later FROM prices WHERE id=?", [1], "later"),
    ("SELECT json_extract(raw,?) FROM sample WHERE id=?", ["$", 2], "json_extract(raw,?)"),
    ("SELECT json_extract(label,?) FROM names WHERE id=?", ["$", 8], "json_extract(label,?)"),
    ("SELECT glob(?,raw) FROM sample WHERE id=?", ["*", 2], "glob(?,raw)"),
    ("SELECT avg(r) FROM prices WHERE k=?", [4], "avg(r)"),
    ("SELECT json_group_array(raw) FROM sample WHERE id=?", [5], "json_group_array(raw)"),
    ("SELECT json_group_object(label,id) FROM names WHERE id=?", [0], "json_group_object(label,id)"),
    ("SELECT -min(label) FROM names WHERE id>=?", [2], "-min(label)"),
    ("SELECT round(label) FROM names WHERE id>=?", [2], "round(label)"),
    ("SELECT count(*) + -max(raw) FROM sample WHERE id>=?", [0], "count(*) + -max(raw)"),
]


REJECTED = [
    ("WITH q AS (SELECT id,stamp FROM clocks) SELECT id FROM q WHERE time(stamp,?) IS NULL", ["automatic"]),
    ("WITH q AS (SELECT id,stamp FROM clocks) SELECT id FROM q WHERE time(stamp)>?", [42]),
    ("WITH q AS (SELECT id FROM pairs) SELECT id FROM q WHERE typeof(rowid)=?", ["integer"]),
    ("SELECT id FROM sample WHERE typeof(raw,id)=?", ["blob"]),
    ("WITH q AS (SELECT id,r FROM pairs) SELECT id FROM q WHERE length(r)>?", [0]),
    ("WITH q AS (SELECT raw FROM sample) SELECT raw FROM q WHERE octet_length(bad.raw)=?", [1]),
    ("WITH q AS (SELECT city FROM regions) SELECT city FROM q WHERE like(?,city,'!!')", ["%"]),
    ("WITH q AS (SELECT city FROM regions) SELECT city FROM q WHERE glob(?,city)=0", [b"*"]),
    ("WITH q AS (SELECT state,city FROM regions) SELECT city FROM q WHERE city LIKE concat(state,city,?)", ["%"]),
    ("WITH q AS (SELECT state,city FROM regions) SELECT city FROM q WHERE city GLOB concat(?,state)", [b"*"]),
    ("WITH q AS (SELECT id,name FROM folders) SELECT id FROM q WHERE name LIKE id LIMIT ?", [5]),
    ("WITH q AS (SELECT name FROM folders) SELECT name FROM q WHERE name GLOB bad.name LIMIT ?", [1]),
    ("WITH q AS (SELECT id,name FROM folders) SELECT id FROM q WHERE id IN (name,?)", [5]),
    ("WITH q AS (SELECT x,y FROM pairs) SELECT x FROM q WHERE x NOT IN (?,bad.y)", [1]),
    ("WITH q AS (SELECT city,state FROM regions) SELECT city FROM q WHERE city BETWEEN state AND ?", [1]),
    ("WITH q AS (SELECT city,state FROM regions) SELECT city FROM q WHERE city BETWEEN ? AND state", [b"a"]),
    ("WITH q AS (SELECT id,name FROM folders) SELECT id FROM q WHERE id BETWEEN name AND ?", [5]),
    ("WITH q AS (SELECT x,y FROM pairs) SELECT x FROM q WHERE x BETWEEN ? AND bad.y", [1]),
    ("WITH q AS (SELECT id,name FROM folders) SELECT id FROM q WHERE id=name LIMIT ?", [1]),
    ("WITH q AS (SELECT x,y FROM pairs) SELECT x FROM q WHERE x=bad.y LIMIT ?", [1]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q WHERE NOT (x>? OR missing IS NULL)", [0]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q WHERE x>? AND NOT", [1]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q WHERE (x>? OR missing IS NULL)", [0]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q WHERE (x>? OR x<?", [1, 3]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q WHERE x>? OR missing IS NULL", [0]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q WHERE x BETWEEN ? AND ? AND", [1, 3]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q WHERE x*?>0", ["2"]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q WHERE ?-x+?>0", [1, 3]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q ORDER BY x*?", ["2"]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x FROM q ORDER BY ?-x+?", [1, 3]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x*? FROM q", ["2"]),
    ("WITH q AS (SELECT x FROM pairs) SELECT ?-x FROM q", [b"1"]),
    ("WITH q AS (SELECT x FROM pairs) SELECT x*?+? FROM q", [3, 1]),
    ("WITH q AS (SELECT id FROM sample WHERE id>?), p AS (SELECT id FROM q), "
     "r AS (SELECT id FROM q) SELECT id FROM r", [0]),
    ("WITH q AS (SELECT id FROM sample), p AS (SELECT id FROM q), "
     "r AS (SELECT id FROM p WHERE id>?) SELECT id FROM r", []),
    ("WITH q AS NOT (SELECT id FROM sample WHERE id=?) SELECT * FROM q JOIN sample USING(id)", [1]),
    ("WITH q AS MATERIALIZED MATERIALIZED (SELECT id FROM sample) SELECT * FROM q JOIN sample USING(id)", []),
    ("WITH q AS NOT MATERIALIZED MATERIALIZED (SELECT id FROM sample WHERE id=?) SELECT * FROM q", [1]),
    ("SELECT state BETWEEN ? AND ? FROM regions LIMIT 0", ["A", b"Z"]),
    ("SELECT state BETWEEN ? AND ? FROM regions LIMIT 0", [0, "Z"]),
    ("SELECT state NOT BETWEEN ? AND 1 FROM regions LIMIT 0", [""]),
    ("SELECT state>=? FROM regions LIMIT 0", [b"CA"]),
    ("SELECT min(id) FROM regions GROUP BY state BETWEEN ? AND ? LIMIT 0", ["A", 1]),
    ("SELECT sum(state>?) FROM regions LIMIT 0", [7]),
    ("SELECT id FROM regions ORDER BY state<? LIMIT 0", [0]),
    ("SELECT insensitive BETWEEN ? AND ? FROM sample LIMIT 0", ["A", "z"]),
    ("SELECT raw BETWEEN ? AND ? FROM sample LIMIT 0", ["A", "z"]),
    ("SELECT state FROM regions GROUP BY state HAVING state>=? LIMIT 0", [b"CA"]),
    ("SELECT state FROM regions GROUP BY state HAVING state BETWEEN ? AND ? LIMIT 0", ["A", 1]),
    ("SELECT state FROM regions WHERE state NOT BETWEEN ? AND ? LIMIT 0", [b"A", "Z"]),
    ("SELECT state FROM regions WHERE state BETWEEN ? AND x'41' LIMIT 0", [""]),
    ("SELECT state FROM regions WHERE state>=? LIMIT 0", [0]),
    ("SELECT insensitive FROM sample WHERE insensitive<? LIMIT 0", ["A"]),
    ("SELECT state FROM regions GROUP BY state HAVING state=? LIMIT 0", [b"CA"]),
    ("SELECT state FROM regions GROUP BY state HAVING state IN (?,NULL,?) LIMIT 0", ["CA", b"SP"]),
    ("SELECT state FROM regions GROUP BY state HAVING state IS ? LIMIT 0", [b""]),
    ("SELECT state FROM regions GROUP BY state HAVING state<>? LIMIT 0", [0]),
    ("SELECT state FROM regions GROUP BY state HAVING state LIKE ? LIMIT 0", [b"%"]),
    ("SELECT state FROM regions GROUP BY state HAVING state+1>? LIMIT 0", [1]),
    ("SELECT state FROM regions GROUP BY state HAVING city=? LIMIT 0", ["Dublin"]),
    ("SELECT state FROM regions GROUP BY state HAVING count(*)=state LIMIT 0", []),
    ("SELECT insensitive FROM sample GROUP BY insensitive HAVING insensitive=? LIMIT 0", ["A"]),
    ("SELECT count(*) AS true FROM pairs HAVING count(*) IS TRUE LIMIT 0", []),
    ("SELECT count(*) AS FALSE FROM pairs HAVING count(*) = FALSE LIMIT 0", []),
    ("SELECT y FROM pairs GROUP BY y HAVING NOT x LIMIT 0", []),
    ("SELECT y FROM pairs GROUP BY y HAVING y=? LIMIT 0", ["1"]),
    ("SELECT y FROM pairs GROUP BY y HAVING y>? LIMIT 0", [b"1"]),
    ("SELECT r FROM pairs GROUP BY r HAVING r>0 LIMIT 0", []),
    ("SELECT count(*) FROM pairs HAVING y=1 LIMIT 0", []),
    ("SELECT count(*) FROM pairs HAVING count(*) IS TRUE AND count(*)-? LIMIT 0", ["1"]),
    ("SELECT count(*) FROM pairs HAVING NOT count(*) IS ? LIMIT 0", ["true"]),
    ("SELECT y FROM pairs GROUP BY y HAVING count(*)>? OR x=? LIMIT 0", [0, 2]),
    ("SELECT count(*) FROM pairs HAVING count(*)>? OR count(*)>?", [0]),
    ("SELECT count(*) FROM pairs HAVING count(*)>? OR", [1]),
    ("SELECT count(*) AS n FROM pairs HAVING (n>? OR n<?) AND n=? LIMIT 0", [1, 2, "3"]),
    ("SELECT count(*) AS n FROM pairs HAVING (n>? OR n<?) AND n=? LIMIT 0", [1, 2]),
    ("SELECT count(*) AS n FROM pairs HAVING NOT (n>? OR n=?)", [1, 2, 3]),
    ("SELECT count(*) AS n FROM pairs HAVING n>0 OR NOT (n>?)", [b"1"]),
    ("SELECT count(*) AS n FROM pairs HAVING " + "NOT " * 17 + "(n>?)", [1]),
    ("SELECT count(*) AS n FROM pairs HAVING " + "(" * 17 + "n>?" + ")" * 17, [1]),
    ("SELECT count(*) AS n FROM pairs HAVING " + " OR ".join(["(n=? AND n=?)"] * 4) + " OR n=?", [1] * 9),
    ("SELECT count(*) AS n FROM pairs HAVING (n>0 OR ()) AND n=?", [7]),
    ("SELECT count(*) AS n FROM pairs HAVING " + " OR ".join(["n=?"] * 9), [0] * 9),
    ("SELECT y FROM pairs GROUP BY y HAVING count(*)>x LIMIT 0", []),
    ("SELECT y FROM pairs GROUP BY y HAVING count(*)>min(y) LIMIT 0", []),
    ("SELECT count(*) FROM pairs HAVING count(*)=unknown LIMIT 0", []),
    ("SELECT y,count(*) OVER () AS kept FROM pairs GROUP BY y HAVING count(*)>kept LIMIT 0", []),
    ("SELECT count(*) FROM pairs HAVING count(*)>count(y)+? LIMIT 0", ["1"]),
    ("SELECT count(*) AS n FROM pairs HAVING count(*) FILTER (WHERE n>?)>0", [1]),
    ("SELECT y FROM pairs GROUP BY y ORDER BY count(*) FILTER (WHERE missing>?)", [1]),
    ("SELECT y FROM pairs GROUP BY y HAVING sum(id) FILTER (WHERE id>?)>0 LIMIT 0", ["1"]),
    ("SELECT y FROM pairs GROUP BY y HAVING min(y) FILTER (WHERE id>?)>0", [1]),
    ("SELECT count(*) AS n FROM pairs HAVING n IN (NULL,?,1) LIMIT 0", ["1"]),
    ("SELECT count(*) FROM pairs HAVING count(*) NOT IN (?,2)", [b"2"]),
    ("SELECT count(*) FROM pairs HAVING count(*) IN (" + ",".join(["?"]*65) + ")", [1]*65),
    ("SELECT count(*) FROM pairs HAVING count(*) IN (SELECT y FROM pairs WHERE id>?)", [1]),
    ("SELECT count(*) FROM pairs HAVING max(id) IS ?", ["1"]),
    ("SELECT min(id) AS lo FROM pairs HAVING lo IS NOT ? LIMIT 0", [b"1"]),
    ("SELECT count(*) FROM pairs HAVING count(*) IS DISTINCT FROM ?", [b""]),
    ("SELECT count(*) AS n FROM pairs HAVING n IS NOT DISTINCT FROM ?", [""]),
    ("SELECT count(*) FROM pairs HAVING max(y)>?", [0]),
    ("SELECT min(y) AS first_y FROM pairs GROUP BY x HAVING first_y>?", [0]),
    ("SELECT count(DISTINCT y),max(x) FROM pairs INDEXED BY pair_key LIMIT ?", [0]),
    ("SELECT count(DISTINCT x),count(DISTINCT id) FROM pairs INDEXED BY pair_key LIMIT ?", [0]),
    ("SELECT y,count(DISTINCT x) FROM pairs INDEXED BY pair_key GROUP BY y LIMIT ?", [0]),
    ("SELECT count(*) FROM pairs HAVING count(*) BETWEEN ? AND ?", [None, b"2"]),
    ("SELECT count(*) FROM pairs HAVING count(*) NOT BETWEEN ? AND ? LIMIT 0", ["1", None]),
    ("SELECT count(DISTINCT id) FILTER (WHERE x>?) FROM pairs INDEXED BY pair_key WHERE y>?", [1, 0]),
    ("SELECT count(DISTINCT y),avg(id>x) FROM pairs INDEXED BY pair_key LIMIT ?", [0]),
    ("SELECT count(DISTINCT y),sum(id>?) FROM pairs INDEXED BY pair_key", [b"1"]),
    ("SELECT count(DISTINCT y) FILTER (WHERE x>?) FROM pairs INDEXED BY pair_key", [1]),
    ("SELECT count(DISTINCT x),count(DISTINCT y) FROM pairs INDEXED BY pair_key LIMIT ?", [0]),
    ("SELECT count(DISTINCT y) FROM pairs INDEXED BY pair_key WHERE y BETWEEN ? AND ?", [1, b"2"]),
    ("SELECT count(DISTINCT id>?) OVER () FROM pairs LIMIT 0", [1]),
    ("SELECT sum(DISTINCT id>? AND y>?) FROM pairs", [1, 2]),
    ("SELECT avg(DISTINCT id>?) FROM pairs", [b"1"]),
    ("SELECT y,total(DISTINCT x>?) FROM pairs INDEXED BY pair_key GROUP BY y", [0]),
    ("SELECT sum(id>?) FILTER (WHERE y>?) FROM pairs LIMIT 0", [1]),
    ("SELECT count(y>?) FROM pairs GROUP BY y", ["1"]),
    ("SELECT y,sum(x>?) FROM pairs INDEXED BY pair_key GROUP BY y", [0]),
    ("SELECT y,sum(id>?) FROM pairs GROUP BY y HAVING sum(id>?)>?", [0, b"2", 1]),
    ("SELECT x IN (1,?) FROM cutoffs LIMIT 0", ["1"]),
    ("SELECT r NOT IN (?,NULL) FROM (SELECT r FROM cutoffs) q", [b"2"]),
    ("SELECT id FROM cutoffs ORDER BY x IN (?,?)", [1, "2"]),
    ("SELECT raw IN (" + ",".join(["?"]*65) + ") FROM sample LIMIT 0", [None]*65),
    ("SELECT x BETWEEN ? AND ? FROM cutoffs LIMIT 0", [1]),
    ("SELECT x NOT BETWEEN ? AND ? FROM cutoffs LIMIT 0", [1, b"2"]),
    ("SELECT x BETWEEN ? AND ? FROM cutoffs LIMIT 0", ["1", 2]),
    ("SELECT s BETWEEN ? AND ? FROM (SELECT s FROM sample) q LIMIT 0", [1, 2]),
    ("SELECT x BETWEEN x AND ? FROM cutoffs LIMIT 0", [2]),
    ("SELECT raw IS s FROM sample LIMIT ?", [0]),
    ("SELECT s=trimmed FROM sample LIMIT ?", [0]),
    ("SELECT raw IS DISTINCT FROM z.raw FROM sample LIMIT ?", [0]),
    ("SELECT id FROM sample ORDER BY b IS s LIMIT ?", [0]),
    ("SELECT id FROM pairs ORDER BY x IS missing LIMIT ?", [0]),
    ("SELECT id FROM sample WHERE raw IS s LIMIT ?", [0]),
    ("SELECT id FROM sample WHERE insensitive IS DISTINCT FROM s LIMIT ?", [0]),
    ("SELECT a.id FROM pairs a JOIN pairs b ON a.x IS NOT DISTINCT b.y LIMIT ?", [0]),
    ("SELECT id FROM pairs WHERE x IS other.id LIMIT ?", [0]),
    ("SELECT y+x FROM pairs UNION SELECT y+x FROM pairs ORDER BY x+y LIMIT ?", [0]),
    ("SELECT x+y FROM pairs UNION SELECT x+y FROM pairs ORDER BY x+r LIMIT ?", [0]),
    ("SELECT x+y FROM pairs UNION SELECT x+y FROM pairs ORDER BY x-y LIMIT ?", [0]),
    ("SELECT a.id+y FROM pairs a JOIN pairs b ON a.id=b.id LIMIT ?", [0]),
    ("SELECT a.x+b.y FROM pairs a LIMIT ?", [0]),
    ("SELECT s+n FROM sample LIMIT ?", [0]),
    ("SELECT x+y+? FROM pairs LIMIT 0", [1]),
    ("SELECT id FROM pairs WHERE x+y+? LIMIT 0", [2]),
    ("SELECT id FROM pairs WHERE x+?=0 LIMIT 0", [b"x"]),
    ("SELECT id FROM pairs WHERE x+bad.y>? LIMIT 0", [2]),
    ("SELECT id FROM names WHERE ?-label IS NULL LIMIT 0", [3]),
    ("SELECT count(*) FILTER(WHERE id+missing>?) FROM pairs LIMIT 0", [3]),
    ("SELECT id FROM names WHERE label IN (SELECT n FROM sample WHERE id>?)", [0]),
    ("SELECT id FROM names WHERE label IN (SELECT b FROM sample WHERE id>?)", [0]),
    ("SELECT id FROM sample WHERE raw IN (SELECT label FROM names WHERE id>?)", [0]),
    ("SELECT id FROM names WHERE label IN (SELECT s FROM sample WHERE sample.id=names.id) LIMIT ?", [0]),
    ("SELECT id FROM names WHERE label NOT IN (SELECT s FROM sample WHERE id=?) LIMIT 0", []),
    ("SELECT ? AS tag,id FROM sample LIMIT 0", []),
    ("SELECT ?,id FROM sample", [1, 2]),
    ("SELECT ? AS tag,id FROM sample WHERE tag=?", ["x", "x"]),
    ("SELECT ?0,id FROM sample", ["x"]),
    ("SELECT s FROM sample UNION SELECT ? UNION SELECT insensitive FROM sample UNION SELECT ? LIMIT 0", [1, 2]),
    ("SELECT ? UNION SELECT s AS k FROM sample p ORDER BY p.k LIMIT 0", [1]),
    ("SELECT ? UNION SELECT upper(s) AS k FROM sample p ORDER BY lower(p.s) LIMIT 0", ["x"]),
    ("SELECT ? INTERSECT SELECT ?,?", [1, 1, 2]),
    ("SELECT k FROM (SELECT ? AS k,? AS K UNION SELECT ?,?) LIMIT 0", [1, 2, 3, 4]),
    ("SELECT q.k FROM (SELECT ? AS k UNION SELECT ?) s LIMIT ?", [1, 2, 0]),
    ("SELECT count(*) FROM (SELECT ? AS k UNION SELECT ?) WHERE k=?", [1, 2, 3]),
    ("SELECT count(*) FROM (SELECT ? AS k UNION SELECT ? LIMIT ?) LIMIT 0", [1, 2, None]),
    (" UNION ALL ".join(["SELECT ?"] * 17) + " LIMIT 0", [1] * 17),
    (" UNION ".join(["SELECT ?"] * 16) + " LIMIT 0", [1] * 15),
    ("SELECT ? UNION SELECT ? ORDER BY 2 LIMIT 0", [1, 2]),
    ("SELECT ? EXCEPT SELECT missing FROM sample LIMIT 0", [1]),
    ("SELECT ? INTERSECT SELECT ? LIMIT ?", [1, 1, "1"]),
    ("SELECT ? UNION SELECT ? UNION ALL SELECT ? ORDER BY 2", [1, 2, 3]),
    ("SELECT ? EXCEPT SELECT ?", [1]),
    ("SELECT ? AS tag,id FROM sample UNION ALL SELECT ?,missing FROM names LIMIT 1", ["a", "b"]),
    ("SELECT ?,id FROM sample ORDER BY 3", [b""]),
    ("SELECT ? AS name UNION ALL SELECT id,s FROM sample LIMIT 1", [1]),
    ("SELECT ? UNION ALL SELECT id FROM sample ORDER BY n LIMIT 0", [0]),
    ("SELECT ? UNION ALL SELECT ? ORDER BY 2 LIMIT ?", [1, 2, 0]),
    ("SELECT ? UNION ALL SELECT ? ORDER BY ? LIMIT ?", [1, 2, 1, 1]),
    ("SELECT ? UNION ALL SELECT ? ORDER BY 1 LIMIT ?", [1, 2, "1"]),
    ("SELECT ? UNION ALL SELECT ? ORDER BY 1 LIMIT ? OFFSET ?", [1, 2, 0, None]),
    ("SELECT ? UNION ALL SELECT missing FROM sample LIMIT 0", [None]),
    ("SELECT ? UNION ALL SELECT ?", [1]),
    ("SELECT ? UNION ALL SELECT ?", [1, 2, 3]),
    ("SELECT ? UNION ALL SELECT ? LIMIT ?", [1, 2, None]),
    ("SELECT ? UNION ALL SELECT ? LIMIT ? OFFSET ?", [1, 2, 1, b"0"]),
    ("SELECT ? UNION ALL SELECT id FROM sample INDEXED BY absent LIMIT ?", [1, 1]),
    ("SELECT ? UNION ALL SELECT ?; SELECT ?", [1, 2, 3]),
    ("SELECT lag(CASE WHEN n>? THEN ? ELSE b END) OVER () FROM sample", [1]),
    ("SELECT lead(CASE WHEN n>? THEN ? ELSE b END) OVER () FROM sample", [1, 2, 3]),
    ("SELECT first_value(CASE WHEN n=? THEN ? ELSE missing END) OVER () FROM sample LIMIT 0", [1, 2]),
    ("SELECT nth_value(CASE WHEN n=? THEN id ELSE n+? END,?) OVER () FROM sample", [1, b"2", 1]),
    ("SELECT lag(id,?) OVER (ORDER BY a.id) FROM sample a JOIN names b ON a.id=b.id LIMIT 0", [1]),
    ("SELECT lead(b.label,?) OVER (ORDER BY id) FROM sample a JOIN names b ON a.id=b.id", [1]),
    ("SELECT lead(b.label,?,c.id) OVER (ORDER BY a.id) FROM sample a JOIN names b ON a.id=b.id", [1]),
    ("SELECT quote(lag(s,?) OVER w) ISNULL FROM sample WINDOW w AS (ORDER BY id)", [1]),
    ("SELECT quote(nth_value(raw,?) OVER w) FROM sample WINDOW w AS (ORDER BY id)", []),
    ("SELECT hex(lead(raw,?) OVER (),?) FROM sample", [1, 2]),
    ("SELECT quote(raw),count(*) FROM sample WHERE id>? GROUP BY n", [0]),
    ("SELECT quote(?),hex(?)", [1]),
    ("SELECT length(lag(label,?) OVER (),?) FROM names", [1, 2]),
    ("SELECT typeof(nth_value(raw,?) OVER z) FROM sample LIMIT 0", [2]),
    ("SELECT typeof(lead(label,?,?) OVER w) FROM names WINDOW w AS (ORDER BY id)", [1]),
    ("SELECT count(*) OVER (PARTITION BY label COLLATE unknown) FROM names WHERE id>? LIMIT 0", [1]),
    ("SELECT lag(id,?) OVER (ORDER BY label COLLATE unknown) FROM names", [1]),
    ("SELECT count(*) OVER (ORDER BY label COLLATE ?) FROM names", ["nocase"]),
    ("SELECT lead(label,?) OVER (ORDER BY label COLLATE nocase COLLATE rtrim) FROM names", [1]),
    ("SELECT rank() OVER (ORDER BY label DESC COLLATE nocase) FROM names WHERE id>?", [1]),
    ("SELECT id FROM names ORDER BY label COLLATE ?", ["NOCASE"]),
    ("SELECT label FROM names ORDER BY 1 COLLATE custom LIMIT ?", [0]),
    ("SELECT id FROM names WHERE id>? ORDER BY label COLLATE BINARY COLLATE NOCASE", [1]),
    ("SELECT id FROM (SELECT id,label FROM names) ORDER BY label DESC COLLATE RTRIM LIMIT ?", [2]),
    ("SELECT lag(id,?) OVER w + lead(id,?) OVER w FROM names WINDOW w AS (ORDER BY id)", [1]),
    ("SELECT lag(id,?) OVER w + lead(id,?) OVER w FROM names WINDOW w AS (ORDER BY id)", [1, 1, 1]),
    ("SELECT lag(id,?) OVER w - lead(id,?) OVER w FROM names WINDOW w AS (ORDER BY id)", [1, "2"]),
    ("SELECT sum(id) OVER () - max(id) OVER () + ? FROM names", [2]),
    ("SELECT count(*) OVER () - min(id) OVER () FROM names WHERE id>? ORDER BY 2", [1]),
    ("SELECT lag(id,?) OVER w - max(missing) OVER w FROM names WINDOW w AS (ORDER BY id) LIMIT 0", [1]),
    ("SELECT lag(id,?) OVER w - max(id) OVER z FROM names WINDOW w AS (ORDER BY id)", [1]),
    ("SELECT lag(id*?,1,?) OVER (ORDER BY id) FROM names", ["2", 1]),
    ("SELECT lead(?-id) OVER (ORDER BY id) FROM names", [b"1"]),
    ("SELECT lead(id,?/2.0,?) OVER (ORDER BY id) FROM names LIMIT 0", [3, 0]),
    ("SELECT lag(id,id+?,?) OVER (ORDER BY id) FROM names", ["2", None]),
    ("SELECT lead(id,?,id+?) OVER (ORDER BY id) FROM names", [1, b"0"]),
    ("SELECT lag(id*?,1,id+?) OVER (ORDER BY id) FROM names", [1]),
    ("SELECT lag(id*?,1,id+?) OVER (ORDER BY id) FROM names", [1, 2, 3]),
    ("SELECT lag(k*?,id-?,?) OVER (ORDER BY k) FROM prices GROUP BY k", [2, 1, 0]),
    ("SELECT lag(id,1,bad.id+?) OVER () FROM names LIMIT 0", [1]),
    ("SELECT ?+count(*) OVER () FROM names", ["1"]),
    ("SELECT max(id) OVER ()-? FROM names", [b"1"]),
    ("SELECT ?-lag(id,?) OVER (ORDER BY id) FROM names", [1]),
    ("SELECT lag(id,?) OVER (ORDER BY id)+? FROM names", [1]),
    ("SELECT ?+count(*) OVER () FROM names", [1, 2]),
    ("SELECT id+count(*) OVER ()+? FROM names", [1]),
    ("SELECT ?-sum(id) OVER () FROM names ORDER BY unknown", [1]),
    ("SELECT sum(missing BETWEEN ? AND ?) OVER () FROM names LIMIT 0", [1, 4]),
    ("SELECT sum(id BETWEEN ? AND ?) OVER () FROM names", ["1", 2]),
    ("SELECT sum(id BETWEEN ? AND ?) OVER () FROM names", [None, b"2"]),
    ("SELECT sum(id BETWEEN ? AND ?) OVER () FROM names", [1]),
    ("SELECT sum(label LIKE ?) OVER () FROM names", [b"a%"]),
    ("SELECT sum(insensitive=?) OVER () FROM sample", ["a"]),
    ("SELECT sum(amount>=?) OVER () FROM prices GROUP BY k", [2]),
    ("SELECT sum(id>?) FILTER (WHERE missing=?) OVER () FROM prices LIMIT 0", [0, 1]),
    ("SELECT count(*)-count(*) FILTER (WHERE k>?),count(*) OVER () FROM keyed", [2]),
    ("SELECT count(*)-count(*) FILTER (WHERE missing>=?) FROM names LIMIT 0", [0]),
    ("SELECT count(*)+sum(id) FILTER (WHERE count(*)>=?) FROM names", [0]),
    ("SELECT count(*)+sum(id) FILTER (WHERE id>=?) OVER () FROM names", [1]),
    ("SELECT sum(id) AS n,count(*)-count(*) FILTER (WHERE n>?) FROM names", [1]),
    ("SELECT -sum(id) FILTER (WHERE id>?) FILTER (WHERE id<?) FROM names", [1, 3]),
    ("SELECT mod(?,?)", ["1", 2]),
    ("SELECT mod(?,?)", [1, b"2"]),
    ("SELECT mod(?)", [1]),
    ("SELECT mod(?,?,?)", [1, 2, 3]),
    ("SELECT mod(label,?) FROM names LIMIT 0", [3]),
    ("SELECT mod(id,bad.n) FROM sample WHERE id=?", [2]),
    ("SELECT mod(id,s) FROM sample WHERE id=?", [1]),
    ("SELECT mod(?,id) FROM names", ["2"]),
    ("SELECT mod(n,?) FROM sample", [b"3"]),
    ("SELECT mod(count(*),?) FROM names", ["3"]),
    ("SELECT mod(?,sum(id)) FROM names", [b"1"]),
    ("SELECT mod(sum(id),count(*) FILTER (WHERE bad.id=?)) FROM names", [2]),
    ("SELECT mod(id,count(*) FILTER (WHERE id>?)) FROM names", [2]),
    ("SELECT mod(sum(id),?) FROM names WHERE id=?", [2]),
    ("SELECT mod(count(*),?) FROM names", [2, 1]),
    ("SELECT id FROM names WHERE mod(id,?)", ["3"]),
    ("SELECT id FROM names WHERE mod(?,id)", [b"1"]),
    ("SELECT id FROM names WHERE mod(label,?) IS NULL LIMIT 0", [3]),
    ("SELECT count(*) FILTER (WHERE mod(k,?)) FROM keyed", ["3"]),
    ("SELECT count(*) FILTER (WHERE mod(rowid,?)) FROM keyed", [3]),
    ("SELECT count(*) FILTER (WHERE mod(n,?)) FROM keyed", [3]),
    ("SELECT id FROM (SELECT id FROM names) x WHERE mod(bad.id,?)", [2]),
    ("SELECT id FROM (SELECT id FROM names) x WHERE mod(id,rowid)=?", [2]),
    ("SELECT DISTINCT label IS NULL FROM names WHERE id>? ORDER BY label", [99]),
    ("SELECT id FROM names ORDER BY label IS ?", [1]),
    ("SELECT DISTINCT label LIKE ? FROM names ORDER BY label LIKE ?", ["A%", "B%"]),
    ("SELECT id FROM names ORDER BY label=?", [42]),
    ("SELECT id FROM names ORDER BY label LIKE ?", [b"%"]),
    ("SELECT row_number() OVER (),label IS NULL AS gap FROM names ORDER BY gap", []),
    ("SELECT id FROM sample WHERE n IS ?", ["1"]),
    ("SELECT id FROM sample WHERE s IS DISTINCT FROM ?", [42]),
    ("SELECT id FROM sample WHERE raw IS NOT DISTINCT ?", [None]),
    ("SELECT id FROM sample WHERE n IS NOT ?", []),
    ("SELECT n IS ? FROM sample", ["1"]),
    ("SELECT id IS NOT ? FROM sample", [b"1"]),
    ("SELECT raw IS DISTINCT ? FROM sample", [None]),
    ("SELECT s IS TRUE AS false FROM sample", []),
    ("SELECT raw IS NULL AND n IS NULL FROM sample WHERE id>?", [100]),
    ("SELECT n IS NULL IS NULL FROM sample", []),
    ("SELECT (key IS NULL FROM json_each(?)", ["true"]),
    ("SELECT missing IS NOT NULL FROM json_tree(?)", [None]),
    ("SELECT key FROM json_each(?)", [b"[]"]),
    ("SELECT value FROM json_each(?)", ["bad"]),
    ("SELECT key FROM json_each(?) LIMIT 1", ["[1,2,]"]),
    ("SELECT key FROM json_each(?)", []),
    ("SELECT key FROM json_each(?)", ["[]", 1]),
    ("SELECT key FROM json_each(?,?)", ["[]", b"$"]),
    ("SELECT key FROM json_each(?,?)", ["[]", "$[-1]"]),
    ("SELECT count(*)=count(*)=1 FROM json_tree(?)", ["[]"]),
    ("SELECT count(*)=count(missing) FROM json_tree(?)", ["[]"]),
    ("SELECT count(*)=count(id) FROM json_tree(?) ORDER BY 2", ["[]"]),
    ("SELECT count(*)>? FROM (SELECT id FROM sample)", ["4"]),
    ("SELECT root FROM json_each(?)", ["[]"]),
    ("SELECT j.* FROM json_each(?) t", ["[1]"]),
    ("SELECT json FROM json_tree(?)", ["[1]"]),
    ("SELECT rowid FROM json_tree(?)", ["[1]"]),
    ("SELECT * AS bad FROM json_tree(?)", ["[]"]),
    ("SELECT count(*) FROM json_tree(?)", ['[' + '0,'*65535 + '0]']),
    ("SELECT key FROM json_tree(?) LIMIT 1", ["["*1001+"]"*1001]),
    ("SELECT atom FROM json_tree(?) LIMIT 1", ["["*1000 + '"' + "a"*20000 + '"' + "]"*1000]),
    ("SELECT key FROM json_tree(?,?)", ["[0,[]]x", "$[0]"]),
    ("SELECT key FROM json_tree(?,?)", ["[]", "$[-1]"]),
    ("SELECT key FROM json_tree(?)", [b"[]"]),
    ("SELECT json_group_array(value) FROM (SELECT value FROM json_tree(?))", ["[[]]"]),
    ("SELECT count(*) FROM json_each(?)", ['[' + '0,'*65536 + '0]']),
    ("SELECT count(*) FROM json_each(?,?)", ['{"' + 'x'*4080 + '":[' + '0,'*3000 + '0]}', '$.' + 'x'*4080]),
    ("SELECT json_group_array(value) FROM (SELECT value FROM json_each(?))", ["[[1]]"]),
    ("SELECT j.key FROM documents d,json_each(d.doc,?) j", ["$.a"]),
    ("SELECT key,value FROM json_each(?)", ["["*1001+"]"*1001]),
    ("SELECT j.key FROM (SELECT key,value FROM json_each(?)) j JOIN documents d ON d.id=j.value",
     ['[1,"2"]']),
    ("SELECT json_patch(?,?)", ["{}", b"{}"]),
    ("SELECT json_patch(?,?)", [b"{}", "{}"]),
    ("SELECT json_patch(?,?)", ["{}", "bad"]),
    ("SELECT json_patch(?,?)", ["bad", None]),
    ("SELECT json_patch(?,?)", ["{}", '{"x":}']),
    ("SELECT json_patch(?,?)", ["{}", r'{"\uD800":1}']),
    ("SELECT json_patch(doc,?) FROM documents", []),
    ("SELECT json_patch(doc,?) FROM documents", ["{}", "{}"]),
    ("SELECT json_patch(doc,?) FROM documents LIMIT 0", [b"{}"]),
    ("SELECT json_patch(doc,doc) FROM documents", []),
    ("SELECT json_set(?,?,?)", [b"{}", "$.a", "x"]),
    ("SELECT json_replace(?,?,?)", ["[0]", "$[0]", b"[1]"]),
    ("SELECT json_insert(?,?,?)", ["{}", "$.a", b""]),
    ("SELECT json_set(?,?,?)", ["{}", "$.a", b"1"]),
    ("SELECT json_set(?,?,?)", ["[1]", 1, 2]),
    ("SELECT json_replace(?,?,?)", ["[1]", "$[1].", 2]),
    ("SELECT json_insert(?,?,?)", ["[]", "$[-1]", 1]),
    ("SELECT json_set(?,?,?)", ["{}", "$.a", 1, 2]),
    ("SELECT json_set(?,?)", ["{}", "$.a"]),
    ("SELECT json_insert(?,?,?,?)", ["{}", "$.a", 1, "$.b"]),
    ("SELECT json_set(doc,?,?) FROM documents", ["$.a"]),
    ("SELECT json_set(doc,?,?) FROM documents LIMIT 0", ["$.a", b""]),
    ("SELECT json_insert(doc,?,id) FROM documents", ["$.a"]),
    ("SELECT json_replace(doc,?,json(?)) FROM documents", ["$.a", "[1,2,,]"]),
    ("SELECT json(?)", ["{a:1,,}"]),
    ("SELECT json(?)", ["{1x:2}"]),
    ("SELECT json(?)", ["{null_item:2}"]),
    ("SELECT json(?)", ["{QNaN:1}"]),
    ("SELECT json(?)", ["[1,] /* open"]),
    ("SELECT json(?)", ["{} // suffix\u2028false"]),
    ("SELECT json(?)", ["'not closed"]),
    ("SELECT json(?)", [r"'\x0'"]),
    ("SELECT json(?)", [r"'\v'"]),
    ("SELECT json(?)", [r"'\09'"]),
    ("SELECT json(?)", ["+NaN"]),
    ("SELECT json(?)", ["0x"]),
    ("SELECT json(?)", ["-1.E+"]),
    ("SELECT jsonb(?)", ["[1]"]),
    ("SELECT typeof(jsonb(?))", [None]),
    ("SELECT json(jsonb(?))", [b"[]"]),
    ("SELECT json(jsonb(?))", ["[1,,]"]),
    ("SELECT json_pretty(jsonb(?),?)", [b"{}", "\t"]),
    ("SELECT json(jsonb(?,?))", ["[]", 1]),
    ("SELECT json(jsonb(?),?)", ["[]", 1]),
    ("SELECT json_extract(jsonb(?),?)", ['{"a":1}', "$.a"]),
    ("SELECT json_pretty(?)", ["[1,,]"]),
    ("SELECT json_pretty(?,?)", ["[2]", b"\xff"]),
    ("SELECT json_pretty(?,?)", [b"[]", " "]),
    ("SELECT json_pretty(?)", ["["*1000 + "1" + "]"*1000]),
    ("SELECT json_pretty(?,?,?)", ["[]", " ", " "]),
    ("SELECT json(?)", ["1/**/2"]),
    ("SELECT json(?)", ["{x:1,}garbage"]),
    ("SELECT json(?)", ["["*1001+"2,"+"]"*1001]),
    ("SELECT ? -> '$'", ["{key:1,}"]),
    ("SELECT json_extract(?,?)", ["{key:1,}", "$.key"]),
    ("SELECT json_set(?,NULL,?)", ["bad", 1]),
    ("SELECT json_replace(?,?,?)", ["{}x", "$", 1]),
    ("SELECT json_insert(?,?,1.5)", ["[]", "$[#]"]),
    ("SELECT json_set(?" + ",?,?"*17 + ")", ["{}"] + ["$.a", 1]*17),
    ("SELECT json_remove(?,?)", [b"{}", "$"]),
    ("SELECT json_remove(?,?)", ["{}", 0]),
    ("SELECT json_remove(?,?)", ["bad", None]),
    ("SELECT json_remove(?,?)", ["[1,2,]", "$[0]"]),
    ("SELECT json_remove(?,?)", ["[1,2]", "$[#-]"]),
    ("SELECT json_remove(?,?)", ["{}", r'$."a\"b"']),
    ("SELECT json_remove(?,?)", ["[]", "$[#-2147483648]"]),
    ("SELECT json_remove(doc,?) FROM documents LIMIT 0", [b"$"]),
    ("SELECT json_remove(doc,?) FROM documents", []),
    ("SELECT json_remove(doc,?) FROM documents", ["$[-1]"]),
    ("SELECT json_remove(doc" + ",?" * 17 + ") FROM documents", ["$[0]"] * 17),
    ("SELECT json_remove(jsonb_group_array(id),?) FROM documents", ["$[0]"]),
    ("WITH q(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM q UNION ALL SELECT n+2 FROM q LIMIT 2) "
     "SELECT n FROM q", [2**63 - 2]),
    ("WITH q(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM q UNION ALL SELECT n+2 FROM q LIMIT 65537) "
     "SELECT n FROM q LIMIT 1", [0]),
    ("WITH q(n) AS (VALUES(?) UNION SELECT n+1 FROM q UNION ALL SELECT n+2 FROM q LIMIT 3) SELECT n FROM q", [0]),
    ("WITH q(n) AS (VALUES(?) UNION SELECT a.n+1 FROM q a UNION SELECT a.n+2 FROM q b LIMIT 3) SELECT n FROM q", [0]),
    ("WITH p(n,d) AS (VALUES(?,0) UNION SELECT child,d+1 FROM edge JOIN p ON edge.parent=p.n "
     "WHERE ?>=p.d ORDER BY 2,1 LIMIT 1) SELECT * FROM p", [1, "0"]),
    ("WITH p(n,d) AS (VALUES(?,0),(?,1) UNION ALL SELECT child,d+1 FROM edge JOIN p "
     "ON edge.parent=p.n ORDER BY 2 LIMIT 3) SELECT n,d FROM p", [1, 2]),
    ("WITH p(n,d) AS (VALUES(?,0) UNION ALL SELECT child,d+1 FROM edge JOIN p ON edge.parent=p.n "
     "WHERE p.d<? ORDER BY 2,1) SELECT n,d FROM p", [1, "2"]),
    ("WITH p(n) AS (VALUES(?) UNION SELECT child FROM edge JOIN p ON edge.parent=p.n) SELECT n FROM p", ["1"]),
    ("WITH p(n) AS (VALUES(?) UNION ALL SELECT child FROM p t JOIN edge e ON e.parent=p.n) SELECT n FROM p", [1]),
    ("WITH p(n) AS (VALUES(?) UNION SELECT child FROM edge e JOIN p ON edge.parent=p.n) SELECT n FROM p", [1]),
    ("WITH p(n) AS (VALUES(?) UNION SELECT child FROM edge JOIN p ON edge.child=p.n) SELECT n FROM p", [1]),
    ("WITH q(n) AS (VALUES(1) UNION SELECT (n+1)%? FROM q) SELECT n FROM q", [0]),
    ("WITH q(n) AS (VALUES(1) UNION SELECT (n+1)%? FROM q) SELECT n FROM q LIMIT 1", [65537]),
    ("WITH q(n) AS (VALUES(?) UNION SELECT (n+1)%3 FROM q) SELECT n FROM q", [2**63 - 1]),
    ("WITH q(n) AS (VALUES(?) UNION SELECT (n+1)%3 FROM q ORDER BY n+1) SELECT n FROM q", [1]),
    ("WITH q(n) AS (VALUES(0),(?) UNION ALL SELECT n+1 FROM q LIMIT 4) SELECT n FROM q", [2**63 - 1]),
    ("WITH q(n) AS (VALUES(0),(?) UNION ALL SELECT n+1 FROM q LIMIT 4) SELECT n FROM q", [None]),
    ("WITH q(n) AS (VALUES(0),(?) UNION ALL SELECT n+2 FROM q WHERE n<?) SELECT n FROM q", [1, 999999]),
    ("WITH q(n) AS (VALUES(0),(?) UNION ALL SELECT n+1 FROM q ORDER BY 1 DESC LIMIT 2) SELECT n FROM q",
     [2**63 - 1]),
    ("WITH q(n) AS (SELECT ? UNION ALL SELECT q.n+1 FROM q s LIMIT 2) SELECT n FROM q", [1]),
    ("WITH q(n) AS (SELECT ? UNION ALL SELECT s.n+1 FROM q s WHERE q.n<3) SELECT n FROM q", [1]),
    ("WITH q(n) AS (SELECT ? UNION ALL SELECT s.n+1 FROM q s ORDER BY s.n LIMIT 2) SELECT n FROM q", [1]),
    ("WITH q(n) AS (SELECT 1 UNION ALL SELECT q.n+? FROM q ORDER BY q.n+? LIMIT 2) SELECT n FROM q", [1, 1]),
    ("WITH q(n) AS (SELECT ? UNION ALL SELECT n+1 FROM q LIMIT 2) SELECT n FROM q", [2**63 - 1]),
    ("WITH q(n) AS (SELECT ? UNION ALL SELECT n-1 FROM q LIMIT 2) SELECT n FROM q", [-2**63]),
    ("WITH q(n) AS (SELECT ? UNION ALL SELECT n+1 FROM q LIMIT 2) SELECT n FROM q", ["1"]),
    ("WITH q(n) AS (SELECT ? AS a UNION ALL SELECT n+1 FROM q ORDER BY n LIMIT 2) SELECT n FROM q", [1]),
    ("WITH q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q LIMIT 1 OFFSET ?) SELECT n FROM q", [1000000]),
    ("WITH q(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM q LIMIT 1 OFFSET 1) SELECT n FROM q", [2**63 - 1]),
    ("WITH q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q LIMIT ?) SELECT n FROM q", [None]),
    ("WITH RECURSIVE q(n) AS (VALUES(1) UNION ALL SELECT n+? FROM q WHERE n<5) SELECT * FROM q", [0]),
    ("WITH RECURSIVE q(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM q WHERE n<5) SELECT * FROM q", ["1"]),
    ("WITH RECURSIVE q(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM q WHERE n<=?) SELECT n FROM q", [1000000]),
    ("SELECT id FROM visible WHERE key=?", [1]),
    ("SELECT * FROM visible_again WHERE key=?", [2]),
    ("SELECT date(?)", ["2024-01-01 12:00:00.1234"]),
    ("SELECT id FROM dates WHERE date(stamp,?) IS NULL", ["automatic"]),
    ("SELECT unixepoch(1.5,?)", ["unixepoch"]),
    ("SELECT unixepoch(?,?)", [0, "+5373485 days"]),
    ("SELECT unixepoch(stamp,?) FROM dates WHERE id<0", ["+0.5 seconds"]),
    ("SELECT id FROM dates WHERE id<0 AND unixepoch(stamp,?)>?", ["localtime", 0]),
    ("SELECT unixepoch(stamp,?),count(*) FROM dates GROUP BY unixepoch(stamp,?)", ["+1 day", "-1 day"]),
    ("SELECT unixepoch(?,?,?)", [0, "unixepoch", "unixepoch"]),
    ("SELECT unixepoch(?,?,?)", [0, "unixepoch", "+5373485 days"]),
    ("SELECT time(stamp,?,?) FROM epochs WHERE id<0", ["unixepoch", "+1.5 hours"]),
    ("SELECT id FROM epochs WHERE id<0 AND unixepoch(stamp,?,?)>?", ["unixepoch", "auto", 0]),
    ("SELECT unixepoch(stamp,?,?),count(*) FROM epochs GROUP BY unixepoch(stamp,?,?)",
     ["unixepoch", "+1 minute", "unixepoch", "-1 minute"]),
    ("SELECT datetime(?,?,?,?)", [0, "unixepoch", "+1 day", "+1 hour"]),
    ("SELECT unixepoch(?,?)", ["now", "subsec"]),
    ("SELECT unixepoch(?,?)", ["2440587.500000006", "subsecond"]),
    ("SELECT unixepoch(stamp,?),count(*) FROM dates GROUP BY unixepoch(stamp)", ["subsec"]),
    ("SELECT strftime(?,?,?)", ["%s", "23:59:59.9995", "subsec"]),
    ("SELECT datetime(?,?)", ["now", "julianday"]),
    ("SELECT date(stamp,?,?) FROM clocks WHERE id<0", ["+1 day", "julianday"]),
    ("SELECT time(stamp,?,?) FROM clocks WHERE id<0", ["julianday", "unixepoch"]),
    ("SELECT julianday(?,?,?)", [0, "julianday", "julianday"]),
    ("SELECT date(stamp),count(*) FROM clocks GROUP BY date(stamp,?)", ["julianday"]),
    ("SELECT strftime(?,?,?)", ["%j", 625713, "julianday"]),
    ("SELECT time(?,?)", [" 2440587.5 ", "auto"]),
    ("SELECT date(?,?)", ["+1e3", "auto"]),
    ("SELECT datetime(?,?)", ["now", "auto"]),
    ("SELECT date(stamp,?),count(*) FROM dates GROUP BY date(stamp,?,?)", ["auto", "auto", "+0 days"]),
    ("SELECT datetime(?,?)", ["1711065600.0", "auto"]),
    ("SELECT date(stamp,?,?) FROM epochs WHERE id<0", ["auto", "auto"]),
    ("SELECT julianday(stamp,?,?) FROM epochs WHERE id<0", ["+1 day", "auto"]),
    ("SELECT date(stamp,?),count(*) FROM epochs GROUP BY date(stamp,?)", ["auto", "unixepoch"]),
    ("SELECT julianday(?)", ["now"]),
    ("SELECT julianday(?)", ["subsecond"]),
    ("SELECT julianday(?)", ["2440587.500000006"]),
    ("SELECT julianday(?,?)", ["0.0", "unixepoch"]),
    ("SELECT julianday(stamp,?) FROM dates WHERE id<0", ["automatic"]),
    ("SELECT julianday(stamp,?),count(*) FROM dates GROUP BY julianday(stamp)", ["+1 day"]),
    ("SELECT unixepoch(?)", ["now"]),
    ("SELECT unixepoch(?)", ["23:59:59.9995"]),
    ("SELECT datetime(?)", ["subsecond"]),
    ("SELECT time(?,?)", ["now", "subsec"]),
    ("SELECT datetime(stamp,?,?) FROM dates WHERE id<0", ["subsec", "unixepoch"]),
    ("SELECT time(stamp,?,?) FROM clocks WHERE id<0", ["subsecond", "1.5 hours"]),
    ("SELECT unixepoch(stamp,?) FROM dates WHERE id<0", ["subsecs"]),
    ("SELECT unixepoch(stamp),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%s"]),
    ("SELECT strftime(?,?,?)", ["%j", "0000-01-01", "-94637902732 seconds"]),
    ("SELECT strftime(?,stamp,?) FROM dates WHERE id<0", ["%m", "1 month"]),
    ("SELECT strftime(?,stamp,?,?) FROM dates WHERE id<0", ["%Y", "+1 day", "-1 hour"]),
    ("SELECT strftime(?,stamp,?),count(*) FROM dates GROUP BY strftime(?,stamp,?)",
     ["%d", "+1 hour", "%d", "-1 hour"]),
    ("SELECT strftime(?,stamp,?),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%d", "0 days", "%d"]),
    ("SELECT strftime(?,?,?)", ["%H", "00:00", "+5373485 days"]),
    ("SELECT strftime(?,stamp,?) FROM dates WHERE id<0", ["%M", "+1.5 hours"]),
    ("SELECT strftime(?,stamp,?,?) FROM dates WHERE id<0", ["%S", "+1 hour", "unixepoch"]),
    ("SELECT strftime(?,stamp,?),count(*) FROM dates GROUP BY strftime(?,stamp,?)",
     ["%H", "+1 hour", "%H", "-1 hour"]),
    ("SELECT strftime(?,stamp,?),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%H", "0 days", "%H"]),
    ("SELECT strftime(?,?)", ["%w", "-0200-03-01"]),
    ("SELECT strftime(?,?)", ["%Y", "00:00:00.1234"]),
    ("SELECT strftime(?,?)", ["%s", "now"]),
    ("SELECT strftime(?,?)", ["%s", "-0200-03-01"]),
    ("SELECT strftime(?,stamp,?) FROM epochs WHERE id<0", ["%s", "subsecs"]),
    ("SELECT strftime(?,stamp),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%s", "%S"]),
    ("SELECT strftime(?,?,?)", ["%j", -156805121932, "unixepoch"]),
    ("SELECT strftime(?,?,?)", ["%Y", "0.0", "unixepoch"]),
    ("SELECT strftime(?,stamp,?),count(*) FROM epochs GROUP BY strftime(?,stamp,?)",
     ["%m", "unixepoch", "%M", "unixepoch"]),
    ("SELECT strftime(?,?,?)", ["%H", "0.0", "unixepoch"]),
    ("SELECT strftime(?,stamp,?) FROM epochs WHERE id<0", ["%H", "automatic"]),
    ("SELECT strftime(?,stamp,?) FROM epochs WHERE id<0", ["%m", "automatic"]),
    ("SELECT strftime(?,stamp,?),count(*) FROM epochs GROUP BY strftime(?,stamp,?)",
     ["%H", "unixepoch", "%M", "unixepoch"]),
    ("SELECT date(?,?)", ["0.0", "unixepoch"]),
    ("SELECT date(stamp,?,?) FROM epochs WHERE id<0", ["unixepoch", "1 month"]),
    ("SELECT date(?,?,?)", [0, "unixepoch", "+5373485 days"]),
    ("SELECT strftime(?,stamp,?,?) FROM epochs WHERE id<0", ["%m", "unixepoch", "unixepoch"]),
    ("SELECT date(stamp,?,?),count(*) FROM epochs GROUP BY date(stamp,?,?)",
     ["unixepoch", "+1 day", "unixepoch", "-1 day"]),
    ("SELECT strftime(?,?,?,?)", ["%j", -156805121933, "unixepoch", "+1 second"]),
    ("SELECT date(stamp,?),count(*) FROM epochs GROUP BY datetime(stamp,?)", ["unixepoch", "unixepoch"]),
    ("SELECT date(stamp,?) FROM dates WHERE id<0", ["128970000000 hours"]),
    ("SELECT date(stamp,?) FROM dates WHERE id<0", ["-1.5 minutes"]),
    ("SELECT date(stamp,?,?) FROM dates WHERE id<0", ["+1 hour", "weekday 7"]),
    ("SELECT date(stamp,?),count(*) FROM dates GROUP BY date(stamp,?)", ["1 hour", "-1 hour"]),
    ("SELECT date(?,?,?)", [4797, "start of month", "1 day"]),
    ("SELECT date(?,?)", ["00:00:00.1234", "start of day"]),
    ("SELECT date(?,?)", [4797, "weekday 3"]),
    ("SELECT date(?,?,?)", ["0000-01-01", "-1 second", "weekday 1"]),
    ("SELECT date(stamp,?,?) FROM dates WHERE id<0", ["1 day", "weekday 7"]),
    ("SELECT id FROM dates WHERE date(stamp,?,?) IS NULL", ["weekday 1", "1 day"]),
    ("SELECT date(?,?,?,?)", ["2024-01-01", "14 days", "weekday 1", "1 day"]),
    ("SELECT date(stamp,?) FROM dates WHERE id<0", ["weekday 7"]),
    ("SELECT id FROM dates WHERE date(stamp,?) IS NULL", ["weekday -1"]),
    ("SELECT datetime(?,?)", ["12:00", "+1.5 hours"]),
    ("SELECT datetime(?,?)", ["12:00", "+30 mins"]),
    ("SELECT datetime(stamp,?) FROM dates WHERE id<0", ["464270000000000 seconds"]),
    ("SELECT datetime(stamp,?),count(*) FROM dates GROUP BY datetime(stamp,?)", ["1 hour", "1 minute"]),
    ("SELECT datetime(?,?)", ["-0200-03-01", "0 days"]),
    ("SELECT datetime(?,?)", ["2024-02-29", "0.5 days"]),
    ("SELECT datetime(stamp,?) FROM clocks WHERE id<0", ["5373485 days"]),
    ("SELECT id FROM dates WHERE datetime(stamp,?) IS NULL", ["weekday 1"]),
    ("SELECT datetime(stamp,?) FROM dates GROUP BY datetime(stamp,?)", ["1 day", "-1 day"]),
    ("SELECT datetime(?)", ["now"]),
    ("SELECT datetime(?)", ["-0200-03-29"]),
    ("SELECT datetime(?)", ["23:59:59.9995+02:00"]),
    ("SELECT datetime(?,?)", ["123.0", "unixepoch"]),
    ("SELECT time(?,?)", [b"1", "unixepoch"]),
    ("SELECT datetime(stamp,?,?) FROM epochs WHERE id<0", ["1 day", "unixepoch"]),
    ("SELECT datetime(stamp,?) FROM clocks WHERE id<0", ["automatic"]),
    ("SELECT id FROM dates WHERE datetime(stamp,?) IS NULL", ["start of day"]),
    ("SELECT date(?,?)", ["2024-01-01", "weekday 1.5"]),
    ("SELECT date(stamp,?) FROM dates WHERE id<0", ["start of week"]),
    ("SELECT date(stamp,?,?,?) FROM dates WHERE id<0", ["start of month", "+1 month", "-2 days"]),
    ("SELECT id FROM dates WHERE date(stamp,?,?,?) IS NULL", ["start of month", "+2.5 months", "-1 day"]),
    ("SELECT date(?,?,?,?)", ["2024-01-01", "start of year", "+1 month", "-1 day"]),
    ("SELECT date(stamp,?,?) FROM dates WHERE id<0", ["start of month", "-176547 months"]),
    ("SELECT strftime(?,stamp),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%w", "%u"]),
    ("SELECT strftime(?,stamp),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%Y-%m-%d %H:%M", "%H:%M"]),
    ("SELECT strftime(?,stamp,?) FROM clocks WHERE id<0", ["%Y-%m-%d %H:%M:%S", "localtime"]),
    ("SELECT strftime(?,?)", ["%Y-%m-%dT%H:%M:%S", "now"]),
    ("SELECT strftime(?,stamp) FROM dates WHERE id<0", ["%Y-%m-%d %H:%M:%f%f"]),
    ("SELECT strftime(?,stamp),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%G", "%Y"]),
    ("SELECT strftime(?,stamp) FROM dates WHERE id<0", ["%Y-W%V"]),
    ("SELECT strftime(?,stamp,?) FROM dates WHERE id<0", ["%V", "localtime"]),
    ("SELECT strftime(?,stamp),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%W", "%U"]),
    ("SELECT strftime(?,stamp),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%M", "%m"]),
    ("SELECT strftime(?,stamp,?) FROM clocks WHERE id<0", ["%H", "utc"]),
    ("SELECT strftime(?,?)", ["%S", "23:59:59.9995+02:00"]),
    ("SELECT strftime(?,stamp) FROM dates WHERE id<0", ["%J"]),
    ("SELECT strftime(?,stamp) FROM dates WHERE id<0", ["%ff"]),
    ("SELECT strftime(?,?)", ["%f", "00:00:00.0001"]),
    ("SELECT strftime(?,?)", ["%f", "2440587.500000006"]),
    ("SELECT strftime(?,stamp),count(*) FROM clocks GROUP BY strftime(?,stamp)", ["%f", "%S"]),
    ("SELECT strftime(?,stamp) FROM dates WHERE id<0", [42]),
    ("SELECT id FROM dates WHERE strftime(?,stamp)=?", ["%i", "00"]),
    ("SELECT strftime(?,stamp),count(*) FROM dates GROUP BY strftime(?,stamp)", ["%d", "%e"]),
    ("SELECT strftime(?,stamp),count(*) FROM clocks GROUP BY strftime(?,stamp)", ["%I", "%l"]),
    ("SELECT strftime(?,stamp),count(*) FROM clocks GROUP BY strftime(?,stamp)", ["%p", "%P"]),
    ("SELECT strftime(?,stamp,?) FROM dates", ["%Y", "localtime"]),
    ("SELECT date(stamp,?,?) FROM dates WHERE id<0", ["start of year", "14714 years"]),
    ("SELECT date(?,?,?)", ["2024-01-31", "start of month", "1 year"]),
    ("SELECT date(stamp,?,?) FROM dates", ["start of month", "1 hour"]),
    ("SELECT date(stamp,?,?) FROM dates WHERE id<0", ["1 day", "start of month"]),
    ("SELECT date(stamp,?,?) FROM dates", ["start of month", "5373485 days"]),
    ("SELECT date(stamp,?) FROM dates WHERE id<0", ["+1 month"]),
    ("SELECT date(stamp,?) FROM dates", [1]),
    ("SELECT date(stamp,?) FROM dates", ["5373485 days"]),
    ("WITH q AS (SELECT stamp FROM dates LIMIT 0) SELECT stamp FROM q WHERE date(stamp,?)=?", ["1.5 days", "x"]),
    ("SELECT date(?)", ["now"]),
    ("SELECT date(?,?)", ["2024-02-28", "+1 month"]),
    ("SELECT time(?)", ["now"]),
    ("SELECT time(?)", [b"12:00"]),
    ("SELECT time(?)", ["12:00:59.9995+02:00"]),
    ("SELECT time(?,?)", ["10:00", "+1.5 hours"]),
    ("SELECT time(stamp,?) FROM clocks WHERE id<0", ["-7737900000000 minutes"]),
    ("SELECT time(stamp,?),count(*) FROM clocks GROUP BY datetime(stamp,?)", ["1 hour", "1 hour"]),
    ("SELECT time(?,?,?)", ["10:00", "1 hour", "30 minutes"]),
    ("SELECT time(?) AS stamp WHERE time(?)", ["15:10", "now"]),
    ("SELECT count(*) FROM clocks WHERE time(?)", ["subsecond"]),
    ("SELECT id FROM names RIGHT JOIN sample USING(id) WHERE id>?", [0]),
    ("SELECT id FROM names NATURAL FULL OUTER JOIN sample LIMIT ?", [5]),
    ("SELECT a.id FROM names a RIGHT JOIN names b ON a.id=b.id AND b.id>?", []),
    ("SELECT k || ? || count(*) FROM prices GROUP BY k", [1]),
    ("SELECT k || ? || count(*) FROM prices GROUP BY k", [b"/"]),
    ("SELECT k || ? || count(*) FROM prices GROUP BY id LIMIT 0", [" "]),
    ("SELECT k FROM prices GROUP BY k HAVING (k || count(*)) GLOB ?", [3]),
    ("SELECT k FROM prices GROUP BY k HAVING (k || sum(id)) LIKE ?", []),
    ("SELECT k FROM prices GROUP BY k ORDER BY (count(*) || ? || id)", [" "]),
    ("SELECT jsonb_group_array(label) FROM names WHERE id=?", [0]),
    ("SELECT jsonb_group_object('k',label) FROM names WHERE id=?", [0]),
    ("SELECT json_type(jsonb_group_array(id)) FROM names LIMIT ?", [0]),
    ("SELECT json_extract(json_group_array(doc),?) FROM documents LIMIT 0", ["x"]),
    ("SELECT json_type(json_group_array(doc),?) FROM documents", [1]),
    ("SELECT json_array_length(json_group_array(missing)) FROM names WHERE id=?", [0]),
    ("SELECT json_type(json_group_array(id)) AS kind FROM names HAVING kind>?", [2]),
    ("SELECT printf(?,id) FROM sample LIMIT 0", ["%4097d"]),
    ("SELECT format(?,id) FROM sample LIMIT 0", ["%n"]),
    ("SELECT format(?,?)", ["%d %i", 1]),
    ("SELECT format(?,?)", [b"%d", 1]),
    ("SELECT format(?,?)", ["%d\0", 1]),
    ("SELECT format(?,?)", [None, 1]),
    ("SELECT printf('%d',?)", []),
    ("SELECT upper(substr(label,?)) FROM names", [0]),
    ("SELECT upper(substr(label,1,?)) FROM names", [-1]),
    ("SELECT a.id FROM names a JOIN names b ON upper(substr(a.label,1,?))=substr(b.label,1,?)", [1, "1"]),
    ("SELECT json_group_array(json_object('id',id,?,label)) FROM names", ["n"]),
    ("SELECT json_group_array(json_object('id',id,'n',missing)) FROM names WHERE id=?", [1]),
    ("SELECT json_group_array(json_object('id',id,'n',doc -> ?)) FROM documents", [-1]),
    ("SELECT json_group_array(json_object('id',id,'n',json_extract(doc,?))) FROM documents", ["$["]),
    ("SELECT json_group_array(json_object('id',id,'n',doc -> ?)) FROM documents", []),
    ("SELECT json_group_array(json_object(?)) WHERE 0", ["id"]),
    ("SELECT json_group_array(json_array(?,?)) WHERE 0", [1]),
    ("SELECT json_object(?,?)", [None, 1]),
    ("SELECT json_object(?,?)", [1, "a"]),
    ("SELECT json_object(?,?)", [b"key", 1]),
    ("SELECT json_quote(?)", [b""]),
    ("SELECT json_array(?,?)", [1, b"blob"]),
    ("SELECT json_object(?)", ["id"]),
    ("SELECT json_quote(?,?)", [None, None]),
    ("SELECT json_array(?)", []),
    ("SELECT json_array(json(?))", ["bad"]),
    ("SELECT json_group_array(json_extract(?,?))", ["{}", "$["]),
    ("SELECT json_group_array(json_extract(doc,?)) FROM documents", [1]),
    ("SELECT json_group_array(doc ->> ?) FROM documents", ["0"]),
    ("SELECT json_group_object(id,doc -> ?) FROM documents", [-1]),
    ("SELECT json_group_array(json_extract(doc,?)) FILTER (WHERE id>?) FROM documents", ["$.a"]),
    ("SELECT json_group_array(json_extract(?,?))", ["{}", "$", 1]),
    ("SELECT json_group_array(json_extract(doc,?) ORDER BY missing) FROM documents", ["$"]),
    ("SELECT substr(label,?) FROM names", [0]),
    ("SELECT substr(label,1,?) FROM names", [-1]),
    ("SELECT substring(label,1,?) FROM names", [2**31]),
    ("SELECT substr(label,?,1) FROM names", [None]),
    ("SELECT a.id FROM names a JOIN names b ON substr(a.label,1,?)=substr(b.label,?,?)", [2, 1]),
    ("SELECT a.id FROM names a JOIN names b ON substr(a.label,1,?)=substr(b.label,?,?)", [2, 1, "2"]),
    ("SELECT CASE WHEN id>? THEN count(*) END FROM names", [0]),
    ("SELECT CASE WHEN k>? THEN count(*) ELSE ? END FROM prices GROUP BY k", [1]),
    ("SELECT CASE WHEN k>? THEN count(*) ELSE ? END FROM prices GROUP BY k", ["1", 0]),
    ("SELECT CASE WHEN k>? THEN count(*) ELSE ? END FROM prices GROUP BY k", [1, 0, 0]),
    ("SELECT group_concat(label) FILTER (WHERE id>?) FROM names", []),
    ("SELECT group_concat(label) FILTER (WHERE label GLOB ?) FROM names", [b"abc"]),
    ("SELECT json_group_object(id,label) FILTER (WHERE id=?) FROM names", [2, 1]),
    ("SELECT json_group_array(id) FILTER (WHERE id>=?) OVER () FROM names", [2]),
    ("SELECT id FROM sample INDEXED BY blobs WHERE b=? OR n>?", [b"", 0]),
    ("SELECT id FROM sample INDEXED BY bytes WHERE raw=? AND n>?", [None, 0]),
    ("SELECT id FROM sample INDEXED BY words WHERE raw=? AND n>?", ["7", 0]),
    ("SELECT count(*) FILTER (WHERE n>?) FROM sample", []),
    ("SELECT count(*) FILTER (WHERE n>?) FROM sample", [1, 2]),
    ("SELECT count(*) FILTER (WHERE s LIKE ?) FROM sample", [b"abc"]),
    ("SELECT count(*) FILTER (WHERE n>?) FROM sample WHERE id>?", [1]),
    ("SELECT rank() FILTER (WHERE n>?) OVER (ORDER BY id) FROM sample", [1]),
    ("SELECT lead(id) FILTER (WHERE n>?) OVER () FROM sample", [1]),
    ("SELECT count(*) FILTER (WHERE n>?) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample", [1]),
    ("SELECT count(*) FILTER (WHERE n>?) OVER () FROM sample", []),
    ("SELECT count(*) FILTER (WHERE n>?) OVER () FROM sample", [1, 2]),
    ("SELECT count(*) FILTER (WHERE s LIKE ?) OVER () FROM sample", [b"abc"]),
    ("SELECT count(*) FILTER (WHERE n>?) OVER () FROM sample GROUP BY s", [1]),
    ("SELECT n AS x,count(*) FILTER (WHERE x>?) OVER () FROM sample", [1]),
    ("SELECT k,lag(amount) OVER (ORDER BY k) FROM prices WHERE id>? GROUP BY k", [1]),
    ("SELECT k,rank() OVER (ORDER BY id) FROM prices WHERE id>? GROUP BY k", [1]),
    ("SELECT lag(count(*),1,amount) OVER (ORDER BY k) FROM prices WHERE id>? GROUP BY k", [1]),
    ("SELECT count(*) OVER () AS n FROM prices GROUP BY k HAVING n>?", [0]),
    ("SELECT k,count(*) FILTER (WHERE id>?),rank() OVER (ORDER BY amount) FROM prices GROUP BY k", [0]),
    ("SELECT k,count(*)*?,rank() OVER (ORDER BY k) AS r FROM prices GROUP BY k HAVING r>0", [2]),
    ("SELECT k,count(*) FILTER (WHERE id>?) AS n,lag(count(*)) OVER (ORDER BY n) FROM prices GROUP BY k", [0]),
    ("SELECT id,count(*) FILTER (WHERE id>?),sum(count(*)) OVER () FROM prices", [1]),
    ("SELECT k,lag(count(*)) OVER (ORDER BY k),count(*) FILTER (WHERE id>?) OVER () FROM prices GROUP BY k", [1]),
    ("SELECT k,count(*) FILTER (WHERE id>?),lag(count(*) FILTER (WHERE id>?)) OVER (ORDER BY k) "
     "FROM prices GROUP BY k", [1, 2]),
    ("SELECT count(*) OVER () AS n,max(id) FROM names HAVING n>?", [0]),
    ("SELECT count(*) OVER w FROM names HAVING count(*)>? WINDOW w AS (ORDER BY max(id))", [0]),
    ("SELECT min(id),rank() OVER (ORDER BY missing) FROM names LIMIT ?", [0]),
    ("SELECT max(id),count(*) FILTER (WHERE id>?) OVER () FROM names", [1]),
    ("SELECT max(sum(id)) OVER (ORDER BY n) FROM sample WHERE n>?", [1]),
    ("SELECT id,count(*),row_number() OVER () FROM names WHERE id>?", [2]),
    ("SELECT count(*) OVER () FROM names WHERE id>? ORDER BY rank() OVER (ORDER BY count(*))", [2]),
    ("SELECT count(*) OVER (),max(id) FROM names WHERE id>? ORDER BY label", [2]),
    ("SELECT count(*) AS n,rank() OVER () AS r FROM sample WHERE id<? HAVING n>=? ORDER BY r", [4, 4]),
    ("SELECT rank() OVER (ORDER BY count(*)) FROM sample WHERE n>? GROUP BY insensitive", [1]),
    ("SELECT count(*) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample", [-1]),
    ("SELECT count(b) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample", [None]),
    ("SELECT first_value(n) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample", ["2 tracks"]),
    ("SELECT first_value(n) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample", [b"2"]),
    ("SELECT count(*) OVER (ORDER BY id ROWS (?/2.0) PRECEDING) FROM names", [3]),
    ("SELECT count(*) OVER (ORDER BY id ROWS (?+1) PRECEDING) FROM names", [2**63-1]),
    ("SELECT count(*) OVER (ORDER BY id ROWS (?+1) PRECEDING) FROM names", [None]),
    ("SELECT count(*) OVER (ORDER BY id ROWS ? PRECEDING) FROM names", [str(2**63)]),
    ("SELECT count(*) OVER (ORDER BY id ROWS ? PRECEDING) FROM names", ["1\0"]),
    ("SELECT count(*) OVER (ORDER BY id ROWS BETWEEN CURRENT ROW AND (? - 2) FOLLOWING) FROM names", [1]),
    ("SELECT count(*) OVER (ORDER BY id ROWS (?+?) PRECEDING) FROM names", [1]),
    ("SELECT count(*) OVER w FROM sample WINDOW w AS (ORDER BY id ROWS ? FOLLOWING)", [2]),
    ("SELECT count(*) OVER w FROM sample WINDOW w AS (ORDER BY id ROWS BETWEEN CURRENT ROW AND ? PRECEDING)", [0]),
    ("SELECT avg(n) OVER (ORDER BY id ROWS ? PRECEDING) FROM sample", [None]),
    ("SELECT count(*) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING AND ? FOLLOWING) FROM sample", [-1]),
    ("SELECT first_value(raw,?) OVER () FROM sample", [1]),
    ("SELECT first_value(n+?) OVER () FROM sample", ["3"]),
    ("SELECT nth_value(?*n,?) OVER () FROM sample", [b"2", 1]),
    ("SELECT nth_value(id+?,?) OVER () FROM sample", [2]),
    ("SELECT last_value(s*?) OVER () FROM sample", [2]),
    ("SELECT last_value(other.raw) OVER () FROM sample WHERE id=?", [0]),
    ("SELECT nth_value(raw,missing) OVER () FROM sample WHERE id=?", [2]),
    ("WITH q(i) AS (VALUES (?)) SELECT nth_value(i,rowid) OVER () FROM q", [2]),
    ("SELECT lag(raw,?) OVER (ORDER BY id) FROM sample", ["1"]),
    ("SELECT lead(raw,?) OVER (ORDER BY id) FROM sample", [b"0"]),
    ("SELECT lag(s,?,missing) OVER (ORDER BY id) FROM sample", [1]),
    ("SELECT lead(missing) OVER (ORDER BY id) FROM sample WHERE id=?", [0]),
    ("SELECT lead(id,?,0,1) OVER (ORDER BY id) FROM sample", [2]),
    ("WITH q(i) AS (VALUES (?)) SELECT lag(i,rowid) OVER (ORDER BY i) FROM q", [1]),
    ("SELECT id,min(b) OVER (),max(n) OVER (ORDER BY missing) FROM sample WHERE id=?", [0]),
    ("SELECT id,rank() OVER (ORDER BY id) FROM sample WHERE id=? ORDER BY count(*) OVER missing", [0]),
    ("SELECT min(n) OVER w,max(n) OVER v FROM sample WHERE id=? WINDOW w AS (ORDER BY id),"
     "v AS (ORDER BY n ROWS -1 PRECEDING)", [0]),
    ("SELECT ntile(?) OVER (ORDER BY id) FROM sample", [4]),
    ("SELECT ntile(0) OVER (ORDER BY id) FROM sample WHERE id=?", [1]),
    ("SELECT ntile(9223372036854775808) OVER (ORDER BY id) FROM sample WHERE id=?", [1]),
    ("SELECT ntile(id) OVER (ORDER BY id) FROM sample WHERE id=?", [1]),
    ("SELECT cume_dist(?) OVER (ORDER BY id) FROM sample", [1]),
    ("SELECT sum(n) OVER (ORDER BY id ROWS UNBOUNDED FOLLOWING) FROM sample WHERE id=?", [0]),
    ("SELECT count(*) OVER (ORDER BY n RANGE UNBOUNDED PRECEDING EXCLUDE TIES) FROM sample WHERE id=?", [0]),
    ("SELECT max(n) OVER (ORDER BY n GROUPS BETWEEN UNBOUNDED PRECEDING AND ? FOLLOWING) FROM sample", [1]),
    ("SELECT rank() OVER w FROM sample WHERE id=? WINDOW w AS (ORDER BY n ROWS BETWEEN UNBOUNDED PRECEDING)", [0]),
    ("SELECT id FROM sample WHERE id=? ORDER BY max(n) OVER (),2", [0]),
    ("SELECT id FROM sample WHERE id=? ORDER BY rank() OVER w", [0]),
    ("SELECT DISTINCT id FROM sample WHERE id=? ORDER BY count(*) OVER ()", [0]),
    ("SELECT DISTINCT insensitive,max(n) OVER () FROM sample WHERE id=?", [0]),
    ("WITH q(i) AS (VALUES (?)) SELECT i FROM q ORDER BY max(rowid) OVER ()", [1]),
    ("WITH q(a,b) AS (VALUES (?)) SELECT a FROM q", [1]),
    ("WITH q(a) AS (VALUES (?,?)) SELECT a FROM q", [1, 2]),
    ("WITH q(a,A) AS (VALUES (?,?)) SELECT a FROM q", [1, 2]),
    ("WITH q(v) AS (VALUES (?)) SELECT v,count(*) OVER (ORDER BY rowid) FROM q", [1]),
    ("WITH q(v) AS (VALUES (?)) SELECT max(rowid) OVER () FROM q", [1]),
    ("WITH q(v) AS (VALUES (?)) SELECT column1 FROM q", [1]),
    ("SELECT sum(id) OVER (),count(*) FROM (SELECT id FROM sample WHERE id=?)", [0]),
    ("SELECT rank() OVER w FROM sample WHERE id=? WINDOW z AS (ORDER BY n)", [0]),
    ('SELECT rank() OVER w FROM sample WHERE id=? WINDOW "w" AS (ORDER BY id)', [0]),
    ("SELECT max(insensitive) OVER w FROM sample WHERE id=? WINDOW w AS (ORDER BY n ROWS CURRENT ROW)", [0]),
    ("SELECT min(trimmed) OVER (ORDER BY n ROWS ? PRECEDING) FROM sample", [2]),
    ("SELECT id AS k,rank() OVER w FROM sample WHERE id=? WINDOW w AS (ORDER BY k)", [0]),
    ("SELECT sum(n) OVER (ORDER BY n ROWS BETWEEN ? PRECEDING AND CURRENT ROW) FROM sample", [-1]),
    ("SELECT count(DISTINCT raw) OVER () FROM sample WHERE id=?", [0]),
    ("SELECT min(DISTINCT raw) OVER () FROM sample WHERE id=?", [0]),
    ("SELECT min(insensitive) OVER () FROM sample WHERE id=?", [0]),
    ("SELECT rank(?) OVER (ORDER BY id) FROM sample", [1]),
    ("SELECT rank() OVER (ORDER BY id) AS r,dense_rank() OVER (ORDER BY id) AS d FROM sample WHERE d=?", [1]),
    ("SELECT " + ",".join(["max(n) OVER ()"]*17) + " FROM sample WHERE id=?", [0]),
    ("SELECT row_number() OVER (ORDER BY ?) FROM sample", [1]),
    ("SELECT row_number() OVER (ORDER BY n) AS pos FROM sample WHERE pos=?", [1]),
    ("SELECT row_number() OVER (PARTITION BY raw ORDER BY n ROWS ? PRECEDING EXCLUDE TIES) FROM sample", [1]),
    ("SELECT row_number() OVER (ORDER BY n),count(*) FROM sample WHERE n>?", [0]),
    ("SELECT json_extract(?,?,?)", ["{}", "$", b"$.x"]),
    ("SELECT json_extract(?,?,?)", ["bad", None, "$"]),
    ("SELECT json_extract(doc,?,?) FROM documents", ["$.a", "$["]),
    ("SELECT json_extract(doc,?,?),count(*) FROM documents GROUP BY json_extract(doc,?,?)",
     ["$.a", "$.b", "$.b", "$.a"]),
    ("SELECT json_extract(doc" + ",?"*17 + ") FROM documents", ["$"]*17),
    ("SELECT ? -> ?", ['{"1":0}', "1"]),
    ("SELECT doc ->> ? FROM documents", ["01"]),
    ("SELECT ? -> ?", ["[]", -1]),
    ("SELECT ? ->> ?", ["[]", b"0"]),
    ("SELECT ? -> ?", ["bad", None]),
    ("SELECT doc -> ? ->> ? FROM documents", ["a", "$[x]"]),
    ("SELECT doc ->> ? -> ? FROM documents", ["a", 0]),
    ("SELECT doc -> ?,count(*) FROM documents GROUP BY doc ->> ?", ["a", "a"]),
    ("SELECT json_extract(?,?)", [r'"\ud800"', "$"]),
    ("SELECT json_extract(?,?)", ['{"a":1,"b":}', "$.a"]),
    ("SELECT json_extract(?,?)", ["[]", "a"]),
    ("SELECT json_extract(?,?)", ["1e999", "$"]),
    ("SELECT json_extract(?,0)", ["[]"]),
    ("SELECT json(?)", [b"[]"]),
    ("SELECT json_valid(?)", [b"[]"]),
    ("SELECT json_type(?,?)", ["[]", "$[-1]"]),
    ("SELECT json_array_length(?,?)", ["[]", 0]),
    ("SELECT json_type(?,?)", ['{"a":1,"b":}', "$.a"]),
    ("SELECT json_type(doc,?) FROM documents WHERE id>?", ["$.a"]),
    ("SELECT json_type(doc,?) FROM (SELECT doc FROM documents WHERE id=?)", [3, "$.a"]),
    ("SELECT json_type(doc,?),count(*) FROM documents GROUP BY json_type(doc,?)", ["$.a", "$.b"]),
    ("SELECT id FROM names WHERE label LIKE concat(label,?)", [b"%"]),
    ("SELECT id FROM names WHERE label GLOB concat(?,label)", [1]),
    ("SELECT id FROM names WHERE glob(concat(?,label),label)", ["雪"*16667]),
    ("SELECT id FROM names WHERE label GLOB concat(?,label,label)", ["?"]),
    ("SELECT id FROM names WHERE like(id,label)=?", [1]),
    ("SELECT id FROM prices WHERE id=-9223372036854775808.0 LIMIT ?", [1]),
    ("SELECT id FROM prices WHERE amount>1.3x LIMIT ?", [1]),
    ("SELECT id FROM prices WHERE amount<1e999 LIMIT ?", [1]),
    ("SELECT id FROM names WHERE label>1.5 LIMIT ?", [1]),
    ("SELECT id FROM prices WHERE id BETWEEN ? AND 1.5e+", [1]),
    ("SELECT glob(?,label) FROM names", [b"*"]),
    ("SELECT glob(?,label) FROM names", ["雪"*16667]),
    ("SELECT id FROM names WHERE glob(?,label)", [1]),
    ("SELECT id FROM names WHERE like(?,label,?)", ["%", "!!"]),
    ("SELECT label LIKE ? AS hit,count(*) FROM names GROUP BY like(?,label)", ["a%", "b%"]),
    ("SELECT ifnull(?,?) FROM names", [1]),
    ("SELECT ifnull(label,?) FROM names", [1, 2]),
    ("SELECT coalesce(?,unbound) FROM names", ["given"]),
    ("SELECT coalesce(label,id,?) FROM names", [None]),
    ("SELECT ifnull(label,?) AS x FROM names ORDER BY x", [""]),
    ("SELECT coalesce(1,?,?) FROM names", ["unused"]),
    ("SELECT ? / count(*) FROM sample", [b"3"]),
    ("SELECT ? & count(*) FROM sample", ["1"]),
    ("SELECT ? - count(*) FROM sample WHERE id>?", [1]),
    ("SELECT ? + count(*) * 2 FROM sample", [2]),
    ("SELECT id FROM names a JOIN names b USING(id) JOIN sample c ON c.id=a.id WHERE c.id=?", [2]),
    ("SELECT * FROM sample a JOIN names b ON c.id=a.id JOIN names c ON c.id=?", [1]),
    ("SELECT * FROM names a JOIN names b USING(id) JOIN names c USING(id) "
     "JOIN names d USING(id) JOIN names e USING(id) WHERE id=?", [1]),
    ("SELECT * FROM names a JOIN names b USING(id) LEFT JOIN names c ON a.id=c.id+?", ["1"]),
    ("SELECT * FROM sample x JOIN sample y USING(id,insensitive) WHERE id=?", [0]),
    ("SELECT id FROM names WHERE id=? ORDER BY label NULLS", [0]),
    ("SELECT raw FROM sample WHERE id>=? ORDER BY NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,id", [0]),
    ("SELECT id FROM (SELECT id FROM sample LIMIT ?) ORDER BY NULL NULLS FIRST DESC", [3]),
    ("VALUES (?), (?,?)", [1, 2, 3]),
    ("VALUES (?), (?)", [1]),
    ("SELECT column2 FROM (VALUES (?))", [3]),
    ("SELECT ? -- comment\nSELECT 2", [1]),
    ("SELECT ? AS v -- extra ?", [1, 2]),
    ("SELECT * FROM (VALUES (?),(?)) q JOIN names n ON n.id=q.column1", [1, "3"]),
    ("SELECT id FROM names WHERE CASE WHEN id=? THEN ? ELSE 1 END", [2, b"1"]),
    ("SELECT id FROM names WHERE CASE WHEN id=? THEN 1 WHEN id=? THEN ? ELSE 0 END", [2, 3]),
    ("SELECT id FROM sample WHERE CASE insensitive WHEN ? THEN 1 END", ["X"]),
    ("SELECT id FROM names WHERE CASE id WHEN ? THEN 1 END", ["1"]),
    ("SELECT id FROM names WHERE CASE WHEN id=? THEN id ELSE 0 END", [3]),
    ("SELECT json_group_array(raw ORDER BY insensitive) FROM sample WHERE id>?", [1]),
    ("SELECT json_group_array(DISTINCT insensitive) FROM sample WHERE id>?", [1]),
    ("SELECT json_group_object(CAST(id AS INTEGER),raw) FROM sample WHERE id>?", [1]),
    ("SELECT json_group_array(json_object(?,label)) FROM names", ["k"]),
    ("SELECT json_group_array(label,?) FROM names", [","]),
    ("SELECT id FROM (SELECT id FROM (SELECT id FROM names WHERE id>?) LIMIT ?) LIMIT ?", [3, 2]),
    ("SELECT id FROM (SELECT label FROM (SELECT id,label FROM names LIMIT ?))", [2]),
    ("WITH x AS (SELECT id FROM names LIMIT ?), y AS (SELECT id FROM x) SELECT x.id FROM y", [2]),
    ("WITH x AS (SELECT id FROM names LIMIT ?), y AS (SELECT * FROM y) SELECT * FROM y", [2]),
    ("SELECT * FROM names JOIN (SELECT id FROM sample WHERE id=?) q ON names.id=q.rowid", [1]),
    ("SELECT * FROM names JOIN (SELECT id FROM sample WHERE id=?) q USING(id)", []),
    ("SELECT * FROM (SELECT id FROM sample LIMIT ?) q JOIN names USING(id)", ["3"]),
    ("SELECT * FROM names JOIN (SELECT id,id FROM sample LIMIT ?) q USING(id)", [2]),
    ("SELECT * FROM names n JOIN (SELECT insensitive AS label FROM sample WHERE id>?) q USING(label)", [0]),
    ("WITH x AS (SELECT id FROM sample WHERE id=?) SELECT * FROM x a JOIN x b ON a.id<b.id", [2]),
    ("SELECT count(*) FROM (SELECT id FROM names WHERE id>?) GROUP BY rowid", [1]),
    ("SELECT id FROM (SELECT * FROM names) q GROUP BY id ORDER BY names.id LIMIT ?", [1]),
    ("SELECT count(*) FROM (SELECT insensitive FROM sample WHERE id>?) GROUP BY insensitive", [0]),
    ("SELECT label,count(*) FROM (SELECT * FROM names) GROUP BY id HAVING label>? LIMIT ?", [1, 2]),
    ("SELECT label FROM (SELECT * FROM names) GROUP BY label HAVING count(*)>?", ["1"]),
    ("SELECT label=? FROM names", [7]),
    ("SELECT insensitive=? FROM sample", ["A"]),
    ("SELECT count(*) FROM sample GROUP BY trimmed=?", ["A"]),
    ("SELECT raw=? FROM sample GROUP BY raw=?", ["a", b"a"]),
    ("SELECT raw=? FROM sample GROUP BY raw<>?", ["a","a"]),
    ("SELECT raw=? FROM sample GROUP BY 1 ORDER BY raw=?", ["a","b"]),
    ("SELECT id FROM sample WHERE length(raw)>?", ["1"]),
    ("SELECT id FROM sample WHERE length(raw)=?", [b"1"]),
    ("SELECT length(s) FROM sample GROUP BY length(b)", []),
    ("SELECT sum(rowid) FROM (SELECT id FROM names WHERE id>?)", [0]),
    ("SELECT min(insensitive) FROM (SELECT * FROM sample WHERE id>?)", [0]),
    ("SELECT avg(k) FROM (SELECT k FROM prices LIMIT ?) HAVING avg(k)>?", [3]),
    ("SELECT id,min(k),max(amount) FROM prices WHERE k>=?", [1]),
    ("SELECT id,min(k),min(k) FILTER (WHERE id>?) FROM prices", [1]),
    ("SELECT k,id,max(amount) FROM prices GROUP BY k ORDER BY min(k) LIMIT ?", [2]),
    ("SELECT length(avg(id)) FROM names WHERE id>?", [2]),
    ("SELECT concat(count(*),' items') AS label FROM sample HAVING label>?", [3]),
    ("SELECT id FROM sample INDEXED BY bytes WHERE length(raw)>?", [3]),
    ("SELECT id AS size FROM sample WHERE sample.size>?", [2]),
    ("SELECT n+1 AS adjusted FROM sample WHERE adjusted=?", [2]),
    ("SELECT count(*) AS total FROM sample WHERE total>?", [1]),
    ("SELECT count(*) AS n FROM sample GROUP BY id HAVING n>?", [1]),
    ("SELECT count(*)>? FROM names", ["1"]),
    ("SELECT count(*)+? FROM sample", ["1"]),
    ("SELECT sum(n)/count(*) FROM sample HAVING sum(n)*?>?", [b"2", 1]),
    ("SELECT n,count(*)+sum(n) FROM sample GROUP BY n ORDER BY 3", []),
    ("SELECT sum(n)+count(?) FROM sample", [1]),
    ("SELECT -count(*)+? FROM sample", ["2"]),
    ("SELECT count(*) FROM sample HAVING count(*)>? AND avg(id)>?", [0, "1"]),
    ("SELECT total(id) FROM sample HAVING total(id)>? OR count(*)>?", [0, "1"]),
    ("SELECT round(avg(id),?) FROM sample", [1]),
    ("SELECT n FROM sample GROUP BY n ORDER BY ? * count(*)", ["2"]),
    ("SELECT n FROM sample GROUP BY n ORDER BY ? * count(*)", [None]),
    ("SELECT n FROM sample GROUP BY n ORDER BY ? * count(*),2", [-1]),
    ("SELECT n FROM sample GROUP BY n ORDER BY length(group_concat(id)) AS size LIMIT ?", [3]),
    # The input column s wins over the output alias in HAVING.
    ("SELECT n,total(id) AS s FROM sample GROUP BY n HAVING s>? AND count(*)=?", [2, 1]),
    ("SELECT max(n)+ -n FROM sample WHERE id>?", [1]),
    ("SELECT x.id FROM names x LEFT JOIN names y ON x.id=y.id AND y.id>?", ["3"]),
    ("SELECT x.id FROM names x JOIN names y ON x.id>y.id OR y.id=?", []),
    ("SELECT x.id FROM names x JOIN names y ON x.id=y.id OR id=?", [1]),
    ("SELECT id FROM sample WHERE id>raw AND id>?", [2]),
    ("SELECT id FROM sample WHERE s=insensitive", []),
    ("SELECT x.id FROM sample x JOIN names y WHERE x.id=id AND y.id>?", [2]),
    ("SELECT id FROM names WHERE NOT (id=?)", ["1"]),
    ("SELECT id FROM names WHERE NOT (id=? OR)", [1]),
    ("SELECT id FROM names WHERE label GLOB ?", [1]),
    ("SELECT id FROM names WHERE label GLOB ?", ["?"*50001]),
    ("SELECT id FROM names WHERE label GLOB ? ESCAPE '!'", ["*"]),
    ("SELECT cast(? AS TEXT)", [1]),
    ("WITH q AS (SELECT insensitive FROM sample) SELECT * FROM q WHERE insensitive=?", ["a"]),
    ("SELECT DISTINCT insensitive FROM (SELECT * FROM sample WHERE id>?)", [1]),
    ("SELECT raw FROM (SELECT raw,id FROM sample WHERE id<?) ORDER BY id,2", [3]),
    ("SELECT id FROM (SELECT id FROM sample WHERE id<?) q ORDER BY sample.id", [3]),
    ("SELECT * FROM (SELECT id FROM sample WHERE id>?) WHERE id>? LIMIT ?", [1, 2]),
    ("SELECT id FROM (SELECT id FROM sample) q WHERE q.id=? LIMIT ?", ["1", 1]),
    ("WITH q AS (SELECT id FROM sample) SELECT * FROM q WHERE missing=?", [2]),
    ("SELECT CASE WHEN ? THEN 1 ELSE ? END", [1]),
    ("SELECT coalesce(1, ?)", []),
    ("SELECT ifnull(?, ?, ?)", [1, 2, 3]),
    ("SELECT x.id FROM sample x WHERE x.n IN (SELECT id FROM names y WHERE y.id=x.n OR y.id=?)", [1]),
    ("SELECT x.id FROM sample x WHERE x.n IN (SELECT id FROM names y WHERE y.label=x.s)", []),
    ("SELECT x.id FROM sample x JOIN names y ON y.id=x.id+?", ["1"]),
    ("SELECT x.id FROM sample x JOIN names y ON y.id=x.n+?", [1]),
    ("SELECT x.id FROM names x WHERE EXISTS (SELECT 1 FROM sample y WHERE y.s=x.label)", []),
    ("SELECT x.id FROM names x WHERE EXISTS (SELECT 1 FROM sample y WHERE y.id=x.id OR y.id=?)", [3]),
    ("SELECT x.id FROM names x WHERE NOT EXISTS (SELECT 1 FROM sample y WHERE y.n=x.id AND y.n=?)", ["1"]),
    ("SELECT count(n) FROM sample INDEXED BY words WHERE raw=?", ["7"]),
    ("SELECT max(n) FROM sample INDEXED BY words WHERE s IN (?,?)", ["7", "8"]),
    ("SELECT group_concat(s ORDER BY insensitive) FROM sample WHERE n=?", [0]),
    ("SELECT string_agg(s,missing ORDER BY id) FROM sample", []),
    ("SELECT x.id FROM names x JOIN sample y ON x.label=y.insensitive", []),
    ("SELECT x.id FROM names x JOIN sample y ON x.label=y.b", []),
    ("SELECT * FROM names JOIN sample USING(label)", []),
    ("SELECT upper(label) AS name FROM names ORDER BY name", []),
    ("SELECT lower(x.label) FROM (SELECT label FROM names) y", []),
    ("SELECT concat(label,id) FROM names WHERE id=?", [1]),
    ("SELECT id FROM names WHERE label LIKE ?", [b"A"]),
    ("SELECT id FROM (SELECT id FROM names WHERE id=?)", ["1"]),
    ("WITH c AS (SELECT id FROM names) SELECT missing FROM c", []),
    ("SELECT id FROM names WHERE label LIKE ?", [1]),
    ("SELECT id FROM sample WHERE insensitive=?", ["A"]),
    ("SELECT id FROM sample WHERE trimmed=?", ["a "]),
    ("SELECT id FROM sample WHERE id=?", ["1"]),
    ("SELECT id FROM sample WHERE n=?", [b"1"]),
    ("SELECT id FROM sample WHERE s=?", [7]),
    ("SELECT n FROM sample INDEXED BY bytes WHERE raw<>?", ["a\0b"]),
    ("SELECT id FROM sample WHERE raw BETWEEN ? AND ?", ["a", "z"]),
    ("SELECT id FROM sample WHERE raw=?", [None, "extra"]),
    ("SELECT id FROM sample WHERE id IN (?)", ["1"]),
    ("SELECT id FROM sample WHERE id IN (" + ",".join("?"*164) + ")", [1]*163 + ["1"]),
    ("SELECT id FROM sample WHERE s NOT IN (?)", [1]),
    ("SELECT id FROM sample LIMIT ?", ["1"]),
    ("SELECT id FROM sample LIMIT ?", [None]),
    ("SELECT id FROM sample LIMIT coalesce(?,?)", [None, None]),
    ("SELECT id FROM sample LIMIT ifnull(?,?)", ["1", 2]),
]


# A literal restriction and a bound-value restriction may have identical messages.
FAILURES = [
    ("PRAGMA table_info(t)", [1], "RSQL_BIND"),
    ("PRAGMA table_info(?)", ["t"], "RSQL_SQL"),
    ("PRAGMA table_xinfo(t); DELETE FROM t", [], "RSQL_SQL"),
    ("PRAGMA journal_mode=WAL", [], "RSQL_SQL"),
    ("SELECT ?0", [1], "RSQL_SQL"),
    ("SELECT ?32767", [], "RSQL_SQL"),
    ("SELECT ?" + "9"*100, [], "RSQL_SQL"),
    ("SELECT ?2", [1], "RSQL_BIND"),
    ("SELECT ?1,?1", [1, 2], "RSQL_BIND"),
    ("SELECT ?2,?1,?", [1, 2], "RSQL_BIND"),
    ("SELECT id FROM t WHERE s LIKE ? ESCAPE '' LIMIT 0", ["%"], "RSQL_SQL"),
    ("SELECT id FROM t WHERE s NOT LIKE ? ESCAPE ? LIMIT 0", ["%", "\0"], "RSQL_BIND"),
    ("SELECT s LIKE NULL ESCAPE ? FROM t LIMIT 0", ["雪雪"], "RSQL_BIND"),
    ("SELECT like(?,s,?) FROM t LIMIT 0", ["%", ""], "RSQL_BIND"),
    ("SELECT s BETWEEN ? AND 2 FROM t LIMIT 0", ["A"], "RSQL_SQL"),
    ("SELECT s BETWEEN ? AND ? FROM t LIMIT 0", ["A", 2], "RSQL_BIND"),
    ("SELECT s NOT BETWEEN x'41' AND ? FROM t LIMIT 0", ["B"], "RSQL_SQL"),
    ("SELECT s NOT BETWEEN ? AND 'B' FROM t LIMIT 0", [b"A"], "RSQL_BIND"),
    ("SELECT s>=? FROM (SELECT s FROM t) q LIMIT 0", [0], "RSQL_BIND"),
    ("SELECT s BETWEEN ? AND x'42' FROM (SELECT s FROM t) q LIMIT 0", [None], "RSQL_SQL"),
    ("SELECT sum(s BETWEEN ? AND ?) FROM t LIMIT 0", ["CA", b"WA"], "RSQL_BIND"),
    ("SELECT id FROM t ORDER BY s NOT BETWEEN ? AND 1 LIMIT 0", [""], "RSQL_SQL"),
    ("SELECT n IN (?, '2') FROM t LIMIT 0", [1], "RSQL_SQL"),
    ("SELECT n IN (1, ?) FROM t LIMIT 0", ["2"], "RSQL_BIND"),
    ("SELECT n NOT IN (" + "1,"*63 + "?) FROM (SELECT n FROM t) q LIMIT 0", [b"2"], "RSQL_BIND"),
    ("SELECT n NOT IN (" + "1,"*62 + "?, '2') FROM t LIMIT 0", [1], "RSQL_SQL"),
    ("SELECT n BETWEEN ? AND 2 FROM t LIMIT 0", ["1"], "RSQL_BIND"),
    ("SELECT n BETWEEN '1' AND 2 FROM t LIMIT 0", [], "RSQL_SQL"),
    ("SELECT n NOT BETWEEN NULL AND ? FROM (SELECT n FROM t) q LIMIT 0", [b"2"], "RSQL_BIND"),
    ("SELECT n NOT BETWEEN NULL AND x'32' FROM (SELECT n FROM t) q LIMIT 0", [], "RSQL_SQL"),
    ("SELECT lag(id*?,1,id+1) OVER (ORDER BY id) FROM t", ["2"], "RSQL_BIND"),
    ("SELECT lag(id*'2',1,id+?) OVER (ORDER BY id) FROM t", [1], "RSQL_SQL"),
    ("SELECT lead(id,?/2.0) OVER (ORDER BY id) FROM t", [3], "RSQL_BIND"),
    ("SELECT lead(id,3/2.0) OVER (ORDER BY id) FROM t", [], "RSQL_SQL"),
    ("SELECT sum(id) OVER (ORDER BY id ROWS (1 - 2) PRECEDING) FROM t", [], "RSQL_SQL"),
    ("SELECT sum(id) OVER (ORDER BY id ROWS (? - 2) PRECEDING) FROM t", [1], "RSQL_BIND"),
    ("SELECT count(*) OVER (ORDER BY id ROWS '2ms' PRECEDING) FROM t", [], "RSQL_SQL"),
    ("SELECT count(*) OVER (ORDER BY id ROWS ? PRECEDING) FROM t", ["2ms"], "RSQL_BIND"),
    ("SELECT ? - lag(id) OVER (ORDER BY id) FROM t", ["2"], "RSQL_BIND"),
    ("SELECT '2' - lag(id) OVER (ORDER BY id) FROM t", [], "RSQL_SQL"),
    ("SELECT json_object(1,2)", [], "RSQL_SQL"),
    ("SELECT json_object(?,2)", [1], "RSQL_BIND"),
    ("SELECT json_array(x'41')", [], "RSQL_SQL"),
    ("SELECT json_array(?)", [b"A"], "RSQL_BIND"),
    ("SELECT json_object(?,x'41')", ["v"], "RSQL_SQL"),
    ("SELECT * FROM t LIMIT NULL", [], "RSQL_SQL"),
    ("SELECT * FROM t LIMIT ?", [None], "RSQL_BIND"),
    ("SELECT id FROM t LIMIT ?, NULL", [1], "RSQL_SQL"),
    ("SELECT id FROM t LIMIT 0, ?", [b"1"], "RSQL_BIND"),
    ("SELECT id FROM t LIMIT NULL OFFSET ?", [0], "RSQL_SQL"),
    ("SELECT id FROM t LIMIT 1 OFFSET ?", ["a"], "RSQL_BIND"),
    ("SELECT id FROM t WHERE id = ?", ["42"], "RSQL_BIND"),
    ("SELECT id < ? FROM t WHERE id<0", ["42"], "RSQL_BIND"),
    ("SELECT id < '42' FROM t WHERE id<0", [], "RSQL_SQL"),
    ("SELECT id FROM t ORDER BY s>=?", [1], "RSQL_BIND"),
    ("SELECT count(*) FROM t GROUP BY s>=1", [], "RSQL_SQL"),
    ("SELECT id FROM t WHERE id = ?", [], "RSQL_BIND"),
    ("SELECT id FROM t", [42], "RSQL_BIND"),
    ("SELECT id FROM missing", [], "RSQL_SQL"),
    ("SELECT missing FROM t", [], "RSQL_SQL"),
    ("DELETE FROM t", [], "RSQL_SQL"),
    ("SELECT * FROM t WHERE s = 5", [], "RSQL_SQL"),
    ("SELECT * FROM t WHERE s = ?", [5], "RSQL_BIND"),
]


PARALLEL_SQL = "SELECT id,s,b FROM samples WHERE id BETWEEN ? AND ? ORDER BY id"


def overlapping_cases(path):
    """Disjoint ranges on one snapshot, including an overflow value and embedded zeros."""
    with closing(sqlite3.connect(path)) as db:
        cases = []
        for first in (0, 128, 256, 384):
            params = [first, first + 4]
            cases.append((params, db.execute(PARALLEL_SQL, params).fetchall()))
        return cases
