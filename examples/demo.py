"""SQLite writes a disposable DB. RattleSQL opens it after SQLite exits."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from moons import create

root = Path(__file__).resolve().parents[1]
binary = root / os.getenv("RATTLESQL_BIN", ".local/rattlesql")
with tempfile.TemporaryDirectory() as temp:
    filename = Path(temp) / "observatory.db"
    create(filename)
    for args in [[], ["--scan", "moons"], ["SELECT * FROM moons ORDER BY id DESC LIMIT 2"],
                 ["SELECT * FROM moons WHERE id = 128"]]:
        print("$", shlex.join(["rattlesql", "observatory.db", *args]), flush=True)
        subprocess.run([binary, filename, *args], check=True)
