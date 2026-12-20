"""Keep two short histories in the ordinary crash suite."""
import unittest

import sequence


class Sequences(unittest.TestCase):
    def test_restarts_across_batches(self):
        for seed in (1949, 798):
            with self.subTest(seed=seed):
                counts = sequence.run(seed, 64)
                self.assertEqual(counts["kills"], 36)
                self.assertEqual(counts["restarts"], 32)
                self.assertEqual(counts["commit"] + counts["lost-ack"], 20)
                self.assertEqual(counts["rollback"], 8)
                self.assertEqual(counts["UNIQUE"] + counts["CHECK"], 8)
                self.assertGreater(counts["grow"], 0)
                self.assertGreater(counts["shrink"], 0)
