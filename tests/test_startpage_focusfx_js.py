"""起始页 `web/js/start/focusfx.js` 的 Node 侧测试。

focusfx.js 用 UMD 尾巴把 `shouldOn` / `within` 挂到 module.exports（浏览器里是
`document` 那一半），这里用 `node -e` 直接 require 测判定真值表；DOM 那一半
（谁算主动、什么时候复位）在 `tools/_start_focusfx.js` 里用假 DOM 冒烟。

判定为什么值得单测：`#q` 带 autofocus，条件写宽了起始页一打开整屏壁纸就糊，
写窄了用户点搜索框都亮不起来——两头都是肉眼可见的坏。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOCUS_JS = ROOT / "web" / "js" / "start" / "focusfx.js"
SMOKE = ROOT / "tools" / "_start_focusfx.js"


def _node() -> str:
    exe = shutil.which("node")
    if not exe:
        raise unittest.SkipTest("node 不在 PATH，跳过 JS 测试")
    return exe


def node_eval(expr: str, data=None):
    code = ("const c = require(process.argv[1]);"
            "const d = JSON.parse(process.env.FF_DATA || '{}');"
            "process.stdout.write(JSON.stringify(" + expr + "));")
    env = os.environ.copy()
    env["FF_DATA"] = json.dumps({} if data is None else data)
    out = subprocess.run([_node(), "-e", code, str(FOCUS_JS)],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=15)
    if out.returncode != 0:
        raise AssertionError(out.stderr.strip() or out.stdout.strip())
    return json.loads(out.stdout)


class ShouldOn(unittest.TestCase):
    """三条件缺一不可：用户主动 + 焦点在表单里 + 窗口在前台。"""

    def test_all_three_true(self) -> None:
        self.assertTrue(node_eval(
            "c.shouldOn(d)",
            {"armed": True, "inForm": True, "hasFocus": True}))

    def test_each_condition_is_required(self) -> None:
        for drop in ("armed", "inForm", "hasFocus"):
            with self.subTest(drop=drop):
                state = {"armed": True, "inForm": True, "hasFocus": True}
                state[drop] = False
                self.assertFalse(node_eval("c.shouldOn(d)", state))

    def test_missing_or_garbage_state(self) -> None:
        """判定函数被传 null / 缺字段时不能抛，一律当「不亮」。"""
        self.assertFalse(node_eval("c.shouldOn(null)"))
        self.assertFalse(node_eval("c.shouldOn({})"))


class Within(unittest.TestCase):
    """`within` 判焦点是不是还在搜索框这一窝里（输入框、引擎按钮、它的菜单）。"""

    def test_uses_contains_when_available(self) -> None:
        out = node_eval(
            "c.within(d.node, {contains: (n) => n === 1})", {"node": 1})
        self.assertTrue(out)

    def test_walks_parent_chain_without_contains(self) -> None:
        """假 DOM 不一定实现 contains，兜底要能沿父链上溯。"""
        script = (
            "const box = {};"
            "const mid = {parentNode: box};"
            "const node = {parentNode: mid};"
            "process.stdout.write(JSON.stringify(c.within(node, box)));")
        env = os.environ.copy()
        out = subprocess.run(
            [_node(), "-e", "const c = require(process.argv[1]);" + script, str(FOCUS_JS)],
            capture_output=True, text=True, encoding="utf-8", env=env, timeout=15)
        self.assertEqual(out.returncode, 0, out.stderr.strip())
        self.assertEqual(out.stdout.strip(), "true")

    def test_null_ends(self) -> None:
        self.assertFalse(node_eval("c.within(null, {})"))
        self.assertFalse(node_eval("c.within({}, null)"))


class DomSmoke(unittest.TestCase):
    """假 DOM 冒烟：`tools/_start_focusfx.js` 自己判对错，这里只要它退出 0。"""

    def test_smoke_passes(self) -> None:
        out = subprocess.run([_node(), str(SMOKE)],
                             capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0,
                         (out.stdout + out.stderr).strip()[-800:])
        self.assertIn("0 failed", out.stdout)


if __name__ == "__main__":
    unittest.main()
