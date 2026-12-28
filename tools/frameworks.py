"""Open every table in the databases from frameworks.sh and compare all rows with SQLite."""
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory


def tables(path):
    """Every row of every table except virtual ones, whose storage SQLite keeps in ordinary tables."""
    with closing(sqlite3.connect(path)) as db:
        # Work on a copy. A framework can leave its database in WAL mode.
        db.execute("PRAGMA journal_mode=DELETE")
        names = [name for name, virtual in db.execute(
            "SELECT name, sql LIKE 'CREATE VIRTUAL%' FROM sqlite_schema WHERE type='table'") if not virtual]
        for name in names:
            sql = 'SELECT * FROM "{}"'.format(name.replace('"', '""'))
            yield name, sql, [[{"hex": v.hex()} if isinstance(v, bytes) else v for v in row] for row in db.execute(sql)]


def main():
    folder, *readers = sys.argv[1:]
    readers = dict(reader.split("=", 1) for reader in readers)
    opened, failures = defaultdict(int), defaultdict(list)
    count = rows = 0
    for source in sorted(Path(folder).glob("*.db")):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "copy.db"
            shutil.copyfile(source, path)
            found = list(tables(path))
            here = defaultdict(int)
            for name, sql, expected in found:
                rows += len(expected)
                for label, reader in readers.items():
                    run = subprocess.run([Path(reader).resolve(), path, sql], capture_output=True, text=True)
                    actual = [json.loads(line) for line in run.stdout.splitlines()] if run.returncode == 0 else None
                    if actual is not None and sorted(map(json.dumps, actual)) == sorted(map(json.dumps, expected)):
                        here[label] += 1
                    else:
                        failures[label].append(f"{source.stem}.{name}: {run.stderr.strip() or 'different rows'}")
        count += len(found)
        print(f"{source.stem:16}" + "".join(f"  {label} {here[label]}/{len(found)}" for label in readers))
        for label in readers:
            opened[label] += here[label]
    print(f"{'all':16}" + "".join(f"  {label} {opened[label]}/{count}" for label in readers) + f"  {rows} rows, SQLite {sqlite3.sqlite_version}")
    for line in failures[list(readers)[0]]:
        print(line)
    if opened[list(readers)[0]] != count:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
