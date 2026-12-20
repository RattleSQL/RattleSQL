"""Synchronize live callbacks on independent reads of one closed snapshot."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
from threading import Barrier
import unittest

from fixture import PARALLEL_SQL, batch_cases, overlapping_cases
import rattlesql


class Overlap(unittest.TestCase):
    def test_overlapping_callbacks(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        path = Path(root.name) / "batch.db"
        batch_cases(path)
        cases = overlapping_cases(path)
        image = path.read_bytes()
        gate = Barrier(len(cases), timeout=10)

        def run(worker):
            params, expected = cases[worker]
            visit, source = (rattlesql.visit_image, image) if worker % 2 else (rattlesql.visit, path)
            error = LookupError(f"worker {worker}")
            for turn in range(16):
                mode = (worker + turn) % len(cases)
                rows = []

                def columns(names):
                    gate.wait()
                    self.assertEqual(names, ("id", "s", "b"))

                def receive(row):
                    rows.append(row)
                    if len(rows) == 1:
                        gate.wait()
                        if mode == 1:
                            return False
                        if mode == 2:
                            raise error
                        if mode == 3:
                            nested = rattlesql.query_image(image, "SELECT s FROM samples WHERE id=?", params[:1])
                            self.assertEqual(nested, [(row[1],)])

                try:
                    done = visit(source, PARALLEL_SQL, receive, params, on_columns=columns)
                except LookupError as caught:
                    self.assertEqual(mode, 2)
                    self.assertIs(caught, error)
                else:
                    self.assertNotEqual(mode, 2)
                    self.assertEqual(done, mode != 1)
                self.assertEqual(rows, expected[:1] if mode in (1, 2) else expected)

        # The first native call opens the host executable once per process.
        self.assertEqual(rattlesql.query_image(image, "SELECT count(*) FROM samples"), [(513,)])
        before = set(os.listdir("/proc/self/fd"))
        with ThreadPoolExecutor(max_workers=len(cases)) as pool:
            list(pool.map(run, range(len(cases))))
        self.assertEqual(set(os.listdir("/proc/self/fd")), before)
        self.assertFalse(any(fd.resolve() == path for fd in Path("/proc/self/fd").iterdir()))
        self.assertEqual(path.read_bytes(), image)
