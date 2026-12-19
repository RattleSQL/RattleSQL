"""Independently count file reads on the 4 KiB fixture. Requires Linux strace."""
from pathlib import Path
import re
import subprocess
import tempfile

from matrix import BINARY, SCAN, measure

with tempfile.TemporaryDirectory() as temp:
    path = Path(temp) / "stars.db"
    log = Path(temp) / "trace"
    print("Page bytes    File bytes  Scan pages  Max lookup")
    measure(path, 4096)
    for query in (SCAN, SCAN + " WHERE id = 0"):
        subprocess.run(["strace", "-s", "0", "-P", path, "-o", log,
                        "-e", "trace=read,lseek,openat", BINARY, path, query],
                       check=True, stdout=subprocess.DEVNULL, timeout=30)
        data = log.read_text()
        reads = [int(n) for n in re.findall(r"^read\(.*= (\d+)$", data, re.M)]
        pages = [1 + int(n) // 4096 for n in re.findall(r"^lseek\(.*= (\d+)$", data, re.M)]
        if not reads or reads != [100] + [4096] * len(pages) or pages[:2] != [1, 2]:
            raise ValueError(f"unexpected trace: {data[:500]}")
        if query == SCAN:
            if len(set(pages)) != len(pages) or len(pages) * 4096 != path.stat().st_size:
                raise ValueError("scan did not visit each page exactly once")
        elif len(pages) != 3 or pages[-1] < 3:
            raise ValueError(f"expected schema, root, leaf. Visited {pages}")
        print(f"{query}\n  {len(reads):,} reads, {sum(reads):,} bytes including header and schema")
        if len(pages) == 3:
            print("  Page path:", " → ".join(map(str, pages)))
