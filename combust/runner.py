"""
runner.py – Execute test cases from a generated .output file in parallel.

Design
------
Rather than generating individual temp scripts from the test-case bodies,
this module operates directly on the already-written combined .output file.
It:

  1. Parses the .output file, splitting it at banner lines into individual
     test-case sections (header + body).
  2. Extracts DATADIR, PORT, MYSQLD, and MYSQLADMIN from each body so the
     runner knows where each test case leaves its state.
  3. Runs each body as a /bin/bash script in a ThreadPoolExecutor.
  4. On PASS  → deletes DATADIR (clean slate).
     On FAIL  → preserves DATADIR and writes a standalone repro script
                to the repro_dir so the failure can be reproduced with a
                single command.

The TestResult dataclass is the currency between this module, the CLI,
and the reporter.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field


# ── Constants ─────────────────────────────────────────────────────────────────

# Matches the three-line banner written by writer.py
_BLOCK_RE = re.compile(
    r'-- -{10}  ----  --\n'            # top divider
    r'-- (Test case:[^\n]+?)  --\n'    # header line
    r'-- -{10}  ----  --\n'            # bottom divider
    r'(.*?)(?=-- -{10}  ----  --|$)',  # body up to next block or EOF
    re.DOTALL,
)

# Extractors for variables set in the rendered body preamble
# PORT uses shell arithmetic: PORT=$(( 20000 + 1 )) — extract the computed integer
_DATADIR_RE  = re.compile(r'^DATADIR=/\S+',       re.MULTILINE)
_PORT_RE     = re.compile(r'^PORT=\$\(\(\s*(\d+)\s*\+\s*(\d+)\s*\)\)', re.MULTILINE)
_MYSQLD_RE   = re.compile(r'^MYSQLD=(\S+)',        re.MULTILINE)
_MYSQLADM_RE = re.compile(r'^MYSQLADMIN=(\S+)',    re.MULTILINE)


# ── Result container ──────────────────────────────────────────────────────────

@dataclass
class TestResult:
    """Outcome of executing one test case."""

    index:       int           # 1-based
    header:      str           # e.g. "Test case:     1"
    is_negative: bool          # True when header contains "NEGATIVE"
    exit_code:   int           # shell exit code; -1 = timeout; -2 = internal error
    stdout:      str
    stderr:      str
    duration_s:  float
    datadir:     str  = ""     # extracted DATADIR path (empty if not found)
    repro_path:  str  = ""     # path to repro script (non-empty on failure)

    @property
    def passed(self) -> bool:
        """
        Positive case  →  passes on exit 0.
        Negative case  →  passes on any non-zero exit (server rejected bad value).
        Timeout / internal error  →  always fail.
        """
        if self.exit_code < 0:
            return False
        return self.exit_code != 0 if self.is_negative else self.exit_code == 0

    @property
    def status(self) -> str:
        if self.exit_code == -1:
            return "TIMEOUT"
        if self.exit_code == -2:
            return "ERROR"
        return "PASS" if self.passed else "FAIL"


# ── Public API ────────────────────────────────────────────────────────────────

def split_output_file(output_path: str) -> list[tuple[str, str]]:
    """
    Parse a combined .output file and return (header, body) pairs.

    Parameters
    ----------
    output_path : str
        Path to the file written by writer.write_output().

    Returns
    -------
    list[tuple[str, str]]
        One element per test case, in file order.
    """
    try:
        with open(output_path, 'r') as fh:
            content = fh.read()
    except OSError as exc:
        raise RuntimeError(f"Cannot read output file '{output_path}': {exc}") from exc

    blocks = _BLOCK_RE.findall(content)
    if not blocks:
        raise RuntimeError(
            f"No test-case blocks found in '{output_path}'. "
            f"Is it a valid combust output file?"
        )
    return [(hdr.strip(), body) for hdr, body in blocks]


def run_all(test_cases:  list[tuple[str, str]],
            jobs:        int  = os.cpu_count() or 4,
            timeout:     int  = 300,
            repro_dir:   str  = "repro",
            debug:       bool = False,
            progress_cb        = None) -> list[TestResult]:
    """
    Execute all test cases in parallel.

    Parameters
    ----------
    test_cases : list[tuple[str, str]]
        (header, body) pairs — either from split_output_file() or from
        generator.build_test_cases().
    jobs : int
        Max concurrent executions.
    timeout : int
        Per-test wall-clock timeout in seconds.
    repro_dir : str
        Directory where repro scripts are written for failing test cases.
        Created if it does not exist.
    debug : bool
        Keep temp scripts on disk; print extra diagnostics.
    progress_cb : callable | None
        Called as  progress_cb(result, done_count, total)  after each
        completion.  Invoked from the worker thread — use a lock if needed.

    Returns
    -------
    list[TestResult]
        One entry per test case, in original order.
    """
    os.makedirs(repro_dir, exist_ok=True)

    total   = len(test_cases)
    results = [None] * total
    done_n  = 0
    lock    = threading.Lock()

    def _run_one(idx: int, header: str, body: str) -> TestResult:
        return _execute(idx + 1, header, body, timeout, repro_dir, debug)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {
            pool.submit(_run_one, i, hdr, body): i
            for i, (hdr, body) in enumerate(test_cases)
        }
        for future in as_completed(futures):
            idx = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                hdr, _ = test_cases[idx]
                result = TestResult(
                    index=idx + 1, header=hdr,
                    is_negative="NEGATIVE" in hdr,
                    exit_code=-2, stdout="", stderr=str(exc), duration_s=0.0,
                )
            results[idx] = result
            with lock:
                done_n += 1
                done_snap = done_n
            if progress_cb:
                progress_cb(result, done_snap, total)

    return results  # type: ignore[return-value]


# ── Internal helpers ──────────────────────────────────────────────────────────

def _to_str(value: 'str | bytes | None') -> str:
    """Safely convert subprocess output to str regardless of Python version."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _execute(index:     int,
             header:    str,
             body:      str,
             timeout:   int,
             repro_dir: str,
             debug:     bool) -> TestResult:

    # Extract metadata baked into the rendered body
    # PORT: $(( base + offset )) — evaluate the arithmetic
    port_m = _PORT_RE.search(body)
    port   = str(int(port_m.group(1)) + int(port_m.group(2))) if port_m else ""

    # DATADIR may contain ${PORT} — resolve it now that we know port
    datadir_m = _DATADIR_RE.search(body)
    datadir   = datadir_m.group(0).split('=', 1)[1] if datadir_m else ""
    if port:
        datadir = datadir.replace('${PORT}', port)

    mysqld    = _extract(body, _MYSQLD_RE)
    mysqladmin= _extract(body, _MYSQLADM_RE)

    # Write temp script
    fd, script_path = tempfile.mkstemp(
        prefix=f"mpt_tc{index:05d}_", suffix=".sh"
    )
    try:
        with os.fdopen(fd, 'w') as fh:
            fh.write("#!/bin/bash\nset -o pipefail\n")
            fh.write(body)
        os.chmod(script_path,
                 stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)

        if debug:
            print(f"[TC#{index:04d}] script={script_path}  datadir={datadir}")

        start = time.monotonic()
        try:
            proc = subprocess.run(
                ["/bin/bash", script_path],
                capture_output=True, text=True, timeout=timeout,
            )
            elapsed   = time.monotonic() - start
            exit_code = proc.returncode
            stdout    = _to_str(proc.stdout)
            stderr    = _to_str(proc.stderr)
        except subprocess.TimeoutExpired as exc:
            elapsed   = time.monotonic() - start
            exit_code = -1
            # On Python 3.8, TimeoutExpired.stdout/stderr are bytes when
            # capture_output=True is used, even with text=True on the run() call.
            stdout    = _to_str(exc.stdout) if exc.stdout else ""
            stderr    = _to_str(exc.stderr) if exc.stderr else ""

    finally:
        if not debug:
            try:
                os.unlink(script_path)
            except OSError:
                pass
        else:
            script_path = script_path   # keep for repro reference

    # Build preliminary result (repro_path filled in below if needed)
    result = TestResult(
        index       = index,
        header      = header,
        is_negative = "NEGATIVE" in header,
        exit_code   = exit_code,
        stdout      = stdout,
        stderr      = stderr,
        duration_s  = elapsed,
        datadir     = datadir,
    )

    if result.passed:
        # ── PASS: clean up datadir ────────────────────────────────────────────
        if datadir and os.path.isdir(datadir):
            try:
                shutil.rmtree(datadir)
                if debug:
                    print(f"[TC#{index:04d}] PASS — removed {datadir}")
            except OSError as e:
                if debug:
                    print(f"[TC#{index:04d}] warning: could not remove {datadir}: {e}")
    else:
        # ── FAIL: preserve datadir, write repro script ────────────────────────
        repro_path = _write_repro(
            index, header, body, datadir, port, mysqld, mysqladmin,
            exit_code, stdout, stderr, repro_dir,
        )
        result.repro_path = repro_path
        if debug:
            print(f"[TC#{index:04d}] FAIL — datadir preserved: {datadir}")
            print(f"[TC#{index:04d}]       repro script: {repro_path}")

    return result


def _extract(body: str, pattern: re.Pattern) -> str:
    m = pattern.search(body)
    return m.group(1) if m else ""


def _write_repro(index:      int,
                 header:     str,
                 body:       str,
                 datadir:    str,
                 port:       str,
                 mysqld:     str,
                 mysqladmin: str,
                 exit_code:  int,
                 stdout:     str,
                 stderr:     str,
                 repro_dir:  str) -> str:
    """
    Write a standalone repro script for a failing test case.

    The script re-runs the exact same body but without the initial
    datadir wipe / --initialize-insecure steps so the preserved
    datadir state is used as-is.

    Returns the path to the written script.
    """
    is_neg    = "NEGATIVE" in header
    status    = "NEGATIVE-PASS-EXPECTED" if is_neg else "FAIL"
    safe_hdr  = re.sub(r'[^A-Za-z0-9_]', '_', header)[:60]
    filename  = f"repro_tc{index:05d}.sh"
    path      = os.path.join(repro_dir, filename)

    # Produce a clean description of what went wrong
    fail_reason = (
        f"exit code {exit_code} (timeout)"  if exit_code == -1 else
        f"exit code {exit_code} (internal)"  if exit_code == -2 else
        f"exit code {exit_code}"
    )

    lines = [
        "#!/bin/bash",
        "# ============================================================",
        f"# Repro script for: {header}",
        f"# Status at time of failure: {status}",
        f"# Failure reason: {fail_reason}",
        f"# Preserved datadir: {datadir}",
        f"# mysqld binary: {mysqld}",
        f"# mysqladmin binary: {mysqladmin}",
        f"# Port: {port}",
        "# ============================================================",
        "# This script re-runs the exact test case that failed.",
        "# The datadir above has been preserved exactly as it was at",
        "# failure time — do NOT delete it before running this script.",
        "#",
        "# Usage:",
        f"#   bash {path}",
        "# ============================================================",
        "",
        "set -o pipefail",
        "",
        "# ---- Failure context ----",
        "# stdout at time of failure:",
    ]
    for ln in (stdout or "(empty)").splitlines():
        lines.append(f"#   {ln}")
    lines += [
        "#",
        "# stderr at time of failure:",
    ]
    for ln in (stderr or "(empty)").splitlines():
        lines.append(f"#   {ln}")
    lines += [
        "",
        "# ---- Re-run ----",
        "# The body below is identical to the original test case,",
        "# EXCEPT the 'rm -rf DATADIR' and '--initialize-insecure'",
        "# steps are skipped so the preserved state is used.",
        "",
    ]

    # Rewrite body: skip rm -rf and initialize-insecure blocks
    skip_next_blank = False
    in_init_block   = False
    for line in body.splitlines():
        stripped = line.strip()

        # Skip: rm -rf "${DATADIR}"
        if re.match(r'rm\s+-rf\s+["\$]', stripped):
            skip_next_blank = True
            continue
        # Skip: mkdir -p "${DATADIR}"
        if re.match(r'mkdir\s+-p\s+["\$]', stripped):
            continue
        # Skip: ---- Step 2 comment + the mysqld --initialize-insecure block ----
        if '# ---- Step 2: initialize datadir ----' in stripped:
            in_init_block = True
        if in_init_block:
            # End of init block is detected by the if [ $? -ne 0 ] guard closing fi
            if stripped == 'fi' and in_init_block:
                in_init_block = False
            continue
        if skip_next_blank and stripped == '':
            skip_next_blank = False
            continue

        lines.append(line)

    content = "\n".join(lines) + "\n"

    try:
        with open(path, 'w') as fh:
            fh.write(content)
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR |
                       stat.S_IRGRP | stat.S_IXGRP)
    except OSError as exc:
        return f"(could not write repro script: {exc})"

    return path
