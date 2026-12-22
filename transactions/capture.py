"""Save interrupted transfers before either engine touches the journal."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import batches
import crash
import reverse
import sequence
import sql_crash

ROOT = Path(__file__).resolve().parents[1]


def capture(archive, cut, label):
    with TemporaryDirectory(prefix="rattlesql-capture-") as tmp:
        folder = Path(tmp)
        path = folder / "transfer.db"
        log = folder / "transfer.db-journal"
        if cut in crash.CUTS:
            crash.stop_at(folder, cut)
        elif cut == "rollback":
            reverse.stop(folder, "flushed-credit")
            reverse.interrupt_rollback(folder)
        else:
            reverse.stop(folder, cut)

        archive.writestr(f"{cut}/pages.bin", path.read_bytes())
        journal = log.exists()
        if journal:
            archive.writestr(f"{cut}/journal.bin", log.read_bytes())
        alone = folder / "alone.db"
        alone.write_bytes(path.read_bytes())
        raw = crash.sqlite(alone)
        restore = crash.recover if cut in crash.CUTS else reverse.restore
        recovered = crash.compare_recovery(folder, restore)
        # compare_recovery has already compared both engines' full database bytes.
        digest = sha256(path.read_bytes()).hexdigest()
        writer = "RattleSQL" if cut in crash.CUTS else "SQLite"
        if cut == "rollback":
            writer = "Both engines"
        return dict(cut=cut, writer=writer, label=label, journal=journal, raw=raw,
                    reopened=recovered, rattle_sha256=digest)


def capture_queue(archive):
    """Freeze the same uncommitted merge at three points in its rollback."""
    _, seed, insert, delete = sql_crash.queue_edits(True)
    args = ["sql", seed + insert, delete]
    with TemporaryDirectory(prefix="rattlesql-queue-") as tmp:
        source = Path(tmp)
        sequence.stop(source, "commit", args, "synced")
        control = crash.fork(source, "control")
        batches.complete(control, "recover", args)
        original = (control / "transfer.db").read_bytes()
        crash.require(len(original) == 7 * 4096 and original[8192] == 2, "expected seven-page queue")
        for cut in ("synced", "undo-3", "undo-6", "undo-7"):
            folder = crash.fork(source, cut)
            if cut != "synced":
                sequence.stop(folder, "recover", args, cut)
            archive.writestr(f"queue/{cut}/pages.bin", (folder / "transfer.db").read_bytes())
            archive.writestr(f"queue/{cut}/journal.bin", (folder / "transfer.db-journal").read_bytes())
            batches.complete(folder, "recover", args)
            crash.require((folder / "transfer.db").read_bytes() == original, (cut, "queue replay differs"))
        return sha256(original).hexdigest()


def build(path):
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as archive:
        archive.write(ROOT / "transactions/replay.py", "__main__.py")
        archive.write(ROOT / "LICENSE", "LICENSE")
        cases = [capture(archive, cut, label) for cut, label in crash.CUTS.items()]
        cases.extend(capture(archive, cut, cut.replace("-", " ").capitalize())
                     for cut in reverse.STAGES)
        cases.append(capture(archive, "rollback", "Rollback interrupted"))
        info = dict(sqlite_writer=reverse.library().sqlite3_libversion().decode(),
                    sqlite_reader=sqlite3.sqlite_version, cases=cases, queue_sha256=capture_queue(archive))
        archive.writestr("capture.json", json.dumps(info, indent=2) + "\n")


def main():
    out = ROOT / ".local/dist/rattlesql-crashes.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        staged = Path(tmp) / out.name
        build(staged)
        subprocess.run([sys.executable, "-I", staged], cwd=tmp, check=True, timeout=30)
        staged.replace(out)
    print(f"Replay offline with python3 {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
