"""Verify each music screen and measure complete calls in separate Linux processes."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
SCREENS = ("artist search", "album tracks", "playlist", "artist totals")
RUNS = 31


def python_child():
    import music
    job = json.load(sys.stdin)
    sample = job["sample"]
    name = sample["name"]
    if music.screens[name] != (sample["sql"], sample["params"]):
        raise ValueError(f"changed Python query for {name}")
    expected = [tuple(row) for row in job["expected"]]
    times = []
    for i in range(-3, job["runs"]):
        start = time.perf_counter_ns()
        rows = music.browse(job["path"], name)
        elapsed = time.perf_counter_ns() - start
        if rows != expected or any(tuple(map(type, a)) != tuple(map(type, b)) for a, b in zip(rows, expected)):
            raise ValueError(f"wrong rows for {name}")
        if i >= 0:
            times.append(elapsed)
    peak = re.search(r"^VmHWM:\s+(\d+) kB$", Path("/proc/self/status").read_text(), re.M)
    print(json.dumps(dict(times=times, peak=int(peak[1]))))


def run(app, env, compiler):
    import corpus
    if not compiler:
        raise SystemExit("make music needs tsc on PATH or RATTLESQL_TSC pointing to tsc")
    shutil.copyfile(ROOT / "examples/music.ts", app / "music.ts")
    shutil.copyfile(ROOT / "tools/music_bench.js", app / "measure.js")
    subprocess.run([compiler, "--strict", "--module", "node16", "--target", "es2022", "music.ts"],
                   cwd=app, env=env, check=True, timeout=30)
    env = dict(env, PYTHONPATH=os.pathsep.join(str(ROOT / d) for d in ("examples", "bindings")))
    env.pop("RATTLESQL_LIB", None)
    path = corpus.chinook()
    before = corpus.fingerprint(path)
    requests = {q["name"]: q for q in json.loads((ROOT / "site/catalogue.json").read_text())}
    print(f"SQLite {sqlite3.sqlite_version} · {RUNS} calls after 3 warmups per driver and screen")
    print("Screen          Rows  Pages    Python median   Peak RSS      Node median   Peak RSS")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for name in SCREENS:
            sample = requests[name]
            expected = db.execute(sample["sql"], sample["params"]).fetchall()
            if not sample["matched"] or sample["work"]["rows"] != len(expected):
                raise ValueError(f"check catalogue work for {name}")
            # These screens return only strings and small integers. Keep Node's bigint conversion exact.
            if any(type(v) is not str and (type(v) is not int or abs(v) >= 2**53) for row in expected for v in row):
                raise ValueError("unexpected catalogue type or width")
            payload = json.dumps(dict(path=str(path), sample=sample, expected=expected, runs=RUNS))
            line = f"{name:15} {len(expected):4} {sample['work']['pages']:6}"
            for command in ([sys.executable, str(Path(__file__).resolve())], ["node", "measure.js"]):
                output = subprocess.run(command, cwd=app, env=env, text=True, input=payload, stdout=subprocess.PIPE,
                                        timeout=60, check=True)
                result = json.loads(output.stdout)
                if len(result["times"]) != RUNS or min(result["times"]) <= 0 or result["peak"] <= 0:
                    raise ValueError("missing timing or memory data")
                line += f" {statistics.median(result['times']) / 1e6:12.3f} ms {result['peak']/1024:6.1f} MiB"
            print(line)
            print(f"  First row  {expected[0]}")
    if corpus.fingerprint(path) != before:
        raise ValueError("snapshot changed")


if __name__ == "__main__":
    python_child()
