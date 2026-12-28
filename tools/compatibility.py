"""Compare the published CLI, checked main and both installed preview drivers with SQLite."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

import corpus
from matrix import ROOT, BINARY
from node_corpus import consumer
import snapshot_demo

TAG = "v0.1.0"
SHA256 = "3fb6af0aacf00a315fcd722fda628e9cae1e156034e8cee60ac388da72b3cab2"


def download(app, tag=TAG, digest=SHA256):
    name = f"rattlesql-{tag}-linux-x86_64"
    archive = corpus.source(f"RattleSQL/RattleSQL/releases/download/{tag}/{name}.tar.gz",
                            digest, origin="https://github.com/")
    release = app / "released"
    with tarfile.open(archive) as tar:
        release.write_bytes(tar.extractfile(f"{name}/rattlesql").read())
    release.chmod(0o500)
    expected = f"RattleSQL {tag.removeprefix('v')}"
    if subprocess.check_output([release, "--version"], timeout=10, text=True).strip() != expected:
        raise ValueError("unexpected release")
    print(f"{tag} archive verified · {digest}", flush=True)
    return release


def reject_cli(binary, path, args, reason):
    result = subprocess.run([binary, path, *args], timeout=10, capture_output=True)
    if result.returncode != 1 or result.stdout or reason.encode() not in result.stderr:
        raise ValueError(f"expected {reason!r} from {binary} on {path.name}, {args}: {result}")


def refusals(app, driver, node):
    import crash

    def check(path, sql, reason, code="RSQL_OPEN", *, sidecar=False, alias=False, released_reason=None):
        before = {p: corpus.fingerprint(p) for p in path.parent.glob(path.name + "*")}
        if alias:
            # v0.1.0 looks only beside the supplied name. Preserve this negative control.
            corpus.compare(path, [sql], [("Titan", 30), ("Europa", 30)], binary=app / "released")
        else:
            reject_cli(app / "released", path, [sql], released_reason or reason)
        reject_cli(BINARY, path, [sql], reason)
        sources = [(driver.visit, driver.query, path)]
        if not sidecar:
            sources.append((driver.visit_image, driver.query_image, path.read_bytes()))
        for visit, query, source in sources:
            calls = []
            for run in (lambda: visit(source, sql, calls.append, on_columns=calls.append),
                        lambda: query(source, sql)):
                try:
                    run()
                except driver.OperationalError as exc:
                    if calls or exc.code != code or reason not in str(exc):
                        raise
                else:
                    raise ValueError(f"Python accepted {path.name}, {sql}")
        subprocess.run(["node", "corpus.js", path, sql, "[]", code, *(["path"] if sidecar else [])],
                       check=True, timeout=15)
        if before != {p: corpus.fingerprint(p) for p in path.parent.glob(path.name + "*")}:
            raise ValueError(f"refusal changed {path} or a sidecar")

    sql = "SELECT * FROM moons"
    moons = app / "moons.db"
    for statement, reason in (("DELETE FROM moons", "unsupported SQL"),
                              ("SELECT missing FROM moons", "unknown column")):
        check(moons, statement, reason, "RSQL_SQL")
    check(moons, sql + " JOIN moons", "distinct table names", "RSQL_SQL",
          released_reason="unsupported trailing syntax")
    for name, pragma, reason in (("wal", "journal_mode=WAL", "rollback journal mode"),
                                 ("utf16", "encoding='UTF-16le'", "UTF-8 text encoding")):
        path = app / f"{name}.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA {pragma}")
            db.execute("CREATE TABLE moons(id INTEGER PRIMARY KEY)")
        check(path, sql, reason)
    short = app / "short.db"
    short.write_bytes(moons.read_bytes()[:-1])
    check(short, sql, "incomplete page")
    guarded = app / "guarded.db"
    guarded.write_bytes(moons.read_bytes())
    (app / "guarded.db-wal").touch()
    check(guarded, sql, "journal or WAL", sidecar=True)
    folder = app / "crash"
    folder.mkdir()
    path = folder / "transfer.db"
    crash.stop_at(folder, "debit")
    check(path, crash.SQL, "journal or WAL", sidecar=True)
    before = {p: corpus.fingerprint(p) for p in folder.iterdir()}
    attempt = subprocess.run([sys.executable, app / "examples/snapshot.py", path], cwd=folder,
                             timeout=10, capture_output=True)
    if attempt.returncode != 1 or attempt.stdout or b"recover" not in attempt.stderr:
        raise ValueError(f"expected SQLite backup to refuse a hot journal: {attempt}")
    if before != {p: corpus.fingerprint(p) for p in folder.iterdir()}:
        raise ValueError("SQLite backup changed the interrupted transaction")
    shortcut = folder / "shortcut.db"
    shortcut.symlink_to(path.name)
    check(shortcut, crash.SQL, "journal or WAL", sidecar=True, alias=True)
    other = folder / "other.db"
    other.hardlink_to(path)
    check(other, crash.SQL, "hard link", sidecar=True, alias=True)
    other.unlink()
    print("Four SQL refusals, three unusable snapshots and two path-only guards passed", flush=True)
    print("Symlink and hard link: v0.1.0 shows 30 + 30. Main and both drivers refused.", flush=True)

    # Preserve the original for SQLite. Only the disposable control loses its sidecar.
    partial = folder / "control.db"
    partial.write_bytes(path.read_bytes())
    if crash.sqlite(partial) != crash.HALF or crash.compare_recovery(folder) != crash.OLD:
        raise ValueError("unexpected balances after the debit")
    if (folder / "transfer.db-journal").exists():
        raise ValueError("SQLite left a hot journal")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for binary in (app / "released", BINARY):
            corpus.compare(path, [crash.SQL], db.execute(crash.SQL), binary=binary)
        for visit, source in ((driver.visit, path), (driver.visit_image, path.read_bytes())):
            corpus.compare_native(visit, source, crash.SQL, db.execute(crash.SQL))
        node(path, crash.SQL, db)
        # Clean single-link snapshots remain accessible through the symlink.
        corpus.compare(shortcut, [crash.SQL], db.execute(crash.SQL))
        corpus.compare_native(driver.visit, shortcut, crash.SQL, db.execute(crash.SQL))
        node(shortcut, crash.SQL, db)
    print("File alone: 30 + 30. After independent recoveries all four readers saw 70 + 30.", flush=True)


def new_features(app, driver, node):
    path = app / "indexed.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE t(id INTEGER PRIMARY KEY, k INTEGER);
            INSERT INTO t VALUES(1,4),(2,4),(3,5);
            CREATE INDEX by_k ON t(k);
        """)
    before = corpus.fingerprint(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        release = app / "released"
        reject_cli(release, path, ["--index", "by_k"], "single SELECT")
        corpus.compare(path, ["--index", "by_k"], db.execute("SELECT k,id FROM t ORDER BY k,id"))
        for sql, params, reason in (("SELECT * FROM t ORDER BY id LIMIT -1", [], "nonnegative limit"),
                                    ("SELECT k FROM t WHERE id = ?", [1], "single SELECT"),
                                    ("SELECT l.id, r.k FROM t l JOIN t r ON r.id=l.id ORDER BY l.id",
                                     [], "unsupported SQL or table definition"),
                                    ("SELECT k,count(*) AS n FROM t GROUP BY k ORDER BY k",
                                     [], "unsupported SQL or table definition"),
                                    ("SELECT id FROM t INDEXED BY by_k WHERE k=4 ORDER BY k,id",
                                     [], "unsupported trailing syntax")):
            args = [sql, *map(str, params)]
            reject_cli(release, path, args, reason)
            corpus.compare(path, args, db.execute(sql, params))
            for visit, source in ((driver.visit, path), (driver.visit_image, path.read_bytes())):
                corpus.compare_native(visit, source, sql, db.execute(sql, params), params)
            node(path, sql, db, params)
    if corpus.fingerprint(path) != before:
        raise ValueError("index probes changed the database")
    print("Only main accepted --index, INDEXED BY, integer parameters, a keyed join and grouped counts", flush=True)


def installed():
    # Entered only in the extracted preview's venv. No source package on sys.path.
    import rattlesql
    app = Path.cwd()
    if not Path(rattlesql.__file__).resolve().is_relative_to(app / ".venv"):
        raise ValueError("Python is not using the installed preview")
    sys.path.append(str(ROOT / "transactions"))
    node = consumer(app, os.environ)
    refusals(app, rattlesql, node)
    new_features(app, rattlesql, node)
    snapshot_demo.exercise(app / "released", rattlesql, node, app / "examples/snapshot.py")
    corpus.run(rattlesql, node, app / "released")


def main():
    from driver_preview import staged, verify

    with TemporaryDirectory(prefix="rattlesql-compat-") as tmp:
        app = Path(tmp)
        download(app)
        verify(staged(), app)
        env = dict(os.environ, RATTLESQL_BIN=str(app / "rattlesql"),
                   RATTLESQL_TX=str(ROOT / "bazel-bin/transactions/transactions"))
        for name in ("RATTLESQL_LIB", "NODE_PATH", "NODE_OPTIONS", "LD_LIBRARY_PATH", "PYTHONPATH"):
            env.pop(name, None)
        subprocess.run([app / ".venv/bin/python", "-E", "-s", Path(__file__).resolve(), "--installed"],
                       cwd=app, env=env, check=True, timeout=360)
        subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=app, check=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--installed"]:
        installed()
    elif len(sys.argv) == 1:
        main()
    else:
        raise SystemExit("usage: python3 tools/compatibility.py")
