"""
generator.py – Drive covering-array generation and render test cases.

This module sits between the parser (which produces a ParsedInput) and
the output writer.  It:

  1. Separates single-value variables from multi-value ones.
  2. Validates that every multi-value variable appears in the test code.
  3. Delegates to covering.py for the actual array generation.
  4. Builds negative test cases (one per negative value per variable).
  5. Renders each test-case row into a fully substituted string.
"""

from __future__ import annotations

import re
import sys

from .covering import generate_covering_array, generate_single_row
from .parser   import ParsedInput


# ── Public API ────────────────────────────────────────────────────────────────

def build_test_cases(parsed: ParsedInput,
                     interactions: int = 2,
                     debug: bool = False
                     ) -> list[tuple[str, str]]:
    """
    Build all test cases from a ParsedInput.

    Parameters
    ----------
    parsed : ParsedInput
    interactions : int
        t-way interaction strength (2 = pairwise).
    debug : bool

    Returns
    -------
    list[tuple[str, str]]
        Each element is  (header_comment, rendered_test_code).
        *header_comment* is e.g.  "Test case:     1"  or
        "Test case:     7  -NEGATIVE test case for $port = 99999".
    """
    variables  = parsed.variables
    posval     = parsed.posval
    test_code  = parsed.test_code

    # ── 1. Split single-value vs multi-value ─────────────────────────────────
    single_vars   = {n: v[0] for n, v in variables.items()
                     if posval[n] == 1 and len(v) == 1}
    covering_vars = {n: v for n, v in variables.items()
                     if n not in single_vars}

    # ── 2. Warn and drop unused variables ────────────────────────────────────
    unused = [n for n in covering_vars
              if not re.search(re.escape(n), test_code)]
    for n in unused:
        print(f"WARNING: variable {n} is defined but not used in test code – skipping.")
    for n in unused:
        del covering_vars[n]

    if len(covering_vars) == 0:
        print("\nERROR: No usable multi-value variables found in test code.\n")
        sys.exit(1)

    for n, vals in covering_vars.items():
        if len(vals) < 2:
            print(f"\nERROR: Variable '{n}' needs at least 2 values.\n")
            sys.exit(1)

    # Clamp effective t to number of available variables (allows single-var inputs)
    effective_t = min(interactions, len(covering_vars))

    # ── 3. Build covering-array inputs ───────────────────────────────────────
    param_names       = sorted(covering_vars.keys())
    param_values      = [covering_vars[n]  for n in param_names]
    param_sizes_pos   = [posval[n]          for n in param_names]
    param_sizes_total = [len(covering_vars[n]) for n in param_names]

    # Forbid negative-value indices from the main (positive) covering array
    exclusions: set = set()
    for i, n in enumerate(param_names):
        if posval[n] == 1:
            for vi in range(1, param_sizes_total[i]):
                exclusions.add((i, vi))

    if debug:
        print(f"[generator] param_sizes_pos   = {param_sizes_pos}")
        print(f"[generator] param_sizes_total = {param_sizes_total}")
        print(f"[generator] effective interaction strength = {effective_t}")

    # ── 4. Generate positive test rows ───────────────────────────────────────
    main_rows = generate_covering_array(
        param_sizes_pos, t=effective_t, exclusions=exclusions, seed=42)

    # ── 5. Generate negative test rows ───────────────────────────────────────
    neg_rows: list[tuple[list[int], str]] = []
    for i, n in enumerate(param_names):
        pos   = posval[n]
        total = param_sizes_total[i]
        for ineg in range(pos, total):
            row = generate_single_row(param_sizes_pos, i, ineg,
                                      seed=ineg * 10_000)
            row[i] = ineg
            label = param_values[i][ineg]
            neg_rows.append((row, f"  -NEGATIVE test case for {n} = {label}"))

    # ── 6. Sorted variable names for substitution (longest first) ────────────
    sorted_names = sorted(covering_vars.keys(), key=len, reverse=True)

    # ── 7. Render all test cases ──────────────────────────────────────────────
    results: list[tuple[str, str]] = []
    tc_num = 0

    for row in main_rows:
        tc_num += 1
        header = f"Test case:{tc_num:6d}"
        body   = _render(row, single_vars, sorted_names,
                         param_names, param_values, test_code, tc_num)
        results.append((header, body))

    for row, neg_label in neg_rows:
        tc_num += 1
        header = f"Test case:{tc_num:6d} {neg_label}"
        body   = _render(row, single_vars, sorted_names,
                         param_names, param_values, test_code, tc_num)
        results.append((header, body))

    return results


# ── Internal helpers ─────────────────────────────────────────────────────────

def _render(row: list[int],
            single_vars: dict,
            sorted_names: list[str],
            param_names: list[str],
            param_values: list[list[str]],
            test_code: str,
            test_case: int) -> str:
    """Substitute all variables and counter tokens into *test_code*."""
    tc = test_code

    # Multi-value substitutions (longest name first avoids partial matches)
    for name in sorted_names:
        idx = param_names.index(name)
        val = param_values[idx][row[idx]]
        tc  = re.sub(re.escape(name), val, tc)

    # Single-value substitutions
    for name, val in single_vars.items():
        tc = re.sub(re.escape(name), val, tc)

    # Counter tokens  $++N  /  $--N  /  $++
    for p in range(1, 10):
        tc = tc.replace(f'$++{p}', str(test_case + p))
        tc = tc.replace(f'$--{p}', str(test_case - p))
    tc = tc.replace('$++', str(test_case))

    return tc
