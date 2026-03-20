"""Tests for the parallel execution runner."""

import os
import shutil
import stat
import tempfile
import unittest

from combust.runner import run_all, split_output_file, TestResult
from combust.writer import write_output


# ── Helpers ──────────────────────────────────────────────────────────────────

def _tc(header, body):
    return (header, body)


def _write_output_file(test_cases):
    """Write test_cases to a temp .output file; return the path."""
    fd, path = tempfile.mkstemp(suffix='.output')
    os.close(fd)
    write_output(test_cases, path)
    return path


# ── TestResult unit tests ─────────────────────────────────────────────────────

class TestTestResult(unittest.TestCase):

    def _r(self, exit_code, is_negative=False):
        return TestResult(
            index=1, header="Test case:     1", is_negative=is_negative,
            exit_code=exit_code, stdout="", stderr="", duration_s=0.1,
        )

    def test_positive_pass_on_exit_0(self):
        self.assertTrue(self._r(0).passed)

    def test_positive_fail_on_nonzero(self):
        self.assertFalse(self._r(1).passed)

    def test_negative_pass_on_nonzero(self):
        self.assertTrue(self._r(1, is_negative=True).passed)

    def test_negative_fail_on_exit_0(self):
        self.assertFalse(self._r(0, is_negative=True).passed)

    def test_timeout_never_passes(self):
        self.assertFalse(self._r(-1).passed)
        self.assertFalse(self._r(-1, is_negative=True).passed)

    def test_status_pass(self):    self.assertEqual(self._r(0).status,  "PASS")
    def test_status_fail(self):    self.assertEqual(self._r(1).status,  "FAIL")
    def test_status_timeout(self): self.assertEqual(self._r(-1).status, "TIMEOUT")
    def test_status_error(self):   self.assertEqual(self._r(-2).status, "ERROR")


# ── split_output_file tests ───────────────────────────────────────────────────

class TestSplitOutputFile(unittest.TestCase):

    def test_splits_correct_count(self):
        cases = [_tc(f"Test case:     {i}", f"echo {i}\n") for i in range(1, 6)]
        path  = _write_output_file(cases)
        try:
            blocks = split_output_file(path)
            self.assertEqual(len(blocks), 5)
        finally:
            os.unlink(path)

    def test_header_preserved(self):
        cases = [_tc("Test case:     42", "exit 0\n")]
        path  = _write_output_file(cases)
        try:
            blocks = split_output_file(path)
            self.assertIn("Test case:", blocks[0][0])
            self.assertIn("42", blocks[0][0])
        finally:
            os.unlink(path)

    def test_body_content_preserved(self):
        cases = [_tc("Test case:     1", "echo hello_world\n")]
        path  = _write_output_file(cases)
        try:
            blocks = split_output_file(path)
            self.assertIn("hello_world", blocks[0][1])
        finally:
            os.unlink(path)

    def test_negative_header_preserved(self):
        cases = [_tc("Test case:     7  -NEGATIVE test case for $x = bad",
                     "exit 1\n")]
        path  = _write_output_file(cases)
        try:
            blocks = split_output_file(path)
            self.assertIn("NEGATIVE", blocks[0][0])
        finally:
            os.unlink(path)

    def test_missing_file_raises(self):
        with self.assertRaises(RuntimeError):
            split_output_file("/tmp/does_not_exist_xyz.output")

    def test_empty_file_raises(self):
        fd, path = tempfile.mkstemp(suffix='.output')
        os.close(fd)
        try:
            with self.assertRaises(RuntimeError):
                split_output_file(path)
        finally:
            os.unlink(path)

    def test_roundtrip_with_run(self):
        """split → run → results should have correct count."""
        cases = [_tc(f"Test case:     {i}", "exit 0\n") for i in range(1, 4)]
        path  = _write_output_file(cases)
        repro = tempfile.mkdtemp()
        try:
            blocks  = split_output_file(path)
            results = run_all(blocks, jobs=2, timeout=10, repro_dir=repro)
            self.assertEqual(len(results), 3)
            self.assertTrue(all(r.status == "PASS" for r in results))
        finally:
            os.unlink(path)
            shutil.rmtree(repro, ignore_errors=True)


# ── run_all execution tests ───────────────────────────────────────────────────

class TestRunAll(unittest.TestCase):

    def setUp(self):
        self.repro_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.repro_dir, ignore_errors=True)

    def _run(self, cases, **kw):
        return run_all(cases, repro_dir=self.repro_dir,
                       timeout=kw.pop('timeout', 10), **kw)

    def test_passing_scripts(self):
        results = self._run([_tc("Test case:     1", "exit 0\n"),
                             _tc("Test case:     2", "exit 0\n")], jobs=2)
        self.assertTrue(all(r.status == "PASS" for r in results))

    def test_failing_script_status(self):
        results = self._run([_tc("Test case:     1", "exit 1\n")])
        self.assertEqual(results[0].status, "FAIL")
        self.assertEqual(results[0].exit_code, 1)

    def test_captures_stdout(self):
        results = self._run([_tc("Test case:     1", 'echo "hello world"\n')])
        self.assertIn("hello world", results[0].stdout)

    def test_captures_stderr(self):
        results = self._run([_tc("Test case:     1", 'echo "err msg" >&2\n')])
        self.assertIn("err msg", results[0].stderr)

    def test_order_preserved_under_parallelism(self):
        cases = [_tc(f"Test case:     {i}", f"sleep 0.0{9-i}; exit 0\n")
                 for i in range(1, 6)]
        results = self._run(cases, jobs=5)
        for i, r in enumerate(results, 1):
            self.assertEqual(r.index, i)

    def test_negative_passes_on_nonzero_exit(self):
        cases = [_tc("Test case:     1  -NEGATIVE test case for $x = bad",
                     "exit 1\n")]
        results = self._run(cases)
        self.assertTrue(results[0].is_negative)
        self.assertEqual(results[0].status, "PASS")

    def test_timeout_respected(self):
        results = self._run([_tc("Test case:     1", "sleep 60\n")], timeout=1)
        self.assertEqual(results[0].exit_code, -1)
        self.assertEqual(results[0].status, "TIMEOUT")

    def test_duration_recorded(self):
        results = self._run([_tc("Test case:     1", "sleep 0.05; exit 0\n")])
        self.assertGreater(results[0].duration_s, 0.0)

    def test_progress_callback_invoked(self):
        calls = []
        def cb(r, done, total): calls.append((done, total))
        cases = [_tc(f"Test case:     {i}", "exit 0\n") for i in range(1, 4)]
        self._run(cases, jobs=2, progress_cb=cb)
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(t == 3 for _, t in calls))

    def test_many_parallel_jobs(self):
        cases = [_tc(f"Test case:     {i}", "exit 0\n") for i in range(1, 21)]
        results = self._run(cases, jobs=10)
        self.assertTrue(all(r.status == "PASS" for r in results))

    # ── Datadir + repro behaviour ─────────────────────────────────────────────

    def test_datadir_cleaned_on_pass(self):
        """DATADIR= extracted from body must be deleted on PASS."""
        datadir = tempfile.mkdtemp()
        body = f"DATADIR={datadir}\nMYSQLD=/bin/true\nMYSQLADMIN=/bin/true\nexit 0\n"
        self._run([_tc("Test case:     1", body)])
        self.assertFalse(os.path.exists(datadir),
                         "datadir should be removed after a passing test")

    def test_datadir_preserved_on_fail(self):
        """DATADIR= extracted from body must be kept on FAIL."""
        datadir = tempfile.mkdtemp()
        body = f"DATADIR={datadir}\nMYSQLD=/bin/true\nMYSQLADMIN=/bin/true\nexit 1\n"
        self._run([_tc("Test case:     1", body)])
        self.assertTrue(os.path.exists(datadir),
                        "datadir should be preserved after a failing test")
        shutil.rmtree(datadir, ignore_errors=True)

    def test_repro_script_written_on_fail(self):
        """A repro script must be created in repro_dir for a failing test."""
        datadir = tempfile.mkdtemp()
        body = f"DATADIR={datadir}\nMYSQLD=/bin/true\nMYSQLADMIN=/bin/true\nexit 2\n"
        results = self._run([_tc("Test case:     1", body)])
        self.assertTrue(results[0].repro_path,
                        "repro_path should be non-empty on failure")
        self.assertTrue(os.path.isfile(results[0].repro_path),
                        "repro script file must exist on disk")
        shutil.rmtree(datadir, ignore_errors=True)

    def test_repro_script_is_executable(self):
        """Repro script must be chmod +x."""
        datadir = tempfile.mkdtemp()
        body = f"DATADIR={datadir}\nMYSQLD=/bin/true\nMYSQLADMIN=/bin/true\nexit 1\n"
        results = self._run([_tc("Test case:     1", body)])
        if results[0].repro_path:
            mode = os.stat(results[0].repro_path).st_mode
            self.assertTrue(mode & stat.S_IXUSR, "repro script must be executable")
        shutil.rmtree(datadir, ignore_errors=True)

    def test_repro_script_contains_header_comment(self):
        """Repro script must document the failing test case header."""
        datadir = tempfile.mkdtemp()
        body = f"DATADIR={datadir}\nMYSQLD=/bin/true\nMYSQLADMIN=/bin/true\nexit 1\n"
        results = self._run([_tc("Test case:     1", body)])
        if results[0].repro_path:
            with open(results[0].repro_path) as f:
                content = f.read()
            self.assertIn("Test case:", content)
        shutil.rmtree(datadir, ignore_errors=True)

    def test_no_repro_on_pass(self):
        """No repro script should be written for a passing test."""
        datadir = tempfile.mkdtemp()
        body = f"DATADIR={datadir}\nMYSQLD=/bin/true\nMYSQLADMIN=/bin/true\nexit 0\n"
        results = self._run([_tc("Test case:     1", body)])
        self.assertEqual(results[0].repro_path, "",
                         "repro_path should be empty on PASS")


if __name__ == '__main__':
    unittest.main()
