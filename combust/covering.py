"""
covering.py – Greedy pairwise / t-way covering-array generator.

Replaces any external binary dependency with a pure-Python implementation.
"""

from __future__ import annotations

import itertools
import random


def _all_t_way_combos(num_params: int, t: int):
    """Yield every t-sized index combination from num_params parameters."""
    yield from itertools.combinations(range(num_params), t)


def _build_uncovered(param_sizes: list[int], t: int,
                     exclusions: set | None = None) -> set:
    """
    Build the full set of t-way value tuples that must be covered.

    Each element is  (param_indices_tuple, value_indices_tuple).
    *exclusions* is an optional set of (param_idx, val_idx) forbidden cells.
    """
    pairs: set = set()
    for combo in _all_t_way_combos(len(param_sizes), t):
        ranges = [range(param_sizes[c]) for c in combo]
        for vals in itertools.product(*ranges):
            if exclusions and any((pi, vi) in exclusions
                                  for pi, vi in zip(combo, vals)):
                continue
            pairs.add((combo, vals))
    return pairs


def generate_covering_array(param_sizes: list[int],
                             t: int = 2,
                             exclusions: set | None = None,
                             seed: int | None = None) -> list[list[int]]:
    """
    Greedy covering-array generator.

    Parameters
    ----------
    param_sizes : list[int]
        Number of values for each parameter.
    t : int
        Interaction strength (2 = pairwise, 3 = 3-way, …).
    exclusions : set[tuple[int,int]] | None
        Forbidden (param_idx, val_idx) cells kept out of the main array
        (used for negative-value constraints).
    seed : int | None
        RNG seed for reproducible output.

    Returns
    -------
    list[list[int]]
        Each inner list is one test row: a list of 0-based value indices,
        one per parameter.
    """
    rng = random.Random(seed)
    num_params = len(param_sizes)
    uncovered = _build_uncovered(param_sizes, t, exclusions)
    tests: list[list[int]] = []

    while uncovered:
        best_row: list[int] = []
        best_count = -1
        candidates = max(50, num_params * 5)

        for _ in range(candidates):
            row = [rng.randrange(s) for s in param_sizes]
            count = sum(
                1 for combo in _all_t_way_combos(num_params, t)
                if (combo, tuple(row[c] for c in combo)) in uncovered
            )
            if count > best_count:
                best_count, best_row = count, row[:]
                if best_count > len(uncovered) * 0.8:
                    break  # good enough – skip remaining candidates

        # Mark everything this row covers as covered
        for combo in _all_t_way_combos(num_params, t):
            uncovered.discard((combo, tuple(best_row[c] for c in combo)))

        tests.append(best_row)

    return tests


def generate_single_row(param_sizes: list[int],
                         forced_param: int,
                         forced_val: int,
                         seed: int | None = None) -> list[int]:
    """
    Generate one row with a single parameter forced to a specific value.

    All other parameters receive random valid values.  Used to produce
    negative test cases where one invalid value is exercised at a time.

    Parameters
    ----------
    param_sizes : list[int]
        Number of positive values per parameter.
    forced_param : int
        0-based index of the parameter to force.
    forced_val : int
        0-based value index to force for that parameter.
    seed : int | None
        RNG seed.
    """
    rng = random.Random(seed)
    row = [rng.randrange(s) for s in param_sizes]
    row[forced_param] = forced_val
    return row
