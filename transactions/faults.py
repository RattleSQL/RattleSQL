"""Check actual Linux call ordering and inject failed calls in disposable child processes."""
from collections import Counter
from contextlib import closing
from difflib import unified_diff
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

import batches
import crash
import retry
import sequence
import sql_crash
import priority
import test_delete_merge
import test_delete_overflow
import test_delete_tree
import test_index_cross
import test_index_delete
import test_index_insert
import test_index_reuse
import test_index_unique
import test_index_update
import test_insert_overflow
import test_integer_resize
import test_overflow_priority
import test_singleton
import test_split_chain
import test_table_root
import test_update
import update_demo

# Invocation order, path, and (for positioned calls) byte count and offset.
# A failure that moves to a different operation must fail the test.
SETUP = [
    "openat dir", "openat db", "pwrite64 db 16384@0", "fsync db", "fsync dir",
]
WRITE = [
    "fcntl db", "pread64 db 16384@0", "openat journal",
    "pwrite64 journal 16407@1", "fsync journal", "pwrite64 journal 1@0",
    "fsync journal", "fsync dir",
]
PAGES = ["pwrite64 db 4096@0", "pwrite64 db 4096@8192", "pwrite64 db 4096@12288"]
FINISH = ["fsync db", "unlinkat journal", "fsync dir"]
RECOVER = [
    "openat dir", "openat db", "fcntl db", "pread64 db 16384@0",
    "openat journal", "pread64 journal 16408@0",
]
TRACE = "openat,fcntl,pread64,pwrite64,fsync,fdatasync,unlinkat,unlink,ftruncate,rename,renameat"


def describe(line, folder):
    call = line.split("(", 1)[0]
    if call in ("openat", "unlinkat"):
        filename = line.split('"')[1]
    else:
        filename = str(Path(line.split("<", 1)[1].split(">", 1)[0]).relative_to(folder))
    target = {".": "dir", "transfer.db": "db", "transfer.db-journal": "journal"}[filename]
    desc = f"{call} {target}"
    if call in ("pwrite64", "pread64"):
        length, offset = re.search(r", (\d+), (\d+)\)\s+=", line).groups()
        desc += f" {length}@{offset}"
    if call == "ftruncate":
        desc += " " + re.search(r">, (\d+)\)", line).group(1)
    if call == "fcntl":
        crash.require("F_SETLK" in line and "l_whence=SEEK_SET" in line, line)
        kind, start, length = re.search(r"l_type=(F_\w+), .*l_start=(\d+), l_len=(\d+)", line).groups()
        if kind == "F_WRLCK":
            crash.require((start, length) == ("1073741824", "512"), line)
        else:
            desc += f" {kind} {length}@{start}"
    return desc


def attempt(folder, mode, args, sequence, failure):
    command = ["strace", "-qq", "-s", "1", "-x", "-y", "-o", "trace", "-e", f"trace={TRACE}"]
    if failure:
        index, error = failure
        calls = [entry.split()[0] for entry in sequence[:index + 1]]
        operation = calls[-1]
        ordinal = calls.count(operation)
        command.extend(["-e", f"inject={operation}:error={error}:when={ordinal}"])
    result = subprocess.run([*command, crash.WRITER, mode, *args], cwd=folder, capture_output=True,
                            input=b"+" * 64, timeout=15)
    lines = (folder / "trace").read_text().splitlines()
    if mode == "shared":
        crash.require("O_RDONLY" in lines[0] and "O_NOFOLLOW" in lines[0], lines[0])
    observed = [describe(line, folder) for line in lines]
    expected = sequence[:failure[0] + 1] if failure else sequence
    crash.require(observed == expected, (mode, failure, observed, expected, result.stderr))
    if failure:
        crash.require(result.returncode == 1 and b"transaction:" in result.stderr, result)
        crash.require(f"= -1 {error} " in lines[-1] and "(INJECTED)" in lines[-1], lines[-1])
    else:
        crash.require(result.returncode == 0 and not result.stderr, result)
    return result


def trace(mode, sequence, failure=None):
    with TemporaryDirectory(prefix="rattlesql-fault-") as scratch:
        folder = Path(scratch).resolve()
        if mode == "recover":
            crash.stop_at(folder, "synced")
        result = attempt(folder, mode, [], sequence, failure)
        committed = mode == "transfer" and (not failure or failure[0] == len(sequence) - 1)
        if failure and committed:
            crash.require(b"outcome uncertain" in result.stderr, result.stderr)
        balances = crash.compare_recovery(folder)
        crash.require(balances == (crash.NEW if committed else crash.OLD), (mode, failure, balances))


def resize_calls(grow, index=False):
    # Exercise both a rollback after extending and a rollback after
    # shrinking. The latter has two distinct ftruncate calls.
    if index:
        # The first table leaf and table root do not change. Page three
        # changes type, the right table leaf changes, and two children
        # appear or disappear. The journal saves only modified old pages.
        small, large = (5, (1, 3, 5)), (7, (1, 3, 5, 6, 7))
    else:
        small, large = (3, (1, 2, 3)), (7, (1, 2, 3, 4, 5, 6, 7))
    (old, saved), (new, writes) = (small, large) if grow else (large, small)
    log = 4096 + 4104 * len(saved)

    def pages(numbers):
        return [f"pwrite64 db 4096@{(n-1) * 4096}" for n in numbers]

    return [
        "openat dir", "openat db", f"pwrite64 db {old * 4096}@0", "fsync db", "fsync dir",
        "fcntl db", f"pread64 db {old * 4096}@0", "openat journal",
        f"pwrite64 journal {log - 1}@1", "fsync journal", "pwrite64 journal 1@0",
        "fsync journal", "fsync dir", *pages(writes),
        *([] if grow else [f"ftruncate db {new * 4096}"]),
        "fsync db", f"pread64 db {new * 4096}@0", "openat journal", f"pread64 journal {log}@0",
        *pages(saved), f"ftruncate db {old * 4096}", *FINISH,
    ]


def transcript(name, folder, saved=None):
    """Translate the successful persistence calls into disk actions, in observed order."""
    actions, edits, pages = [], [], []
    lines = (folder / "trace").read_text().splitlines()
    calls = [describe(line, folder) for line in lines]
    start = calls.index("openat journal")
    if saved is not None:
        start += 2  # open and pread of the existing journal, checked by attempt
    for call, line in zip(calls[start:], lines[start:]):
        result = int(line.rsplit(" = ", 1)[1].split("<")[0])
        if call == "openat journal":
            crash.require(result >= 0 and "O_CREAT|O_EXCL" in line, line)
            actions.append("create folder journal")
        elif call.startswith("pwrite64 "):
            _, target, span = call.split()
            size, offset = map(int, span.split("@"))
            crash.require(result == size, line)
            if target == "db":
                crash.require(size == 4096 and offset % size == 0, line)
                page = f"page{offset // size + 1}" if saved is None else f"(piece old {offset} {size})"
                pages.append(page)
                edits.append(f"put {offset} {page}")
                actions.append(f"write db {offset} {page}")
            elif offset == 1:
                actions.append("write log 1 rest")
            else:
                crash.require(span == "1@0" and r'"\xd9"' in line, line)
                actions.append("write log 0 [ 217 ]")
        else:
            crash.require(result == 0, line)
            if call.startswith("ftruncate db "):
                size = int(call.split()[-1])
                edits.append(f"cut {size}")
                actions.append(f"truncate db {size}")
            else:
                actions.append({"fsync journal": "sync_file log", "fsync dir": "sync_folder folder",
                                "fsync db": "sync_file db", "unlinkat journal": "unlink folder journal"}[call])
    params = " ".join(pages)
    body = ",\n        ".join(actions)
    if saved is not None:
        old, torn, parts = saved
        return f"""
{name} : (folder db : ℕ) (journal : Name) (old torn rest : Bytes)
    → length old ≡ {old} → length torn ≡ {torn}
    → repair folder db journal old [ {parts} ] torn (some (217 ∷ rest))
    ≡ [ {body} ]
{name} folder db journal old torn rest before after = rw resized refl
  where
    resized : trim old torn ≡ [ cut {old} ]
    resized = rw (before, after) refl
"""
    return f"""
{name} : (folder db log : ℕ) (journal : Name) (rest {params} : Bytes)
    → commit folder db log journal 217 rest
        [ {', '.join(edits)} ]
    ≡ [ {body} ]
{name} folder db log journal rest {params} = refl
"""


def commit_traces():
    text = """-- Generated by transactions/faults.py from successful Linux calls. Payloads stay symbolic.
from Prim.Native.Nat use ℕ
from RattleDisk.Disk use Bytes, Name, create, sync_file, sync_folder, truncate, unlink, write
from RattleSqlDisk.Commit use commit, cut, put
from RattleSqlDisk.Recover use piece, repair, trim
from native.List use length
from std.Option use some
from std.List use [], ◌∷◌
from std.Path use refl, ◌≡◌
"""
    with TemporaryDirectory(prefix="rattlesql-trace-") as tmp:
        folder = Path(tmp).resolve()
        attempt(folder, "transfer", [], SETUP + WRITE + PAGES + FINISH, None)
        text += transcript("transfer", folder)
        path = folder / "transfer.db"
        crash.require(crash.rattle(path) == crash.sqlite(path) == crash.NEW, "wrong transfer")
    for name, grow in (("split", True), ("shrink", False)):
        if grow:
            rows, after = sql_crash.reference(*sql_crash.index_resize(False))
            edits = [("insert", *after[-1])]
        else:
            rows, edits = batches.resize(False)
        # The existing rollback fixture starts with the same commit through fsync(db).
        calls = resize_calls(grow, index=grow)
        prefix = calls[:calls.index("fsync db", len(SETUP))]
        with TemporaryDirectory(prefix="rattlesql-trace-") as tmp:
            folder = Path(tmp).resolve()
            args = batches.encode(rows, edits)
            steps = attempt(folder, "commit", args, prefix + FINISH, None).stdout.decode().splitlines()
            text += transcript(name, folder)
            batches.compare(folder, batches.reference(rows, edits))
        with TemporaryDirectory(prefix="rattlesql-repair-") as tmp:
            folder = Path(tmp).resolve()
            batches.interrupt(folder, "commit", args, steps, "synced")
            peer = crash.fork(folder, "sqlite")
            log = (folder / "transfer.db-journal").read_bytes()
            old = int.from_bytes(log[16:20], "big") * 4096
            image = (folder / "transfer.db").read_bytes()
            torn = len(image)
            replay = crash.replay(crash.journal_frame(image, log))
            crash.require(replay.returncode == 0, replay.stderr)
            crash.require(log[0] == 217 and old != torn, "expected published resize")
            # Derive saved regions from the journal, independently of the writes.
            numbers = [int.from_bytes(log[i:i+4], "big") for i in range(4096, len(log), 4104)]
            parts = ", ".join(f"({(n-1)*4096}, 4096)" for n in numbers)
            recovery = ["openat dir", "openat db", "fcntl db", *calls[len(prefix) + 1:]]
            attempt(folder, "recover", args, recovery, None)
            text += transcript("repair_" + name, folder, (old, torn, parts))
            restored = batches.compare(folder, sorted(rows))
            crash.require(replay.stdout == restored == batches.compare(peer, sorted(rows)), "repair differs from SQLite")
    return text


def resize_faults(index=False):
    counts = Counter()
    sites = 0
    for grow in (True, False):
        if index:
            rows, after = sql_crash.reference(*sql_crash.index_resize(not grow))
            edits = [("insert", *after[-1])] if grow else [("delete", rows[-1][0])]
            crash.require(batches.reference(rows, edits) == after, "index resize fixture drift")
        else:
            rows, edits = batches.resize(grow)
        args = batches.encode(rows, edits)
        calls = resize_calls(grow, index)
        with TemporaryDirectory(prefix="rattlesql-resize-") as tmp:
            root = Path(tmp).resolve()
            attempt(root, "rollback", args, calls, None)
            original = batches.compare(root, sorted(rows))
            for i, call in enumerate(calls):
                if call.startswith("ftruncate "):
                    errors = ["EIO"]
                elif call.startswith("pwrite64 db 4096@") and (index or int(call.split("@")[1]) >= 12288):
                    errors = ["EIO", "ENOSPC"]
                else:
                    continue
                sites += 1
                for error in errors:
                    folder = root / f"{i}-{error}"
                    folder.mkdir()
                    attempt(folder, "rollback", args, calls, (i, error))
                    crash.require((folder / "transfer.db-journal").exists(), "lost journal")
                    crash.require(batches.restored(folder, args, rows) == original, "resize drift")
                    counts[error] += 1
    label = "index" if index else "resize"
    print(f"{label:9} {sites:2} calls   " + "   ".join(f"{name} × {n}" for name, n in counts.items()))


def index_scans(path):
    with closing(sqlite3.connect(path)) as db:
        return [test_index_update.ordered(db, hint) for hint in ('INDEXED BY "by priority"', 'NOT INDEXED')]


def body_scans(path):
    with closing(sqlite3.connect(path)) as db:
        return [test_insert_overflow.contents(db, hint) for hint in ('INDEXED BY "by priority"', 'NOT INDEXED')]


def update_case(path, label):
    # Each edit starts with a closed SQLite file. Moving to a full leaf
    # changes the root and can involve a third child besides the endpoints.
    merge = test_delete_merge.MERGES.get(label.removeprefix("undo "))
    if merge:
        build, writes, *_ = merge
        return build(path), index_scans, writes
    if label in ("distinct", "undistinct"):
        return test_index_unique.build_unique(path), index_scans, test_integer_resize.WIDTH_PAGES
    if label in ("widen", "unwiden", "reusewide", "unreusewide"):
        free = 2 if label.endswith("reusewide") else 0
        return test_integer_resize.build_width(path, free), index_scans, test_integer_resize.WIDTH_PAGES
    if label in ("spill", "unspill"):
        return test_insert_overflow.build_append(path), body_scans, test_insert_overflow.APPEND
    if label in ("respill", "unrespill"):
        return test_insert_overflow.build_reuse(path), body_scans, test_insert_overflow.REUSE
    if label in ("longbody", "unlongbody"):
        return test_overflow_priority.build_overflow(path), body_scans, test_overflow_priority.WRITES
    if label in ("finish", "unfinish"):
        return test_delete_overflow.build_finish(path), body_scans, test_delete_overflow.WRITES
    if label in ("maximum", "unmaximum"):
        return test_delete_tree.build_leaf(path), index_scans, test_delete_tree.LEAF_PAGES
    if label in ("divider", "undivider"):
        return test_delete_tree.build_divider(path), index_scans, test_delete_tree.DIVIDER_PAGES
    if label in ("delete", "undelete", "drain", "undrain", "refill", "unrefill"):
        build = {"delete": test_index_delete.build_delete, "drain": test_index_delete.build_drain,
                 "refill": test_index_delete.build_refill}[label.removeprefix("un")]
        return build(path), index_scans, test_index_delete.DELETE_PAGES
    if label == "update":
        update_demo.build(path)
        pages = 1, 2, 3
    elif label == "cross":
        pages = test_index_cross.build(path)
    elif label == "adjacent":
        # Fill seven more bytes on the left. Four remain for MOVE.
        test_index_cross.build(path, count=600, free=False)
        with closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO tasks VALUES(0,3,NULL)")
            db.commit()
        pages = 1, 3, 6, 7, 8
    elif label == "distant":
        # MOVE needs seven bytes on page nine. Only six remain, so
        # ten must absorb a key before the move from eleven can fit.
        test_index_cross.build(path, free=False)
        pages = 1, 3, 8, 9, 10, 11
    elif label in ("remote", "triple"):
        # Without room in the middle leaf both dividers must move.
        sql = test_index_update.build_remote(path, spare=label == "remote")
        return sql, index_scans, (1, 7, 8, 9, 10, 11)
    elif label in ("outside", "restore"):
        # A fourth leaf supplies the replacement for a remote divider.
        return test_split_chain.build_spare(path), index_scans, test_split_chain.WRITES
    elif label in ("reuse", "free"):
        return test_index_reuse.build_reuse(path), index_scans, test_index_reuse.PAGES
    elif label in ("leaf", "unleaf"):
        return test_index_reuse.build_leaf(path), index_scans, test_index_reuse.LEAF_PAGES
    elif label in ("merge", "unmerge"):
        return test_singleton.build_merge(path), index_scans, test_singleton.MERGE_PAGES
    elif label in ("collapse", "expand"):
        return test_singleton.build_collapse(path), index_scans, test_singleton.COLLAPSE_PAGES
    elif label in ("eight", "restore8"):
        return test_singleton.build_eight(path), index_scans, test_singleton.EIGHT_PAGES
    elif label in ("far", "unfar"):
        return test_singleton.build_remote(path), index_scans, test_singleton.REMOTE_PAGES
    elif label in ("table", "untable"):
        return test_table_root.build_root(path), index_scans, test_table_root.ROOT_PAGES
    elif label in ("four", "unfour", "three", "unthree", "reuse4", "unreuse4"):
        free = {"four": 0, "three": 1, "reuse4": 4}[label.removeprefix("un")]
        return test_table_root.build_roots(path, free), index_scans, test_table_root.ROOTS_PAGES
    elif label in ("third", "unthird", "trunk", "untrunk"):
        free = int(label.endswith("trunk"))
        return test_index_insert.build_third(path, free), index_scans, test_index_insert.THIRD_PAGES
    elif label in ("fourth", "unfourth"):
        return test_index_insert.build_fourth(path), index_scans, test_index_insert.FOURTH_PAGES
    elif label in ("free4", "unfree4"):
        return test_index_insert.build_fourth_reuse(path), index_scans, test_index_insert.FOURTH_REUSE
    elif label in ("both", "unboth", "pair", "unpair"):
        free = 2 if label.endswith("pair") else 0
        return test_index_insert.build_both(path, free), index_scans, test_index_insert.BOTH_PAGES
    elif label in ("nine", "unnine"):
        return test_index_insert.build_nine(path), index_scans, tuple(range(1, 10))
    elif label in ("balance", "unbalance", "append", "unappend"):
        # Unlike the ordinary root split, the table root and both leaves
        # change. Undo restores all eight old pages or five plus truncation.
        free = 4 if label.endswith("balance") else 0
        writes = tuple(range(1, 9 if free else 8))
        return test_index_insert.build_balance(path, free), index_scans, writes
    elif label in ("root", "unroot", "mixed", "unmixed", "grow2", "ungrow2"):
        free = {"root": 2, "mixed": 1, "grow2": 0}[label.removeprefix("un")]
        return test_index_insert.build_insert(path, free), index_scans, test_index_insert.INSERT_PAGES
    elif label in ("split", "undo"):
        # Only the first five writes have corresponding old pages.
        return test_index_update.build_split(path), index_scans, (1, 4, 7, 8, 9, 10)
    else:
        raise ValueError(label)
    return update_demo.MOVE, priority.scans, pages


def update_prefix(original, changed, calls):
    # Each successful page write takes effect before the injected failure.
    # A split's final write extends the file. Its undo truncates it last.
    result = bytearray(original)
    source = changed
    for call in calls:
        if call.startswith("pwrite64 db "):
            at = int(call.split("@")[1])
            result[at:at+4096] = source[at:at+4096]
        elif call == "fsync db":
            source = original
        elif call.startswith("ftruncate db "):
            del result[int(call.split()[-1]):]
    return result


def update_faults(label):
    counts = Counter()
    with TemporaryDirectory(prefix="rattlesql-update-fault-") as tmp:
        root = Path(tmp).resolve()
        path = root / "transfer.db"
        sql, scans, writes = update_case(path, label)
        original = path.read_bytes()
        _, old = scans(path)
        reference = root / "reference.db"
        reference.write_bytes(original)
        with closing(sqlite3.connect(reference)) as db:
            crash.require(db.execute(sql).rowcount == 1, sql)
            db.commit()
        _, new = scans(reference)
        saved = tuple(n for n in writes if n * 4096 <= len(original))
        log_size = 4096 + 4104*len(saved)
        calls = ["openat dir", "openat db", "fcntl db", f"pread64 db {len(original)}@0",
                 "openat journal", f"pwrite64 journal {log_size - 1}@1", *WRITE[4:],
                 *(f"pwrite64 db 4096@{4096*(page-1)}" for page in writes), *FINISH]
        operation = sql.split()[0].lower()
        args = [operation, str(update_demo.counter(path)), sql]
        clean = crash.fork(root, "clean")
        attempt(clean, "commit", args, calls, None)
        changed = (clean / path.name).read_bytes()
        length = len(original) + 4096*(len(writes) - len(saved))
        crash.require(original != changed and len(changed) == length, "wrong priority edit or length")
        crash.require(scans(clean / path.name) == [new, new], "wrong clean commit")
        mode, start = "commit", 0
        if label.startswith("un") or label in ("restore", "free", "expand", "restore8"):
            # The commit cases already cover the first database sync.
            mode, start = "rollback", calls.index("fsync db") + 1
            calls = [*calls[:start], f"pread64 db {length}@0", "openat journal", f"pread64 journal {log_size}@0",
                     *(f"pwrite64 db 4096@{4096*(page-1)}" for page in saved),
                     *([f"ftruncate db {len(original)}"] if length > len(original) else []), *FINISH]
            rollback = crash.fork(root, "rollback")
            attempt(rollback, mode, args, calls, None)
            crash.require((rollback / path.name).read_bytes() == original, "wrong clean rollback")
        for i, call in enumerate(calls[start:], start):
            errors = ["EIO"]
            if call.startswith(("pwrite64 ", "fsync ", "ftruncate ")) or i == calls.index("openat journal"):
                errors.append("ENOSPC")
            if call == "fcntl db":
                errors.append("EAGAIN")
            for error in errors:
                folder = crash.fork(root, f"{i}-{error}")
                result = attempt(folder, mode, args, calls, (i, error))
                removed = i == len(calls) - 1
                committed = removed and mode == "commit"
                crash.require((b"outcome uncertain" in result.stderr) == committed, result)
                if error == "EAGAIN":
                    crash.require(b"database busy" in result.stderr, result)
                image = folder / path.name
                log = folder / "transfer.db-journal"
                crash.require(image.read_bytes() == update_prefix(original, changed, calls[:i]), (call, error))
                if removed:
                    crash.require(not log.exists(), "journal survived unlink")
                elif calls.index("pwrite64 journal 1@0") < i:
                    journal = log.read_bytes()
                    test_update.check_journal(journal, original, saved)
                    replay = crash.replay(crash.journal_frame(image.read_bytes(), journal))
                    crash.require(replay.returncode == 0 and replay.stdout == original, (call, error))
                with closing(sqlite3.connect(image)) as db:
                    crash.require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], (call, error))
                expected = new if committed else old
                crash.require(scans(image) == [expected, expected], (call, error, label))
                crash.require(image.read_bytes() == (changed if committed else original), (call, error))
                counts[error] += 1
    print(f"{label:9} {len(calls) - start:2} calls   " + "   ".join(f"{name} × {n}" for name, n in counts.items()))


def queue_faults():
    calls = [
        "openat dir", "openat db", "fcntl db", "pread64 db 20480@0",
        "openat journal", "pread64 journal 32824@0",
        *(f"pwrite64 db 4096@{page * 4096}" for page in range(7)),
        "ftruncate db 28672", *FINISH,
    ]
    counts = Counter()
    with TemporaryDirectory(prefix="rattlesql-queue-") as tmp:
        root = Path(tmp).resolve()
        queue = sql_crash.InterruptedQueue(root)
        baseline = crash.fork(root, "baseline")
        attempt(baseline, "recover", queue.args, calls, None)
        crash.require((baseline / "transfer.db").read_bytes() == queue.original, "queue baseline")
        for i, call in enumerate(calls):
            errors = ["EIO"]
            if call.startswith(("pwrite64 ", "fsync ", "ftruncate ")):
                errors.append("ENOSPC")
            if call == "fcntl db":
                errors.append("EAGAIN")
            for error in errors:
                folder = crash.fork(root, f"{i}-{error}")
                attempt(folder, "recover", queue.args, calls, (i, error))
                journal = folder / "transfer.db-journal"
                if call == "fsync dir":
                    crash.require(not journal.exists(), "expected completed unlink")
                else:
                    crash.require(journal.read_bytes() == queue.journal, "changed recovery journal")
                # Only completed page writes may have changed the database.
                length = 4096 * sum(c.startswith("pwrite64 ") for c in calls[:i])
                expected = queue.original[:length] + queue.partial[length:]
                crash.require((folder / "transfer.db").read_bytes() == expected, (call, error))
                queue.check_retry(folder)
                counts[error] += 1
    print(f"queue     {len(calls):2} calls   " + "   ".join(f"{name} × {n}" for name, n in counts.items()))


def lost_reply_faults():
    # A retry of a committed request must sync the directory again before
    # reporting success. Verify the syscall order and absence of any writes.
    calls = ["openat dir", "openat db", "fcntl db", "pread64 db 12288@0", "fsync dir"]
    with TemporaryDirectory(prefix="rattlesql-lost-reply-") as tmp:
        root = Path(tmp).resolve()
        direct = retry.seed(root)
        args = batches.restart(direct, sequence.stop(root, "commit", direct, "commit"))
        before = (root / "transfer.db").read_bytes()
        for error in ("EIO", "ENOSPC"):
            result = attempt(root, "retry", args, calls, (len(calls) - 1, error))
            crash.require(b"outcome uncertain" in result.stderr, result.stderr)
            crash.require(b"already-committed" not in result.stdout, result.stdout)
        confirmed = attempt(root, "retry", args, calls, None)
        crash.require(confirmed.stdout.endswith(b"already-committed\n"), confirmed.stdout)
        crash.require(batches.compare(root, batches.reference(batches.START, retry.EDITS)) == before,
                      "retry rewrote a committed image")
    print("retry      1 call    EIO × 1   ENOSPC × 1")


def shared_faults():
    calls = ["openat db", "fcntl db F_RDLCK 1@1073741824", "fcntl db F_RDLCK 510@1073741826",
             "fcntl db F_UNLCK 1@1073741824", "pread64 db 12288@0", "pread64 db 12288@0"]
    with TemporaryDirectory(prefix="rattlesql-shared-") as tmp:
        root = Path(tmp).resolve()
        batches.complete(root, "commit", batches.encode([], [("insert", *r) for r in batches.START]))
        before = batches.compare(root, sorted(batches.START))
        first = attempt(root, "shared", [], calls, None).stdout.splitlines()
        crash.require(len(first) == 3 and first[0] == b"ready" and first[1] == first[2], first)
        for i in range(len(calls)):
            for error in (["EIO", "EAGAIN"] if i in (1, 2) else ["EIO"]):
                result = attempt(root, "shared", [], calls, (i, error))
                emitted = 0 if i == 0 else 2 if i == 5 else 1
                crash.require(result.stdout.splitlines() == first[:emitted], result.stdout)
                crash.require((b"database busy" in result.stderr) == (error == "EAGAIN"), result.stderr)
                crash.require((root / "transfer.db").read_bytes() == before, "shared read changed file")
                crash.require(not (root / "transfer.db-journal").exists(), "reader created a journal")
    print("shared     6 calls   EIO × 6   EAGAIN × 2")


def main():
    if not shutil.which("strace"):
        raise SystemExit("Install strace with syscall injection support to run make fault-test.")
    print(f"SQLite {sqlite3.sqlite_version} · {subprocess.check_output(['strace', '-V'], text=True).splitlines()[0]}")
    for mode, sequence, start in [("transfer", SETUP + WRITE + PAGES + FINISH, len(SETUP)),
                                  ("recover", RECOVER + PAGES + FINISH, 0)]:
        trace(mode, sequence)
        counts = Counter()
        for i in range(start, len(sequence)):
            call = sequence[i].split()[0]
            errors = ["EIO"]
            if call in ("pwrite64", "fsync") or (mode == "transfer" and call == "openat"):
                errors.append("ENOSPC")
            if call == "fcntl":
                errors.append("EAGAIN")
            for error in errors:
                trace(mode, sequence, (i, error))
                counts[error] += 1
        print(f"{mode:8}  {len(sequence) - start:2} calls   " +
              "   ".join(f"{name} × {n}" for name, n in counts.items()))
    expected = Path(__file__).with_name("disk") / "Traces.antt"
    changes = unified_diff(expected.read_text().splitlines(True), commit_traces().splitlines(True),
                           fromfile="disk/Traces.antt", tofile="observed calls")
    diff = "".join(changes)
    crash.require(not diff, diff)
    print("Three commits and two repairs matched the AnTT transcripts.")
    resize_faults()
    resize_faults(index=True)
    queue_faults()
    for label in ("update", "cross", "adjacent", "distant", "remote", "triple", "outside", "restore",
                  "split", "undo", "reuse", "free", "leaf", "unleaf", "merge", "unmerge", "collapse",
                  "expand", "eight", "restore8", "far", "unfar", "root", "unroot", "mixed",
                  "unmixed", "grow2", "ungrow2", "balance", "unbalance", "append", "unappend",
                  "table", "untable", "four", "unfour", "three", "unthree", "reuse4", "unreuse4",
                  "third", "unthird", "trunk", "untrunk", "nine", "unnine",
                  "fourth", "unfourth", "free4", "unfree4",
                  "both", "unboth", "pair", "unpair",
                  "distinct", "undistinct",
                  "widen", "unwiden", "reusewide", "unreusewide", "longbody", "unlongbody",
                  "spill", "unspill", "respill", "unrespill",
                  "maximum", "unmaximum", "divider", "undivider", "delete", "undelete",
                  "drain", "undrain", "refill", "unrefill", "finish", "unfinish"):
        update_faults(label)
    for label in test_delete_merge.MERGES:
        update_faults(label)
        update_faults("undo " + label)
    lost_reply_faults()
    shared_faults()
    print("Both engines recovered identical files. A failed directory sync after commit kept the new balances.")


if __name__ == "__main__":
    main()
