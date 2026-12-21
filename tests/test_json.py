"""JSON text in SQLite snapshots. Use SQLite for answers, including malformed text."""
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

    def test_normalize(self):
        # Turso json.sqltest lines 4–31. Keep repeated names in the
        # document and let the first one win when resolving a path.
        docs = ['{a:5,b:6}', '{a:5,a:3}', '{ MNO_123$xyz : 789 }', '{"a":5, "b":6, }',
                r'{a:[4,5,],$b:{"雪":1.2500e-02,},_c:"a,] } \" \u0000",}',
                r'{"\u0061":2,a:3,"a":[{},[]],}', '{true1:null,False:false,NULL:true,}',
                '{a:1,}\0bad', '[]', 'null', '0', None]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,doc TEXT)", 512, list(enumerate(docs)))
        self.compare("SELECT id,json(doc),json_valid(doc),json(doc) AS normal FROM t ORDER BY id")
        self.compare("SELECT DISTINCT json(doc) AS normal FROM t ORDER BY normal")
        self.compare("SELECT json(doc),count(*) FROM t GROUP BY json(doc) ORDER BY 1")
        self.compare("SELECT json_extract(json(?),'$.a'),json_valid(json(?)),json_valid(?)", [docs[1]]*3)
        self.compare("SELECT json_object('list',json(?)),json_quote(json(?)),json_array(json(?))", docs[:3])
        self.compare("SELECT json_insert('{}','$.list',json(?))", [docs[4]])
        self.compare("SELECT key,value,type FROM json_each(json(?))", [docs[4]])
        self.compare("SELECT fullkey,atom FROM json_tree(json(?)) ORDER BY id", [docs[4]])
        self.compare("SELECT json(?),json_valid(?)", ["["*1000 + "1," + "]"*1000]*2)
        self.compare("SELECT CASE WHEN 0 THEN json(?) ELSE json(?) END", ["{bad:}", docs[2]])

    def test_normalize_tokens(self):
        # Turso json.sqltest lines 32–102 and 3734–3753.
        docs = [r"""{'a"b':"he\'s", 'q': 'he\'s "here"', a: 'z\\', b:' // /* , } '}""",
                r"""['\0x', '\xFf', '\u00ff', '\\', 'a\/b', '\b\f\n\r\t', '\uD83D\uDE00']""",
                r"""{'\x61': '\x41', a:"\x42", 'x':'雪💿',}""",
                "/*abc*/{ /*def*/ aaa /* xyz */ : // tail\n 123 /* xyz */ , /* 123 */ } //end",
                "[0x0,-0X0,+0xaBCdEf,-0xabcdef,0x8000000000000000,0xffffffffffffffff,0x10000000000000000]",
                "[+0.0,-.3,+4.,4.e3,-0.,12.340E+02,2e-123, +Infinity, -Inf, iNf, nan, sNaN, QNAN]",
                *["[1,// tail" + end + "'a\\" + end + "b',]" for end in ("\r", "\n", "\r\n", "\u2028", "\u2029")],
                *["[" + w + "1," + w + "2]" for w in "\v\f\u00a0\u1680\u2000\u200a\u202f\u205f\u3000\ufeff"]]
        self.create("CREATE TABLE t(doc TEXT)", 512, [(x,) for x in docs])
        self.compare("SELECT rowid,json(doc),json_valid(doc) FROM t ORDER BY rowid")
        self.compare("SELECT json_valid(x) FROM (SELECT json(doc) AS x FROM t)")
        self.compare("SELECT json_extract(json(?),'$.a')", [docs[2]])
        self.compare("SELECT fullkey,atom FROM json_tree(json(?)) ORDER BY id",
                     ["{ /* song */ 'ids': [0x36, +2, 54., null,], }"])
        self.compare("SELECT json_array(json(?)),json_set(?, ?, json(?))", [docs[0], "{}", "$.a", docs[4]])

    def test_render_jsonb(self):
        if sqlite3.sqlite_version_info < (3, 45):
            self.skipTest("SQLite added jsonb in 3.45")
        docs = [None, "null", "false", "[]", "{}", "42", '"雪💿"', "[0x36,+2,54.,9999,]",
                r"""/*x*/{a:'\x61',a:"\u0061",b:[{},{"q":"\\\""}],c:NaN,}""",
                *['{"s":"' + "a"*n + '"}' for n in (11, 12, 255, 256, 65535, 65536)]]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,jsonb TEXT)", 512, list(enumerate(docs)))
        self.compare("SELECT id,json(jsonb),json(jsonb(jsonb)) AS data FROM t ORDER BY id")
        self.compare("SELECT json(jsonb(jsonb)) AS data,count(*) FROM t GROUP BY json(jsonb(jsonb)) ORDER BY 1")
        self.compare("SELECT json_group_array(json(jsonb(jsonb)) ORDER BY id) FROM t WHERE id<9")
        self.compare("SELECT json(jsonb(json_group_array(id ORDER BY id))) FROM t")
        self.compare("SELECT json_quote(json(jsonb(?))),json_object(?,json(jsonb(?))),json(jsonb(NULL))",
                     [docs[8], "ids", docs[7]])
        self.compare("SELECT fullkey,atom FROM json_tree(json(jsonb(?)),?) ORDER BY id", [docs[8], "$.b"])
        self.compare("SELECT json(jsonb(?)),json(jsonb(-1)),json(jsonb('null'))", ["{a:1,}"])
        self.compare("SELECT CASE WHEN 0 THEN json(jsonb(?)) ELSE json(jsonb(?)) END", ["bad", docs[8]])
        if sqlite3.sqlite_version_info >= (3, 46):
            self.compare("SELECT json_pretty(jsonb(jsonb),?) FROM t ORDER BY id", ["  "])
            self.compare("SELECT json_array(json_pretty(jsonb(?),?),json(jsonb(?)))", [docs[7], "", docs[8]])

    def test_render_jsonb_limits(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,doc)", 512, [(1, b"[]")])
        for expr in ("jsonb('{}')", "typeof(jsonb('[]'))", "jsonb(NULL)", "json(jsonb())", "json(jsonb(1,2))",
                     "json(jsonb('[]'),1)", "json_pretty(jsonb('[]',1))", "json(jsonb('bad'))",
                     "json(jsonb(x'5b5d'))", "json_pretty(jsonb(x'00'))", "json_array(jsonb('[]'))",
                     "json(jsonb(jsonb('[]')))", "json(jsonb(1.25))", "json(jsonb('[1,]')"):
            with self.subTest(expr=expr):
                self.cli("SELECT " + expr, error=True)
        self.cli("SELECT json(jsonb(doc)) FROM t", error=True)
        self.cli("SELECT json(jsonb(?))", "text:" + "["*1001 + "]"*1001, error=True)

    def test_pretty(self):
        if sqlite3.sqlite_version_info < (3, 46):
            self.skipTest("SQLite added json_pretty in 3.46")
        docs = ["{}", "[]", " {a:1,a:[2,3,],b:{c:'d',},} ", "[[],{},[[]]]", "null", None,
                r"""/*hi*/{'a"b':"雪",a:'\x41',b:0x36,c:-.3E+2,d:NaN}""",
                "42", "true", '"foo"', "[1,2,3]", '{"a":2,"a":3}']
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,doc TEXT)", 512, list(enumerate(docs)))
        self.compare("SELECT id,json_pretty(doc),json_pretty(doc,NULL),json_pretty(doc,'') FROM t ORDER BY id")
        self.compare("SELECT id,json_pretty(doc,?) AS shown FROM t ORDER BY shown,id", ["·"])
        self.compare("SELECT json_pretty(doc,?),count(*) FROM t GROUP BY json_pretty(doc,?) ORDER BY 1", ["  "]*2)
        self.compare("SELECT json_pretty(json_group_array(id ORDER BY id), ?) FROM t", ["\t"])
        self.compare("SELECT json_group_array(json_pretty(doc,?) ORDER BY id) FROM t", [" "])
        self.compare("SELECT json_quote(json_pretty(?)),json_object('k',json_pretty(?)),json_array(json(?))",
                     [docs[2]]*3)
        self.compare("SELECT json_pretty(?,x'33'),json_pretty(?,11),json_pretty(?,?)", [docs[2]]*3 + ["→"])
        self.compare("SELECT json_pretty(123),json_pretty(null),json_pretty('\"x\"')")
        self.compare("SELECT fullkey,atom FROM json_tree(json_pretty(?)) ORDER BY id", [docs[2]])
        for middle in ("[2]", "[]"):
            depth = 998 if middle == "[2]" else 999
            self.compare("SELECT json_pretty(?, '')", ["["*depth + middle + "]"*depth])
        self.compare("SELECT CASE WHEN 1 THEN json_pretty(?) ELSE json_pretty('bad') END", [docs[2]])

    def test_pretty_limits(self):
        self.create("CREATE TABLE t(doc TEXT)")
        for expr in ("json_pretty()", "json_pretty('[]',1,2)", "json_pretty('[]',x'ff')",
                     "json_pretty('[1,,]')", "json_pretty('[] /*')", "json_pretty(x'3132')",
                     "json_pretty('[]',1.5)"):
            with self.subTest(expr=expr):
                self.cli("SELECT " + expr, error=True)
        self.cli("SELECT json_pretty(?)", "text:" + "["*1001 + "]"*1001, error=True)
        # A short UTF-8 indent grows quadratically with the depth.
        self.cli("SELECT json_pretty(?)", "text:" + "["*1000 + "0" + "]"*1000, error=True)
        deep = "["*999 + "0" + "]"*999
        self.create("CREATE TABLE t(doc TEXT)", 512, [(deep,)])
        self.assertIn("payload limit", self.cli("SELECT json_pretty(doc,?) FROM t", "text:"+"雪"*6, error=True))
        self.assertIn("payload limit", self.cli("SELECT json_pretty(doc,?),json_pretty(doc,?) FROM t",
                                                "text:"+" "*9, "text:"+" "*9, error=True))

    def test_normalize_combinations(self):
        rng = random.Random(331)
        labels = ["_", "$", "True", "null0", "a", "MNO_123$xyz", '"a b"', r'"\u0061"', '"雪"']
        values = ["[]", "{}", "null", "-0", "-0.30E-2", "1e+100", "false", "true",
                  "/*id*/0x36", "NaN", "-Infinity", "+.2", "1.e3", r"'a\'b'", r"'\xAb'", "'雪'",
                  r'"}, ], :, \"x\", \\ ,\u00ff"', '"😀"']
        rows = []
        for _ in range(4000):
            doc = rng.choice(values)
            for depth in range(rng.randrange(1, 10)):
                end = rng.choice([", ", "", ",\r\n", "/*x*/", ",//end\u2028", "\u3000"])
                if rng.randrange(2):
                    doc = "[ " + doc + ",\t" + rng.choice(values) + end + "]"
                else:
                    key = rng.choice(labels)
                    doc = "{ " + key + " : " + doc + ", " + key + ":0" + end + "}"
            rows.append((doc,))
        self.create("CREATE TABLE t(doc TEXT)", 512, rows)
        outputs = "rowid,json(doc),json_valid(doc)"
        if sqlite3.sqlite_version_info >= (3, 45):
            outputs += ",json(jsonb(doc))"
        if sqlite3.sqlite_version_info >= (3, 46):
            outputs += ",json_pretty(doc,'  '),json_pretty(jsonb(doc),'  ')"
        self.compare("SELECT " + outputs + " FROM t ORDER BY rowid")

    def test_normalize_limits(self):
        self.create("CREATE TABLE t(doc TEXT)")
        for doc in ("[,]", "{,}", "{a:}", "1,", "[1,,]", "{a:1,,}", "{3d:1}", "{a-b:1}",
                    "{a b:2}", "{a", "{a 1}", "{a:hello}", "{a:[1,}]", "[{},,2]", "{a:[1,],} tail",
                    "{a:01}", "{雪:1}", r'{\u0061:1}', "{x:'hi}", "{x:0x}", "[/*x1,]",
                    "/**", "/*/", "[1,//x\n,]", "[]/*x", "[]//x\u2029tail", "n/*n*/ull", "+/*x*/9", "0x 0",
                    "1/*x*/2", r"'\v'", r"'\01'", r"'\x2'", r"'\u012'", r'"\z"', "'a\nb'", "'a\tb'", "'\\",
                    "+nan", "-NaN", "++1", "+-0", ".e3", "-.", "0.e", "+0.0E+", "0x1.1", "[infX]", "NAN1",
                    "{true:0}", "{false_x:1}", "{null$:2}", "{NaN:0}", "{QNaN_1:2}", "{sNAn:3}",
                    "{inf:0}", "{INFINITY_:1}",
                    "[1, //x]", "["*1001 + "2," + "]"*1001):
            with self.subTest(doc=doc[:50]):
                self.cli("SELECT json(?)", "text:" + doc, error=True)
        for expr in ("? -> '$'", "? ->> '$'", "json_type(?)", "json_array_length(?)", "json_extract(?,'$.a')"):
            self.cli("SELECT " + expr, "text:{a:1,}", error=True)
        # Unquoted keys grow by two bytes. The source still fits.
        doc = '{a:"' + 'z'*(2**23-6) + '"}'
        self.create("CREATE TABLE t(doc TEXT)", 65536, [(doc,)])
        self.assertIn("payload limit", self.cli("SELECT json(doc),json(doc) FROM t", error=True))

    def test_remove(self):
        # Turso json.sqltest lines 1960–2002. Each path sees the previous
        # result. A repeated key can expose the next member of the same name.
        self.create("CREATE TABLE t(doc TEXT)")
        for doc, paths in [
            ('{"a": 5, "a": [5,4,3,2,1]}', ["$.a", "$.a[4]", "$.a[5]", "$.a"]),
            ('{"a": {"b": {"c": 1, "c": 2}, "b": [1,2,3]}}', ["$.a.b.c", "$.a.b[1]"]),
            ('[1,2,3,4,5]', ["$[0]", "$[4]", "$[5]"]),
            ('{"arr": [1,2,3,4,5]}', ["$.arr[#-1]", "$.arr[#-3]", "$.arr[#-1]"]),
            ('{}', ["$.a"]),
            ('{"a": [[1,2], [3,4]]}', ["$.a[0][1]", "$.a[1]"]),
            ('{"a": 1, "b": [1,2], "c": {"d": 3}}', ["$.a", "$.b[0]", "$.c.d"]),
            ('{"key.with.dots": 1, "normal": 2}', ['$."key.with.dots"']),
            ('{"a":{},"a":{"b":9}}', ["$.a.b"]),
            ('[1,2,3]', ["$[0]"] * 3),
            ('[1,2,3]', ["$[#]", "$[#-0]", "$[#-4]"]),
            (' [ 42 , { "a" : [ 1 ] } , null ] ', ["$[1].a", "$[0]", "$[#-1]"]),
            (' [ 1 ] ', []),
            ('["🪐"]', ["$[0]", "$"]),
            ('{"a":3}', ["$.a"]*16),
        ]:
            args = ",?" * len(paths)
            self.compare(f"SELECT json_remove(?{args})", [doc, *paths])
        for sql in (
            "SELECT json_remove(),json_remove(NULL),json_remove(NULL,'$'),json_remove(42,'$.k')",
            "SELECT json_remove(' [1] ',NULL),json_remove('[]','$[0]',NULL),json_remove('null')",
            "SELECT json_array(json_remove('[1,2]','$[0]'),json_remove('[1]','$'),json_remove('true'))",
            "SELECT json_quote(json_remove('1')),json_type(json_remove('[1,2]','$[#-1]'))",
            "SELECT json_remove(json_remove('[0,1,2]','$[1]'),'$[0]') ->> 0",
            "SELECT json_remove('[1,2,3]','$[0]')=json('[2,3]')",
            "SELECT CASE WHEN 0 THEN json_remove('bad','$') ELSE 1 END",
        ):
            self.compare(sql)

    def edit_documents(self):
        rng = random.Random(9002)
        docs = [None, 'null', '[]', '{}', '-0', '2.700e+00', r'{"a\u0000x":[1],"a":[2,3]}',
                r'{"a.b":1,"a":{"b":2}}', '[[[42]]]', r'{"\u0061":[-0,1e20],"a":[3]}',
                r'{"a":[1,2],"a":[3,4],"b":true}', r'{"a":[{"b":1,"b":2},{}],"a":[{"b":0}]}']
        for i in range(244):
            cells = [rng.choice([None, True, False, i, -i, i/8, {"b": "🪐"}, [i, "x,y"], ["}", "]"],
                                 '雪["\0', r'\"],x']) for _ in range(i % 9)]
            item = {"a": cells, "b": cells[::-1], "a.b": {"": i}, "id": i}
            docs.append(json.dumps(item if i % 3 else cells, indent=i % 3, ensure_ascii=i % 2 == 0))
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,doc TEXT)", 512, list(enumerate(docs)))
        return rng

    def test_remove_matrix(self):
        rng = self.edit_documents()
        args = ["$.a", "$.b", "$.id", '$."a.b"', '$."a.b".""', "$.a[0]", "$.b[1]", "$.a[#-1]",
                "$.a[#-2].b", "$.a[0].b", "$.a[0][#-1]", "$[0]", "$[1]", "$[#-1]", "$[#-1][#-1]"]
        for n in range(32):
            paths = rng.choices(args, k=1 + n % 16)
            self.compare("SELECT id,json_remove(doc" + ",?" * len(paths) + ") FROM t ORDER BY id", paths)
        self.compare("SELECT id,json_extract(doc,?,?,?,?),doc->? FROM t ORDER BY id",
                     ["$.a[#-1]", "$.a[#-2]", "$.a[0]", "$.a[#-1]", "$.b[#-1]"])
        self.compare("SELECT id,json_type(doc,?),json_array_length(doc,?) FROM t ORDER BY id",
                     ['$."a.b".""', "$[#-1]"])
        self.compare("SELECT json_remove(doc,?) AS k,count(*) FROM t GROUP BY k ORDER BY k", ["$.a"])
        self.compare("SELECT id FROM t WHERE json_remove(doc,?)=? ORDER BY id", ["$[#-1]", "[]"])
        self.compare("SELECT json_remove(d,?,?) FROM (SELECT doc AS d FROM t WHERE id=? LIMIT 1)", ["$.a", "$.b", 10])
        self.compare("WITH q AS (SELECT doc FROM t WHERE id>=? ORDER BY id LIMIT ?) "
                     "SELECT json_remove(doc,?) FROM q", [4, 3, "$.a"])
        self.compare("SELECT a.id,json_remove(b.doc,'$.a') FROM t a LEFT JOIN t b ON a.id=b.id AND b.id<>2 "
                     "WHERE a.id<=10 ORDER BY a.id")

    def test_each(self):
        # Turso json.sqltest from line 3045. Compare storage classes too.
        self.create("CREATE TABLE t(x)")
        fields = "key,value,type,atom,id,parent,fullkey,path,typeof(key) AS ktype"
        for doc, root in [
            ('[1,2.5,"x",true,false,null]', "$"),
            ('{"a":1,"a":2,"b":[],"c":{}}', "$"),
            (r'{"a space":1,"a.b":2,"\"q\"":3,"_c":4,"":5,"a_1":6,"A1":7,"1":8}', "$"),
            (r'{"\u0061":"\u0041","a\u0000x":0,"x\/y":0,"雪":"🪐"}', "$"),
            ('{"a":[1,2,3]}', "$.a[1]"), ('{"a":true}', "$.a"), ('{"x":null}', "$.x"),
            ('{"a":[[1, "],}"], { "b": [true,null] }] }', "$.a"),
            ('{"a.b":{"x":1,"y":2}}', '$."a.b"'), ('[{"x":0},{"x":1}]', "$[#-1]"),
            ('[{"x":1}]', "$[00]"), ('[null,1]', "$[2]"), ('{}', "$.absent"),
            ('null', '$'), ('true', '$'), ('false', '$'), ('"x"', '$'), ('42', '$'),
            ('[]', '$'), ('{}', '$'), ('[9223372036854775808,-9223372036854775808]', '$'),
        ]:
            self.compare(f"SELECT {fields} FROM json_each(?,?)", [doc, root])
            self.compare("SELECT * FROM json_tree(?,?)", [doc, root])
        for sql in (
            "SELECT count(*) FROM json_each(NULL)", "SELECT count(*) FROM json_each('null')",
            "SELECT key,value FROM json_each('[1]',NULL)", "SELECT count(*) FROM json_each(123)",
            "SELECT count(*) FROM json_each('[1,2,3]') WHERE parent IS NOT NULL",
            "SELECT key,atom,type FROM json_each(json_array(42,'x',NULL)) ORDER BY key",
            "SELECT value,count(*) FROM json_each('[1,2,2,3]') GROUP BY value ORDER BY value",
            "SELECT DISTINCT type FROM json_each('[2,true,1,2.5,null,{}]') ORDER BY type",
            "SELECT j.key,j.value FROM json_each('[3,1,2]') AS j WHERE j.key>=1 ORDER BY j.key DESC",
            "SELECT json_each.key FROM json_each('[1,2,3]') LIMIT 1 OFFSET 1",
            "SELECT key,json_valid(value) AS ok FROM json_each('[{},[],null]') ORDER BY key",
        ):
            self.compare(sql)

    def test_table_null_flags(self):
        # Turso json.sqltest 3120–3136. A JSON null is a row with both
        # fields missing. A SQL NULL document still produces no rows.
        self.create("CREATE TABLE t(x)")
        for doc in ("42", "true", "null", "false", '""', "[]", "[null,0,{}]"):
            self.compare("SELECT (key IS NULL),fullkey,path,(atom IS NULL),type FROM json_each(?)", [doc])
        self.compare("SELECT (key IS NULL), atom ISNULL FROM json_each(NULL)")
        self.compare("SELECT fullkey,atom IS NULL AS blank FROM json_tree(?) ORDER BY blank,id",
                     ['{"a":0,"b":[null,false,{}]}'])
        self.compare("SELECT parent IS NOT NULL AS child,count(*) FROM json_tree(?) GROUP BY child ORDER BY child",
                     ['{"a":0,"b":[null,false,{}]}'])

    def test_each_matrix(self):
        self.edit_documents()
        with closing(sqlite3.connect(self.file)) as db:
            docs = db.execute("SELECT doc FROM t WHERE doc IS NOT NULL ORDER BY id").fetchall()
        for (doc,) in docs:
            for source in ("json_each", "json_tree"):
                self.compare(f"SELECT * FROM {source}(?)", [doc])

    def test_tree(self):
        # Turso json.sqltest lines 3359–3682. Check all nodes in preorder,
        # including the selected root, empty containers and duplicate keys.
        self.create("CREATE TABLE t(x)")
        doc = r' {"a":[{"x":2,"z":3},[0, 1],[],{"x":1,"b.c":5}],"a":[4],"b":[1],"q":[{},{}]} '
        for path in ["$", "$.a", "$.a[0]", "$.a[1]", "$.a[1][1]", "$.a[1][0]", "$.a[#-1]",
                     "$.a[0].z", '$."a"[2]', '$.a[3]."b.c"', "$.a[3].x", "$.a[#-4]", "$.b",
                     "$.q[1]", "$.no", "$.a[4]"]:
            for table in ("json_each", "json_tree"):
                self.compare(f"SELECT j.* FROM {table}(?,?) j", [doc, path])
        for sql in (
            "SELECT count(*) FROM json_tree(NULL)", "SELECT count(*) FROM json_tree('null')",
            "SELECT count(*) FROM json_tree(123)", "SELECT count(*) FROM json_tree('[1]',NULL)",
            "SELECT j.fullkey,j.atom FROM json_tree(?) j WHERE j.atom IS NOT NULL ORDER BY j.fullkey",
            "SELECT json_tree.path,value FROM json_tree(?) WHERE type='object' ORDER BY path",
            "SELECT type,count(*) AS n FROM json_tree(?) GROUP BY type ORDER BY type",
            "WITH q(k,v) AS (SELECT fullkey,atom FROM json_tree(?)) SELECT k,v FROM q WHERE v>1 ORDER BY k",
            "SELECT key,value,type,atom,path,fullkey FROM json_tree(?) LIMIT 5 OFFSET 3",
        ):
            self.compare(sql, [doc] if "?" in sql else [])

    def test_node_offsets(self):
        self.create("CREATE TABLE t(x)")
        # Turso parsed_containers_have_the_minimal_header. Vary payloads
        # beside a scalar, inside a skipped sibling and outside the root.
        for n in (0, 1, 5, 6, 127, 128, 32767, 32768):
            data = '[' + ','.join(['1']*n) + ']'
            self.compare("SELECT max(id) FROM json_tree(?)", [data])
            self.compare("SELECT id FROM json_each(?)", ['[' + data + ',0]'])
        for n in (0, 8, 9, 11, 12, 252, 253, 255, 256, 65531, 65532, 65535, 65536):
            text = 'x'*n
            for doc, path in [
                ('["' + text + '",0]', '$'),
                ('{"' + text + '":[0],"next":[0,1]}', '$.next'),
                ('{"a":[0,1],"b":"' + text + '"}', '$.a'),
                ('[{"a":[0,{"b":2}]},"' + text + '"]', '$[0].a[1]'),
            ]:
                for table in ("json_tree", "json_each"):
                    self.compare(f"SELECT id,parent,type FROM {table}(?,?) ORDER BY id", [doc, path])
        doc = r'{"k\u0000":-0, "雪":{"\u0061":[-13,2.5e+1,true,false,null,"\\","\u0062"]}, "k":[]}'
        for sql in (
            "SELECT * FROM json_tree(?) ORDER BY id DESC",
            "SELECT id,parent,key FROM json_tree(?) WHERE parent IS NOT NULL ORDER BY id",
            "SELECT parent,count(*) FROM json_tree(?) GROUP BY parent ORDER BY parent",
            "SELECT id,atom FROM json_tree(?) WHERE id='0'",
            "SELECT * FROM json_each(json(?))",
            "SELECT j.* FROM json_tree(json_remove(?,'$.k')) j",
            "WITH q AS (SELECT * FROM json_tree(?)) SELECT id,parent,fullkey FROM q ORDER BY id",
        ):
            self.compare(sql, [doc])
        self.compare("SELECT id,parent FROM json_tree(?) ORDER BY id", ["["*1000+"5"+"]"*1000])

    def test_parent_links(self):
        self.create("CREATE TABLE t(x)")
        # Duplicate names give the same fullkey to distinct nodes.
        # The ID join needs exactly one parent for each child.
        for doc, root in [('{"a":[1],"a":[2,3]}', "$"), ('{"a":0,"b":[[],[1,2]]}', "$.b"),
                          ('[[null,true],{},[]]', "$[0]"), ('{"x":[]}', "$.missing")]:
            self.compare("WITH c AS (SELECT * FROM json_tree(?,?)), p AS (SELECT * FROM json_tree(?,?)) "
                         "SELECT c.id,c.fullkey,c.parent,p.fullkey,p.type FROM c LEFT JOIN p ON c.parent=p.id "
                         "ORDER BY c.id", [doc, root, doc, root])

    def test_tree_limits(self):
        self.create("CREATE TABLE t(x)")
        self.compare("SELECT count(*) FROM json_tree(?)", ["["*1000+"7"+"]"*1000])
        self.compare("SELECT fullkey,atom FROM json_tree(?) WHERE atom IS NOT NULL",
                     ["["*1000+'"[] ,\\""'+"]"*1000])
        for sql in (
            "SELECT other.* FROM json_tree('[]') j", "SELECT * AS bad FROM json_tree('[]')",
            "SELECT json FROM json_tree('[]')", "SELECT root FROM json_tree('[]')",
            "SELECT rowid FROM json_tree('[]')", "SELECT key FROM json_tree()",
            "SELECT key FROM json_tree('[1,]') LIMIT 1", "SELECT key FROM json_tree('bad',NULL)",
            "SELECT key FROM json_tree('[0,[1,]]','$[0]')", "SELECT key FROM json_tree('[]','$[-1]')",
            "SELECT key FROM json_tree('[]',1)", "SELECT key FROM json_tree(x'ff')",
            "SELECT j.key FROM t,json_tree(t.x) j", "SELECT value FROM json_tree('[1e999]')",
            "SELECT json_group_array(value) FROM (SELECT value FROM json_tree('[[]]'))",
            "WITH q AS (SELECT value FROM json_tree('[]')) SELECT json_group_object('k',value) FROM q",
        ):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)
        for doc in ["["*1001+"]"*1001, "["*1000 + '"' + "x"*20000 + '"' + "]"*1000,
                    '{"long.object.key":'*1000 + "0" + "}"*1000]:
            self.cli("SELECT atom FROM json_tree(?) LIMIT 1", "text:"+doc, error=True)
        self.create("CREATE TABLE json_tree(x)")
        self.cli("SELECT key FROM json_tree('[]')", error=True)

    def test_each_requests(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,n TEXT)", 512, [(i, str(i)) for i in range(1, 201)])
        for ids in ["[54,2,54,9999]", "[null,3,null,3]", "[]", "[1,200,-1]", json.dumps(list(range(200)))]:
            for plan in ["", " OR 0"]:
                self.compare("SELECT j.key,j.value,t.n FROM (SELECT key,value FROM json_each(?)) j "
                             "LEFT JOIN t ON t.id=j.value" + plan + " ORDER BY j.key", [ids])
            self.compare("WITH q(pos,id) AS (SELECT key,value FROM json_each(?)) "
                         "SELECT q.pos,t.n FROM q LEFT JOIN t ON t.id=q.id ORDER BY q.pos", [ids])
        # SQLite can flatten this projection. Quoting nested arrays would be a wrong answer.
        self.cli("SELECT json_group_array(value) FROM (SELECT value FROM json_each(?))",
                 'text:[[1],{"a":2}]', error=True)
        self.cli("WITH q AS (SELECT value FROM json_each('[[1]]')) SELECT json_group_object('k',value) FROM q",
                 error=True)
        self.compare("SELECT item FROM (SELECT value AS item FROM json_each(?,?)) WHERE item>=? ORDER BY item",
                     ['{"x":[3,2,1]}', "$.x", 2])
        self.compare("SELECT json_extract(value,?) AS n FROM json_each(?,?) WHERE key>=? ORDER BY key",
                     ["$.k", '{"list":[{"k":1},{"k":2}]}', "$.list", 1])

    def test_each_limits(self):
        self.create("CREATE TABLE t(x)")
        for sql in (
            "SELECT other.* FROM json_each('[]') j", "SELECT j.* AS bad FROM json_each('[]') j",
            "SELECT json FROM json_each('[1]')", "SELECT rowid FROM json_each('[]')",
            "SELECT key FROM json_each()", "SELECT key FROM json_each(1,2,3)",
            "SELECT key FROM json_each('bad',NULL)", "SELECT key FROM json_each('[1,]') LIMIT 1",
            "SELECT count(*) FROM json_each('[1,2]x','$[0]')", "SELECT key FROM json_each('[]','$[-1]')",
            "SELECT count(*) FROM json_each(x'ff')", "SELECT value FROM json_each(1.5)",
            "SELECT key FROM json_each('[1]',1)",
            "SELECT j.value FROM t,json_each(t.x) j", "SELECT key FROM json_each('[1e999]')",
            "SELECT json_group_array(value) FROM json_each('[[1]]')",
            "SELECT * FROM (SELECT value,value AS v FROM json_each('[1]'))",
        ):
            with self.subTest(sql=sql):
                self.cli(sql, error=True)
        self.cli("SELECT value FROM json_each(?)", "text:"+"["*1001+"]"*1001, error=True)
        self.compare("SELECT value FROM json_each(?)", ["["*1000+"]"*1000])
        self.create("CREATE TABLE json_each(id INTEGER)")
        self.cli("SELECT key FROM json_each('[1]')", error=True)

    def test_merge_patch(self):
        # Turso json.sqltest lines 1673–1943. Retain the matched label's
        # spelling and its position, even when the patch spells it differently.
        self.create("CREATE TABLE t(doc TEXT)")
        for target, change in [
            (' { "x":100, "x" : 200 } ', '{"x":900}'),
            ('{"a":0,"a":1,"z":3}', '{"a":null,"a":{"x":4}}'),
            ('{"a":1,"z":2}', '{"a":null,"a":2}'),
            (r'{"\u00e9":0}', '{"é":2}'),
            (r'{"a":1}', r'{"a":{"b\u00e9":{"c":null,"d\n":[1]}},"f\u0041":{"g":{}}}'),
            (r'{"\u0000x":0}', '{"":1}'),
            (r'{"\uD83E\uDE90":"\u0041"}', '{"🪐":2}'),
            ('{"k":2}', '{"k":{"x":1},"k":null,"k":{"y":2}}'),
            ('{"x":1}', '{"x":{"a":true,"a":null}}'),
            ('{"x":[1,2]}', '{"x":[ null, { "k":null }, [], "],}" ]}'),
            ('{"x":[null]}', '{"x":{"y":{"z":null},"a":2}}'),
            (r'{"a":"1","k":[1.250,-0,1e2,"\",]}"]}', '{}'),
            ('{}', '{"k":[],"x":1.20e+3,"y":-0,"z":{"a":null}}'),
            ('[]', '{"x":null,"y":1}'), ('true', 'null'), ('1', '"text"'), ('[]', '[]'),
        ]:
            self.compare("SELECT json_patch(?,?)", [target, change])
        for sql in (
            "SELECT json_patch(NULL,'bad'),json_patch('{}',NULL),json_patch(1,2)",
            "SELECT json_array(json_patch('[]','true'),json_patch(1,'null'),json_patch('[]','[2]'))",
            "SELECT json_patch(json_object('k',1),json_object('k',NULL,'x',json_array(1,2)))",
            """SELECT json_patch(json_set('{}','$.a',1),'{"x":2}') ->> 'x'""",
            """SELECT json_remove(json_patch('{}','{"k":1}'),'$.k')""",
            "SELECT coalesce(1,json_patch('bad',json('bad')))",
        ):
            self.compare(sql)

    def test_patch_matrix(self):
        self.edit_documents()
        for change in [
            '{}', 'null', '0', '[1, null, {"a":null}]', '{"a":null}', '{"a":{},"b":null,"id":0}',
            '{"b":[2,3],"x":null}', '{"a":{"x":null,"c":[{}]},"b":{"a":1}}',
            '{"a":1,"a":null,"a":2}', '{"a":{},"a":{"x":1},"a":{"x":null,"y":true}}',
            r'{"\u0061":0,"a":null}', '{"a.b":{"":null,"x":true}}',
            '{"a":{"b":null},"a":{"c":1},"a":{"b":2}}', '{"a":null,"a":null,"a":{}}',
            '{"a":null,"b":null,"id":null,"a.b":null}', '{"a":"雪","🪐":1,"x.y":{"":0}}',
        ]:
            self.compare("SELECT id,json_patch(doc,?) FROM t ORDER BY id", [change])
        self.compare("SELECT json_patch(doc,?) AS k,count(*) FROM t GROUP BY k ORDER BY k", ['{"id":null}'])
        self.compare("SELECT id FROM t WHERE json_patch(doc,?)=? ORDER BY id", ['{"a":null}', '{}'])
        self.compare("SELECT json_group_array(json_patch(doc,?)) FROM t WHERE id<10", ['{"a":1}'])
        self.compare("SELECT json_patch(json_group_object(id,doc),?) FROM t WHERE id<=?", ['{"1":null}', 4])
        self.compare("SELECT json_patch(doc,?) FROM (SELECT doc FROM t WHERE id=?)", ['{"a":[0]}', 6])

    def test_patch_limits(self):
        self.create("CREATE TABLE t(doc TEXT)", 512, [('{}',)])
        for args in ("", "'{}'", "'{}','{}',1", "'bad',NULL", "'{}','bad'", "'0x','2'",
                     "'{}',x'01'", "x'01','{}'", "'{}',1.5", "1.5,'{}'", "'{}','[1,]'"):
            self.cli(f"SELECT json_patch({args})", error=True)
        self.cli("SELECT json_patch(doc,doc) FROM t", error=True)
        for levels in (999, 1000):
            change = '{"x":'*levels + 'null' + '}'*levels
            self.compare("SELECT json_patch(?,?)", [change, change])
        self.cli("SELECT json_patch('{}',?)", 'text:{"x":'+change+'}', error=True)
        # 65,535 members from the table, followed by one or two patch members.
        full = '{' + ','.join(['"x":1']*65535) + '}'
        self.create("CREATE TABLE t(doc TEXT)", 65536, [(full,)])
        self.compare("SELECT json_patch(doc,?) FROM t", ['{"x":null}'])
        error = self.cli("SELECT json_patch(doc,?) FROM t", 'text:{"x":null,"a":1}', error=True)
        self.assertIn("65536 object members", error)
        large = '{"k":"' + 'x'*(16*1024*1024 - 8) + '"}'
        self.create("CREATE TABLE t(doc TEXT)", 65536, [(large,)])
        self.assertIn("payload limit", self.cli("SELECT json_patch(doc,?) FROM t", 'text:{"a":1}', error=True))
        self.compare("SELECT json_patch(doc,?) FROM t", ['{"k":null}'])

    def test_edits(self):
        self.create("CREATE TABLE t(doc TEXT)")
        for f in ("json_set", "json_insert", "json_replace"):
            # Turso json.sqltest covers creation of intermediate containers,
            # overwrites, gaps, root replacements and edits of earlier edits.
            for args in (
                "", "null", "null,'$',1", "' [1] '", "1,'$',null", "'{}','$','[1]'",
                "'{}','$',json('[1]'),'$[#]',2", "'[1]',NULL,3,'$[0]',4",
                "'{}','$.a[0].b[#][#]',json_array(1,2)", "'{}','$.a[1].b',42,'$.x',3",
                "'{}','$.a',json_array(1),'$.a[#]',2,'$.a[#-1]','[3]'",
                "'[{}]','$[0][#]',1", "'[1]','$[#-0]',2", "'[1]','$[#-2]',2",
                "'[0,1,2]','$[3].a[0].b',9", "'[1]','$[00]',1=1", "'{}','$.x',true",
                """'{"a":1,"a":{}}','$.a.b',1""", """'{}','$."a.b".""',3""",
                """'{"a":[0],"a":[1]}','$.a[#]',2,'$.a[0]',4""",
                "'[]','$[#]',json_object('x',1),'$[0].x',json('true')",
                "'{}','$.a',json_remove('[1,2]','$[0]')", "'[0]','$[0]',json('1.2300')",
                "'[0]','$[0]',json_set('{}','$.x','hi')", "'[0]','$[0]',coalesce(NULL,json('[2]'))",
            ):
                self.compare(f"SELECT {f}({args})")
            self.compare(f"SELECT json_array({f}('[1]','$[0]',null),{f}('[]','$[#]','[1]'))")
            self.compare(f"SELECT CASE WHEN 0 THEN {f}('bad','$.x',json('bad')) ELSE 1 END")
            self.compare(f"SELECT {f}('[1]'" + ",'$[0]',42"*16 + ")")

    def test_edit_matrix(self):
        # Same 256 inputs as removal, with replacement values that distinguish
        # JSON from SQL strings. Every cell must agree byte for byte.
        self.edit_documents()
        rng = random.Random(477)
        choices = ["$.a", "$.b", "$.x", '$."a.b".""', "$.a[0]", "$.b[1]", "$.a[#-1]",
                   "$.a[#-2].b", "$.a[0].b", "$.a[0][#-1]", "$[0]", "$[1]", "$[#-1]",
                   "$[0].x[0]", "$.x[#].y", "$.x[#-0]", "$[2][#]", "$[#]", "$.a[#]", "$.a[9]"]
        for n in range(16):
            args = ""
            paths = rng.choices(choices, k=n+1)
            for _ in paths:
                args += ",?," + rng.choice(["null", "42", "'雪'", "'[1]'", "json('[]')",
                                            "json_object('x',0)", "json('false')", "'a''b'"])
            for f in ("json_set", "json_insert", "json_replace"):
                self.compare(f"SELECT id,{f}(doc{args}) FROM t ORDER BY id", paths)

    def test_edit_columns(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,doc TEXT)", 512,
                    [(1, '{"a":1}'), (2, '{}'), (3, '{"a":null}'), (4, None)])
        for f in ("json_set", "json_insert", "json_replace"):
            self.compare(f"SELECT {f}(doc,?,?) AS k,count(*) FROM t GROUP BY k ORDER BY k", ["$.a", 1])
            self.compare(f"SELECT id FROM t WHERE {f}(doc,?,?)=? ORDER BY id", ["$.a", 1, '{"a":1}'])
            self.compare(f"SELECT json_group_array({f}(doc,?,json(?))) FROM t", ["$.a", "[1]"])
            self.compare(f"SELECT json_group_array(k) FROM (SELECT {f}(doc,?,?) AS k FROM t ORDER BY id)",
                         ["$.a", 2])
            self.compare(f"SELECT {f}(json_group_array(id) FILTER (WHERE id<=?),?,json_array(?)) FROM t",
                         [3, "$[2]", 4])
            self.compare(f"SELECT {f}(doc,?,?) FROM (SELECT doc FROM t WHERE id=? LIMIT 1)", ["$.a", 3, 1])
            self.compare(f"WITH q AS (SELECT doc FROM t WHERE id=?) SELECT {f}(doc,?,?) FROM q", [1, "$.a", 3])
            self.compare(f"SELECT a.id,{f}(b.doc,'$.a',42) FROM t a LEFT JOIN t b ON a.id=b.id AND b.id<>2 "
                         "ORDER BY a.id")

    def test_edit_errors(self):
        self.create("CREATE TABLE t(doc TEXT)", 512, [('[1,2,]',)])
        for f in ("json_set", "json_insert", "json_replace"):
            for args in ("'[]','$[0]'", "'{}','$.x',1,'$.y'", "'{}','$.x',1.5", "'{}','$.x',x'01'",
                         "'{}','bad',1", "'{}','$.x.',123", "'[]','$[-1]',1", "1.25,'$',0",
                         "'0x','$',1", "'bad',NULL,3", "'[1,2,]','$[0]',1", "'{}','$.k',json('bad')",
                         "'{}'" + ",NULL,0"*17, "'[]'" + ",'$[0]',0"*17):
                self.cli(f"SELECT {f}({args})", error=True)
            self.cli(f"SELECT {f}(doc,?,1) FROM t", "text:$[0]", error=True)
            self.cli(f"SELECT {f}(doc,'$.x',doc) FROM t", error=True)
        self.cli("SELECT " + "json_set('{}','$.a',"*40 + "1" + ")"*40, error=True)
        deep = "["*999 + "0" + "]"*999
        self.compare("SELECT json_replace('[0]','$[0]',json(?))", [deep])
        self.cli("SELECT json_set('[]','$[#][0]',json(?))", "text:"+deep, error=True)
        self.cli("SELECT json_insert('{}','$.a.b',json(?),'$.a',0)", "text:"+deep, error=True)
        self.compare("SELECT json_set('{}',?,1)", ["$"+".a"*1000])
        self.cli("SELECT json_set('{}',?,1)", "text:$"+".a"*1001, error=True)

    def test_remove_aggregate(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,doc TEXT)",
                    rows=[(1,'{"a":[1,2]}'), (2,'{"a":[3]}'), (3,'{}'), (4,None)])
        self.compare("SELECT json_group_array(json_remove(doc,?)) FROM t", ["$.a[0]"])
        self.compare("SELECT json_group_array(DISTINCT json_remove(doc,'$.a')) FROM t")
        self.compare("SELECT json_group_array(j) FROM (SELECT json_remove(doc,'$.a') AS j FROM t ORDER BY id)")
        self.compare("SELECT json_remove(json_group_array(json_extract(doc,?)) FILTER (WHERE id<=?),?,?) "
                     "AS list FROM t", ["$.a", 3, "$[#-1]", "$[0][0]"])
        self.compare("SELECT json_remove(json_group_array(id),?) FROM t WHERE id<?", ["$[#-1]", 0])
        self.compare("SELECT id,count(*) FROM t GROUP BY id ORDER BY json_remove(json_group_array(id),'$[0]'),id")

    def test_remove_errors(self):
        self.create("CREATE TABLE t(doc TEXT)", rows=[('{"a":1,"b":[1,]}',)])
        for sql in ("SELECT json_remove(doc,'$.a') FROM t", "SELECT json_remove(doc,'$') FROM t",
                    "SELECT json_remove(doc,NULL) FROM t", "SELECT json_remove(doc) FROM t",
                    "SELECT json_remove('[]',1)", "SELECT json_remove(1.25,'$.k')",
                    "SELECT json_remove(x'3132','$')", "SELECT json_remove('[1,2,]','$[#-1]')",
                    "SELECT json_remove('[]'" + ",'$[0]'"*17 + ")",
                    "SELECT json_remove(jsonb_group_array(doc),'$[0]') FROM t"):
            self.cli(sql, error=True)
        for path in ("$[#-]", "$[#2]", "$[#--1]", "$[#-2147483648]", "$[-1]", '$."x', '$."x"x', r'$."a\"b"'):
            self.cli("SELECT json_remove('[1]',?)", "text:"+path, error=True)
        self.cli("SELECT json_remove(?,?)", "text:" + "["*1001 + "]"*1001, "text:$", error=True)
        self.compare("SELECT json_remove(?,?)", ["["*1000 + "]"*1000, "$[0]"])

    def test_remove_limits(self):
        # Repeated reads of one array share its count. Sequential edits
        # must recount and their total extra scan volume is bounded.
        doc = '["' + "x"*(5*1024*1024) + '",1]'
        self.create("CREATE TABLE t(doc TEXT)", 65536, [(doc,)])
        self.compare("SELECT json_extract(doc" + ",'$[#-1]'"*16 + ") FROM t")
        error = self.cli("SELECT json_remove(doc" + ",'$[#-9]'"*16 + ") FROM t", error=True)
        self.assertIn("lookahead limit", error)
        self.compare("SELECT " + ",".join(["json_remove(doc,'$[0]')"]*4) + " FROM t")
        error = self.cli("SELECT " + ",".join(["json_remove(doc,'$[1]')"]*4) + " FROM t", error=True)
        self.assertIn("payload limit", error)

    def test_json_constructors(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY)")
        for sql in (
            "SELECT json_array(),json_object(),json_quote(NULL),json_quote('abc\"xyz')",
            "SELECT json_array(1,2+3,NULL,true,false,'雪','a''b','[1]',json('[1]'))",
            "SELECT json_array(-9223372036854775808,9223372036854775807)",
            "SELECT json_object('id',1,'tracks',json_array('a','b'),'id',2,'none',NULL)",
            "SELECT json_object('a',json_object('b',json_object('c','d')))",
            "SELECT json_object(json('[1]'),json_quote('hi'),'',json_quote(json('[2]')))",
            "SELECT json_array(json_quote('a'),json_quote(NULL),json_quote(2),json_array('[1]'))",
            "SELECT json_array(CASE WHEN 1 THEN json('[1]') ELSE json('broken') END, "
            "coalesce(NULL,json_array(2)),ifnull(json_object(),json('broken')), +json_array())",
            """SELECT json_array(json_extract('{"k":[1]}','$.k'), '[true]'->0, '[true]'->>0, """
            """'{"a":"x"}' -> 'a', '[1]' ->> '$', json_array(1)=1, json_object() IS NOT NULL)""",
            "SELECT json_array(typeof(json_array(1)),json_type(json_object()),json_array_length(json_array(1,2)))",
            "SELECT json_extract(json_object('a',json_array(1,2)),'$.a[1]'), json_array(3,4)->>1",
            "SELECT json_quote((CASE WHEN 0 THEN json_array(1) ELSE '[2]' END))",
            "SELECT CASE WHEN 1 THEN json_array(1) ELSE json_quote(x'ff') END, coalesce(1,json_object(NULL,1))",
            "VALUES(json_array(1,2)),(json_object('a',3))",
            "SELECT json_group_array(v) FROM (SELECT json_array(1,2) AS v)",
            "SELECT json_group_array(json(v)) FROM (SELECT json_array(1,2) AS v)",
        ):
            with self.subTest(sql=sql):
                self.compare(sql)
        for value in ("", "a\"b\\c", "O'Reilly", "[]", "🍒", 0, 2**63-1, -(2**63)):
            self.compare("SELECT json_quote(?),json_object(?,json_array(?,?)),json_array(?,?)",
                         [value, "key", value, value, 1, value])
        self.compare("SELECT json_array(CASE WHEN ? THEN json_array(?) ELSE json_object(?,?) END,?)",
                     [0, 1, "k", 2, 3])

    def test_constructor_subtypes(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY)")
        # Exercise the same selected value through every lazy branch.
        # A skipped arm can have a different subtype from the chosen one.
        for source in ("'[1]'", "json('[1]')", "json_quote('[1]')", "json_array(1)",
                       "'[[1]]'->0", "'[[1]]'->>0", "json_extract('[[1]]','$[0]')", "NULL"):
            choices = [f"({source})", f"CASE WHEN 1 THEN {source} ELSE 's' END",
                       f"CASE 2 WHEN 2 THEN {source} ELSE json('[]') END",
                       f"CASE WHEN 0 THEN json('[]') ELSE {source} END",
                       f"ifnull({source},json('[]'))", f"coalesce(NULL,{source},'s')"]
            self.compare("SELECT json_array(" + ",".join(choices) + ")")

    def test_json_constructor_limits(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY)")
        for call in ("json_quote()", "json_quote('a',2)", "json_object('a')", "json_object(NULL,1)",
                     "json_object(1,1)", "json_array(1,)", "json_array(,1)", "json_quote(x'ff')",
                     "json_object('a',x'ff')", "json_array(1.5)", "json_array(json('broken'))",
                     "json_array(" * 36 + "1" + ")" * 36,
                     "json_array(" + ",".join(["1"] * 65) + ")"):
            with self.subTest(call=call):
                self.cli("SELECT " + call, error=True)
        self.compare("SELECT json_array(" + ",".join(["1"] * 64) + ")")
        self.cli("SELECT CASE WHEN 1 THEN 1 ELSE json_object('odd') END", error=True)
        self.cli("SELECT json_object(?,1)", "1", error=True)
        self.cli("SELECT json_quote(?)", error=True)
        # The inner result and the completed array each fit alone. Together
        # they exceed the shared 16 MiB allowance for this expression.
        paths = ",'$'" * 16
        nested = f"json_extract(json_extract(?{paths}){paths})"
        doc = "text:" + json.dumps(["a" * 40000])
        self.assertIn("payload limit", self.cli(f"SELECT json_array({nested})", doc, error=True))
        self.assertEqual(self.cli(f"SELECT coalesce(1,json_array({nested}))", doc), "[1]\n")
        edit = f"json_set('[]','$[#]',{nested})"
        self.assertIn("payload limit", self.cli(f"SELECT {edit}", doc, error=True))
        self.assertEqual(self.cli(f"SELECT coalesce(1,{edit})", doc), "[1]\n")

    def test_json_list_elements(self):
        rows = [(i, i%3, doc) for i, doc in enumerate((
            None, '{}', '{"a":null}', '{"a":true}', '{"a":false}', '{"a":-0}',
            '{"a":"[1]"}', '{"a":[1]}', '{"a": { "b" : 1.20, "b": 3 }}',
            r'{"a":"\u00e9\u0000a"}', r'{"a":"a\"b\n"}', '{"a":[{"b":"雪🪐"}]}',
        ))]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER, doc TEXT); CREATE INDEX docs ON t(doc)", 512, rows)
        expressions = ("json_extract(doc,'$.a')", "doc->'a'", "doc->>'a'", "json(doc)",
                       "json_extract(doc,'$.a','$.b')", "json_type(doc,'$.a')", "json_array_length(doc,'$.a')",
                       "json_valid(doc)", "doc -> 'a' -> 0 ->> 'b'")
        for expr in expressions:
            for fn in ("json_group_array({})", "json_group_object(id,{})", "json_group_array(json_object('v',{}))"):
                item = fn.format(expr)
                self.compare(f"SELECT {item},length({item}) FROM t NOT INDEXED")
                self.compare(f"SELECT {item} FILTER (WHERE 0) FROM t")
                if sqlite3.sqlite_version_info >= (3, 45):
                    ordered = item[:-1] + " ORDER BY id DESC)"
                    self.compare(f"SELECT k,{ordered} FILTER (WHERE id>=1) FROM t GROUP BY k ORDER BY k")
        self.compare("SELECT json_group_array(json_extract(doc,?)) FILTER (WHERE id>=?) FROM t WHERE id<=?",
                     ["$.a", 2, 9])
        self.compare("SELECT k FROM t GROUP BY k ORDER BY json_group_array(json_extract(doc,?)),k", ["$.a"])
        self.compare("SELECT json_group_array(doc ->> ?) FROM t INDEXED BY docs WHERE doc=?", ["a", '{"a":[1]}'])
        self.compare("SELECT json_group_array(json_extract(doc,'$.a')) FROM t WHERE id<0")
        self.compare("SELECT json_group_array(j) FROM (SELECT json_extract(doc,'$.a') AS j FROM t ORDER BY id)")
        self.compare("SELECT json_group_array(json_extract(q.j,?)) FROM "
                     "(SELECT doc AS j FROM t WHERE id>=? ORDER BY id LIMIT ?) q", ["$.a", 1, 9])
        self.compare("WITH q AS (SELECT doc AS j FROM t WHERE id>=? ORDER BY id LIMIT ?) "
                     "SELECT json_group_array(q.j -> ?) FROM q", [1, 9, "a"])
        self.compare("SELECT x.id,json_group_array(json_extract(y.doc,'$.a')) FROM t x LEFT JOIN t y "
                     "ON x.id=y.id AND y.id>6 GROUP BY x.id ORDER BY x.id")

    def test_distinct_json_elements(self):
        rows = [(i, i%2, doc) for i, doc in enumerate((
            '{"x":"[1]"}', '{"x":[2]}', '{"x":[1]}', '{"x":"[2]"}', '{"x":true}', '{"x":1}',
            '{"x":1,"y":0}', '{}', '{"x":null}', None, '{"x":"1"}', r'{"x":"\u0031"}', '{"x":[ 1 ]}',
        ))]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,g INTEGER,doc TEXT)", 512, rows)
        for expr in ("json_extract(doc,'$.x')", "doc->'x'", "doc->>'x'", "json_type(doc,'$.x')",
                     "json_extract(doc,'$.x','$.y')", "json(doc)"):
            for guard in ("", " FILTER (WHERE id>0)", " FILTER (WHERE 0)"):
                self.compare(f"SELECT json_group_array(DISTINCT {expr}){guard} FROM t")
                if sqlite3.sqlite_version_info >= (3, 45):
                    call = f"json_group_array(DISTINCT {expr} ORDER BY id DESC){guard}"
                    self.compare(f"SELECT {call} FROM t")
                    self.compare(f"SELECT g,{call} FROM t GROUP BY g ORDER BY 1")
        self.create("CREATE TABLE t(doc TEXT)", rows=[('{"x":1}',), ('{"x":1.0}',)])
        self.cli("SELECT json_group_array(DISTINCT doc->>'x') FROM t", error=True)

    def test_json_list_constants(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY)")
        # Pinned Turso agg-functions.sqltest lines 388 and 395.
        self.compare("""SELECT JSON_GROUP_ARRAY(JSON_EXTRACT('{"name":"Alice"}', '$.name'))""")
        self.compare("""SELECT JSON_GROUP_ARRAY('{"name":"Alice"}' ->> '$.name')""")
        self.compare("SELECT json_group_array(json_extract(NULL,'$')),json_group_array(NULL ->> 'a')")
        for doc in ('{"a":[1]}', '{"a":"[1]"}', '{"a":true}', '{}', r'{"a":"\u0041"}'):
            self.compare("SELECT json_group_array(json_extract(?,?)),json_group_array(? -> ?),"
                         "json_group_array(? ->> ?),json_group_array(?)", [doc, "$.a", doc, "a", doc, "a", doc])
        self.compare("SELECT 2,json_group_array(json_extract(?,?,?)) AS a, json_group_array(NULL) WHERE ?",
                     ['{"a":1}', '$.a', '$.b', 0])
        self.compare("SELECT json_group_array(json_extract('bad','$')) WHERE 0")
        self.compare("SELECT json_group_array(json_object('id',?,'tags',json_array(?,?)))", [42, "abc", 2])
        self.compare("SELECT json_group_array(CASE WHEN ? THEN json(?) ELSE ? END),? AS x,"
                     "json_group_array(json_quote(?)) WHERE ? LIMIT ?", [1, "[1]", "[]", 3, "snow", 1, 1])
        self.compare("SELECT json_group_array(json_object(NULL,json('bad'))),json_group_array(json(1)) WHERE 0")
        self.compare("SELECT json_group_array(json_array(json_extract(?,?)) -> 0)", ['{"a":[1]}', "$.a"])
        self.cli("SELECT json_group_array(json_object('id')) WHERE 0", error=True)
        self.cli("SELECT json_group_array(json_array(?)) WHERE 0", error=True)
        self.compare("SELECT json_group_array(json(?)) LIMIT ? OFFSET ?", ["[]", 1, 1])
        self.compare("SELECT j FROM (SELECT json_group_array(json_extract(?,?)) AS j)", ['{"a":[1]}', '$.a'])

    def test_json_list_budget(self):
        # A single fragment fits. Repeating paths must charge the
        # reconstructed bytes, even when they come from one stored value.
        self.create("CREATE TABLE t(doc TEXT)", 65536, [('["' + 'x'*(2**20) + '"]',)])
        paths = ",'$'" * 16
        for qualifier in ("", "DISTINCT "):
            self.assertIn("payload limit", self.cli(
                f"SELECT json_group_array({qualifier}json_extract(doc{paths})) FROM t", error=True))
        half = ",'$'" * 8
        self.assertIn("payload limit", self.cli(
            f"SELECT json_group_array(json_extract(doc{half})),json_group_object('x',json_extract(doc{half})) "
            "FROM t", error=True))
        self.compare(f"SELECT json_group_array(json_extract(doc{paths})) FILTER (WHERE 0) FROM t")

    def test_json_list_errors(self):
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, doc TEXT)",
                    rows=[(1, '{"a":1}'), (2, '{"a":2} junk'), (3, b'[]'), (4, '{"a":1.5}')])
        self.compare("SELECT json_group_array(json_extract(doc,'$.a')) FILTER (WHERE id=1) FROM t")
        self.compare("SELECT json_group_array(doc->'a') FROM t WHERE id=4")
        for query in (
            "SELECT json_group_array(json_extract(doc,'$.a')) FROM t WHERE id<=2",
            "SELECT json_group_object(id,doc->'a') FROM t WHERE id=3",
            "SELECT json_group_array(doc->>'a') FROM t WHERE id=4",
            "SELECT json_group_array(doc->>'a'->'b') FROM t",
            "SELECT json_group_array(json_extract(doc,'$[')) FROM t WHERE id<0",
            "SELECT json_group_array(json_extract(doc,'$.a')) OVER () FROM t",
            "SELECT json_group_array(json_extract('[]','$['))",
            "SELECT json_group_array(json_extract('bad','$'))",
            "SELECT json_group_array(json_extract('1.25','$'))",
            "SELECT json_group_array(json_extract(doc,'$.a')) FROM t GROUP BY id ORDER BY id LIMIT 1",
        ):
            with self.subTest(query=query):
                self.cli(query, error=True)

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

    def test_many_paths(self):
        docs = [None, "null", "false", "-0", "0.2E+01", '"a b"', '["x"]', "[]",
                r'{"a":{"x":true},"a":{"x":false,"y":2}}', r'{"a":{},"a":{"x":1}}',
                r'{"\u0061":{"y":[3]},"a":1}', r'{"a":[{"x":"\u0000"}],"ab":"a\"b","abc":-0.125}']
        rng = random.Random(1964)
        for i in range(256):
            entry = {"x": rng.choice([True, False, i, -i, i/4, None, "a\0b", '🪐"雪', [], {}])}
            doc = {"a": [entry, {"x": i}], "ab": entry, "abc": i, "abc0": [1], "abc1": "雪"}
            docs.append(json.dumps(doc, indent=i % 3, ensure_ascii=i % 2 == 0))
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY,doc TEXT)", 512, list(enumerate(docs)))
        paths = ["$.a[0].x", "$.a[0]", "$", "$.a", "$.a[0].x", "$.abc", "$.ab", "$.abc0", "$.abc1",
                 "$.a[1].x", "$.a.x", "$.a.y", "$.missing", "$[0]", "$.abc1", "$"]
        for seq in (paths, list(reversed(paths)), paths[:2], paths[2:10]):
            args = ",".join("?" for _ in seq)
            self.compare(f"SELECT id,json_extract(doc,{args}) FROM t ORDER BY id", seq)
        self.compare("SELECT json_extract(),json_extract('bad'),json_extract(?,NULL,'$.x')", ["{}"])
        self.compare("SELECT count(*) FROM t WHERE json_extract(doc,'$.a','$.b')='[null,null]'")
        self.compare("SELECT json_extract(doc,?,?) AS k,count(*) FROM t GROUP BY k ORDER BY k", paths[:2])
        self.compare("SELECT json_extract(j,?,?) FROM (SELECT json_group_array(id) AS j FROM t WHERE id<?)",
                     ["$[1]", "$[0]", 2])
        self.cli("SELECT json_extract(doc" + ",'$'"*17 + ") FROM t", error=True)
        self.cli("SELECT json_extract(?, '$',NULL)", "text:bad", error=True)
        self.cli("SELECT json_extract(doc,'$.a','$.b'),count(*) FROM t "
                 "GROUP BY json_extract(doc,'$.b','$.a')", error=True)
        self.cli("SELECT json_extract(?, '$.x', '$.y')", 'text:{"x":3,"y":1,"z":}', error=True)

    def test_repeated_path_byte_limit(self):
        self.create("CREATE TABLE t(doc TEXT)", 65536, [('"' + 'x'*(2**20) + '"',)])
        error = self.cli("SELECT json_extract(doc" + ",'$'"*16 + ") FROM t", error=True)
        self.assertIn("payload limit", error)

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

        # Even a later root replacement cannot excuse an oversized intermediate edit.
        full = '["' + 'a'*(size-4) + '"]'
        self.create("CREATE TABLE t(doc TEXT)", 65536, [(full,)])
        error = self.cli("SELECT json_set(doc,'$[#]',1,'$',0) FROM t", error=True)
        self.assertIn("JSON edit exceeds", error)
        self.compare("SELECT json_replace(doc,'$[0]',0) FROM t")

    def test_extract_scalar_and_fragment(self):
        values = [None, True, False, -2**63, 2**63-1, -2**63-1, 2**63, 2**53+1, 0, -0.0, 2.0, -1.75,
                  "null", "42", "", "é雪🪐", '\0\0after\n', '\\"/\b\f\r\n\t', [0, {"label": "a b"}], {"x": 4}]
        docs = [json.dumps({"item": [v, {"v": v}]}, ensure_ascii=ascii_only, indent=2)
                for v in values for ascii_only in (True, False)]
        docs += [None, '{}', r'{"item": [10], "item": [20]}', r'{"\u0069tem":[null],"item":[2]}',
                 r'{"item":[{"a": 1e+09, "a": -0, "a": 1.2020, "b": " [ ] \\ \"  \/ \u00Aa"}]}',
                 r'{"item":["\uD83E\uDE90\u0000\u2603"]}', r'{"item":["\\u0000"]}',
                 '{"item": ["hello"]}\0ignored', '{"item":[true]}' + ' ' * 12000]
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, doc TEXT)", 512, list(enumerate(docs)))
        for p in ("$", "$.item", "$.item[0]", "$.item[1].v", "$.item[0].x", "$.absent"):
            self.compare("SELECT id,json_extract(doc,?),json_type(doc,?),json(doc) FROM t ORDER BY id", [p, p])
        self.compare("SELECT json_extract(?,?),json_extract(?,?),json_extract(?,?)",
                     ['"abc"', '$', 'true', '$', '[]', '$[0]'])
        self.compare("SELECT json_extract(1,'$'),json_extract(NULL,'$'),json_extract('null','$'),json_extract('{}',NULL)")
        self.compare("SELECT json_extract(json(?),?),json_extract(json_extract(?,?),?)",
                     ['[ 3 ]', '$[0]', '{"a":[false]}', '$.a', '$[0]'])
        self.compare("SELECT json_extract(items,?) FROM (SELECT json_group_array(id) AS items FROM t WHERE id<=?)",
                     ["$[0]", 0])
        self.compare("SELECT json_extract(d,?) FROM (SELECT doc AS d FROM t WHERE id>=? ORDER BY id LIMIT ?) "
                     "ORDER BY d", ['$.item[0]', 7, 5])

    def test_extract_filters_and_groups(self):
        docs = [None, "{}", '{"a":null}', '{"a":"abc"}', '{"a":"2"}', '{"a":0}', '{"a":false}',
                '{"a":true}', '{"a":-1.25}', '{"a":2}', '{"a":1.5}', '{"a":[3]}', '{"a":{"b":1}}']
        self.create("CREATE TABLE t(doc TEXT,id INTEGER PRIMARY KEY) WITHOUT ROWID", 512,
                    [(doc, i) for i,doc in enumerate(docs)])
        for cond in ("=1", "='2'", "!='abc'", "IS NULL", "IS NOT NULL", ">0.5", "BETWEEN -1.5 AND 1",
                     "IN ('abc',2,NULL)", "NOT IN (0,'2')"):
            self.compare(f"SELECT id FROM t WHERE json_extract(doc,'$.a') {cond} ORDER BY id")
        self.compare("SELECT json_extract(doc,?) AS k,count(*) FROM t GROUP BY k ORDER BY k", ["$.a"])
        self.compare("SELECT json_extract(d,?) AS k,count(*) FROM (SELECT doc AS d FROM t WHERE id>=?) "
                     "GROUP BY json_extract(d,?) ORDER BY k", ["$.a", 0, "$.a"])
        self.create("CREATE TABLE t(doc TEXT,id INTEGER PRIMARY KEY)", rows=[(v,i) for i,v in enumerate(docs)])
        self.compare("SELECT a.id,json_extract(b.doc,?) FROM t a LEFT JOIN t b ON a.id=b.id "
                     "AND json_extract(b.doc,?)=? ORDER BY a.id", ["$.a", "$.a", "abc"])

    def test_extract_rejections(self):
        self.create("CREATE TABLE t(doc TEXT)", rows=[('{"a":1,"bad":[1,]}',)])
        for doc in (r'"\ud800"', r'"\udc00"', r'"\ud800\u0020"', '"unfinished', '1e999', '["a",]', '{a:2}'):
            self.cli("SELECT json_extract(?,'$')", "text:"+doc, error=True)
        for sql in ("SELECT json_extract(doc,'$.a') FROM t", "SELECT json_extract(doc,0) FROM t",
                    "SELECT json_extract(x'3132','$')", "SELECT json(1.25)", "SELECT json_extract(1.25,'$')",
                    "SELECT json_extract('bad',NULL)", "SELECT json_extract('[]','$[no]')",
                    "SELECT json_extract(doc,'$.a'),count(*) FROM t GROUP BY json_extract(doc,'$.b')"):
            self.cli(sql, error=True)

    def test_arrows(self):
        values = [None, True, False, -2**63, 2**63-1, 2**53+1, 4, -0.0, 2.0, -1.375, "", "2", "null", "a\0b",
                  'a\n"\\🪐', [1, 2], {"ok": False}]
        docs = [json.dumps({"a": [{"key": v}], "1": "digit", "a.b": v}, indent=2) for v in values]
        docs.extend([None, "{}", "null", '[3,"b"]', r'{"a":[{"key":"\u0000x"}]}', '{"a":null,"a":[1]}'])
        self.create("CREATE TABLE t(id INTEGER PRIMARY KEY, doc TEXT)", 512, list(enumerate(docs)))
        for op in ("->", "->>"):
            for path in ("$.a[0].key", "$", "a", "$.1", 1, "a.b", "missing"):
                self.compare(f"SELECT id,doc {op} ? FROM t ORDER BY id", [path])
            self.compare(f"SELECT id,doc->'a'->0{op}'key' FROM t ORDER BY id")
            self.compare(f"SELECT id,doc -> ? -> ? {op} ? FROM t ORDER BY id", ["a", 0, "key"])
            self.compare(f"SELECT count(*) FROM t WHERE doc->'a'->0{op}'key' IS NULL")
            self.compare(f"SELECT doc->'a'->0{op}'key' AS k,count(*) FROM t GROUP BY k ORDER BY k")
        self.compare("SELECT id FROM t WHERE doc->'a'->0->>'key'>=2.0 ORDER BY id")
        self.compare("SELECT id FROM t WHERE doc->'a'->0->'key'='null' ORDER BY id")
        self.compare("SELECT x.id,y.doc->'a'->0->>'key' FROM t x LEFT JOIN t y "
                     "ON x.id=y.id AND y.doc->'a'->0->>'key'=? ORDER BY x.id", ["null"])
        self.compare("SELECT d -> ? ->> ? FROM (SELECT doc AS d FROM t WHERE id=?)", ["a", 0, 5])
        self.compare("WITH q AS (SELECT doc FROM t WHERE id>=?) SELECT doc -> ? ->> ? FROM q ORDER BY doc LIMIT ?",
                     [3, "a", 0, 4])

    def test_arrow_precedence_and_types(self):
        self.create("CREATE TABLE t(doc TEXT)", rows=[('{"a":1}',)])
        self.compare("SELECT 2 + '[3,4]' ->> 1 * 2, 2 * '[3,4]' ->> 0, 8 / ('[1,4]' ->> 1)")
        self.compare("SELECT '[1,2]' -> true, '[1,2]' ->> false, 'null' -> '$', 'null' ->> '$'")
        self.compare("SELECT '[1,2]' -> NULL, 'null' -> '$' -> '$', '[1]' -> 1 -> '$'")
        self.compare("SELECT typeof(1),typeof(''),typeof(x'00'),typeof(1.25),typeof(NULL)")
        self.compare("SELECT CASE WHEN 0 THEN 'bad' ->> 'x' ELSE ? ->> ? END", ['{"x":42}', "x"])
        for value in (None, False, True, 9007199254740993, 2.25, "title", "null", ["a"], {"b": 1}):
            doc = json.dumps([value])
            self.compare("SELECT ?->0,typeof(?->0),?->>0,typeof(?->>0)", [doc]*4)
        self.compare("SELECT '[1]'" + " -> '$'"*7 + " ->> 0")
        for term in ("'[1]' -> 0.5", "'[1]' -> -1", "'[1]' -> '$[-1]'", "'[]' -> ''",
                     "'{}' ->> 'a' -> 'b'", "'bad' -> NULL", "'[1]' - > 0", "'{}'" + " -> '$'"*9):
            self.cli("SELECT " + term, error=True)
        self.cli("SELECT doc -> 'a',count(*) FROM t GROUP BY doc ->> 'a'", error=True)
        self.cli("SELECT doc -> ? FROM t", "-1", error=True)
        for label in ("1", "01", "0"):
            self.cli("SELECT doc -> ? FROM t", "text:"+label, error=True)
            self.cli("SELECT '{}' ->> ?", "text:"+label, error=True)

    def test_extract_shared_budget(self):
        # Unicode escapes consume six input bytes apiece but only one output byte.
        self.create("CREATE TABLE t(doc TEXT)", 65536, [('"' + r'\u0061' * 180000 + '"',)])
        self.compare("SELECT json_extract(doc,'$'),json_extract(doc,'$') FROM t")
        self.create("CREATE TABLE t(doc TEXT)", 65536, [('"' + "x"*(2**23+1) + '"',)])
        error = self.cli("SELECT json_extract(doc,'$'),json_extract(doc,'$') FROM t", error=True)
        self.assertIn("payload limit", error)

    def test_rejections(self):
        self.create("CREATE TABLE t(doc TEXT,k INTEGER)", rows=[('{"a": [], "bad": [1,]}', 1)])
        for expr in ("json_type(doc,'$.a')", "json_array_length(doc,'$.a')", "json_valid(doc,2)",
                     "json_type(k)", "json_valid(missing)", "json_valid(*)", "json_valid(x'3132')",
                     "json_type('{x:1}')", "json_type('1 2')", "json_valid()", "json_array_length(doc,2)",
                     "json_valid(doc,?)", "json_type('null','.')"):
            self.cli(f"SELECT {expr} FROM t", error=True)
        for path in ("", "$[", "$[]", "$[4294967296]", "$[0]x", "$[-1]", "$.", '$."key', "$..x",
                     "$[0" + "1"*5000 + "]", "$" + ".a"*1001):
            self.cli("SELECT json_type('[]',?)", "text:" + path, error=True)
        self.cli("SELECT json_type(doc,'$.a'),count(*) FROM t GROUP BY json_type(doc,'$.b')", error=True)
        for function in ("json_type", "json_array_length"):
            self.cli(f"SELECT {function}('bad')", error=True)
            self.cli(f"SELECT {function}('bad',NULL)", error=True)
            self.cli(f"SELECT {function}(?,NULL)", "text:bad", error=True)
        self.cli("SELECT json_array_length('[[1,2]')", error=True)
        self.cli("SELECT json_type(x'3132')", error=True)
