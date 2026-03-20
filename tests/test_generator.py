"""Tests for the test-case generator."""

import json
import os
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch

from combust.parser    import parse_file
from combust.generator import build_test_cases


def _write_tmp(json_block, test_code):
    content = json.dumps(json_block) + "\n---\n" + test_code
    fh = tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False)
    fh.write(content)
    fh.close()
    return fh.name


class TestBuildTestCases(unittest.TestCase):

    def test_returns_list_of_tuples(self):
        path = _write_tmp(
            {"variables": {"$a": ["x", "y"], "$b": ["1", "2"]}},
            "cmd $a $b\n")
        try:
            cases = build_test_cases(parse_file(path))
            self.assertIsInstance(cases, list)
            for c in cases:
                self.assertIsInstance(c, tuple)
                self.assertEqual(len(c), 2)
        finally:
            os.unlink(path)

    def test_variable_substituted_in_body(self):
        path = _write_tmp(
            {"variables": {"$mode": ["ON", "OFF"]}},
            "echo $mode\n")
        try:
            cases  = build_test_cases(parse_file(path))
            bodies = [body for _, body in cases]
            self.assertTrue(any("ON"    in b for b in bodies))
            self.assertTrue(any("OFF"   in b for b in bodies))
            self.assertFalse(any("$mode" in b for b in bodies))
        finally:
            os.unlink(path)

    def test_counter_substituted(self):
        path = _write_tmp(
            {"variables": {"$x": ["a", "b"]}},
            "step $++ mode=$x\n")
        try:
            cases = build_test_cases(parse_file(path))
            self.assertIn("step 1", cases[0][1])  # counter still substituted
        finally:
            os.unlink(path)

    def test_negative_cases_generated(self):
        path = _write_tmp(
            {"variables": {"$v": ["good", "-bad"], "$w": ["1", "2"]}},
            "run $v $w\n")
        try:
            cases   = build_test_cases(parse_file(path))
            headers = [h for h, _ in cases]
            self.assertTrue(any("NEGATIVE" in h for h in headers))
        finally:
            os.unlink(path)

    def test_negative_value_absent_from_positive_cases(self):
        path = _write_tmp(
            {"variables": {"$x": ["a", "b"], "$y": ["1", "2", "-99"]}},
            "cmd $x $y\n")
        try:
            cases      = build_test_cases(parse_file(path))
            pos_bodies = [b for h, b in cases if "NEGATIVE" not in h]
            self.assertFalse(any("99" in b for b in pos_bodies))
        finally:
            os.unlink(path)

    def test_single_value_var_always_substituted(self):
        path = _write_tmp(
            {"variables": {"$fixed": ["CONSTANT"], "$v": ["a", "b"]}},
            "run $fixed $v\n")
        try:
            cases = build_test_cases(parse_file(path))
            for _, body in cases:
                self.assertIn("CONSTANT", body)
                self.assertNotIn("$fixed", body)
        finally:
            os.unlink(path)

    def test_unused_variable_prints_warning(self):
        path = _write_tmp(
            {"variables": {"$used": ["a", "b"], "$unused": ["x", "y"]}},
            "cmd $used\n")
        try:
            with patch('sys.stdout', new_callable=StringIO) as mock_out:
                build_test_cases(parse_file(path))
                output = mock_out.getvalue()
            self.assertIn("WARNING", output)
            self.assertIn("$unused", output)
        finally:
            os.unlink(path)

    def test_header_contains_test_case_number(self):
        path = _write_tmp(
            {"variables": {"$a": ["x", "y"], "$b": ["1", "2"]}},
            "cmd $a $b\n")
        try:
            cases = build_test_cases(parse_file(path))
            for hdr, _ in cases:
                self.assertIn("Test case:", hdr)
        finally:
            os.unlink(path)

    def test_reproducible_output(self):
        path = _write_tmp(
            {"variables": {"$a": ["1", "2", "3"], "$b": ["x", "y"]}},
            "run $a $b\n")
        try:
            parsed = parse_file(path)
            self.assertEqual(build_test_cases(parsed), build_test_cases(parsed))
        finally:
            os.unlink(path)

    def test_counter_offset_tokens(self):
        path = _write_tmp(
            {"variables": {"$x": ["a", "b"]}},
            "prev=$--1 cur=$++ next=$++1 mode=$x\n")
        try:
            cases = build_test_cases(parse_file(path))
            hdr, body = cases[0]   # test case 1
            self.assertIn("prev=0", body)
            self.assertIn("cur=1",  body)
            self.assertIn("next=2", body)
        finally:
            os.unlink(path)

    def test_longer_varname_not_clobbered_by_prefix(self):
        """$port_extra must not be partially replaced by $port."""
        path = _write_tmp(
            {"variables": {
                "$port":       ["3306", "3307"],
                "$port_extra": ["yes", "no"],
            }},
            "A=$port B=$port_extra\n")
        try:
            cases = build_test_cases(parse_file(path))
            for _, body in cases:
                self.assertNotIn("$port", body)
                # $port_extra should be fully replaced, not left partially as "3306_extra"
                self.assertNotRegex(body, r'\d{4}_extra')
        finally:
            os.unlink(path)


if __name__ == '__main__':
    unittest.main()
