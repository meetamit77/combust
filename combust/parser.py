"""
parser.py – Parse the combust mixed-format input file.

File format
-----------
The input file consists of two sections separated by a line that contains
only the three characters  ---  (optionally surrounded by whitespace):

    Section 1 – JSON variables block
    ─────────────────────────────────
    A JSON object with a single top-level key  "variables"  whose value
    maps variable names to arrays of string values:

        {
          "variables": {
            "$varname":  ["val1", "val2", ...],
            "$single":   ["only_one_value"],
            "$with_neg": ["good1", "good2", "-bad1", "-bad2"]
          }
        }

    Rules
    ~~~~~
    * Variable names MUST start with a non-alphanumeric character (e.g. $).
    * Values are plain strings.
    * A value prefixed with  -  (and not equal to just  -  ) is a *negative*
      test value: it is stripped of its leading  -  and kept out of the main
      pairwise covering array; instead it drives dedicated negative test cases.
    * A variable with exactly one positive value and no negative values is
      treated as a *single-value* variable: it is substituted verbatim into
      every test case and does NOT participate in the covering array.

    Section 2 – Raw test code template
    ────────────────────────────────────
    Any text (shell script, SQL, etc.).  Variable tokens ($varname) are
    substituted per test case.  Special counter tokens:

        $++      →  current test-case number
        $++N     →  current test-case number + N   (N = 1..9)
        $--N     →  current test-case number - N   (N = 1..9)
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field


@dataclass
class ParsedInput:
    """All data extracted from one input file."""
    # Multi-value variables: name -> list of ALL values (positive first, then negative)
    variables: dict = field(default_factory=dict)
    # Number of positive values per variable name
    posval: dict    = field(default_factory=dict)
    # Raw test code template string
    test_code: str  = ""


_SEPARATOR_RE = re.compile(r'^\s*---\s*$', re.MULTILINE)


def parse_file(filepath: str, debug: bool = False) -> ParsedInput:
    """
    Parse a combust  .json  input file.

    Parameters
    ----------
    filepath : str
        Path to the input file.
    debug : bool
        When True, print parsed variable details to stdout.

    Returns
    -------
    ParsedInput
    """
    try:
        with open(filepath, 'r') as fh:
            content = fh.read()
    except OSError as exc:
        print(f"\nERROR: Cannot open input file '{filepath}': {exc}\n")
        sys.exit(1)

    # ── Split on separator ────────────────────────────────────────────────────
    m = _SEPARATOR_RE.search(content)
    if not m:
        print(
            "\nERROR: Input file must contain a '---' line separating the "
            "JSON variables block from the test code.\n"
        )
        sys.exit(1)

    json_part = content[:m.start()].strip()
    # m.end() points just after the '---' text; skip exactly one following newline
    # so the test-code template begins on the line immediately after the separator.
    raw_tail  = content[m.end():]
    test_code = raw_tail[1:] if raw_tail.startswith('\n') else raw_tail

    # ── Parse JSON block ──────────────────────────────────────────────────────
    try:
        data = json.loads(json_part)
    except json.JSONDecodeError as exc:
        print(f"\nERROR: Failed to parse JSON variables block: {exc}\n")
        sys.exit(1)

    raw_vars = data.get('variables', {})
    if not raw_vars:
        print("\nERROR: No 'variables' key found in the JSON block.\n")
        sys.exit(1)

    result = ParsedInput(test_code=test_code)

    for name, vals in raw_vars.items():
        name = name.strip()

        # ── Validation ────────────────────────────────────────────────────────
        if not name:
            print("\nERROR: Empty variable name in JSON.\n")
            sys.exit(1)
        if re.match(r'\w', name[0]):
            print(
                f"\nERROR: Variable '{name}' must start with a non-alphanumeric "
                f"character (e.g. '$name').\n"
            )
            sys.exit(1)
        if not isinstance(vals, list):
            print(f"\nERROR: Values for '{name}' must be a JSON array.\n")
            sys.exit(1)

        # ── Separate positive / negative values ───────────────────────────────
        pos, neg = [], []
        for v in vals:
            s = str(v)
            if s.startswith('-') and s != '-':
                neg.append(s[1:])   # strip the leading '-'
            else:
                pos.append(s)

        result.variables[name] = pos + neg
        result.posval[name]    = len(pos)

    if debug:
        print("[parser] Loaded variables:")
        for name, all_vals in result.variables.items():
            p = result.posval[name]
            print(f"  {name:40s}  pos={p}  neg={len(all_vals)-p}  vals={all_vals}")

    return result
