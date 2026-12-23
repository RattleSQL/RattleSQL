"""Reproduce the same interrupted transfers for each installed SDK combination."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import crash
import reverse


def prepare(root):
    root.mkdir()
    for cut, raw in (("flushed-debit", crash.HALF), ("flushed-credit", crash.NEW),
                     ("undo-3", (70, 70)), ("debit", crash.HALF), ("synced", crash.NEW),
                     ("commit", crash.NEW)):
        folder = root / cut
        folder.mkdir()
        if cut == "undo-3":
            reverse.stop(folder, "flushed-credit")
            reverse.interrupt_rollback(folder)
        elif cut in reverse.STAGES:
            reverse.stop(folder, cut)
        else:
            crash.stop_at(folder, cut)
        journal = folder / "transfer.db-journal"
        crash.require(journal.exists() == (cut != "commit"), (cut, "unexpected journal"))
        # Only SQLite sees this isolated negative control. A structurally
        # valid file can contain 60, 100 or 140 credits before rollback.
        with TemporaryDirectory() as tmp:
            detached = Path(tmp) / "control.db"
            shutil.copyfile(folder / "transfer.db", detached)
            crash.require(crash.sqlite(detached) == raw, (cut, "wrong crash point"))
    return reverse.library().sqlite3_libversion().decode()


def exercise(seed, refuse, read):
    """Run path-only refusals, recover through SQLite, then allow byte images."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "transfers"
        shutil.copytree(seed, root)
        paths = sorted(root.glob("*/transfer.db"))
        hot = [path for path in paths if path.with_name("transfer.db-journal").exists()]
        crash.require(len(paths) == 6 and len(hot) == 5, "incomplete transfer fixtures")

        def images():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.glob("*/*") if p.is_file()}

        before = images()
        refuse(hot, crash.SQL)
        crash.require(images() == before, "driver touched a database or journal during refusal")
        for path in paths:
            wanted = crash.OLD if path in hot else crash.NEW
            crash.require(crash.sqlite(path) == wanted, (path, "wrong balances after recovery"))
            crash.require(not path.with_name("transfer.db-journal").exists(), "SQLite left a journal")
        clean = images()
        read(paths, crash.SQL)
        crash.require(images() == clean, "driver modified a recovered transfer")
