"""map_check 体量规则自测：同行多语句判据与按角色分档的文件红线。

规则是 tools/map_check.py 里的 _packed_lines / _file_limits，这里只验判据本身：
一行两语句要报，单行复合语句（for i in x: pass / def f(): return 1）不能误报。
"""

import ast
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "map_check", ROOT / "tools" / "map_check.py")
map_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(map_check)


class TestPackedLines(unittest.TestCase):
    def test_two_statements_on_one_line(self):
        self.assertEqual(map_check._packed_lines(ast.parse("a = 1; b = 2\n")), {1: 2})

    def test_single_line_compound_not_flagged(self):
        for src in ("for i in []: pass\n", "def f(): return 1\n", "if True: pass\n"):
            self.assertEqual(map_check._packed_lines(ast.parse(src)), {}, src)

    def test_compound_with_two_body_statements(self):
        self.assertEqual(
            map_check._packed_lines(ast.parse("if True: a = 1; b = 2\n")), {1: 2})

    def test_semicolon_inside_string_is_ignored(self):
        self.assertEqual(map_check._packed_lines(ast.parse("s = 'a; b'\n")), {})


class TestFileTiers(unittest.TestCase):
    def test_tier_fail_limits(self):
        self.assertEqual(map_check._file_limits("tests/test_x.py", "tests"), (200, 600))
        self.assertEqual(map_check._file_limits("app/core/ai_tools.py", "core"), (200, 500))
        self.assertEqual(map_check._file_limits("app/services/x.py", "services"), (200, 400))

    def test_warn_stays_200_in_every_tier(self):
        for rel, layer in (("app/core/ai_tools.py", "core"),
                           ("app/services/x.py", "services"),
                           ("tests/test_x.py", "tests")):
            self.assertEqual(map_check._file_limits(rel, layer)[0], 200)


if __name__ == "__main__":
    unittest.main()
