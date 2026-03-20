"""Tests for the HTML report generator."""

import os
import tempfile
import unittest

from combust.runner   import TestResult
from combust.reporter import write_report


def _r(index, exit_code, is_negative=False, duration=0.5,
       stdout="", stderr="", datadir="", repro_path=""):
    return TestResult(
        index=index,
        header=(
            f"Test case:{index:6d}"
            + ("  -NEGATIVE test case for $x = bad" if is_negative else "")
        ),
        is_negative=is_negative,
        exit_code=exit_code,
        stdout=stdout, stderr=stderr,
        duration_s=duration,
        datadir=datadir,
        repro_path=repro_path,
    )


class TestWriteReport(unittest.TestCase):

    def _write(self, results, **kwargs):
        fd, path = tempfile.mkstemp(suffix='.html')
        os.close(fd)
        try:
            write_report(results, path, **kwargs)
            with open(path, encoding='utf-8') as f:
                return f.read()
        finally:
            os.unlink(path)

    def test_produces_html_file(self):
        fd, path = tempfile.mkstemp(suffix='.html')
        os.close(fd)
        try:
            write_report([_r(1, 0)], path)
            self.assertTrue(os.path.exists(path))
            self.assertGreater(os.path.getsize(path), 0)
        finally:
            os.unlink(path)

    def test_contains_doctype(self):
        self.assertIn('<!DOCTYPE html>', self._write([_r(1, 0)]))

    def test_pass_count_shown(self):
        html = self._write([_r(i, 0) for i in range(1, 4)])
        self.assertIn('>3<', html)

    def test_fail_produces_overall_fail_banner(self):
        self.assertIn('overall-fail', self._write([_r(1, 1)]))

    def test_all_pass_produces_overall_pass_banner(self):
        self.assertIn('overall-pass', self._write([_r(1, 0)]))

    def test_stdout_html_escaped(self):
        html = self._write([_r(1, 0, stdout='<script>alert(1)</script>')])
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('&lt;script&gt;', html)

    def test_stderr_present(self):
        html = self._write([_r(1, 1, stderr='some error text')])
        self.assertIn('some error text', html)

    def test_negative_badge_shown(self):
        self.assertIn('negative', self._write([_r(1, 1, is_negative=True)]))

    def test_input_file_in_header(self):
        html = self._write([_r(1, 0)], input_file='inputs/mysqld_startup.json')
        self.assertIn('mysqld_startup.json', html)

    def test_chart_data_embedded(self):
        html = self._write([_r(1, 0, duration=1.23)])
        self.assertIn('CHART_DATA', html)
        self.assertIn('1.23', html)

    def test_all_statuses_represented(self):
        results = [_r(1, 0), _r(2, 1), _r(3, -1), _r(4, -2)]
        html = self._write(results)
        for s in ('PASS', 'FAIL', 'TIMEOUT', 'ERROR'):
            self.assertIn(s, html)

    def test_interactions_shown(self):
        self.assertIn('3-way', self._write([_r(1, 0)], interactions=3))

    def test_jobs_shown(self):
        self.assertIn('>8<', self._write([_r(1, 0)], jobs=8))

    def test_repro_card_shown_when_repro_dir_given(self):
        html = self._write([_r(1, 1, repro_path='/tmp/repro/repro_tc00001.sh')],
                           repro_dir='/tmp/repro')
        self.assertIn('Repro scripts', html)

    def test_repro_card_absent_without_repro_dir(self):
        html = self._write([_r(1, 1)])
        self.assertNotIn('Repro scripts', html)

    def test_repro_path_shown_in_detail(self):
        html = self._write(
            [_r(1, 1, repro_path='/tmp/repro/repro_tc00001.sh',
                datadir='/tmp/datadir_1')],
            repro_dir='/tmp/repro'
        )
        self.assertIn('repro_tc00001.sh', html)

    def test_preserved_datadir_shown_in_detail(self):
        html = self._write(
            [_r(1, 1, datadir='/tmp/datadir_1',
                repro_path='/tmp/repro/repro_tc00001.sh')],
            repro_dir='/tmp/repro'
        )
        self.assertIn('/tmp/datadir_1', html)

    def test_no_repro_section_on_pass(self):
        """Passing test case detail panel should not contain repro-info div."""
        html = self._write([_r(1, 0, datadir='', repro_path='')])
        # 'repro-info' legitimately appears in the <style> block as a CSS class name.
        # It must NOT appear inside the <tbody> (i.e. as actual DOM content for a row).
        tbody_start = html.find('<tbody>')
        tbody_end   = html.find('</tbody>')
        tbody_html  = html[tbody_start:tbody_end] if tbody_start != -1 else ''
        self.assertNotIn('repro-info', tbody_html)


if __name__ == '__main__':
    unittest.main()
