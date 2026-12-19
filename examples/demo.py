"""SQLite writes a disposable DB. RattleSQL opens it after SQLite exits."""
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
binary = root / os.getenv("RATTLESQL_BIN", ".local/rattlesql")
with tempfile.TemporaryDirectory() as temp:
    filename = Path(temp) / "observatory.db"
    db = sqlite3.connect(filename)
    db.execute("CREATE TABLE moons (id INTEGER PRIMARY KEY, name TEXT, planet TEXT)")
    db.executemany("INSERT INTO moons VALUES (?, ?, ?)", [
        (1, "Io", "Jupiter"), (127, "Europa", "Jupiter"), (128, "Titan", "Saturn"),
        (2**56, "Triton", "Neptune")])
    db.commit()
    db.close()
    for args in [[], ["--scan", "moons"], ["SELECT * FROM moons ORDER BY id DESC LIMIT 2"],
                 ["SELECT * FROM moons WHERE id = 128"]]:
        print("$", shlex.join(["rattlesql", "observatory.db", *args]), flush=True)
        subprocess.run([binary, filename, *args], check=True)
