"""Tests for the covering-array generator."""

import itertools
import unittest

from combust.covering import generate_covering_array, generate_single_row


class TestGenerateCoveringArray(unittest.TestCase):

    def test_basic_2way(self):
        rows  = generate_covering_array([2, 2], t=2, seed=0)
        pairs = {(r[0], r[1]) for r in rows}
        self.assertEqual(pairs, {(0,0),(0,1),(1,0),(1,1)})

    def test_covers_all_pairs_three_params(self):
        sizes = [2, 2, 2]
        rows  = generate_covering_array(sizes, t=2, seed=42)
        for (i, j) in itertools.combinations(range(3), 2):
            covered = {(r[i], r[j]) for r in rows}
            self.assertEqual(covered, {(0,0),(0,1),(1,0),(1,1)},
                             msg=f"Pair ({i},{j}) not fully covered")

    def test_returns_list_of_lists(self):
        rows = generate_covering_array([3, 2], seed=7)
        self.assertIsInstance(rows, list)
        for r in rows:
            self.assertIsInstance(r, list)

    def test_values_in_range(self):
        sizes = [3, 4, 2]
        rows  = generate_covering_array(sizes, seed=1)
        for row in rows:
            for idx, val in enumerate(row):
                self.assertGreaterEqual(val, 0)
                self.assertLess(val, sizes[idx])

    def test_reproducible_with_seed(self):
        a = generate_covering_array([2, 3, 2], seed=99)
        b = generate_covering_array([2, 3, 2], seed=99)
        self.assertEqual(a, b)

    def test_exclusions_respected(self):
        exclusions = {(0, 1)}
        rows = generate_covering_array([2, 2], t=2, exclusions=exclusions, seed=0)
        for row in rows:
            self.assertNotEqual(row[0], 1, "Excluded value appeared in covering array")

    def test_3way(self):
        sizes    = [3, 2, 2]
        rows     = generate_covering_array(sizes, t=3, seed=5)
        expected = set(itertools.product(*[range(s) for s in sizes]))
        covered  = {tuple(r) for r in rows}
        self.assertEqual(expected, covered)


class TestGenerateSingleRow(unittest.TestCase):

    def test_forced_value_present(self):
        row = generate_single_row([3, 3, 3], forced_param=1, forced_val=2, seed=0)
        self.assertEqual(row[1], 2)

    def test_length_matches_param_count(self):
        row = generate_single_row([2, 4, 3], forced_param=0, forced_val=1, seed=0)
        self.assertEqual(len(row), 3)

    def test_other_values_in_range(self):
        sizes = [5, 5, 5]
        row   = generate_single_row(sizes, forced_param=2, forced_val=4, seed=0)
        for i, val in enumerate(row):
            self.assertGreaterEqual(val, 0)
            self.assertLess(val, sizes[i])


if __name__ == '__main__':
    unittest.main()
