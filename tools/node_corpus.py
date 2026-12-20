"""Compare a locally installed Node package with the SQLite cursor, preserving types."""
import json
import shutil
import subprocess
from tempfile import TemporaryFile

from matrix import ROOT


def tagged(value):
    if isinstance(value, int):
        return ["integer", str(value)]
    if isinstance(value, float):
        return ["real", value]
    if isinstance(value, bytes):
        return ["blob", value.hex()]
    return value


def consumer(app, env):
    def compare(path, sql, db, params=()):
        # A temporary file keeps the transport separate from the buffered result.
        with TemporaryFile() as data:
            subprocess.run(["node", "corpus.js", path, sql, json.dumps(params)], cwd=app, env=env,
                           stdout=data, timeout=120, check=True)
            data.seek(0)
            for mode in ("path", "image"):
                expected = db.execute(sql, params)
                if json.loads(data.readline()) != [col[0] for col in expected.description]:
                    raise ValueError(f"Node {mode} column names differ: {sql}")
                for number, row in enumerate(expected, 1):
                    if json.loads(data.readline()) != [tagged(value) for value in row]:
                        raise ValueError(f"Node {mode} row {number} differs: {sql}")
                if json.loads(data.readline()) is not None:
                    raise ValueError(f"Node {mode} unexpected extra rows: {sql}")
            if data.read(1):
                raise ValueError(f"Node trailing output: {sql}")

    shutil.copyfile(ROOT / "bindings/node/corpus.js", app / "corpus.js")
    print("Also checking Node.js file and image queries, types, headers and cancellation", flush=True)
    return compare
