"""Record the new root and both children from the actual commit and undo bytes."""
import json
from pathlib import Path
from struct import unpack_from
import sys
from tempfile import TemporaryDirectory
import unittest

import power

PAGE = power.SECTOR
SITE = Path(__file__).resolve().parents[1] / "site" / "root.json"


def record():
    rows = []
    for name in ("no free", "one free", "two free"):
        with TemporaryDirectory() as folder:
            _, frames, undo = power.update_frames(Path(folder), name)
        before = frames["ready"].db
        after = frames["durable"].db
        root = 4 * PAGE
        slot, = unpack_from(">H", after, root+12)
        left, = unpack_from(">I", after, root+slot)
        right, = unpack_from(">I", after, root+8)
        leaves = [[n, unpack_from(">H", after, (n-1)*PAGE+3)[0]] for n in (left, right)]
        rows.append(dict(free=unpack_from(">I", before, 36)[0],
                         before=len(before)//PAGE, after=len(after)//PAGE,
                         keys=unpack_from(">H", before, root+3)[0], leaves=leaves,
                         records=[int(k[5:]) for k in undo if k[5:].isdigit()],
                         journal=len(frames["armed"].log)))
    return rows


class Replay(unittest.TestCase):
    def test_root_split(self):
        self.assertEqual(record(), json.loads(SITE.read_text()))


if __name__ == "__main__":
    if sys.argv[1:] == ["--record"]:
        print(json.dumps(record(), indent=2))
    else:
        unittest.main()
