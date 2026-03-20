"""
cli.py – Command-line entry point for combust.

Modes
-----
Generate only (default)
    python3 -m combust inputs/sample.json
    → writes a combined .output file, nothing is executed.

Generate + run in parallel
    python3 -m combust inputs/mysqld_startup.json --run
    python3 -m combust inputs/mysqld_startup.json --run -j 8
    python3 -m combust inputs/mysqld_startup.json --run -j 4 \\
        --report output/report.html --repro-dir output/repro

Run a previously generated .output file without re-generating
    python3 -m combust --run-output output/startup.output -j 8
"""

from __future__ import annotations

import argparse
import os
import sys
import threading

from .parser    import parse_file
from .generator import build_test_cases
from .writer    import write_output
from .runner    import run_all, split_output_file
from .reporter  import write_report


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog='combust',
        description=(
            'Pairwise / combinatorial test generation and execution tool '
            'for MySQL startup configurations.'
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  # Generate only
  python3 -m combust inputs/sample.json
  python3 -m combust inputs/mysqld_startup.json 3 -o output/startup_3way.sh

  # Generate + run with 8 parallel jobs + HTML report
  python3 -m combust inputs/mysqld_startup.json --run -j 8 \\
      --report output/report.html --repro-dir output/repro

  # Re-run a previously generated output file (skip re-generation)
  python3 -m combust --run-output output/startup.output -j 4 \\
      --report output/report.html --repro-dir output/repro

  # Debug: keep temp scripts, print diagnostics
  python3 -m combust inputs/mysqld_startup.json --run --debug
""",
    )

    # ── Input source (mutually exclusive) ─────────────────────────────────────
    src = ap.add_mutually_exclusive_group()
    src.add_argument(
        'input_file',
        nargs='?',
        default=None,
        help='Input .json file (JSON variables block + raw test code)',
    )
    src.add_argument(
        '--run-output',
        dest='run_output',
        metavar='OUTPUT_FILE',
        help=(
            'Skip generation — run the test cases from a previously written '
            '.output file directly'
        ),
    )

    ap.add_argument(
        'interactions',
        nargs='?',
        type=int,
        default=2,
        help='Interaction strength: 2 = pairwise (default), 3 = 3-way, …',
    )

    # ── Output ────────────────────────────────────────────────────────────────
    ap.add_argument(
        '-o', '--output',
        dest='out_file',
        default=None,
        help='Combined output file path (default: <input_file>.output)',
    )

    # ── Execution ─────────────────────────────────────────────────────────────
    ap.add_argument(
        '--run',
        action='store_true',
        help='Execute generated test cases in parallel after generating them',
    )
    ap.add_argument(
        '-j', '--jobs',
        dest='jobs',
        type=int,
        default=os.cpu_count() or 4,
        metavar='N',
        help=(
            'Number of test cases to run simultaneously '
            f'(default: CPU count = {os.cpu_count() or 4})'
        ),
    )
    ap.add_argument(
        '--timeout',
        type=int,
        default=300,
        metavar='SECONDS',
        help='Per-test-case wall-clock timeout in seconds (default: 300)',
    )

    # ── Failure handling ──────────────────────────────────────────────────────
    ap.add_argument(
        '--repro-dir',
        dest='repro_dir',
        default='repro',
        metavar='DIR',
        help=(
            'Directory for repro scripts and preserved datadirs on failure '
            '(default: repro/)'
        ),
    )

    # ── Report ────────────────────────────────────────────────────────────────
    ap.add_argument(
        '--report',
        dest='report_file',
        default=None,
        metavar='HTML_FILE',
        help=(
            'Write an HTML report to this path after running '
            '(only with --run / --run-output; '
            'default: <out_file>.html)'
        ),
    )

    # ── Misc ──────────────────────────────────────────────────────────────────
    ap.add_argument(
        '--debug',
        action='store_true',
        help='Print internal diagnostics; keep temp scripts on disk when --run',
    )

    args = ap.parse_args(argv)

    # ── Validation ────────────────────────────────────────────────────────────
    if args.run_output is None and args.input_file is None:
        ap.error("Provide either an input_file or --run-output")

    if args.interactions < 2:
        print(f'\nERROR: interactions="{args.interactions}" must be >= 2\n')
        sys.exit(1)
    if args.jobs < 1:
        print('\nERROR: --jobs must be >= 1\n')
        sys.exit(1)
    if args.timeout < 1:
        print('\nERROR: --timeout must be >= 1\n')
        sys.exit(1)

    # ── Phase 1: generate (or load existing output) ───────────────────────────
    if args.run_output:
        # Run-only mode: parse the existing .output file directly
        print(f"Loading test cases from: {args.run_output}")
        try:
            test_cases = split_output_file(args.run_output)
        except RuntimeError as exc:
            print(f"\nERROR: {exc}\n")
            sys.exit(1)
        out_file    = args.run_output
        input_label = args.run_output
        do_run      = True
    else:
        out_file    = args.out_file or (args.input_file + '.output')
        input_label = args.input_file
        parsed      = parse_file(args.input_file, debug=args.debug)
        test_cases  = build_test_cases(parsed,
                                       interactions=args.interactions,
                                       debug=args.debug)
        write_output(test_cases, out_file)
        do_run      = args.run

    if not do_run:
        return

    # ── Phase 2: run ──────────────────────────────────────────────────────────
    total = len(test_cases)
    print(f"\nRunning {total} test case(s)  |  jobs={args.jobs}  "
          f"timeout={args.timeout}s  repro-dir={args.repro_dir}\n")

    lock        = threading.Lock()
    _STAT_W     = 7

    def _progress(result, done: int, total: int):
        bar_done = int(done / total * 30)
        bar      = '█' * bar_done + '░' * (30 - bar_done)
        pct      = done / total * 100
        neg_tag  = " [neg]" if result.is_negative else ""
        repro    = f"  → {result.repro_path}" if result.repro_path else ""
        with lock:
            print(f"\r  [{bar}] {pct:5.1f}%  TC#{result.index:4d}  "
                  f"{result.status.ljust(_STAT_W)}  "
                  f"{result.duration_s:6.1f}s{neg_tag}{repro}",
                  end='', flush=True)

    results = run_all(
        test_cases,
        jobs       = args.jobs,
        timeout    = args.timeout,
        repro_dir  = args.repro_dir,
        debug      = args.debug,
        progress_cb= _progress,
    )
    print()   # newline after progress bar

    # ── Phase 3: summary ──────────────────────────────────────────────────────
    passed   = sum(1 for r in results if r.status == "PASS")
    failed   = sum(1 for r in results if r.status == "FAIL")
    timeouts = sum(1 for r in results if r.status == "TIMEOUT")
    errors   = sum(1 for r in results if r.status == "ERROR")
    total_t  = sum(r.duration_s for r in results)

    print(f"\n{'─'*60}")
    print(f"  Results:  {passed} PASS  {failed} FAIL  "
          f"{timeouts} TIMEOUT  {errors} ERROR  / {total} total")
    print(f"  Wall time (sum): {total_t:.1f}s")
    print(f"{'─'*60}")

    bad = [r for r in results if r.status != "PASS"]
    if bad:
        print(f"\n  Failures / timeouts:")
        print(f"  {'─'*56}")
        for r in bad:
            repro = f"  repro → {r.repro_path}" if r.repro_path else ""
            ddir  = f"  datadir → {r.datadir}"  if r.datadir    else ""
            print(f"  TC#{r.index:4d}  {r.status:<7}  exit={r.exit_code}"
                  f"  {r.duration_s:.1f}s  {r.header[:55]}")
            if ddir:   print(f"          {ddir}")
            if repro:  print(f"          {repro}")
        print()

    # ── Phase 4: HTML report ──────────────────────────────────────────────────
    report_path = args.report_file or (out_file + '.html')
    write_report(
        results,
        out_path     = report_path,
        input_file   = input_label,
        interactions = args.interactions,
        jobs         = args.jobs,
        repro_dir    = args.repro_dir,
    )

    if bad:
        sys.exit(1)


if __name__ == '__main__':
    main()
