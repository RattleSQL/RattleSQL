"""Demand rejection on a specific contract. Optionally replay the bug on real input."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CHECKED = ROOT / "bazel-bin/rattlesql"


def run(binary, *args):
    p = subprocess.run([binary, *args], check=True, text=True, capture_output=True, timeout=10)
    return [json.loads(line) for line in p.stdout.splitlines()]


def compile_copy(target, *, transactions=False):
    """Build an explicitly unproved executable inside the disposable tree only."""
    shutil.copytree(ROOT / "src", target / "src")
    if transactions:
        for name in ("transactions", "writer"):
            shutil.copytree(ROOT / name / "src", target / name / "src")
    (target / "tools").mkdir()
    shutil.copy2(ROOT / "tools/build", target / "tools/build")
    home = Path(os.getenv("RATTLE_HOME") or ROOT / ".local/toolchain").resolve()
    command = ["tools/build", "--transactions"] if transactions else ["tools/build"]
    subprocess.run(command, cwd=target, env=dict(os.environ, RATTLE_HOME=str(home)), check=True)
    return target / ".local" / ("transactions" if transactions else "rattlesql")


def wrong_row(target):
    broken = compile_copy(target)
    path = target / "moons.db"
    db = sqlite3.connect(path)
    sql = "SELECT id, name FROM moons WHERE id = -129"
    try:
        db.execute("CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT)")
        db.execute("INSERT INTO moons VALUES(-1, 'Titan')")
        db.commit()
        oracle = db.execute(sql).fetchall()
    finally:
        db.close()
    # The sole key is SQLite's signed -1, encoded as nine 0xff bytes.
    encoded = bytes([255]) * 9
    if path.read_bytes().count(encoded) != 1:
        raise SystemExit("Expected one on-disk -1 key")
    for binary, expected in [(CHECKED, -1), (broken, -129)]:
        if run(binary, "--varint", encoded.hex()) != [{"value": 2**64 + expected, "next": 9}]:
            raise SystemExit("Unexpected unsigned key or length")
    good = run(CHECKED, path, sql)
    bad = run(broken, path, sql)
    if oracle != [] or good != [] or bad != [[-129, "Titan"]]:
        raise SystemExit(f"Unexpected row witness: SQLite {oracle}, checked {good}, mutant {bad}")
    print("  SQLite stored exactly one row  →  [-1, \"Titan\"]")
    print("  Rowid bytes                     ff ff ff ff ff ff ff ff ff")
    print("  With byte nine masked          ff ff ff ff ff ff ff ff 7f")
    print(f"  {sql}")
    print("  SQLite and checked RattleSQL   →  no rows")
    print(f"  Mutated reader                 →  {json.dumps(bad[0])}")
    print("  One lost bit makes a nonexistent key return a real moon.")


def wrong_cursor(target):
    broken = compile_copy(target)
    def pair(binary):
        first, = run(binary, "--varint", "81002a")
        second, = run(binary, "--varint", "81002a", str(first["next"]))
        return first["value"], first["next"], second["value"]

    good, bad = pair(CHECKED), pair(broken)
    if good != (128, 2, 42) or bad != (128, 1, 0):
        raise SystemExit(f"Unexpected cursor witness: checked {good}, mutant {bad}")
    print("  Two adjacent integers           81 00 2a")
    print("  Checked reader                  128 → offset 2 → 42")
    print("  Mutated reader                  128 → offset 1 →  0")
    print("  The first value is right. The next read starts one byte early.")


def wrong_shrink(target):
    broken = compile_copy(target, transactions=True)
    baseline = ROOT / "bazel-bin/transactions/transactions"
    subprocess.run(["python3", "transactions/shrink.py", baseline, broken], cwd=ROOT, check=True)


def wrong_wal(target):
    broken = compile_copy(target, transactions=True)
    baseline = ROOT / "bazel-bin/transactions/transactions"
    print("\nChange <= to < when checking whether the last WAL frame fits.", flush=True)
    subprocess.run(["python3", "transactions/wal_capture.py", "--contrast", broken], cwd=ROOT,
                   env=dict(os.environ, RATTLESQL_TX=str(baseline), RATTLESQL_BIN=str(CHECKED)), check=True)


def wrong_order(target):
    broken = compile_copy(target, transactions=True)
    baseline = ROOT / "bazel-bin/transactions/transactions"
    print("\nOmit the database sync before unlink. Only Titan's debit reaches storage.", flush=True)
    subprocess.run(["python3", "transactions/power.py", "--contrast", baseline, broken], cwd=ROOT,
                   env=dict(os.environ, RATTLESQL_TX=str(baseline)), check=True)


def check_copy(target, crate, rule):
    # A random package is never reused. Its Bazel tree outlives the source
    # TemporaryDirectory and can cost tens of MiB even for a rejected proof.
    output = ROOT / "bazel-bin" / target.name
    if output.is_symlink() or output.exists():
        raise FileExistsError(output)
    result = subprocess.run(["tools/bazel", "build", f"//{target.name}/{crate}:{rule}"],
                            cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    # Only remove our new package inside tools/bazel's local output root.
    # Bazel marks some generated directories read-only. Never follow links
    # to shared inputs or modify the permissions of hard-linked files.
    base = output.parent.resolve()
    if base.name == "bin" and base.is_relative_to((ROOT / ".local/bazel-data").resolve()):
        tree = base / target.name
        if not tree.is_symlink() and tree.is_dir():
            for folder, _, _ in os.walk(tree):
                Path(folder).chmod(0o700)
            shutil.rmtree(tree)
    return result


def reject(function, clause, before, after, replay=None, *, crate='wire'):
    with tempfile.TemporaryDirectory(dir=ROOT, prefix="mutation_") as tmp:
        target = Path(tmp)
        dest = target / crate
        shutil.copytree(ROOT / crate, dest, ignore=shutil.ignore_patterns("__pycache__"))
        source = dest / "src/lib.rt"
        code = source.read_text()
        if code.count(before) != 1:
            raise SystemExit(f"Update mutation for the new {function} implementation.")
        source.write_text(code.replace(before, after))
        # The writer capacity contract belongs to the image library. Its
        # copied CLI cannot depend on the reader's package-private lexer.
        rule = "images" if crate == "writer" else crate
        result = check_copy(target, crate, rule)
        log = Path(".local") / f"mutation-{function}.log"
        (ROOT / log).write_text(result.stdout)
        if result.returncode == 0:
            raise SystemExit(f"Checker accepted an incorrect {function}!")
        # Match the clause within this function's diagnostic. Macro expansion
        # can produce multiple failures, each with its own branch name.
        section = result.stdout.partition(f"error: `{function}` has goals")[2].split("\nerror:", 1)[0]
        if not re.search(rf"goal returns[^\s,]*-clause-{re.escape(clause)},", section):
            raise SystemExit(result.stdout)
        print(f"  Rejected by {function}.{clause}  ·  {log}", flush=True)
        if replay:
            replay(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", action="store_true", help="also run the two broken readers on fixed witnesses")
    mode.add_argument("--writer", action="store_true", help="check only the writer capacity regression")
    mode.add_argument("--crash", action="store_true", help="replay all transaction counterexamples")
    mode.add_argument("--wal", action="store_true", help="replay just the WAL boundary counterexample")
    args = parser.parse_args()
    if args.writer:
        reject("room", "fits", "size <= free - 2", "size <= free - 1", crate="writer")
        raise SystemExit(0)
    if not args.replay:
        reject("wal_frame", "exact", "page <= remaining - 24", "page < remaining - 24",
               wrong_wal if args.wal or args.crash else None)
        if args.wal:
            raise SystemExit(0)
        reject("journal_action", "shrink", "if n > new { return (true, false); }",
               "if n > new { return (false, false); }", wrong_shrink if args.crash else None)
        reject("crash_byte", "pending_old", "let deleted = synced && would_persist;",
               "let deleted = would_persist;", wrong_order if args.crash else None)
        if args.crash:
            raise SystemExit(0)
        reject("parameter_bytes", "selected", "(true, &tail[..count])", "(true, &bytes[..count])")
        reject("page_size", "sentinel", "if raw == 1 { 65536 }", "if raw == 1 { 65535 }")
        reject("digit", "last", "if ninth || byte < 128", "if byte < 128")
        reject("index_payload", "size", "(usable - 12) * 64 / 255) - 23;",
               "(usable - 12) * 63 / 255) - 23;")
        reject("freelist_end", "bounded", "if leaves > 1022", "if leaves > 1023")
        reject("index_append", "limit", "pages >= 16384", "pages > 16384")
        reject("index_rotation", "child", "leaf <= 4088 && parent", "leaf <= 4089 && parent")
        reject("index_triple", "parent", "second <= 4072 - other - first", "second <= 4074 - other - first")
        reject("index_partition", "parent", "cell <= 4078 - other", "cell <= 4079 - other")
        reject("overflow_stop", "full", "else { start + capacity }", "else { start + capacity - 1 }")
    print("\n01   The row that never existed\n     Mask the high bit of byte nine.", flush=True)
    reject("ninth", "decode", "append(prefix, bytes[start], true)",
           "append(prefix, bytes[start] & 127, true)", wrong_row if args.replay else None)
    print("\n02   The bug a value-only test misses\n     Leave the cursor on the terminator.", flush=True)
    reject("first", "decode", "return (true, value, start + 1);",
           "return (true, value, start);", wrong_cursor if args.replay else None)
