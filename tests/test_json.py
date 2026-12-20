"""Strict JSON text in SQLite snapshots. Use SQLite for answers, including malformed text."""
from contextlib import closing
import json
import random
import sqlite3

from support import DatabaseCase


class JsonTests(DatabaseCase):
    def compare(self, sql, params=()):
        with closing(sqlite3.connect(self.file)) as db:
            rows = [list(row) for row in db.execute(sql, params)]
        args = ["text:" + p if type(p) is str else str(p) for p in params]
        result = [json.loads(line) for line in self.cli(sql, *args).splitlines()]
        self.assertEqual(len(result), len(rows), sql)
        for i, (row, expected) in enumerate(zip(result, rows)):
            self.assertEqual(row, expected, (i, sql))
            self.assertEqual(list(map(type, row)), list(map(type, expected)), (i, sql))

    def test_document_matrix(self):
        rng = random.Random(98311)

        def node(level):
            if not level or rng.randrange(3) == 0:
                return rng.choice([None, True, False, "雪🪐", '\0"\t\\', rng.randint(-9999, 9999), rng.random()])
            if rng.randrange(2):
                return [node(level-1) for _ in range(rng.randrange(5))]
            return {k: node(level-1) for k in ("a", "b", "☾")}

        texts = [json.dumps({"a": [node(3), node(2)], "b": node(3)}, ensure_ascii=i % 2 == 0)
                 for i in range(400)]
        texts += [None, '{"a":null}', '{"a":[1],"a":[1,2]}', '{"a":0,"a":{"b":false}}',
                  r'{"\u0061":[true,[]]}', '[]', '[0,"x"]', 'null', 'null\0ignored', '1e999',
                  '-0', '1.000', '-1.0e+09', '9223372036854775808', '""', r'"\ud800"']
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, doc TEXT)", 512, list(enumerate(texts)))
        for path in ("$", "$.a", "$.a[0]", "$.a[1].a", "$.a[1][0]", "$.b", "$[1]", "$.absent"):
            self.compare("SELECT id,json_type(doc,?),json_array_length(doc,?) FROM t ORDER BY id", [path, path])
        self.compare("SELECT id FROM t WHERE json_valid(doc) AND json_type(doc,'$.a')=? ORDER BY id", ["array"])
        self.compare("SELECT count(*) FROM t WHERE json_array_length(doc,'$.a')>=2")
        self.compare("SELECT id FROM t WHERE json_type(doc,?) IS NULL ORDER BY id", ["$.a"])
        self.compare("SELECT json_type(doc,'$.a[0]') AS k,count(*) FROM t GROUP BY k ORDER BY k")
        self.compare("SELECT json_array_length(doc,?) AS n,count(*) FROM t GROUP BY json_array_length(doc,?) ORDER BY n",
                     ["$.a", "$.a"])
        self.compare("SELECT x.id,y.id FROM t x LEFT JOIN t y ON x.id=y.id AND json_type(y.doc,'$.b')='object' "
                     "WHERE x.id>=375 ORDER BY x.id")

        # Delete a byte-sized ASCII character or duplicate a delimiter.
        damaged = []
        for text in texts[:400]:
            at = rng.choice([i for i, c in enumerate(text) if c in ',:{}[]"'])
            damaged.extend((text[:at] + text[at+1:], text[:at] + text[at:]))
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, doc TEXT)", 512, list(enumerate(damaged)))
        self.compare("SELECT id,json_valid(doc) FROM t ORDER BY id")
        self.compare("SELECT count(*) FROM t WHERE NOT json_valid(doc)")

    def test_validity_edits(self):
        # Include embedded zeros, invalid escapes and edits to the middle
        # of a number. Some edits produce another valid document.
        rng = random.Random(87214387)
        seeds = ['\r\n[true,false,null,0.0,-1E+2,{},[]]', '{"k":"h\\u0000i","j":[1,2]}',
                 'null', '1.0e+2', '0', '1', '0.0', '1e9', '["雪"]', '"\\u0031"', '"a"',
                 'false', 'true', '{"a":0}', '[1,2]']
        chars = '\r\n\0\t\x01\x7f' + ''.join(chr(i) for i in range(32, 128)) + '雪\uffff'
        docs = []
        for _ in range(50000):
            text = rng.choice(seeds)
            for _ in range(rng.randint(1, 4)):
                at = rng.randrange(len(text)+1)
                text = text[:at] + rng.choice(chars) + text[at+rng.randrange(2):]
            docs.append((text,))
        self.create("CREATE TABLE t(doc TEXT)", rows=docs)
        self.compare("SELECT rowid,json_valid(doc) FROM t ORDER BY rowid")

    def test_outer_paths(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,doc TEXT)",
                    rows=[(1, '{"a":[2]}'), (2, '{"a":"s"}')])
        self.compare("SELECT json_type(j,?) FROM (SELECT doc AS j FROM (SELECT doc FROM t WHERE id=?) "
                     "LIMIT ?) LIMIT ?", ["$.a[0]", 1, 1, 1])
        self.compare("WITH q AS (SELECT doc FROM t WHERE id>=?), r AS (SELECT json_type(doc,?) AS k FROM q "
                     "LIMIT ?) SELECT k FROM r WHERE k=?", [1, "$.a", 2, "text"])
        self.compare("SELECT json_type(l.doc,?),r.id FROM (SELECT id,doc FROM t WHERE id>=?) l "
                     "JOIN (SELECT id FROM t WHERE id<=?) r ON r.id=l.id ORDER BY r.id", ["$.a", 1, 2])
        self.compare("SELECT json_array_length(j),json_type(j,?) FROM "
                     "(SELECT json_group_array(doc) AS j FROM t WHERE id>?)", ["$[1]", 0])

    def test_boundaries(self):
        docs = ["", " ", "{}", "[]", "null", "FALSE", "\ufeff[]", '{"a":3,}', "[+2]", "01", "0x1", "-.1",
                "1.", ".1", "2e", "2e-", "+1", "-1.2e-3", "[]\0x", '"\0"', "1 2", "NaN", "Infinity", "//x\n1",
                '{"n":true}\n', '["a",]', '{"雪":1}', r'"\z"', r'"\u000"', r'"\u00zz"', '"abc' + "\\",
                *['"x'+chr(i)+'y"' for i in range(32)], "["*1000 + "]"*1000, "["*1001 + "]"*1001,
                '{"k":'*1000 + '0' + '}'*1000, '{"k":'*1001 + '0' + '}'*1001,
                "["+"0,"*100000+"1]", 42, 2.25, None]
        self.create("CREATE TABLE t(doc)", 512, [(v,) for v in docs])
        self.compare("SELECT rowid,json_valid(doc) FROM t ORDER BY rowid")
        self.compare("SELECT json_type(?),json_type(NULL),json_type('null'),json_valid(''),json_array_length(123)",
                     ["[null]"])
        self.compare("SELECT json_type(42),json_type(42.0),json_valid(NULL),json_array_length('[]',NULL)")
        self.compare("SELECT json_type(?,?),json_array_length(?,?)", ["[0]", "$[0]", "[[],[]]", "$"])
        self.compare("SELECT json_array_length(doc) FROM t WHERE rowid=?", [len(docs)-3])
        self.compare("SELECT CASE WHEN 1 THEN 3 ELSE json_type('x') END,coalesce(8,json_array_length('?'))")
        self.create("CREATE TABLE t(doc TEXT, id INTEGER PRIMARY KEY) WITHOUT ROWID",
                    rows=[("[]", 1), ('{"a":1}', 2), (None, 3)])
        self.compare("SELECT id,json_type(doc) FROM t WHERE json_valid(doc) ORDER BY id")

    def test_byte_limit(self):
        size = 16 * 1024 * 1024
        for length in (size, size + 1):
            doc = '"' + 'a'*(length-2) + '"'
            self.create("CREATE TABLE t(doc TEXT)", 65536, [(doc,)])
            if length == size:
                self.compare("SELECT json_valid(doc),json_type(doc) FROM t")
            else:
                error = self.cli("SELECT json_valid(doc) FROM t", error=True)
                self.assertIn("JSON input exceeds", error)

    def test_rejections(self):
        self.create("CREATE TABLE t(doc TEXT,k INTEGER)", rows=[('{"a": [], "bad": [1,]}', 1)])
        for expr in ("json_type(doc,'$.a')", "json_array_length(doc,'$.a')", "json_valid(doc,2)",
                     "json_type(k)", "json_valid(missing)", "json_valid(*)", "json_valid(x'3132')",
                     "json_type('{x:1}')", "json_type('1 2')", "json_valid()", "json_array_length(doc,2)",
                     "json_valid(doc,?)", "json_type('null','.')"):
            self.cli(f"SELECT {expr} FROM t", error=True)
        for path in ("", "$[", "$[]", "$[4294967296]", "$[0]x", "$[-1]", "$.", '$."key"', "$..x",
                     "$[0" + "1"*5000 + "]", "$" + ".a"*1001):
            self.cli("SELECT json_type('[]',?)", "text:" + path, error=True)
        self.cli("SELECT json_type(doc,'$.a'),count(*) FROM t GROUP BY json_type(doc,'$.b')", error=True)
        for function in ("json_type", "json_array_length"):
            self.cli(f"SELECT {function}('bad')", error=True)
            self.cli(f"SELECT {function}('bad',NULL)", error=True)
            self.cli(f"SELECT {function}(?,NULL)", "text:bad", error=True)
        self.cli("SELECT json_array_length('[[1,2]')", error=True)
        self.cli("SELECT json_type(x'3132')", error=True)
