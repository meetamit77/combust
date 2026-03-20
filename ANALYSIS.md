# Analyzing combust Runs

This guide explains what is produced after a run, how to interpret the
results, and how to diagnose every category of failure.

---

## Table of Contents

- [What a Run Produces](#what-a-run-produces)
- [Reading the Terminal Summary](#reading-the-terminal-summary)
- [The HTML Report](#the-html-report)
- [Understanding Pass / Fail Semantics](#understanding-pass--fail-semantics)
- [Failure Categories](#failure-categories)
  - [FAIL — exit code 1, duration ~0s](#fail--exit-code-1-duration-0s)
  - [FAIL — exit code 1, duration 15–60s](#fail--exit-code-1-duration-15-60s)
  - [FAIL — exit code 1, duration ~120s+ (near STARTUP_TIMEOUT)](#fail--exit-code-1-duration-120s-near-startup_timeout)
  - [TIMEOUT — exit code -1](#timeout--exit-code--1)
  - [ERROR — exit code -2](#error--exit-code--2)
- [Step-by-Step Failure Diagnosis](#step-by-step-failure-diagnosis)
  - [Step 1: Read the repro script header](#step-1-read-the-repro-script-header)
  - [Step 2: Identify which step failed](#step-2-identify-which-step-failed)
  - [Step 3: Read the error log](#step-3-read-the-error-log)
  - [Step 4: Find the variable combination](#step-4-find-the-variable-combination)
  - [Step 5: Reproduce manually](#step-5-reproduce-manually)
- [Common Failure Patterns](#common-failure-patterns)
- [Useful Commands for Bulk Analysis](#useful-commands-for-bulk-analysis)
- [Negative Test Cases](#negative-test-cases)
- [Environment Issues vs Real Bugs](#environment-issues-vs-real-bugs)

---

## What a Run Produces

After `--run` completes, the following artifacts are written:

```
inputs/
  mysqld_startup.json.output     ← combined generated script (all test cases)

output/
  report.html                    ← self-contained HTML report (open in browser)

output/repro/
  repro_tc00001.sh               ← repro script for TC#1 (only if it failed)
  repro_tc00023.sh               ← repro script for TC#23
  ...                            ← one file per failing test case

/tmp/
  datadir_20001/                 ← preserved datadir for TC#1 (only if failed)
    mysqld_first.log             ← error log from first startup attempt
    mysqld_restart.log           ← error log from crash-recovery restart
                                    (absent if server never reached restart step)
    #innodb_redo/                ← InnoDB redo log files
    mysql/                       ← system schema tables
    auto.cnf                     ← server UUID
    ...
  datadir_20002/                 ← preserved datadir for TC#2
  ...
```

Datadirs for **passing** test cases are deleted automatically.
Datadirs for **failing** test cases are preserved intact for inspection.

---

## Reading the Terminal Summary

```
Results:  82 PASS  64 FAIL  0 TIMEOUT  0 ERROR  / 146 total
Wall time (sum): 3578.3s
```

| Field | Meaning |
|---|---|
| `PASS` | Test case completed and met the pass condition (see below) |
| `FAIL` | Test case ran but exit code did not meet the pass condition |
| `TIMEOUT` | Test case was killed after `--timeout` seconds |
| `ERROR` | Python-level exception before the script ran (e.g. bad binary path) |
| `Wall time (sum)` | Sum of all individual test case durations — divide by `--jobs` to estimate total elapsed time |

The failures list below the summary shows for each failed case:
```
TC#   1  FAIL     exit=1  21.8s  Test case:     1
          datadir → /tmp/datadir_20001
          repro   → output/repro/repro_tc00001.sh
```

- **duration** — time the test case actually took; near-zero means it failed very early (init step); 15–60s means it ran a server cycle; near `--timeout` means the server started but never became ready
- **datadir** — full path to the preserved datadir for manual inspection
- **repro** — path to the self-contained repro script

---

## The HTML Report

Open `output/report.html` in a browser. It contains:

- **Summary cards** at the top — total/pass/fail/timeout/error counts at a glance
- **Duration bar chart** — one bar per test case; colour = status; dimmed bars = negative cases. Tall bars that are FAIL near the timeout threshold usually mean disk/port issues, not real bugs
- **Results table** — filter by status (checkboxes) or search by variable name (e.g. type `innodb_page_size` to see only test cases involving that variable)
- **Detail panel** — click `▶ detail` on any row to see:
  - Preserved datadir path and repro script path (amber, failures only)
  - stdout captured during the run (shows which step failed and the last lines of the error log)
  - stderr from the shell script

**Quickest triage workflow:**
1. Open `report.html`
2. Uncheck `Pass` to hide passing cases
3. Search for a variable name to cluster related failures
4. Expand a detail panel to read the embedded error log excerpt

---

## Understanding Pass / Fail Semantics

| Case type | What it tests | Passes when |
|---|---|---|
| **Positive** | Valid combination of startup flags | Server starts, survives kill-9, recovers cleanly (exit 0) |
| **Negative** | One deliberately invalid flag value | Server rejects the bad value at startup (exit ≠ 0) |

A negative case **failing** (exit 0) means the server accepted a value it should have rejected — that is a real bug worth reporting.

A positive case **failing** can be a real bug or an environment issue. See below.

---

## Failure Categories

### FAIL — exit code 1, duration ~0s

**What happened:** The script exited before any server started.

**Where to look:**
```bash
sed -n '/stdout at time/,/stderr at time/p' output/repro/repro_tc00001.sh | head -20
```

**Common causes:**
- `--initialize-insecure` failed — wrong binary path, missing `--user`, permission error on `/tmp`
- `lower_case_table_names` mismatch between init and startup (already fixed in v1.4.2)
- Disk full before init could write the data dictionary

---

### FAIL — exit code 1, duration 15–60s

**What happened:** The server started, ran through the kill-9 / crash-recovery cycle, but the recovery restart failed.

**This is the most interesting category — likely a real bug.**

**Where to look:**
```bash
# 1. Read the repro script stdout (embedded as comments)
sed -n '/stdout at time/,/stderr at time/p' output/repro/repro_tcNNNNN.sh

# 2. Read the crash-recovery error log
tail -50 /tmp/datadir_NNNNN/mysqld_restart.log

# 3. Compare first-start log vs restart log
diff <(tail -30 /tmp/datadir_NNNNN/mysqld_first.log) \
     <(tail -30 /tmp/datadir_NNNNN/mysqld_restart.log)
```

**Common causes:**
- InnoDB crash recovery assertion or corruption
- A startup flag that is valid on first boot but incompatible with crash recovery
- A flag combination that triggers a known bug

---

### FAIL — exit code 1, duration ~120s+ (near STARTUP_TIMEOUT)

**What happened:** The server process started but never responded to `mysqladmin ping` within `STARTUP_TIMEOUT` seconds, then `wait_for_server` returned failure.

**Where to look:**
```bash
# Check if the server is still running after the test completed
ps aux | grep mysqld | grep datadir_NNNNN

# Check what the server was doing at timeout
tail -30 /tmp/datadir_NNNNN/mysqld_first.log

# Check disk space — large innodb_redo_log_capacity values can fill /tmp
df -h /tmp
```

**Common causes:**
- Disk full (InnoDB redo log resize filling `/tmp`)
- Port collision with a parallel test case (check for duplicate port in the error log: `Address already in use`)
- Server stuck in InnoDB recovery loop
- CPU starvation from a parallel `make -j64` build

---

### TIMEOUT — exit code -1

**What happened:** The entire test case (not just startup) exceeded `--timeout` seconds and was killed by the test framework.

**Where to look:**
```bash
# The repro script will have partial stdout
sed -n '/stdout at time/,/stderr at time/p' output/repro/repro_tcNNNNN.sh

# Check if a mysqld process was orphaned
ps aux | grep mysqld | grep -v grep

# Kill any orphaned processes from that test case
pkill -f "mysqld --no-defaults --datadir=/tmp/datadir_NNNNN"
```

**Common causes:**
- Same as "duration ~120s+" above
- A negative test case where the server accepted the bad value and started successfully (expected to fail fast but ran the full cycle instead)

---

### ERROR — exit code -2

**What happened:** A Python-level exception occurred inside the runner before the script ran. The test was never executed.

**Where to look:**
```bash
# The stderr field in the HTML report detail panel has the Python traceback
# Or check the repro script stderr section:
sed -n '/stderr at time/,/^# ---- Re-run/p' output/repro/repro_tcNNNNN.sh | head -20
```

**Common causes:**
- Binary path in the JSON file does not exist (`ls -la $MYSQLD`)
- Port 0 or another value that causes a subprocess exception before `bash` runs

---

## Step-by-Step Failure Diagnosis

### Step 1: Read the repro script header

Every repro script embeds the full stdout and stderr from the failed run as comments at the top. This is always the fastest way to understand what happened without re-running anything:

```bash
cat output/repro/repro_tc00001.sh | head -50
```

Look for:
- Which step printed last (`--- Starting server ---`, `Waiting for mysqld...`, `ERROR: mysqld process ... exited`, `Ping result after first start`, `--- Restarting ---`)
- The last lines of the embedded error log (the script prints `tail -20 <logfile>` on failure)

---

### Step 2: Identify which step failed

The stdout tells you exactly where the script stopped:

| Last stdout line | Step that failed | Log to check |
|---|---|---|
| `--- Starting server (first boot) ---` | Never got past nohup | `mysqld_first.log` |
| `Waiting for mysqld ... on socket ...` | Server started but died | `mysqld_first.log` |
| `Server ready after Xs` but then failure | First start OK, restart failed | `mysqld_restart.log` |
| `--- Restarting server (crash recovery) ---` | Restart never responded | `mysqld_restart.log` |
| `Server ready status after crash recovery: 1` | Recovery failed | `mysqld_restart.log` |

---

### Step 3: Read the error log

```bash
# First startup log
tail -50 /tmp/datadir_NNNNN/mysqld_first.log

# Crash recovery restart log
tail -50 /tmp/datadir_NNNNN/mysqld_restart.log

# Search for ERROR lines specifically
grep "\[ERROR\]" /tmp/datadir_NNNNN/mysqld_first.log
grep "\[ERROR\]" /tmp/datadir_NNNNN/mysqld_restart.log
```

Key error patterns to recognise:

| Error message | Meaning |
|---|---|
| `Different lower_case_table_names settings` | Init value ≠ startup value |
| `Bind on TCP/IP port: Address already in use` | Port collision with parallel job |
| `No space left on device` | Disk full (check `df -h /tmp`) |
| `InnoDB: Cannot resize redo log` | Disk full during redo log setup |
| `Data Dictionary initialization failed` | Corrupt or mismatched datadir |
| `Plugin mysqlx ... bind() failed` | X Plugin port collision (usually harmless) |
| Stack trace with `Aborting` | Server crash — likely a real bug |
| `innodb_page_size` mismatch | Page size in datadir ≠ startup value |

---

### Step 4: Find the variable combination

Each test case has its exact flag values baked into the generated output file. To see what combination TC#N used:

```bash
# Extract the configuration block for TC#N from the .output file
awk '/-- Test case: *N /,/-- Test case: *[0-9]/' \
    inputs/mysqld_startup.json.output | head -30

# Or grep for a specific variable value
grep -B5 "innodb-page-size=4096" inputs/mysqld_startup.json.output | head -10

# Find all test cases that used a specific flag value
grep -n "innodb-flush-method=O_DIRECT_NO_FSYNC" inputs/mysqld_startup.json.output
```

The repro script also has the full flag set in its `# ---- Re-run ----` section:

```bash
grep "\-\-innodb\|--gtid\|--binlog" output/repro/repro_tc00001.sh | head -20
```

---

### Step 5: Reproduce manually

The repro script is self-contained and can be run directly. It skips the
`rm -rf DATADIR` and `--initialize-insecure` steps so it uses the preserved
datadir state from the original failure:

```bash
# Make sure the datadir still exists
ls /tmp/datadir_NNNNN/

# Run the repro
bash output/repro/repro_tc00001.sh 2>&1 | tee /tmp/repro_output.txt

# Or with extra verbosity
bash -x output/repro/repro_tc00001.sh 2>&1 | tee /tmp/repro_output.txt
```

To start fresh (re-initialize):
```bash
# Edit the repro script to remove the "# SKIPPED" comments and re-enable
# the rm -rf and --initialize-insecure lines, then re-run.
```

---

## Common Failure Patterns

### "All positive cases fail, all negative cases pass"

This means every server startup fails. Almost always an environment issue:

1. Wrong binary path → `ls -la $MYSQLD`
2. Empty or wrong socket path → check `SOCKET=` line in `.output` file
3. `lower_case_table_names` mismatch (fixed in v1.4.2, but verify if using older config)
4. Disk full → `df -h /tmp`
5. Port collision (all tests using same port) → check `PORT=` line in `.output`

### "~50% of positive cases fail"

Likely an intermittent environment issue affecting some parallel jobs:
- Port collisions between parallel workers → increase port base or reduce `-j`
- CPU contention from other processes → reduce `-j` or `nice -n 10`
- Intermittent disk pressure → check `iostat` during the run

### "A specific variable always causes failure"

One variable value reliably causes crashes or rejection — likely a real bug:

```bash
# Find all test cases that used a specific value
grep -l "innodb-page-size=4096" output/repro/repro_tc*.sh

# Check if all of them fail at the same step
grep "stdout at time" output/repro/repro_tc*.sh -A10 | grep "ERROR"
```

### "Recovery fails but first start succeeds"

The most interesting pattern — the server survives normal startup but cannot
recover from a hard kill. Likely an InnoDB crash recovery bug:

```bash
# Compare the two error logs side by side
diff <(grep "\[ERROR\]\|\[Warning\]" /tmp/datadir_NNNNN/mysqld_first.log) \
     <(grep "\[ERROR\]\|\[Warning\]" /tmp/datadir_NNNNN/mysqld_restart.log)
```

---

## Useful Commands for Bulk Analysis

```bash
# Count failures by type of error message
grep -h "ERROR.*\[Server\]\|ERROR.*\[InnoDB\]" \
    /tmp/datadir_*/mysqld_first.log 2>/dev/null \
    | sed 's/.*\[Server\]//' | sort | uniq -c | sort -rn | head -20

# List all unique error messages across all failed datadirs
grep -h "\[ERROR\]" /tmp/datadir_*/mysqld_first.log 2>/dev/null \
    | grep -o '\[.*\].*' | sort -u

# Which test cases failed at crash recovery (have a restart log)
ls /tmp/datadir_*/mysqld_restart.log 2>/dev/null | \
    sed 's|/tmp/datadir_\([0-9]*\)/.*|TC port \1|'

# Find all port collision errors
grep -l "Address already in use" /tmp/datadir_*/mysqld_first.log 2>/dev/null

# Find all disk-full errors
grep -rl "No space left on device" /tmp/datadir_*/mysqld_first.log 2>/dev/null

# Show the flag combination for every failing test case
for f in output/repro/repro_tc*.sh; do
    echo "=== $f ==="
    grep "^\-\-innodb-page-size\|^--innodb-flush-method\|^--gtid-mode" "$f" \
        | head -5
done

# Find negative cases that PASSED (server accepted a bad value — potential bug)
# These would NOT have a repro script (they passed, so no repro written)
# Cross-reference with the HTML report's negative PASS rows
grep "NEGATIVE" inputs/mysqld_startup.json.output | grep -v "repro"
```

---

## Negative Test Cases

Negative test cases use a deliberately invalid value for one variable (prefixed
with `-` in the JSON variables block). They appear in the HTML report with a
yellow **negative** badge.

**A negative case PASSES when the server rejects the bad value** (exits non-zero quickly).

**A negative case FAILS (exit 0) when the server silently accepts the bad value** — this is a real bug.

**A negative case TIMES OUT when the server accepts the bad value and starts normally** — this is also a real bug (the server should have rejected it).

To find negative cases that timed out (potential silent-acceptance bugs):

```bash
# Check the HTML report: filter by TIMEOUT and look for [neg] badge
# Or on the command line, check which timeout repro scripts mention NEGATIVE
grep -l "NEGATIVE" output/repro/repro_tc*.sh 2>/dev/null
```

To inspect a negative case that unexpectedly passed:

```bash
# The repro script for a negative FAIL will have a header like:
# Status at time of failure: NEGATIVE-PASS-EXPECTED
grep -l "NEGATIVE-PASS-EXPECTED" output/repro/repro_tc*.sh

# Read what the server said
sed -n '/stdout at time/,/stderr at time/p' \
    output/repro/repro_tc00XXX.sh | head -30
```

---

## Environment Issues vs Real Bugs

Before filing a bug, rule out these common environment issues:

| Symptom | Environment issue | How to rule it out |
|---|---|---|
| Fails in 0s | Wrong binary path | `$MYSQLD --version` |
| Fails in 0s | `lower_case_table_names` mismatch | Check v1.4.2+ is deployed |
| All positive fail | Empty socket path | `head -15 inputs/*.output` — verify `SOCKET=` |
| Port collision errors | Too many parallel jobs | Reduce `-j`, check `ss -tlnp` |
| Disk full errors | Large redo log values + small `/tmp` | `df -h /tmp`, check `innodb_redo_log_capacity` values |
| Fails only under load | CPU contention | Run with `nice -n 10` or fewer jobs |

Once environment issues are ruled out, a failure is likely a real bug if:
- It is **reproducible** with `bash output/repro/repro_tcNNNNN.sh`
- The error log shows an **assertion**, **signal**, or **explicit abort** with a stack trace
- The same failure appears across **multiple test cases** with different variable combinations (indicating the failure is tied to one specific variable value, not the combination)
- A **negative case** fails or times out (server accepted an invalid value)
