"""起始页 `web/js/start/searchlook.js` 的 Node 侧测试。

searchlook.js 把「聚焦沉浸」的四个数值参数（模糊 / 放大 / 淡化 / 时长）从
localStorage 读到 html 的 CSS 变量上（浏览器里另管面板接线），纯函数挂
module.exports。这里测两件事：

1. `normalize` 的钳制——参数是用户拖出来的，也可能是手改 localStorage 改出来的；
   999px 的模糊会让每帧的滤镜开销失控。
2. `varsOf` 的换算——百分比要变成 `1.03` 这种能直接写进 CSS 的值，而且关闭开关时
   四个变量必须**全部**回到中性，漏一个就会「关了还在糊」。

面板接线（拖滑杆当场生效、预览、去抖落盘）在 `tools/_start_searchlook.js` 里用
假 DOM 冒烟。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOOK_JS = ROOT / "web" / "js" / "start" / "searchlook.js"
SMOKE = ROOT / "tools" / "_start_searchlook.js"

DEFAULTS = {"--shot-on-blur": "6px", "--shot-on-scale": "1.03",
            "--shot-on-dim": "0.58", "--shot-ms": "340ms"}
NEUTRAL = {"--shot-on-blur": "0px", "--shot-on-scale": "1",
           "--shot-on-dim": "1", "--shot-ms": "0ms"}


def _node() -> str:
    exe = shutil.which("node")
    if not exe:
        raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数测试")
    return exe


def node_eval(expr: str, data=None):
    """在 Node 里求值；`d` 是 Python 传过去的 JSON。"""
    code = ("const c = require(process.argv[1]);"
            "const d = JSON.parse(process.env.SL_DATA || 'null');"
            "process.stdout.write(JSON.stringify(" + expr + "));")
    env = os.environ.copy()
    env["SL_DATA"] = json.dumps(data)
    out = subprocess.run([_node(), "-e", code, str(LOOK_JS)],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=15)
    if out.returncode != 0:
        raise AssertionError(out.stderr.strip() or out.stdout.strip())
    return json.loads(out.stdout)


class Normalize(unittest.TestCase):
    """读进来的东西一律收敛成四个整数 + 一个布尔。"""

    def test_defaults_when_nothing_saved(self) -> None:
        got = node_eval("c.normalize(d)", None)
        self.assertEqual(got, {"on": True, "blur": 6, "scale": 3, "dim": 42, "ms": 340})

    def test_keeps_saved_values(self) -> None:
        got = node_eval("c.normalize(d)",
                        {"on": False, "blur": 12, "scale": 6, "dim": 80, "ms": 500})
        self.assertEqual(got, {"on": False, "blur": 12, "scale": 6, "dim": 80, "ms": 500})

    def test_clamps_out_of_range(self) -> None:
        got = node_eval("c.normalize(d)",
                        {"blur": 999, "scale": -5, "dim": 1000, "ms": 5})
        self.assertEqual(got["blur"], 20)
        self.assertEqual(got["scale"], 0)
        self.assertEqual(got["dim"], 100)
        self.assertEqual(got["ms"], 100)

    def test_garbage_falls_back_per_field(self) -> None:
        """一个字段坏了不能把整份设置打回默认——用户只是想改丢失的那一项。"""
        got = node_eval("c.normalize(d)",
                        {"blur": "abc", "scale": 5, "dim": None, "ms": []})
        self.assertEqual(got["blur"], 6)
        self.assertEqual(got["scale"], 5)
        self.assertEqual(got["dim"], 42)
        self.assertEqual(got["ms"], 340)

    def test_rounds_to_int(self) -> None:
        got = node_eval("c.normalize(d)", {"blur": 7.6, "scale": 2.4})
        self.assertEqual(got["blur"], 8)
        self.assertEqual(got["scale"], 2)

    def test_non_object_payload(self) -> None:
        for payload in ([], "x", 7, None):
            with self.subTest(payload=payload):
                got = node_eval("c.normalize(d)", payload)
                self.assertTrue(got["on"])


class VarsOf(unittest.TestCase):
    """设置 → CSS 变量。四个变量必须一起交代，不能漏。"""

    def test_defaults(self) -> None:
        got = node_eval("c.varsOf(c.normalize(null))")
        self.assertEqual(got, DEFAULTS)

    def test_off_is_all_neutral(self) -> None:
        got = node_eval("c.varsOf(c.normalize(d))", {"on": False})
        self.assertEqual(got, NEUTRAL)

    def test_no_float_dust(self) -> None:
        """`1 + 3/100` 在 JS 里是 1.0300000000000002，直接写进 CSS 会带上长尾巴。"""
        got = node_eval("c.varsOf(c.normalize(d))", {"scale": 7, "dim": 42})
        self.assertEqual(got["--shot-on-scale"], "1.07")
        self.assertEqual(got["--shot-on-dim"], "0.58")

    def test_extremes(self) -> None:
        got = node_eval("c.varsOf(c.normalize(d))",
                        {"blur": 20, "scale": 8, "dim": 100, "ms": 800})
        self.assertEqual(got, {"--shot-on-blur": "20px", "--shot-on-scale": "1.08",
                               "--shot-on-dim": "0", "--shot-ms": "800ms"})
        got = node_eval("c.varsOf(c.normalize(d))",
                        {"blur": 0, "scale": 0, "dim": 0, "ms": 100})
        self.assertEqual(got, {"--shot-on-blur": "0px", "--shot-on-scale": "1",
                               "--shot-on-dim": "1", "--shot-ms": "100ms"})


class DomSmoke(unittest.TestCase):
    """假 DOM 冒烟：`tools/_start_searchlook.js` 自己判对错，这里只要它退出 0。"""

    def test_smoke_passes(self) -> None:
        out = subprocess.run([_node(), str(SMOKE)],
                             capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0,
                         (out.stdout + out.stderr).strip()[-800:])
        self.assertIn("0 failed", out.stdout)


if __name__ == "__main__":
    unittest.main()
