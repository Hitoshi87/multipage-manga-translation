"""Check the offline sampler without manga files, credentials or editor ballots."""
from collections import Counter
import random
import unittest

from tools.phase1b.export import edit_groups, select


class Phase1BSamplingTests(unittest.TestCase):
    def test_selection_and_crossover_are_reproducible(self):
        rows = []
        for n in range(160):
            rows.append(dict(sid=str(n), group=n // 4, vol=31 + n % 3,
                             status="completed", flags=["speaker_unclear"] if n < 40 else [],
                             position=n % 20, edited=n % 2 == 0, changed=n % 2 != 0))
        def draw():
            rng = random.Random(20261210)
            sample = select(rows, rng)
            return sample, edit_groups(sample, rng)

        sample, groups = draw()
        self.assertEqual((sample, groups), draw())
        self.assertEqual(len({r["sid"] for r in sample}), 120)
        self.assertEqual(Counter(r["stratum"] for r in sample),
                         {"risk": 20, "boundary": 20, "historical": 40, "changed": 40})
        self.assertEqual(sum(r["group"] in groups for r in sample), 60)

    def test_insufficient_pool_fails_instead_of_relaxing_quotas(self):
        with self.assertRaisesRegex(ValueError, "Insufficient eligible rows"):
            select([], random.Random(20261210))
