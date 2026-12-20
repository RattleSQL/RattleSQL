"""Save interrupted transfers before either engine touches the journal."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import crash
import reverse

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


def build(path):
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as archive:
        archive.write(ROOT / "transactions/replay.py", "__main__.py")
        archive.write(ROOT / "LICENSE", "LICENSE")
        cases = [capture(archive, cut, label) for cut, label in crash.CUTS.items()]
        cases.extend(capture(archive, cut, cut.replace("-", " ").capitalize())
                     for cut in reverse.STAGES)
        cases.append(capture(archive, "rollback", "Rollback interrupted"))
        info = dict(sqlite_writer=reverse.library().sqlite3_libversion().decode(),
                    sqlite_reader=sqlite3.sqlite_version, cases=cases)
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
