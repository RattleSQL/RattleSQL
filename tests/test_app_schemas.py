"""Tables modelled on what common frameworks and applications create. Every one has to open.

The declarations were written for this test. They keep the types, defaults, constraints and quoting
that those tools use, with fewer columns. v0.2.1 opened 15 of the 31 tables."""
from contextlib import closing
import json
import sqlite3

from support import DatabaseCase

APPS = {
"Django": '''CREATE TABLE "django_migrations" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "app" varchar(255) NOT NULL, "name" varchar(255) NOT NULL, "applied" datetime NOT NULL);
CREATE TABLE "auth_user" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "password" varchar(128) NOT NULL, "last_login" datetime NULL, "is_superuser" bool NOT NULL, "username" varchar(150) NOT NULL UNIQUE, "is_active" bool NOT NULL, "date_joined" datetime NOT NULL);
CREATE TABLE "django_admin_log" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "object_id" text NULL, "action_flag" smallint unsigned NOT NULL CHECK ("action_flag" >= 0), "user_id" integer NOT NULL REFERENCES "auth_user" ("id") DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE "django_session" ("session_key" varchar(40) NOT NULL PRIMARY KEY, "session_data" text NOT NULL, "expire_date" datetime NOT NULL);
CREATE TABLE "shop_item" ("id" char(32) NOT NULL PRIMARY KEY, "price" decimal NOT NULL, "meta" text NOT NULL CHECK ((JSON_VALID("meta") OR "meta" IS NULL)), "weight" real NULL, "seen" time NULL);''',
"Rails": '''CREATE TABLE "schema_migrations" ("version" varchar NOT NULL PRIMARY KEY);
CREATE TABLE "ar_internal_metadata" ("key" varchar NOT NULL PRIMARY KEY, "value" varchar, "created_at" datetime(6) NOT NULL, "updated_at" datetime(6) NOT NULL);
CREATE TABLE "posts" ("id" integer PRIMARY KEY AUTOINCREMENT NOT NULL, "title" varchar DEFAULT '' NOT NULL, "published" boolean DEFAULT 0 NOT NULL, "score" float DEFAULT 0.0, "views" bigint DEFAULT 0, "data" json DEFAULT '{}', CONSTRAINT "fk_rails_1" FOREIGN KEY ("views") REFERENCES "ar_internal_metadata" ("key"));
CREATE TABLE "solid_queue_jobs" ("id" integer PRIMARY KEY AUTOINCREMENT NOT NULL, "queue_name" varchar NOT NULL, "priority" integer DEFAULT 0 NOT NULL, "finished_at" datetime(6), "created_at" datetime(6) NOT NULL);''',
"Laravel": '''CREATE TABLE "users" ("id" integer primary key autoincrement not null, "name" varchar not null, "email_verified_at" datetime, "remember_token" varchar, "created_at" datetime);
CREATE TABLE "jobs" ("id" integer primary key autoincrement not null, "queue" varchar not null, "payload" text not null, "attempts" integer not null, "reserved_at" integer);
CREATE TABLE "failed_jobs" ("id" integer primary key autoincrement not null, "uuid" varchar not null, "failed_at" datetime not null default CURRENT_TIMESTAMP);
CREATE TABLE "flags" ("id" integer primary key autoincrement not null, "on" tinyint(1) not null default '1', "kind" varchar check ("kind" in ('a', 'b')) not null default 'a');''',
"SQLAlchemy": '''CREATE TABLE account (id INTEGER NOT NULL, email VARCHAR(255) NOT NULL, active BOOLEAN, created TIMESTAMP DEFAULT CURRENT_TIMESTAMP, ratio FLOAT, PRIMARY KEY (id), UNIQUE (email), CHECK (active IN (0, 1)));
CREATE TABLE tag (id INTEGER NOT NULL, account_id INTEGER, label VARCHAR, ref UUID, body JSON, PRIMARY KEY (id), CONSTRAINT fk FOREIGN KEY(account_id) REFERENCES account (id) ON DELETE CASCADE);
CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL, CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num));''',
"Prisma": '''CREATE TABLE "User" ("id" TEXT NOT NULL PRIMARY KEY, "email" TEXT NOT NULL, "createdAt" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "admin" BOOLEAN NOT NULL DEFAULT false);
CREATE TABLE "Post" ("id" INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, "views" BIGINT NOT NULL DEFAULT 0, "price" DECIMAL, "authorId" TEXT NOT NULL, CONSTRAINT "Post_authorId_fkey" FOREIGN KEY ("authorId") REFERENCES "User" ("id") ON DELETE RESTRICT ON UPDATE CASCADE);
CREATE TABLE "_prisma_migrations" ("id" TEXT PRIMARY KEY NOT NULL, "checksum" TEXT NOT NULL, "finished_at" DATETIME, "started_at" DATETIME NOT NULL DEFAULT current_timestamp, "applied_steps_count" INTEGER UNSIGNED NOT NULL DEFAULT 0);''',
"Anki": '''CREATE TABLE col (id integer PRIMARY KEY, crt integer NOT NULL, conf text NOT NULL, models text NOT NULL);
CREATE TABLE cards (id integer PRIMARY KEY, nid integer NOT NULL, did integer NOT NULL, ord integer NOT NULL, due integer NOT NULL, data text NOT NULL);
CREATE TABLE graves (oid integer NOT NULL, type integer NOT NULL, usn integer NOT NULL, PRIMARY KEY (oid, type)) WITHOUT ROWID;
CREATE TABLE notetypes (id integer NOT NULL PRIMARY KEY, name text NOT NULL COLLATE unicase, config blob NOT NULL);''',
"Firefox places": '''CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url LONGVARCHAR, title LONGVARCHAR, rev_host LONGVARCHAR, visit_count INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0 NOT NULL, typed INTEGER DEFAULT 0 NOT NULL, frecency INTEGER DEFAULT -1 NOT NULL, last_visit_date INTEGER, guid TEXT, url_hash INTEGER DEFAULT 0 NOT NULL);
CREATE TABLE moz_bookmarks (id INTEGER PRIMARY KEY, type INTEGER, fk INTEGER DEFAULT NULL, parent INTEGER, title LONGVARCHAR, dateAdded INTEGER);
CREATE TABLE moz_meta (key TEXT PRIMARY KEY, value NOT NULL) WITHOUT ROWID;''',
"Chrome history": '''CREATE TABLE meta(key LONGVARCHAR NOT NULL UNIQUE PRIMARY KEY, value LONGVARCHAR);
CREATE TABLE urls(id INTEGER PRIMARY KEY AUTOINCREMENT,url LONGVARCHAR,title LONGVARCHAR,visit_count INTEGER DEFAULT 0 NOT NULL,typed_count INTEGER DEFAULT 0 NOT NULL,last_visit_time INTEGER NOT NULL,hidden INTEGER DEFAULT 0 NOT NULL);
CREATE TABLE visits(id INTEGER PRIMARY KEY AUTOINCREMENT,url INTEGER NOT NULL,visit_time INTEGER NOT NULL,from_visit INTEGER,incremented_omnibox_typed_score BOOLEAN DEFAULT FALSE NOT NULL,opener_visit INTEGER);''',
"Chat": '''CREATE TABLE message (_id INTEGER PRIMARY KEY AUTOINCREMENT, key_id TEXT NOT NULL, from_me INTEGER NOT NULL, timestamp INTEGER, text_data TEXT, starred INTEGER, sort_id INTEGER NOT NULL DEFAULT 0);
CREATE TABLE props (_id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, value TEXT);''',
}


class AppSchemas(DatabaseCase):
    def value(self, app, column, kind, row):
        """A value that passes the CHECK constraints above."""
        kind = kind.lower()
        if column == "kind":
            return "a"
        if column in ("meta", "data", "body"):
            return "{}"
        if app == "SQLAlchemy" and column == "active":
            return row % 2
        if any(part in kind for part in ("int", "bool", "float", "real", "decimal")):
            return row + 1
        return f"v{row}"

    def test_every_table_opens(self):
        opened = 0
        for app, script in APPS.items():
            self.file.unlink(missing_ok=True)
            with closing(sqlite3.connect(self.file)) as db:
                db.create_collation("unicase", lambda a, b: (a > b) - (a < b))
                db.executescript(script)
                names = [name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'"
                                                      " AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
                expected = {}
                for name in names:
                    columns = db.execute(f'PRAGMA table_info("{name}")').fetchall()
                    for row in range(3):
                        values = [self.value(app, column[1], column[2], row) for column in columns]
                        db.execute(f'INSERT INTO "{name}" VALUES ({",".join("?" * len(values))})', values)
                    expected[name] = [list(row) for row in db.execute(f'SELECT * FROM "{name}"')]
                db.commit()
            for name in names:
                with self.subTest(app=app, table=name):
                    found = [json.loads(line) for line in self.cli(f'SELECT * FROM "{name}"').splitlines()]
                    self.assertEqual(sorted(map(json.dumps, found)), sorted(map(json.dumps, expected[name])))
                    opened += 1
        self.assertEqual(opened, 31)

    def test_names_written_as_strings(self):
        """FTS5 creates its tables this way, so a search index used to hide them."""
        self.create("""CREATE TABLE 'search_data'('id' INTEGER PRIMARY KEY, block BLOB, 'it''s' TEXT,
                         CONSTRAINT 'c' UNIQUE ('block'), FOREIGN KEY ('block') REFERENCES 'other'('x'));
                       INSERT INTO search_data VALUES (1, x'00ff', 'a');""")
        self.assertEqual(json.loads(self.cli("SELECT * FROM search_data")), [1, {"hex": "00ff"}, "a"])
        self.assertEqual(json.loads(self.cli('SELECT "it\'s", id FROM search_data')), ["a", 1])
        with closing(sqlite3.connect(self.file)) as db:
            try:
                db.execute("CREATE VIRTUAL TABLE notes USING fts5(title, body)")
            except sqlite3.OperationalError:
                self.skipTest("SQLite without FTS5")
            db.execute("INSERT INTO notes VALUES ('Titan', 'a moon of Saturn')")
            db.commit()
            for name in ("data", "idx", "content", "docsize", "config"):
                with self.subTest(name=name):
                    sql = f"SELECT * FROM notes_{name}"
                    expected = [[{"hex": v.hex()} if isinstance(v, bytes) else v for v in row] for row in db.execute(sql)]
                    self.assertEqual([json.loads(line) for line in self.cli(sql).splitlines()], expected)
        self.assertIn("root page", self.cli("SELECT * FROM notes", error=True))

    def test_foreign_key_clauses(self):
        for clause in ("", "ON DELETE CASCADE", "MATCH SIMPLE ON UPDATE SET NULL", "NOT DEFERRABLE", "DEFERRABLE",
                       "ON DELETE NO ACTION DEFERRABLE INITIALLY DEFERRED", "NOT DEFERRABLE INITIALLY IMMEDIATE", "NOT NULL",
                       "DEFERRABLE INITIALLY DEFERRED NOT NULL DEFAULT 3"):
            for ddl in (f"v INTEGER REFERENCES p(id) {clause}, w TEXT",) + (() if "NULL" in clause and "SET" not in clause else
                       (f"v INTEGER, w TEXT, FOREIGN KEY (v) REFERENCES p(id) {clause}",)):
                with self.subTest(ddl=ddl):
                    self.create(f"CREATE TABLE p(id INTEGER PRIMARY KEY); CREATE TABLE t({ddl}); INSERT INTO t VALUES (1, 'x');")
                    self.assertEqual(json.loads(self.cli("SELECT * FROM t")), [1, "x"])
