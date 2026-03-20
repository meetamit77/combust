"""Tests for the input-file parser."""

import json
import os
import tempfile
import unittest

from combust.parser import parse_file


def _write_tmp(json_block, test_code):
    content = json.dumps(json_block) + "\n---\n" + test_code
    fh = tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False)
    fh.write(content)
    fh.close()
    return fh.name


class TestParseFile(unittest.TestCase):

    def test_basic_parse(self):
        path = _write_tmp(
            {"variables": {"$a": ["x", "y"], "$b": ["1", "2"]}},
            "do $a and $b\n")
        try:
            result = parse_file(path)
            self.assertEqual(set(result.variables.keys()), {"$a", "$b"})
            self.assertEqual(result.variables["$a"], ["x", "y"])
            self.assertEqual(result.posval["$a"], 2)
            self.assertIn("do $a and $b", result.test_code)
        finally:
            os.unlink(path)

    def test_negative_values_separated(self):
        path = _write_tmp(
            {"variables": {"$p": ["good1", "good2", "-bad1", "-bad2"]}},
            "run $p\n")
        try:
            result = parse_file(path)
            self.assertEqual(result.posval["$p"], 2)
            self.assertEqual(result.variables["$p"],
                             ["good1", "good2", "bad1", "bad2"])
        finally:
            os.unlink(path)

    def test_single_value_variable(self):
        path = _write_tmp(
            {"variables": {"$x": ["only"], "$y": ["a", "b"]}},
            "cmd $x $y\n")
        try:
            result = parse_file(path)
            self.assertEqual(result.posval["$x"], 1)
            self.assertEqual(len(result.variables["$x"]), 1)
        finally:
            os.unlink(path)

    def test_test_code_preserved_exactly(self):
        code = "line1\n  indented\n# comment\n$var\n"
        path = _write_tmp({"variables": {"$var": ["a", "b"]}}, code)
        try:
            result = parse_file(path)
            self.assertEqual(result.test_code, code)
        finally:
            os.unlink(path)

    def test_missing_separator_exits(self):
        fh = tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False)
        fh.write('{"variables": {"$a": ["x","y"]}}\nno separator here\n')
        fh.close()
        try:
            with self.assertRaises(SystemExit):
                parse_file(fh.name)
        finally:
            os.unlink(fh.name)

    def test_bad_json_exits(self):
        fh = tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False)
        fh.write('{ bad json }\n---\ncode\n')
        fh.close()
        try:
            with self.assertRaises(SystemExit):
                parse_file(fh.name)
        finally:
            os.unlink(fh.name)

    def test_alphanumeric_var_name_exits(self):
        path = _write_tmp({"variables": {"badname": ["a", "b"]}}, "cmd\n")
        try:
            with self.assertRaises(SystemExit):
                parse_file(path)
        finally:
            os.unlink(path)

    def test_sample_input_file(self):
        here   = os.path.dirname(__file__)
        sample = os.path.join(here, '..', 'inputs', 'sample.json')
        result = parse_file(sample)
        self.assertTrue(result.variables)
        self.assertTrue(result.test_code.strip())

    def test_mysqld_startup_input_file(self):
        here    = os.path.dirname(__file__)
        startup = os.path.join(here, '..', 'inputs', 'mysqld_startup.json')
        result  = parse_file(startup)
        self.assertGreaterEqual(len(result.variables), 90)
        self.assertTrue(result.test_code.strip())


if __name__ == '__main__':
    unittest.main()
