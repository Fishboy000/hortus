"""起始页 `web/js/start/keynav.js` 的 Node 侧测试。

keynav.js 用 UMD 尾巴把纯函数挂到 module.exports（浏览器里仍挂
`window.DGStart.keynav`），这里用 `node -e` 直接 require 来测三件事：
网格列数怎么数、方向键落到哪一格、什么算「正在输入」。不需要 DOM / jsdom。

DOM 那一半（高亮、roving focus、Delete 二次确认）在
`tools/_start_keynav.js` 里用假 DOM 冒烟。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEYNAV_JS = ROOT / "web" / "js" / "start" / "keynav.js"


def _node() -> str:
    exe = shutil.which("node")
    if not exe:
        raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数测试")
    return exe


def node_eval(expr: str, data=None):
    """在 Node 里求值，`d` 是 Python 传过去的 JSON 数据。"""
    code = ("const c = require(process.argv[1]);"
            "const d = JSON.parse(process.env.KN_DATA || '{}');"
            "process.stdout.write(JSON.stringify(" + expr + "));")
    env = os.environ.copy()
    env["KN_DATA"] = json.dumps({} if data is None else data)
    out = subprocess.run([_node(), "-e", code, str(KEYNAV_JS)],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=15)
    if out.returncode != 0:
        raise AssertionError(f"node 执行失败：{out.stderr}")
    return json.loads(out.stdout or "null")


class TestModuleSurface(unittest.TestCase):
    def test_exports_bind_for_browser(self):
        self.assertEqual(node_eval("typeof c.bind"), "function")

    def test_exports_pure_functions(self):
        names = node_eval("['colsOf','moveIndex','isTyping'].map(k => typeof c[k])")
        self.assertEqual(names, ["function", "function", "function"])


class TestColsOf(unittest.TestCase):
    def cases(self, tops, tol=None):
        return node_eval("c.colsOf(d.tops, d.tol)", {"tops": tops, "tol": tol})

    def test_empty_list_is_one_column(self):
        # 空盘也要返回 1：调用方拿它当除数，不能是 0
        self.assertEqual(self.cases([]), 1)

    def test_single_row(self):
        self.assertEqual(self.cases([0, 0, 0]), 3)

    def test_stops_at_second_row(self):
        self.assertEqual(self.cases([0, 0, 0, 100, 100]), 3)

    def test_single_column(self):
        self.assertEqual(self.cases([0, 96, 192]), 1)

    def test_subpixel_drift_counts_as_same_row(self):
        # 同一行里 top 差零点几像素是常态，不能因此少算一列
        self.assertEqual(self.cases([0, 0.4, 0.2, 96]), 3)

    def test_custom_tolerance(self):
        self.assertEqual(self.cases([0, 12], 20), 2)
        self.assertEqual(self.cases([0, 12]), 1)


class TestMoveIndex(unittest.TestCase):
    """网格 3 列 5 格：0 1 2 / 3 4"""

    def go(self, index, key, cols=3, total=5):
        return node_eval("c.moveIndex(d.index, d.key, d.cols, d.total)",
                         {"index": index, "key": key, "cols": cols, "total": total})

    def test_right_moves_one(self):
        self.assertEqual(self.go(0, "ArrowRight"), 1)

    def test_right_crosses_into_next_row(self):
        self.assertEqual(self.go(2, "ArrowRight"), 3)

    def test_right_stops_at_last(self):
        self.assertEqual(self.go(4, "ArrowRight"), 4)

    def test_left_stops_at_first(self):
        self.assertEqual(self.go(0, "ArrowLeft"), 0)

    def test_down_steps_a_whole_row(self):
        self.assertEqual(self.go(0, "ArrowDown"), 3)

    def test_down_clamps_to_last(self):
        self.assertEqual(self.go(3, "ArrowDown"), 4)
        self.assertEqual(self.go(4, "ArrowDown"), 4)

    def test_up_steps_a_whole_row(self):
        self.assertEqual(self.go(4, "ArrowUp"), 1)

    def test_up_clamps_to_first(self):
        self.assertEqual(self.go(0, "ArrowUp"), 0)

    def test_no_cursor_lands_on_first(self):
        # 还没高亮时任何方向键都先落到第一格，不是「第一格再走一步」
        for key in ("ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"):
            self.assertEqual(self.go(-1, key), 0, key)

    def test_single_column_ignores_left_right(self):
        # 收藏列表就一列，←→ 不接管，别把事件吃掉
        self.assertEqual(self.go(1, "ArrowRight", cols=1), -1)
        self.assertEqual(self.go(1, "ArrowLeft", cols=1), -1)

    def test_single_column_still_moves_up_down(self):
        self.assertEqual(self.go(1, "ArrowDown", cols=1), 2)
        self.assertEqual(self.go(2, "ArrowUp", cols=1), 1)

    def test_other_keys_are_not_ours(self):
        self.assertEqual(self.go(1, "Home"), -1)
        self.assertEqual(self.go(1, "Enter"), -1)
        self.assertEqual(self.go(1, " "), -1)

    def test_empty_list(self):
        self.assertEqual(self.go(0, "ArrowDown", total=0), -1)


class TestIsTyping(unittest.TestCase):
    def check(self, el):
        return node_eval("c.isTyping(d.el)", {"el": el})

    def test_input(self):
        self.assertTrue(self.check({"tagName": "INPUT"}))

    def test_lowercase_tag_name(self):
        # 有些环境给的是小写，别因此漏判
        self.assertTrue(self.check({"tagName": "input"}))

    def test_textarea_and_select(self):
        self.assertTrue(self.check({"tagName": "TEXTAREA"}))
        self.assertTrue(self.check({"tagName": "SELECT"}))

    def test_content_editable(self):
        self.assertTrue(self.check({"tagName": "DIV", "isContentEditable": True}))

    def test_card_is_not_typing(self):
        self.assertFalse(self.check({"tagName": "A"}))
        self.assertFalse(self.check({"tagName": "DIV"}))

    def test_missing_target(self):
        self.assertFalse(self.check(None))


if __name__ == "__main__":
    unittest.main()
