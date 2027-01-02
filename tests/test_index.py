"""Physical index entries live on both interior and leaf pages."""
from contextlib import closing
import json
import sqlite3

from support import DatabaseCase, PAGE_SIZES, ROOT


class IndexTests(DatabaseCase):
    def compare_index(self, name, sql):
        with closing(sqlite3.connect(self.file)) as db:
            expected = [[{"hex": v.hex()} if isinstance(v, bytes) else v for v in row]
                        for row in db.execute(sql)]
        actual = [json.loads(line) for line in self.cli("--index", name).splitlines()]
        self.assertEqual(actual, expected)

    def test_unordered_group_index(self):
        # Swap adjacent leaf pointers within a key and across group boundaries.
        for i, reason in ((1, "rowids"), (2, "keys")):
            self.create("CREATE TABLE t(k); CREATE INDEX ix ON t(k);", 512,
                        [(1,), (2,), (2,), (3,)])
            image = bytearray(self.file.read_bytes())
            self.assertEqual(image[1024], 10)
            p = 1024 + 8 + 2*i
            image[p:p+4] = image[p+2:p+4] + image[p:p+2]
            self.file.write_bytes(image)
            extrema = "SELECT count(*),min(k),max(k) FROM t INDEXED BY ix WHERE k BETWEEN 1 AND 3"
            self.assertIn("unordered group " + reason, self.cli(extrema, error=True))
            ids = "SELECT count(DISTINCT rowid) FROM t INDEXED BY ix WHERE k BETWEEN 1 AND 3 AND rowid>99"
            self.assertIn("unordered group " + reason, self.cli(ids, error=True))
            for predicate in ("", "WHERE k BETWEEN 1 AND 3 AND rowid>99"):
                for expr in ("count(*)", "avg(DISTINCT rowid>1)", "max(rowid) FILTER (WHERE rowid<0)"):
                    sql = f"SELECT count(DISTINCT k) FILTER (WHERE rowid>99),{expr} FROM t INDEXED BY ix {predicate}"
                    self.assertIn("unordered group " + reason, self.cli(sql, error=True))
            for order in ("ASC", "DESC"):
                for predicate in ("", "WHERE k BETWEEN 1 AND 3", "WHERE k BETWEEN 1 AND 3 AND rowid>99"):
                    sql = f"SELECT k,count(*) FROM t {predicate} GROUP BY k ORDER BY k {order} LIMIT 1"
                    self.assertIn("unordered group " + reason, self.cli(sql, error=True))
                    distinct = sql.replace("count(*)", "count(DISTINCT k) FILTER (WHERE rowid>99)")
                    self.assertIn("unordered group " + reason, self.cli(distinct, error=True))

    def test_unordered_descending_summary(self):
        for i, part in ((0, "keys"), (1, "rowids")):
            self.create("CREATE TABLE t(k); CREATE INDEX ix ON t(k DESC)", 512, [(1,), (2,), (2,), (3,)])
            data = bytearray(self.file.read_bytes())
            pos = 1024 + 8 + 2*i
            data[pos:pos+4] = data[pos+2:pos+4] + data[pos:pos+2]
            self.file.write_bytes(data)
            sql = "SELECT count(DISTINCT k) FILTER (WHERE rowid>99) FROM t INDEXED BY ix"
            self.assertIn("unordered group " + part, self.cli(sql, error=True))
            extrema = "SELECT rowid,count(*),max(k) FROM t INDEXED BY ix WHERE k>=1"
            self.assertIn("unordered group " + part, self.cli(extrema, error=True))
            skipped = "SELECT max(k) FILTER (WHERE rowid>99) FROM t INDEXED BY ix WHERE k>=1"
            self.assertIn("unordered group " + part, self.cli(skipped, error=True))

    def test_nonunique_descending_index(self):
        ids = [-(2**63), *range(-500, 500), 2**63-1]
        self.create('CREATE TABLE t(id INTEGER PRIMARY KEY, category, sub);'
                    'CREATE INDEX "By category" ON t(category DESC, sub);', 512,
                    [(i, i % 7 if i % 3 else None, "雪" + str(i % 17)) for i in ids])
        self.assertEqual(self.file.read_bytes()[1024], 2)  # interior index
        self.compare_index("by category", "SELECT category, sub, id FROM t ORDER BY category DESC, sub, id")
        self.cli("--index", "missing", error=True)
        self.cli("--index", "t", error=True)

    def test_index_payload_boundaries(self):
        for page in PAGE_SIZES:
            with self.subTest(page=page):
                maximum = ((page - 12) * 64 // 255) - 23
                minimum = ((page - 12) * 32 // 255) - 23
                rows = []
                for n in [maximum, page - 4 + minimum, page - 4 + maximum]:
                    # Place the BLOB length near serial-type and overflow boundaries.
                    for delta in range(-6, 2):
                        rows.append((bytes([len(rows)]) * (n + delta),))
                self.create("CREATE TABLE t(b BLOB UNIQUE)", page, rows)
                self.compare_index("sqlite_autoindex_t_1", "SELECT b, rowid FROM t ORDER BY b, rowid")

    def test_without_rowid_and_its_secondary_index(self):
        self.create('''CREATE TABLE t(note TEXT, a INTEGER, b TEXT, PRIMARY KEY(b DESC,a)) WITHOUT ROWID;
                       CREATE INDEX idx ON t(a);''', 512,
                    [("n"*200, i % 4, str(i)) for i in range(100)])
        self.compare_index("t", "SELECT b, a, note FROM t ORDER BY b DESC, a")
        self.compare_index("idx", "SELECT a, b FROM t ORDER BY a, b DESC")
        self.cli("--scan", "t", error=True)

    def test_index_cycle_and_bad_cell(self):
        self.create("CREATE TABLE t(k); CREATE INDEX ix ON t(k);", 512,
                    [(str(i)*4,) for i in range(400)])
        data = bytearray(self.file.read_bytes())
        root = 1024
        self.assertEqual(data[root], 2)
        offset = int.from_bytes(data[root + 12:root + 14], "big")
        data[root + offset:root + offset + 4] = (3).to_bytes(4, "big")
        self.file.write_bytes(data)
        self.assertIn("repeated page", self.cli("--index", "ix", error=True))
        data[root + 12:root + 14] = b"\x00\x02"
        self.file.write_bytes(data)
        self.assertIn("invalid cell", self.cli("--index", "ix", error=True))


class NumericFilterTests(DatabaseCase):
    def compare(self, sql):
        with closing(sqlite3.connect(self.file)) as db:
            expected = [list(row) for row in db.execute(sql)]
        actual = [json.loads(line) for line in self.cli(sql).splitlines()]
        self.assertEqual(actual, expected)
        self.assertEqual([list(map(type, row)) for row in actual], [list(map(type, row)) for row in expected])

    def test_ordered_queue(self):
        # Turso indexed-by-no-where with a covering projection and an
        # explicit order. Include the integer alias and a non-key column.
        for declared in ("ASC", "DESC"):
            self.create(f'''CREATE TABLE "work list"(ticket INTEGER PRIMARY KEY, priority INTEGER, body TEXT);
                CREATE UNIQUE INDEX "pick next" ON "work list"(priority {declared});''', 512)
            query = 'SELECT priority,ticket FROM "work list" INDEXED BY "pick next" ORDER BY priority'
            self.compare(query)
            ids = [-2**63, *range(-180, 180), 2**63-1]
            with closing(sqlite3.connect(self.file)) as db, db:
                db.executemany('INSERT INTO "work list" VALUES(?,?,?)',
                               [(i, None if i % 5 == 0 else -1-i, str(i)) for i in ids])
            self.assertEqual(self.file.read_bytes()[1024], 2)  # Includes promoted priorities.
            for order in ("ASC", "DESC"):
                with self.subTest(declared=declared, order=order):
                    self.compare(f"{query} {order}")
                    self.compare(f"{query} {order} LIMIT 27 OFFSET 49")
                    self.compare(f"{query} {order} LIMIT 0")
                    self.compare(f"{query} {order} LIMIT 4 OFFSET 400")
                    self.compare(f"{query} {order}," + ("ticket" if order == declared else "ticket DESC"))

    def test_ordered_covering_ties(self):
        # The physical suffix is the signed rowid, even if a declared
        # column shadows its SQL spelling. A reverse walk flips both keys.
        ids = [-2**63, *range(-210, 210), 2**63-1]
        for declared in ("ASC", "DESC"):
            self.create(f'''CREATE TABLE t(rowid TEXT, id INTEGER PRIMARY KEY, k INTEGER);
                           CREATE INDEX ix ON t(k {declared});''', 512,
                        [(str(i), i, (None, 7, "雪", 1.25)[i % 4]) for i in ids])
            for order in ("ASC", "DESC"):
                tie = "ASC" if order == declared else "DESC"
                query = f"SELECT id,k,_rowid_ FROM t INDEXED BY ix ORDER BY k {order}"
                self.compare(query)
                self.compare(f"{query},oid {tie} LIMIT 150 OFFSET 15")
                self.compare(f"SELECT id FROM t INDEXED BY ix ORDER BY k {order},id {tie}")
                self.compare(f"SELECT k AS place FROM t INDEXED BY ix ORDER BY place {order}")
                self.cli(f"{query},id " + ("DESC" if tie == "ASC" else "ASC"), error=True)
            self.cli("SELECT rowid FROM t INDEXED BY ix ORDER BY k", error=True)

    def test_ordered_legacy_index(self):
        # SQLite honors DESC only in schema format 4. Create the index
        # after switching the closed table to format 3.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,v TEXT)", rows=[(2, 4, "x"), (3, 7, "y")])
        image = bytearray(self.file.read_bytes())
        image[44:48] = (3).to_bytes(4, "big")
        self.file.write_bytes(image)
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("CREATE INDEX ix ON t(k DESC)")
            db.execute("CREATE INDEX regular ON t(k)")
            self.assertEqual(db.execute("PRAGMA index_xinfo(ix)").fetchone()[3], 0)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        # With a descending comparator on ascending bytes the count was
        # two instead of one, the lookup missed 4 and max(k) returned 4.
        for sql in ("SELECT k,id FROM t INDEXED BY ix ORDER BY k DESC",
                    "SELECT k,id FROM t INDEXED BY ix WHERE k>=3 ORDER BY k DESC",
                    "SELECT count(*) FROM t INDEXED BY ix WHERE k=7",
                    "SELECT v FROM t INDEXED BY ix WHERE k=4",
                    "SELECT max(k) FROM t INDEXED BY ix WHERE k>1",
                    "SELECT k,count(*) FROM t INDEXED BY ix GROUP BY k ORDER BY k DESC"):
            with self.subTest(sql=sql):
                self.assertIn("schema format 4", self.cli(sql, error=True))
                self.compare(sql.replace("ix", "regular"))
        self.compare("SELECT id FROM t WHERE k IN (SELECT k FROM t INDEXED BY ix) ORDER BY id")

    def test_ordered_covering_limits(self):
        self.create('''CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, v TEXT COLLATE NOCASE);
                       CREATE INDEX ix ON t(k);
                       CREATE INDEX ix_text ON t(v);
                       CREATE INDEX ix_other ON t(k COLLATE RTRIM);
                       CREATE INDEX ix_pair ON t(k,id);
                       CREATE INDEX ix_partial ON t(k) WHERE k>0;
                       CREATE TABLE other(k);
                       CREATE INDEX ix_wrong ON other(k);''', rows=[(1, 2, "z"), (2, None, "A")])
        for idx in ("missing", "ix_other", "ix_text", "ix_pair", "ix_partial", "ix_wrong"):
            self.cli(f"SELECT k,id FROM t INDEXED BY {idx} ORDER BY k", error=True)
        self.cli("SELECT v FROM t INDEXED BY ix_text ORDER BY v", error=True)
        for sql in (
            "SELECT k,id FROM t INDEXED BY ix",
            "SELECT v FROM t INDEXED BY ix ORDER BY k",
            "SELECT k FROM t INDEXED BY ix WHERE id<5 ORDER BY k",
            "SELECT k FROM t INDEXED BY ix WHERE v='A' ORDER BY k",
            "SELECT count(*) FROM t INDEXED BY ix ORDER BY k",
            "SELECT * FROM (SELECT k FROM t INDEXED BY ix ORDER BY k)",
        ):
            self.cli(sql, error=True)
        for order in ("id", "k,v", "k,id,v", "k COLLATE NOCASE", "k NULLS LAST", "k DESC NULLS FIRST"):
            self.cli(f"SELECT k,id FROM t INDEXED BY ix ORDER BY {order}", error=True)

    def test_descending_ranges(self):
        # Entries with equal keys cross leaf and interior pages. Keep the
        # signed rowid suffix ascending in a forward physical walk.
        ids = [-(2**63), *range(-650, 650), 2**63-1]
        values = [None, -4, 2, 3, 3.0, 3, 3.0, 3.25, 4, "text"]
        rows = [(i, values[i % len(values)], str(i)) for i in ids]
        for size in (512, 4096):
            self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k,v); CREATE INDEX ix ON t(k DESC);", size, rows)
            self.assertEqual(self.file.read_bytes()[size*2], 2)
            for order in ("k DESC,id", "k,id DESC"):
                for where in ("k>=3", "k>3", "k<3", "k<=3", "k IS NOT NULL", "k IS NULL", "k=3",
                              "k BETWEEN 2 AND 4", "k BETWEEN 3 AND 3", "k IN (4,2,3,2,NULL)"):
                    for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                        sql = f"SELECT k,id FROM t {hint} WHERE {where} ORDER BY {order}"
                        with self.subTest(size=size, sql=sql):
                            self.compare(sql + " LIMIT 29 OFFSET 121")
                            self.compare(sql + " LIMIT 7 OFFSET 517")
                for where in ("k=3", "k IS NULL", "k IN (4,2,3,2,NULL)"):
                    self.compare(f"SELECT v,k,id FROM t INDEXED BY ix WHERE {where} ORDER BY {order} LIMIT 41 OFFSET 120")
            for where in ("k=3", "k IS NULL", "k IN (3)", "k IN (3,3)", "k BETWEEN 3 AND 3", "k>=3"):
                for order in ("k", "k DESC"):
                    self.compare(f"SELECT k,id FROM t INDEXED BY ix WHERE {where} ORDER BY {order} LIMIT 25")
            self.compare("SELECT k,id FROM t INDEXED BY ix WHERE k IN (4,3,2) ORDER BY k DESC,id")
            self.compare("SELECT count(*) FROM t INDEXED BY ix WHERE k>3")
            self.compare("SELECT v FROM t INDEXED BY ix WHERE k=3 ORDER BY id DESC LIMIT 9")
            self.compare("SELECT k,id FROM t WHERE k>=2 ORDER BY k,id LIMIT 10")
            for order in ("k,id", "k DESC,id DESC"):
                self.cli(f"SELECT k,id FROM t INDEXED BY ix WHERE k>=2 ORDER BY {order}", error=True)
            self.cli("SELECT v FROM t INDEXED BY ix WHERE k>=2 ORDER BY k DESC,id", error=True)

    def test_single_key_tie_direction(self):
        for direction in ("ASC", "DESC"):
            self.create(f"CREATE TABLE t(k); CREATE INDEX ix ON t(k {direction});", 512,
                        [(3.0,), (3,), (3.0,), (3,)])
            for where in ("k=3", "k IN (3)", "k IN (3,3)", "k BETWEEN 3 AND 3"):
                for order in ("ASC", "DESC"):
                    self.compare(f"SELECT k,rowid FROM t INDEXED BY ix WHERE {where} ORDER BY k {order} LIMIT 1")

    def test_descending_text_bounds(self):
        values = ["a", "b", "c", "z", None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT); CREATE INDEX ix ON t(k DESC);",
                    512, [(i, values[i % 5]) for i in range(-400, 400)])
        for order in ("k DESC,id", "k,id DESC"):
            for where in ("k BETWEEN 'a' AND 'c'", "k>'a' AND k<='z' AND id>=-100", "k IN ('z','a','b')"):
                self.compare(f"SELECT k,id FROM t INDEXED BY ix WHERE {where} ORDER BY {order} LIMIT 12 OFFSET 157")
        self.cli("SELECT k FROM t INDEXED BY ix WHERE k<='c' ORDER BY k COLLATE NOCASE", error=True)

    def test_text_interval(self):
        # The local bytes of these long keys are identical. Both endpoints
        # and an intervening key occur on interior pages as well as leaves.
        prefix = "雪" * 600
        keys = [None, "", "A", "a", "a ", "é", *[prefix + s for s in "ABCDE"], b"A"]
        ids = [-(2**63), *range(-119, 119), 2**63-1]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,v TEXT);"
                    "CREATE INDEX ix ON t(k); CREATE INDEX folded ON t(k COLLATE NOCASE)", 512,
                    [(i, keys[j % len(keys)], "payload") for j, i in enumerate(ids)])
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for lo, hi in (("", "a"), ("A", "A"), ("a", "A"), ("B", "C"), ("é", prefix),
                       (prefix+"B", prefix+"D"), (prefix+"C", prefix+"C"), (prefix+"C!", prefix+"D"),
                       (prefix+"D", prefix+"C"), (prefix+"E!", "🪐")):
            test = f"k BETWEEN '{lo}' AND '{hi}'"
            for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                source = f" FROM t {hint} WHERE {test}"
                with self.subTest(lo=lo[-2:], hi=hi[-2:], hint=hint):
                    self.compare("SELECT k,id" + source + " ORDER BY k,id")
                    self.compare("SELECT id,k" + source + " ORDER BY k DESC,id DESC LIMIT 19 OFFSET 8")
                    self.compare("SELECT count(*)" + source)
                    self.compare("SELECT k,count(*),min(id),max(id)" + source +
                                 " AND id>=-90 GROUP BY k ORDER BY k DESC")
        self.compare("SELECT k,id FROM t WHERE k BETWEEN '' AND 'é' ORDER BY k COLLATE NOCASE,id")
        self.compare("SELECT k,id FROM t WHERE k BETWEEN '' AND 'é' ORDER BY k COLLATE RTRIM,id")
        for sql in ("SELECT v FROM t INDEXED BY ix WHERE k BETWEEN 'A' AND 'a'",
                    "SELECT k FROM t INDEXED BY folded WHERE k BETWEEN 'A' AND 'a'",
                    "SELECT k FROM t INDEXED BY ix WHERE k NOT BETWEEN 'A' AND 'a'",
                    "SELECT k FROM t INDEXED BY ix WHERE k BETWEEN NULL AND 'a'"):
            self.cli(sql, error=True)

    def test_upper_text_interval(self):
        # Excluding a separator also excludes all its duplicates in
        # neighboring leaves. Include an empty key beside NULL and a BLOB.
        prefix = "雪" * 600
        keys = [None, "", "A", "A ", "a", "é", prefix, prefix+"a", prefix+"b", b"A"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT); CREATE INDEX ix ON t(k)", 512,
                    list(enumerate(keys*22, -110)))
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for end in ("", "A", "A ", "B", "é", prefix, prefix+"a", prefix+"aa", "🪐"):
            for op in ("<", "<="):
                for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                    source = f" FROM t {hint} WHERE k {op} '{end}'"
                    with self.subTest(end=end[-2:], op=op, hint=hint):
                        self.compare("SELECT id,k" + source + " ORDER BY k,id")
                        self.compare("SELECT k,id" + source + " ORDER BY k DESC,id DESC LIMIT 11 OFFSET 16")
                        self.compare("SELECT count(*)" + source)
                        self.compare("SELECT k,count(*),max(id)" + source + " AND id<93 GROUP BY k ORDER BY k")
        for test in ("k<NULL", "k<=NULL", "k>'A'", "k>='A'", "k BETWEEN NULL AND 'A'"):
            self.cli("SELECT k FROM t INDEXED BY ix WHERE " + test, error=True)

    def test_paired_text_bounds(self):
        # A local prefix cannot distinguish these separators. Reject an
        # entire duplicate run at either strict end, in both directions.
        prefix = "甲" * 560
        keys = [None, "", "A", "a", "a ", "é", prefix, prefix+"a", prefix+"b", b"A"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT); CREATE INDEX ix ON t(k)", 512,
                    list(enumerate(keys*22, -110)))
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for low, high in (("", "a"), ("A", "A"), ("a", "A"), (prefix, prefix+"b"), (prefix+"a", prefix+"a")):
            for left in (">", ">="):
                for right in ("<", "<="):
                    a, b = f"k{left}'{low}'", f"k{right}'{high}'"
                    for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
                        source = f" FROM t {hint} WHERE "
                        with self.subTest(low=low[-2:], high=high[-2:], ops=(left, right), hint=hint):
                            self.compare("SELECT k,id" + source + f"{a} AND {b} ORDER BY k,id")
                            self.compare("SELECT id,k" + source + f"({b}) AND ({a}) ORDER BY k DESC,id DESC "
                                         "LIMIT 13 OFFSET 16")
                            self.compare("SELECT count(*)" + source + f"{b} AND {a}")
                            self.compare("SELECT k,count(*),min(id)" + source +
                                         f"id>-92 AND {b} AND {a} GROUP BY k ORDER BY k")
                            self.compare("SELECT k,max(id)" + source +
                                         f"{a} AND {b} AND (id<0 OR id>70) GROUP BY k ORDER BY k DESC")

    def test_required_text_bounds(self):
        # Keep the non-adjacent terms in Turso's where-multiple-and
        # regression. No branch of an OR is itself a required bound.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,v TEXT); CREATE INDEX ix ON t(k)", 512,
                    [(i, k, v) for i, (k, v) in enumerate([(None, "a"), ("", "z"), ("A", None),
                                                           ("a", "a"), ("b", "X"), ("c", "z")]*4)])
        for test in ("k>='A' OR k<'c'", "NOT (k>='A' AND k<'c')", "(k>='A' AND k<'c') OR k IS NULL",
                     "(k>='A' OR id=1) AND k<'c'", "k>='A' AND (k<'c' OR id=5)", "k>='A' AND v<'c'",
                     "k>='A' AND k>'a'", "k<'c' AND k<='A'", "k>=NULL AND k<'c'", "k>='A' AND k<NULL",
                     "k>'A' AND id!=4 AND k<'c'", "k>='A' AND NOT k<'c'"):
            with self.subTest(test=test):
                self.compare(f"SELECT id,k FROM t WHERE {test} ORDER BY k,id")
                self.cli(f"SELECT id,k FROM t INDEXED BY ix WHERE {test} ORDER BY k,id", error=True)
        for clause in ("k>='A' AND k<'c' AND id>6", "k>='A' AND (k<'c' AND id>6)",
                       "(id>6 AND k>='A') AND k<'c'", "id>6 AND (k<'c' AND k>='A')"):
            self.compare(f"SELECT k,min(id),count(*) FROM t INDEXED BY ix WHERE {clause} GROUP BY k ORDER BY k")
        for order in ("k COLLATE NOCASE,id", "k COLLATE RTRIM,id", "k DESC,id", "id"):
            self.compare(f"SELECT k,id FROM t WHERE k>='A' AND k<'c' ORDER BY {order}")
        self.compare("SELECT v FROM t WHERE k>='A' AND k<'c' ORDER BY id")
        self.cli("SELECT v FROM t INDEXED BY ix WHERE k>='A' AND k<'c'", error=True)

    def test_text_range_rowids(self):
        # Like Turso's indexed-by-correlated-rowid-from-covering-index,
        # the smallest key has the larger ID. The index row has no table id
        # of its own. Read the signed suffix, including on spilled keys.
        prefix = "甲"*600
        keys = ["B", "A", "a", "é", prefix, prefix+"z", None, b"X"]
        ids = [-(2**63), *range(-118, 120), 2**63-1]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,v TEXT); CREATE INDEX ix ON t(k)", 512,
                    [(i, k, str(i)) for i, k in zip(ids, keys*30)])
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for test in ("k>='A' AND k<'雪' AND id!=1", "id>0 AND k BETWEEN 'A' AND '雪'",
                     "k>'B' AND k<='雪' AND (id<0 OR id>90)", "k<='é' AND NOT (id<0 OR id>20)",
                     f"k<='{prefix}z' AND k>'{prefix}' AND id!=0", "k<'雪' AND k>'A' AND id=NULL",
                     "k>='A' AND k<'雪' AND id NOT IN (3,7,NULL)", "k>='A' AND k<'雪' AND id=3",
                     "k>='A' AND k<'雪' AND id IN (3,7,7,NULL,-118,90)",
                     "k>='A' AND k<'雪' AND (id=3 OR id=-118)",
                     "k>='A' AND k<'雪' AND NOT (id=3 AND id>-4)",
                     "k>='A' AND k<'雪' AND (((id!=5 AND (id=5 OR TRUE)) OR FALSE) AND (id=6 OR FALSE))"):
            for hint in ("INDEXED BY ix", "NOT INDEXED", ""):
                with self.subTest(test=test[:20], hint=hint):
                    source = f" FROM t {hint} WHERE {test}"
                    self.compare("SELECT count(*)" + source)
                    self.compare("SELECT count(*)" + source + " LIMIT 1 OFFSET 1")
                    self.compare("SELECT id,k" + source + " ORDER BY k,id")
                    self.compare("SELECT k,id" + source + " ORDER BY k DESC,id DESC LIMIT 9 OFFSET 4")
        # An OR branch is not a required interval. The unpaired lower
        # bound explicitly rejects the stored BLOB on a table scan.
        for hint in ("", " INDEXED BY ix"):
            self.cli(f"SELECT k,id FROM t{hint} WHERE (k>='A' AND k<'雪') OR id=2 ORDER BY k,id", error=True)
        for suffix in (" AND v!='3' ORDER BY k,id", " AND id!=3 ORDER BY k,id DESC",
                       " AND id!=3 ORDER BY k COLLATE NOCASE,id", " AND id!=3 ORDER BY id"):
            query = "SELECT k,id FROM t{} WHERE k>='A' AND k<'雪'" + suffix
            self.compare(query.format(""))
            self.cli(query.format(" INDEXED BY ix"), error=True)
        self.cli("SELECT v FROM t INDEXED BY ix WHERE k>='A' AND k<'雪' AND id!=3 ORDER BY k,id", error=True)

    def test_glob_is_not_a_text_interval(self):
        # A BLOB sorts above every text endpoint. SQLite builds that
        # convert BLOBs for GLOB can still match its bytes. Skipping it
        # would silently turn a refusal into a wrong count.
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT); CREATE INDEX ix ON t(k)", 512,
                    [(1, "The Moon"), (2, b"The Moon"), (3, "The!"), (4, None)])
        for hint in ("", " NOT INDEXED", " INDEXED BY ix"):
            query = f"SELECT count(*) FROM t{hint} WHERE "
            self.compare(query + "k>='The ' AND k<'The!' AND id IN (1,2)")
        for hint in ("", " NOT INDEXED"):
            query = f"SELECT count(*) FROM t{hint} WHERE k GLOB 'The *' AND id IN (1,2)"
            self.assertIn("pattern matching requires stored text", self.cli(query, error=True))

    def test_text_range_bad_suffix(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT); CREATE INDEX ix ON t(k)", 512,
                    [(i, "A") for i in range(10, 19)])
        query = "SELECT count(*) FROM t INDEXED BY ix WHERE k>='A' AND k<'B' AND id IS NOT NULL"
        self.compare(query)
        # Slot 3 sits between the boundary probes. Give its signed rowid
        # the serial type of a one-byte BLOB and keep the payload length.
        data = bytearray(self.file.read_bytes())
        page = 1024
        self.assertEqual(data[page], 10)
        at = page + int.from_bytes(data[page+14:page+16], "big")
        self.assertEqual(data[at:at+6], bytes([5, 3, 15, 1, 65, 13]))
        data[at+3] = 14
        self.file.write_bytes(data)
        self.assertIn("invalid covering entry", self.cli(query, error=True))
        summary = "SELECT count(*),min(k),max(k) FROM t INDEXED BY ix WHERE k BETWEEN 'A' AND 'B'"
        self.assertIn("invalid covering entry", self.cli(summary, error=True))

    def test_text_range_shadowed_rowid(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k TEXT,rowid INTEGER); CREATE INDEX ix ON t(k)", 512,
                    [(2, "A", 9), (1, "B", None), (0, "B", 9)])
        for test in ("id!=2", "_rowid_!=2", "oid!=2"):
            self.compare(f"SELECT k,id FROM t INDEXED BY ix WHERE k>='A' AND k<'Z' AND {test} ORDER BY k,id")
        query = "SELECT k,id FROM t{} WHERE k>='A' AND k<'Z' AND rowid!=2 ORDER BY k,id"
        self.compare(query.format(""))
        self.cli(query.format(" INDEXED BY ix"), error=True)

    def test_real_bounds_on_rowids(self):
        ids = [-(2**63), -(2**63)+1, -2**53-1, -2**53, -2**53+1, *range(-60, 61),
               2**53-1, 2**53, 2**53+1, 2**63-2, 2**63-1]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, note TEXT)", 512, [(i, "v"*50) for i in ids])
        bounds = ("-1e99", "-9223372036854775808.0", "-9007199254740993.0", "-1.5", "-.1", "0.0",
                  "+0.5", "2.", "1.25e+1", "9007199254740992.0", "9007199254740993.0",
                  "9223372036854775808.0", "1e99")
        for bound in bounds:
            for op in ("<", "<=", "=", "!=", ">", ">="):
                cond = f"id {op} {bound}"
                if op == "=" and bound == "-9223372036854775808.0":
                    self.cli(f"SELECT id FROM t WHERE {cond}", error=True)
                    continue
                self.compare(f"SELECT id FROM t WHERE {cond} ORDER BY id DESC")
                self.compare(f"SELECT count(*) FROM t WHERE {cond}")
                self.compare(f"SELECT count(*) FROM t WHERE {cond} AND id!=-2")
                self.compare(f"SELECT count(*) FROM t WHERE NOT ({cond})")
        for lo in bounds[::2]:
            for hi in bounds[1::2]:
                self.compare(f"SELECT count(*) FROM t WHERE id BETWEEN {lo} AND {hi}")
                self.compare(f"SELECT id FROM t WHERE id NOT BETWEEN {lo} AND {hi} ORDER BY id LIMIT 3 OFFSET 1")
        for bad in ("1e", "7e+", "1e-1oops", "2.0.0", "1e999", "1.5+2", "1.e2a", "--2.0"):
            self.cli("SELECT id FROM t WHERE id=" + bad, error=True)

    def test_minimum_rowid_real_equality(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER)",
                    rows=[(-2**63,-2**63),(1,1)])
        x = "-9223372036854775808.0"
        # SQLite may run a rowid seek for equality but scan for OR 0.
        # Keep the disagreement out of accepted answers on both paths.
        for test in (f"id={x}",f"id=={x} OR 0",f"NOT id={x}",f"rowid IN ({x},1)"):
            self.cli("SELECT id FROM t WHERE " + test, error=True)
        self.cli(f"SELECT x FROM (SELECT id AS x FROM t) WHERE x={x}", error=True)
        self.cli(f"SELECT q.id FROM (SELECT id FROM t) q JOIN t USING(id) WHERE q.id={x}", error=True)
        self.compare("SELECT id FROM t WHERE id=-9223372036854775808")
        self.compare(f"SELECT id FROM t WHERE id BETWEEN {x} AND {x}")
        self.compare(f"SELECT id FROM t WHERE k={x}")

    def test_real_bounds_on_indexes(self):
        values = [None, -(2**63), -(2**53)-1, -2**53, -3, -1.5, 0, 0.5, 1, 1.25, 42, 42.5,
                  2**53, 2**53+1, 2**63-1, float(2**63), -1e200, "no", bytes(900), "345", "1abc", "雪"]
        for decl in ("INTEGER", "REAL", "NUMERIC(10,2)", "DECIMAL", ""):
            self.create(f"CREATE TABLE t(id INTEGER PRIMARY KEY,k {decl},note TEXT);CREATE INDEX ix ON t(k)",
                        512, [(i,k,str(i)) for i,k in enumerate(values*10)])
            self.assertEqual(self.file.read_bytes()[1024], 2)
            for cond in ("<.5", "<=-1.5", ">=-2.75", ">42.5", "BETWEEN -1.5 AND 1.25", "BETWEEN 1.0 AND 0",
                         "BETWEEN -9223372036854775808 AND 9223372036854775808.0",
                         "BETWEEN 9007199254740992.0 AND 9007199254740993", "=42.5", "=42.0",
                         "=9007199254740992.0", "=-9007199254740992.0", ">=9.223372036854776e18"):
                for hint in ("INDEXED BY ix", "NOT INDEXED"):
                    query = f"FROM t {hint} WHERE k {cond}"
                    self.compare(f"SELECT count(*) {query}")
                    self.compare(f"SELECT id {query} ORDER BY k DESC,id DESC LIMIT 31 OFFSET 2")
                    if cond.startswith("="):
                        self.compare(f"SELECT id,note,k {query} ORDER BY id")
                        self.compare(f"SELECT count(*),min(id),max(id) {query}")
            self.compare("SELECT id FROM t WHERE k<>1.25 AND NOT (k BETWEEN -1.0 AND 1) ORDER BY id")
            self.compare("SELECT id FROM t WHERE k NOT BETWEEN 99.5 AND -2 ORDER BY id")
            self.cli("SELECT id FROM t INDEXED BY ix WHERE k!=1.25", error=True)
            self.cli("SELECT id FROM t WHERE note>=1.25", error=True)

    def test_real_predicates_in_other_clauses(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,k NUMERIC);"
                    "INSERT INTO t VALUES (1,0.25),(2,1.5),(3,NULL),(4,0.5)")
        self.compare("SELECT k FROM (SELECT k FROM t) WHERE k>=0.5 ORDER BY k")
        self.compare("SELECT x.id,y.id FROM t x LEFT JOIN t y ON x.id=y.id AND y.k>0.49 "
                     "WHERE x.k<=1.5 ORDER BY x.id")
        self.compare("SELECT k,avg(id) AS m FROM t GROUP BY k HAVING m>=1.5 AND sum(id)<4.0 ORDER BY m")
        self.compare("SELECT avg(k) FROM t HAVING avg(k)>0.6")
        self.compare("SELECT id FROM t WHERE CASE WHEN k<.75 THEN 1 ELSE 0 END > .5 ORDER BY id")
        self.create("CREATE TABLE t(v DECIMAL(11,2),id INTEGER PRIMARY KEY) WITHOUT ROWID",
                    rows=[(None,1),(1.5,2),(2,3)])
        self.compare("SELECT id FROM t WHERE v BETWEEN 1.25 AND 1.75 ORDER BY id")
        self.compare("SELECT id FROM t WHERE id>1.25 AND v<2.0 ORDER BY id")

    def test_numeric_storage_classes(self):
        values = [None, -(2**63), -(2**53)-1, -3, -1.5, 0, 0.5, 1, 1.25, 2, 2**53, 2**53+1,
                  2**63-1, float(2**63), -1.0e200, "no", bytes(1800), "345", "1abc", "雪"]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, memo TEXT);"
                    "CREATE INDEX by_k ON t(k)", 512,
                    [(i, k, f"m{i}") for i, k in enumerate(values)])
        for condition in ("=0","=345", "=-3", "=9223372036854775807", "=-9223372036854775808",
                          "=9007199254740993", "BETWEEN -9223372036854775808 AND 9223372036854775807",
                          "BETWEEN -1 AND 1", "BETWEEN -2 AND 0", "BETWEEN 1 AND 2", "BETWEEN 3 AND 2"):
            with self.subTest(condition=condition):
                for projection in ("memo", "k,id", "count(*)"):
                    self.compare(f"SELECT {projection} FROM t NOT INDEXED WHERE k {condition} ORDER BY rowid")
                self.compare(f"SELECT id FROM t WHERE k {condition} ORDER BY id DESC LIMIT 2")
                self.compare(f"SELECT id, k FROM t INDEXED BY by_k WHERE k {condition} ORDER BY k")
                self.compare(f"SELECT count(*) FROM t INDEXED BY by_k WHERE k {condition}")

    def test_turso_multiple_rows(self):
        setup = ROOT / "third_party/turso/indexed-by-multiple-rows.sql"
        self.create(setup.read_text(), 512)
        self.compare("SELECT * FROM t14 INDEXED BY i14 WHERE a = 1")
        self.compare("SELECT rowid, a FROM t14 INDEXED BY i14 WHERE a=1 ORDER BY a")
        self.compare("SELECT a, rowid FROM t14 NOT INDEXED WHERE a=1")
        self.compare("SELECT count(*) FROM t14 WHERE a=1")

    def test_blob_literal_key(self):
        self.create("CREATE TABLE t(k,v); CREATE INDEX by_k ON t(k); "
                    "INSERT INTO t VALUES (x'00FF',1),(x'',0),('2',1),(x'32',NULL),(NULL,2)")
        for hint in ("", "INDEXED BY by_k", "NOT INDEXED"):
            for cond in ("k=X'00ff'", "k=x'' AND v=0", "k=x'32' AND v IS NULL"):
                self.compare(f"SELECT rowid FROM t {hint} WHERE {cond} ORDER BY rowid")
        for bad in ("x'00F'", "X'gg'", "x'雪'", "x'00'')'", "x'01", "x '00'"):
            self.cli(f"SELECT rowid FROM t WHERE k={bad}", error=True)

    def test_indexed_conjunction(self):
        setup = ROOT / "third_party/turso/indexed-by-multiple-rows.sql"
        self.create(setup.read_text(), 512)
        for query in (
            "SELECT rowid FROM t14 INDEXED BY i14 WHERE a=1 AND b=20",
            "SELECT count(*) FROM t14 INDEXED BY i14 WHERE b>10 AND a=1",
            "SELECT a,count(*) FROM t14 INDEXED BY i14 WHERE b=10 AND a=1 GROUP BY a",
            "SELECT a FROM t14 INDEXED BY i14 WHERE a=1 AND a=2",
        ):
            with self.subTest(sql=query):
                self.compare(query)

    def test_null_key_lookup(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, s TEXT, v INTEGER);"
                    "CREATE INDEX ix ON t(k)", 512,
                    [(i, i % 4 if i % 3 else None, "x" * (3000 if i % 17 == 0 else 3), i % 11)
                     for i in range(-600, 601)])
        for hint in ("", "INDEXED BY ix", "NOT INDEXED"):
            for fields, tail in (
                ("id,k,v", "k IS NULL ORDER BY id"),
                ("*", "k IS NOT DISTINCT FROM NULL ORDER BY id DESC LIMIT 7 OFFSET 301"),
                ("id", "k IS NULL ORDER BY v,id DESC LIMIT 5 OFFSET 2"),
                ("id,v", "k IS NULL AND v=3 ORDER BY id DESC LIMIT 8 OFFSET 4"),
                ("id,v", "k IS 2 AND NOT (v=3 OR id=2) ORDER BY id LIMIT 11 OFFSET 7"),
                ("id,v", "(v=2 OR v=4) AND k IS NOT DISTINCT FROM 2.0 ORDER BY id DESC"),
                ("id", "k ISNULL AND k IS NOT NULL ORDER BY id"),
                ("count(*),sum(v)", "k IS NULL"),
                ("v,count(*)", "k IS NULL GROUP BY v ORDER BY v"),
            ):
                self.compare(f"SELECT {fields} FROM t {hint} WHERE {tail}")
            window = (f"SELECT id,count(*) OVER (ORDER BY id) FROM t {hint} "
                      "WHERE k IS NULL ORDER BY id DESC LIMIT 3")
            if hint == "INDEXED BY ix":
                self.assertIn("window functions", self.cli(window, error=True))
            else:
                self.compare(window)
        for condition in ("k IS NOT NULL", "k IS FALSE", "k IS DISTINCT FROM 2", "NOT (k IS NULL AND v=1)",
                          "(k IS 1 OR v=3)", "(k IS NULL OR k IS 1) AND v>0"):
            self.cli(f"SELECT v FROM t INDEXED BY ix WHERE {condition}", error=True)
            self.compare(f"SELECT id,v FROM t WHERE {condition} ORDER BY id")

    def test_stale_null_key(self):
        self.create("CREATE TABLE t(k, v); CREATE INDEX ix ON t(k); INSERT INTO t VALUES(NULL, 'x')", 512)
        data = bytearray(self.file.read_bytes())
        cell = 512 + int.from_bytes(data[520:522], "big")
        self.assertEqual(data[cell:cell+6], bytes([4, 1, 3, 0, 15, 120]))
        # Serial type 8 occupies the same space as NULL but represents integer zero.
        data[cell+3] = 8
        self.file.write_bytes(data)
        for tail in ("k IS NULL", "k IS NULL AND (v='never' OR rowid=2) ORDER BY rowid LIMIT 1 OFFSET 1"):
            self.assertIn("index key mismatch", self.cli(f"SELECT v FROM t INDEXED BY ix WHERE {tail}", error=True))

    def test_lookup_residual_and_pagination(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, s TEXT, v REAL);"
                    "CREATE INDEX by_k ON t(k); CREATE INDEX by_s ON t(s)", 512,
                    [(i, i % 3, None if i % 7 == 0 else "song" + str(i % 9), i % 5 - 1.5)
                     for i in range(-900, 901)])
        for hint in ("", "INDEXED BY by_k", "NOT INDEXED"):
            for projection, tail in (
                ("id", "k=1 AND s IS NULL ORDER BY id DESC LIMIT 8 OFFSET 3"),
                ("id", "k=1 AND (s IS NULL OR id=4) ORDER BY id DESC LIMIT 8 OFFSET 3"),
                ("id,s", "(s IS NULL OR v<0) AND k=2 ORDER BY v,id LIMIT 17 OFFSET 4"),
                ("count(*)", "NOT (id>20 OR s='song1') AND k=1"),
                ("count(*)", "((k=2 AND id>0) OR v<1) AND k=1"),
                ("k,count(*)", "k=2 AND (id<0 OR s IS NULL) GROUP BY k"),
                ("id", "k=0 AND (v<0 OR v>1) AND id BETWEEN -45 AND 65 ORDER BY id"),
                ("id", "k=0 AND (v<0 OR v>1) AND id BETWEEN 5 AND 4 ORDER BY id"),
                ("id", "k=1 AND NOT (id>0 AND k=2) ORDER BY id ASC LIMIT 9"),
                ("*", "v>1 AND k=1 AND s GLOB 'song?' ORDER BY k,id DESC LIMIT 9 OFFSET 6"),
                ("count(*)", "k=1 AND s IS NOT NULL"),
                ("k,count(*)", "v>=0 AND k=2 GROUP BY k"),
                ("k,count(*) FILTER (WHERE k=id),sum(id) FILTER (WHERE id<0)", "k=1 GROUP BY k"),
                ("count(*) FILTER (WHERE k=1 AND s IS NULL)", "k=1"),
                ("count(*) FILTER (WHERE id<0)", "k=2 AND v>=0"),
                ("count(*) FILTER (WHERE s GLOB s),max(id) FILTER (WHERE length(s)>3)", "k=1"),
                ("count(*)", "v>2 AND k=1 AND k<2"),
                ("id,k", "k=1 AND k=2 ORDER BY id"),
                ("s,id", "k=2 AND v<1 ORDER BY s,id LIMIT 8 OFFSET 3"),
                ("id", "k=2 AND s IS NOT NULL ORDER BY id LIMIT 2 OFFSET 900"),
                ("id", "k=2 AND v IN (1.5,2.5,NULL) ORDER BY id ASC"),
            ):
                with self.subTest(hint=hint, query=tail):
                    self.compare(f"SELECT {projection} FROM t {hint} WHERE {tail}")
        for query in (
            "SELECT id FROM t INDEXED BY by_s WHERE k=1 AND s='song1' ORDER BY id DESC",
            "SELECT count(*) FILTER (WHERE s GLOB s),max(id) FILTER (WHERE length(s)>3) "
            "FROM t INDEXED BY by_s WHERE s='song1'",
            "SELECT id FROM t WHERE k=1 AND id>600 ORDER BY id",
            "SELECT id FROM t WHERE k=1 OR v>1 ORDER BY id",
            "SELECT id FROM t WHERE NOT (k=1 AND v>1) ORDER BY id",
            "SELECT id FROM t WHERE CASE WHEN k=1 THEN 0 ELSE 1 END=1 ORDER BY id",
            "SELECT id,count(*) FILTER (WHERE s IS NULL) OVER (ORDER BY id ROWS 1 PRECEDING) "
            "FROM t WHERE v<1 AND k=1 ORDER BY id DESC LIMIT 7 OFFSET 3",
        ):
            with self.subTest(sql=query):
                self.compare(query)
        for expr in ("k=1 OR v>1", "NOT (k=1 AND v>1)", "CASE WHEN k=1 THEN 0 ELSE 1 END=1",
                     "(k=1 OR k=2) AND v>1", "NOT (k=1 OR v<1) AND id>1",
                     "k=1 AND CASE WHEN k=2 THEN 0 ELSE 1 END",
                     "k IN (1,2) AND v<0", "k>1 AND v<0"):
            self.cli(f"SELECT id FROM t INDEXED BY by_k WHERE {expr}", error=True)

    def test_duplicate_separator_keys_and_direction(self):
        ids = [-(2**63), *range(-4500, 4500), 2**63-1]
        self.create('CREATE TABLE t(id INTEGER PRIMARY KEY, category INTEGER, label TEXT);'
                    'CREATE INDEX "by category" ON t(category ASC)', 512,
                    [(i, None if i % 13 == 0 else i % 31, "other") for i in ids])
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for condition in ("=0", "=14", "=30", "=-1", "=42", "BETWEEN 13 AND 17", "BETWEEN 6 AND 5"):
            with self.subTest(condition=condition):
                base = f'SELECT id, category, _rowid_ FROM t INDEXED BY "by category" WHERE category {condition}'
                for direction in ("ASC", "DESC"):
                    self.compare(f"{base} ORDER BY category {direction}")
                    self.compare(f"{base} ORDER BY category {direction} LIMIT 11")
                    self.compare(f"{base} ORDER BY category {direction}, id {direction} LIMIT 9")
                self.compare(f"SELECT count(*) FROM t WHERE category {condition}")
        self.compare("SELECT id FROM t WHERE category BETWEEN 5 AND 11 ORDER BY category DESC LIMIT 0")
        self.compare("SELECT id FROM t WHERE category=7 ORDER BY category ASC, id DESC LIMIT 12")
        self.compare("SELECT id FROM t WHERE category BETWEEN 1 AND 7 ORDER BY category, id DESC")
        self.cli('SELECT id FROM t INDEXED BY "by category" WHERE category BETWEEN 1 AND 7 '
                 'ORDER BY category, id DESC', error=True)
        self.compare("SELECT label FROM t WHERE category = 17 ORDER BY rowid LIMIT 10")
        self.compare("SELECT count(*) FROM t WHERE category=1 LIMIT 0")
        self.compare("SELECT count(*) FROM t WHERE category=1 LIMIT 1")

    def test_sparse_table_lookups(self):
        ids = [-(2**63), *range(-3000, 3000), 2**63-1]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, body TEXT, price REAL);"
                    "CREATE INDEX by_k ON t(k)", 512,
                    [(i, 7 if i % 13 == 0 or abs(i) > 3000 else None,
                      "雪" * (1100 if i % 17 == 0 else 3) + str(i), float(i % 29)) for i in ids])
        self.assertEqual(self.file.read_bytes()[1024], 2)
        for hint in ("", "INDEXED BY by_k", "NOT INDEXED"):
            for clause in ("k = 7 ORDER BY id", "k = 7 ORDER BY id DESC",
                           "k BETWEEN 7 AND 7 ORDER BY k, id DESC LIMIT 45 OFFSET 39",
                           "k = 7 ORDER BY id LIMIT 0", "k = 8 ORDER BY id",
                           "k = 7 LIMIT 20 OFFSET 9223372036854775807"):
                with self.subTest(hint=hint, clause=clause):
                    self.compare(f"SELECT price, body, id, body FROM t {hint} WHERE {clause}")

    def test_sort_after_equality_lookup(self):
        # Turso sort-elim-all-eq-order-non-index. Duplicate keys
        # reach the sorter in rowid order, not in title order.
        self.create("""CREATE TABLE t(id INTEGER PRIMARY KEY,k INTEGER,s TEXT COLLATE NOCASE,v REAL);
                       CREATE INDEX by_k ON t(k);""", 512,
                    [(i, i % 5, [None, "é", "Z", "a", "A", "a ", "zz"][i % 7], i % 13)
                     for i in range(-800, 801)])
        for hint in ("", "INDEXED BY by_k", "NOT INDEXED"):
            for fields, tail in (
                ("id", "k=1 ORDER BY s NULLS LAST,id DESC LIMIT 10 OFFSET 23"),
                ("v,id", "k=1 ORDER BY s COLLATE BINARY,v DESC,id"),
                ("*", "k=2 ORDER BY s DESC NULLS FIRST,id LIMIT 6"),
                ("id,k", "k=3 ORDER BY k,s COLLATE RTRIM,id LIMIT 25"),
                ("id", "k=4 ORDER BY s,id LIMIT 0"),
                ("id", "k=9 ORDER BY v DESC,id LIMIT 7"),
                ("v,id", "k=0 ORDER BY v LIMIT 5 OFFSET 1000"),
                ("id", "k BETWEEN 1 AND 1 ORDER BY v DESC,id LIMIT 7"),
            ):
                self.compare(f"SELECT {fields} FROM t {hint} WHERE {tail}")
        for predicate in ("k>1", "k IN (1,2)", "k BETWEEN 1 AND 2"):
            self.cli(f"SELECT id FROM t INDEXED BY by_k WHERE {predicate} ORDER BY s", error=True)

    def test_descending_filtered_lookups(self):
        ids = [-(2**63), *range(-650, 650), 2**63-1]
        rows = [(i, [None, 1, 2.0, 2, 3][i % 5], None if i % 7 == 0 else str(i % 11)) for i in ids]
        for size in (512, 4096):
            self.create("CREATE TABLE t(pk INTEGER PRIMARY KEY,priority,title TEXT);"
                        "CREATE INDEX queue ON t(priority DESC); CREATE INDEX names ON t(title DESC)", size, rows)
            for index, key in (("queue", "priority=2"), ("queue", "priority IS NULL"),
                               ("names", "title='5'"), ("names", "title IS NULL")):
                for hint in ("", "INDEXED BY " + index, "NOT INDEXED"):
                    for fields, tail in (
                        ("pk", "AND (title='5' OR priority IS NULL) ORDER BY pk DESC LIMIT 9 OFFSET 4"),
                        ("*", "AND NOT (pk=1 OR pk=3) ORDER BY pk LIMIT 7 OFFSET 99"),
                        ("count(*)", "AND (priority=1 OR title IS NULL)"),
                        ("pk", "ORDER BY title,priority DESC,pk LIMIT 9 OFFSET 11"),
                        ("title,pk", "ORDER BY length(title) DESC,pk LIMIT 7 OFFSET 9"),
                        ("pk", "AND title IS NOT NULL ORDER BY title DESC,pk LIMIT 6 OFFSET 5"),
                        ("pk,priority", "AND pk BETWEEN -500 AND 500 ORDER BY pk DESC LIMIT 4 OFFSET 200"),
                        ("pk", "AND pk<>5 ORDER BY pk DESC LIMIT 2 OFFSET 5000"),
                    ):
                        sql = f"SELECT {fields} FROM t {hint} WHERE {key} {tail}"
                        with self.subTest(size=size, sql=sql):
                            self.compare(sql)
            for tail in ("priority>1 AND title='x'", "priority=1 OR title='x'", "NOT (priority=2 AND pk=1)",
                         "priority IN (1,2) AND title='5'", "priority BETWEEN 1 AND 2 ORDER BY title,pk"):
                self.cli(f"SELECT title FROM t INDEXED BY queue WHERE {tail}", error=True)
            for where in ("priority=2", "priority BETWEEN 2 AND 2"):
                self.compare(f"SELECT priority,pk FROM t INDEXED BY queue WHERE {where} AND pk<>1 "
                             "ORDER BY priority LIMIT 5")

    def test_dangling_and_stale_index_entries(self):
        self.create("CREATE TABLE t(k, v); CREATE INDEX ix ON t(k); CREATE INDEX rev ON t(k DESC);"
                    "INSERT INTO t VALUES(42, 'x')", 512)
        original = self.file.read_bytes()
        cell = 512 + int.from_bytes(original[520:522], "big")
        self.assertEqual(original[cell+1], 1)
        self.assertEqual(original[cell+5], 42)
        for slot, new, message in [(1, 2, "missing indexed row"), (5, 23, "index key mismatch")]:
            data = bytearray(original)
            data[cell + slot] = new
            self.file.write_bytes(data)
            self.assertIn(message, self.cli("SELECT v FROM t INDEXED BY ix WHERE k=42", error=True))
            self.assertIn(message, self.cli("SELECT v FROM t INDEXED BY rev WHERE k=42", error=True))
            self.assertIn(message, self.cli("SELECT v FROM t INDEXED BY rev WHERE k IN (42,23) "
                                            "ORDER BY k DESC,rowid", error=True))
            for tail in ("AND v='never' ORDER BY rowid DESC LIMIT 1 OFFSET 1", "ORDER BY v,rowid LIMIT 1"):
                self.assertIn(message, self.cli(f"SELECT rowid FROM t INDEXED BY rev WHERE k=42 {tail}", error=True))
            self.assertIn(message, self.cli("SELECT max(v) FROM t WHERE k=42", error=True))
            self.assertIn(message, self.cli("SELECT rowid FROM t WHERE k=42 ORDER BY v LIMIT 1", error=True))
            self.assertIn(message, self.cli("SELECT count(*) FROM t WHERE k=42 AND v IS NULL", error=True))
            # A failed residual or offset must never hide the stale entry.
            self.assertIn(message, self.cli("SELECT rowid FROM t WHERE k=42 AND (v IS NULL OR rowid=2) "
                                            "ORDER BY rowid LIMIT 1 OFFSET 1", error=True))

    def test_lookup_rejects_table_cycle(self):
        self.create("CREATE TABLE t(k,v); CREATE INDEX ix ON t(k)", 512, [(7, str(i)) for i in range(500)])
        data = bytearray(self.file.read_bytes())
        self.assertEqual(data[512], 5)
        data[520:524] = (2).to_bytes(4, "big")
        self.file.write_bytes(data)
        self.assertIn("repeated page", self.cli("SELECT v FROM t WHERE k=7 ORDER BY rowid DESC", error=True))

    def test_reject_inapplicable_forced_paths(self):
        self.create('''CREATE TABLE t(a INTEGER, b TEXT);
                       CREATE TABLE u(a INTEGER);
                       CREATE INDEX other ON u(a);
                       CREATE INDEX partial ON t(a) WHERE a > 5;
                       CREATE INDEX composite ON t(a,b);
                       CREATE INDEX reversed ON t(a DESC);
                       CREATE INDEX by_name ON t(b);
                       CREATE INDEX expression ON t(a + 1);
                       CREATE INDEX by_a ON t(a);
                       INSERT INTO t VALUES(1, 'x');''')
        for idx in ("absent", "other", "partial", "composite", "by_name", "expression"):
            self.cli(f"SELECT a FROM t INDEXED BY {idx} WHERE a=1", error=True)
        self.compare("SELECT a FROM t INDEXED BY reversed WHERE a=1")
        self.compare("SELECT b FROM t INDEXED BY by_a WHERE a=1")
        self.cli("SELECT b FROM t INDEXED BY by_a WHERE a>0", error=True)
        self.cli("SELECT a FROM t INDEXED BY by_a WHERE rowid=1", error=True)
        self.compare("SELECT a FROM t NOT INDEXED WHERE a=1 ORDER BY a")
        self.compare("SELECT rowid, a FROM t WHERE a=1 ORDER BY a")

    def test_without_rowid_logical_columns(self):
        self.create('''CREATE TABLE t(note TEXT, a INTEGER, price REAL, b TEXT,
                    PRIMARY KEY(b DESC, a)) WITHOUT ROWID;''', 512,
                    [("雪" * (i % 23), i, float(i // 2), f"key-{i:04d}") for i in range(360)])
        for sql in [
            "SELECT * FROM t ORDER BY b", "SELECT * FROM t ORDER BY b DESC", "SELECT a FROM t ORDER BY a",
            "SELECT note, a, b, a, price FROM t ORDER BY b LIMIT 15",
            "SELECT b, price FROM t WHERE a BETWEEN 10 AND 25 ORDER BY b DESC",
            "SELECT note FROM t WHERE a=342", "SELECT count(*) FROM t",
            "SELECT count(*) FROM t WHERE a BETWEEN 7 AND 325", "SELECT count(*) FROM t LIMIT 0",
        ]:
            self.compare(sql)
        for sql in [
            "SELECT rowid FROM t", "SELECT _rowid_ FROM t", "SELECT * FROM t WHERE oid=1",
            "SELECT b FROM t ORDER BY rowid",
            "SELECT a FROM t WHERE a=1 ORDER BY a, rowid",
        ]:
            self.cli(sql, error=True)

    def test_single_key_without_rowid(self):
        for ddl in ("WITHOUT ROWID", "STRICT, WITHOUT ROWID", "WITHOUT ROWID, STRICT"):
            self.create(f"CREATE TABLE t(rowid TEXT, k INTEGER PRIMARY KEY DESC, x REAL) {ddl}", 512,
                        [("Ada", -(2**63), 1.5), ("B", 127, 0), ("C", 2**63-1, 2)])
            self.compare("SELECT * FROM t ORDER BY k")
            self.compare("SELECT k, rowid, x FROM t ORDER BY k DESC LIMIT 2")
            self.compare("SELECT count(*) FROM t WHERE k=127")
            self.cli("SELECT oid FROM t", error=True)

    def test_key_collation_overrides(self):
        self.create("CREATE TABLE t(k TEXT, PRIMARY KEY(k COLLATE NOCASE))", rows=[("a",), ("B",)])
        self.compare("SELECT k FROM t ORDER BY rowid")
        self.create("CREATE TABLE t(k TEXT, PRIMARY KEY(k COLLATE NOCASE)) WITHOUT ROWID",
                    rows=[("a",), ("B",)])
        self.assertIn("collation", self.cli("SELECT * FROM t ORDER BY k", error=True))
