"""
writer.py – Write generated test cases to an output file.
"""

from __future__ import annotations

import sys


_DIVIDER = "-- ----------  ----  --"


def write_output(test_cases: list[tuple[str, str]],
                 out_path: str) -> None:
    """
    Write all test cases to *out_path*.

    Parameters
    ----------
    test_cases : list[tuple[str, str]]
        Each element is  (header_comment, rendered_body)  as returned by
        generator.build_test_cases().
    out_path : str
        Destination file path.  Will be created or overwritten.
    """
    try:
        with open(out_path, 'w') as fh:
            for header, body in test_cases:
                fh.write(f"{_DIVIDER}\n")
                fh.write(f"-- {header}  --\n")
                fh.write(f"{_DIVIDER}\n")
                fh.write(body)
    except OSError as exc:
        print(f"\nERROR: Cannot write output file '{out_path}': {exc}\n")
        sys.exit(1)

    print(f"\nGenerated {len(test_cases)} test case(s) in: {out_path}\n")
