"""起始页 `web/js/start/config.js` 纯函数的 Node 侧测试。

config.js 用 UMD 尾巴把纯函数挂到 module.exports，浏览器里仍挂
`window.DGStart.config`；这里用 `node -e` 直接 require 来测形状校验、
导出载荷、导入 patch、文件名与提示文案，不需要 DOM / jsdom。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_JS = ROOT / "web" / "js" / "start" / "config.js"


def _node() -> str:
    exe = shutil.which("node")
    if not exe:
        raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数测试")
    return exe


def node_eval(expr: str, data=None):
    """在 Node 里求值，`d` 是 Python 传过去的 JSON 数据。"""
    code = ("const c = require(process.argv[1]);"
            "const d = JSON.parse(process.env.CFG_DATA || '{}');"
            "process.stdout.write(JSON.stringify(" + expr + "));")
    env = os.environ.copy()
    env["CFG_DATA"] = json.dumps({} if data is None else data)
    out = subprocess.run([_node(), "-e", code, str(CONFIG_JS)],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=15)
    if out.returncode != 0:
        raise AssertionError(f"node 执行失败：{out.stderr}")
    return json.loads(out.stdout)


class TestModule(unittest.TestCase):
    def test_能在Node里require且不碰DOM(self) -> None:
        keys = node_eval("Object.keys(c).sort()")
        for name in ("shape", "exportPayload", "importPatch", "fileName",
                     "summary", "VERSION", "HINT_KEY"):
            self.assertIn(name, keys)

    def test_node_check语法通过(self) -> None:
        out = subprocess.run([_node(), "--check", str(CONFIG_JS)],
                             capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(out.returncode, 0, out.stderr)


class TestShape(unittest.TestCase):
    def test_合法配置与脏形状(self) -> None:
        cases = [
            {"apps": [], "bookmarks": []},
            {"version": 1, "wallpaper": {"file": "wp.mp4", "kind": "video"},
             "apps": [{"name": "A", "url": "https://a.example.com"}],
             "bookmarks": []},
            None, [], "text", 42,
            {"apps": "bad", "bookmarks": []},
            {"apps": [], "bookmarks": {}},
            {"apps": [], "bookmarks": [], "wallpaper": "wp.mp4"},
            {"apps": [], "bookmarks": [], "wallpaper": []},
            {"wallpaper": {}},
        ]
        got = node_eval("d.map(function (x) { return c.shape(x); })", cases)
        self.assertEqual(got[0], "")
        self.assertEqual(got[1], "")
        self.assertEqual(got[2], "配置文件不是对象")
        self.assertEqual(got[3], "配置文件不是对象")
        self.assertEqual(got[4], "配置文件不是对象")
        self.assertEqual(got[5], "配置文件不是对象")
        self.assertEqual(got[6], "图标列表必须是数组")
        self.assertEqual(got[7], "收藏列表必须是数组")
        self.assertEqual(got[8], "壁纸配置必须是对象")
        self.assertEqual(got[9], "壁纸配置必须是对象")
        self.assertEqual(got[10], "配置里没有图标或收藏列表")


class TestPayload(unittest.TestCase):
    def test_导出只含文件名与外观参数不含原件(self) -> None:
        data = {
            "version": 1,
            "wallpaper": {"file": "wp_123.mp4", "kind": "video",
                          "dim": 0.4, "blur": 2, "ink": "dark"},
            "apps": [{"id": "a1", "name": "站点", "url": "https://a.example.com",
                      "icon": ""}],
            "bookmarks": [{"id": "b1", "name": "收藏",
                           "url": "https://b.example.com"}],
            "unknown_future_key": {"keep": "me"},
        }
        got = node_eval("c.exportPayload(d)", data)
        self.assertEqual(set(got), {"version", "wallpaper", "backgrounds",
                                    "rotation", "apps", "bookmarks"})
        self.assertEqual(got["wallpaper"], {"file": "wp_123.mp4", "kind": "video",
                                            "dim": 0.4, "blur": 2, "ink": "dark"})
        self.assertEqual(got["backgrounds"], [])
        self.assertEqual(got["rotation"], {"enabled": False, "mode": "sequence",
                                           "cursor": -1})
        self.assertEqual(got["apps"], data["apps"])
        self.assertEqual(got["bookmarks"], data["bookmarks"])
        self.assertEqual(got["bookmarks"], data["bookmarks"])
        self.assertNotIn("unknown_future_key", got)

    def test_导入patch只带三块不夹带importing(self) -> None:
        raw = {"version": 1, "wallpaper": {"file": "wp.png"},
               "apps": [], "bookmarks": [], "extra": 1}
        got = node_eval("c.importPatch(d)", raw)
        self.assertEqual(set(got), {"wallpaper", "apps", "bookmarks"})
        self.assertNotIn("importing", got)

    def test_缺wallpaper块的patch不带wallpaper(self) -> None:
        got = node_eval("c.importPatch(d)", {"apps": [], "bookmarks": []})
        self.assertEqual(set(got), {"apps", "bookmarks"})

    def test_文件名按本地日期(self) -> None:
        got = node_eval("c.fileName(new Date(2026, 10, 5))")
        self.assertEqual(got, "startpage-config-20261105.json")

    def test_汇总文案带条数(self) -> None:
        got = node_eval("c.summary(d)", {"imported": {"apps": 3, "bookmarks": 4,
                                                       "backgrounds": 2}})
        self.assertIn("3", got)
        self.assertIn("4", got)
        self.assertIn("2 个背景", got)
        self.assertEqual(node_eval("c.summary({})"),
                         "已导入 0 个图标 / 0 条收藏 / 0 个背景")


if __name__ == "__main__":
    unittest.main()
