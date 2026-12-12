"""起始页 `web/js/start/appcard.js` 的 Node 侧测试。

盯的是一件事：**深色单色 logo 要不要铺浅底**。GitHub 的 favicon 是不透明均值
(23,21,21) 的黑猫，压在 `rgba(22,22,24,.32)` 的图标块上差不到 2/255，看着
就像「图标被设了透明、整块淡掉了」。判据 `isDarkInk` 必须只认「又暗又无彩」，
彩色图标（红底白字那种）不能被误伤——铺上白底反而比现在更难看。

阈值对应的真实取样在 `tests` 里直接写死，将来换算法也能一眼看出是为了救谁：
GitHub (23,21,21)、深灰 (60,60,60) 命中；浅灰 (214,214,214)、红 (216,102,102)、
蓝 (39,80,192) 不命中。

`darkInk` 的取样要 canvas：Node 里没有 document，必须安静返回 null（当彩色处理），
不许抛——一盘图标只要有一个抛出去就整块不画。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPCARD_JS = ROOT / "web" / "js" / "start" / "appcard.js"


def _node() -> str:
    exe = shutil.which("node")
    if not exe:
        raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数测试")
    return exe


def node_eval(expr: str, data=None):
    code = ("const c = require(process.argv[1]);"
            "const d = JSON.parse(process.env.AC_DATA || '{}');"
            "process.stdout.write(JSON.stringify(" + expr + "));")
    env = os.environ.copy()
    env["AC_DATA"] = json.dumps({} if data is None else data)
    out = subprocess.run([_node(), "-e", code, str(APPCARD_JS)],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=15)
    if out.returncode != 0:
        raise AssertionError(f"node 执行失败：{out.stderr}")
    return json.loads(out.stdout or "null")


class TestSurface(unittest.TestCase):
    def test_new_pure_functions_exported(self):
        names = node_eval("['isDarkInk','darkInk'].map(k => typeof c[k])")
        self.assertEqual(names, ["function", "function"])

    def test_old_pure_functions_still_there(self):
        # 拆函数时别把老口径碰掉：initial 与 inkOn 是文字图标模式在用的
        names = node_eval("['initial','inkOn','iconBox','card'].map(k => typeof c[k])")
        self.assertEqual(names, ["function", "function", "function", "function"])

    def test_initial(self):
        self.assertEqual(node_eval("c.initial('github')"), "G")
        self.assertEqual(node_eval("c.initial('  数字花园 ')"), "数")
        self.assertEqual(node_eval("c.initial('')"), "?")


class TestIsDarkInk(unittest.TestCase):
    """按真实缓存图标取样写的用例，不是凑出来的三个数。"""

    def check(self, rgb):
        return node_eval("c.isDarkInk(d.r, d.g, d.b)", {"r": rgb[0], "g": rgb[1], "b": rgb[2]})

    def test_github_black_cat(self):
        # data/cache/icons/84b7e44a….ico：不透明像素均值 (23,21,21)
        self.assertTrue(self.check((23, 21, 21)))

    def test_dark_grey_logo(self):
        # 另一个缓存图标 (60,60,60)：深灰单色，同样在深底上隐形
        self.assertTrue(self.check((60, 60, 60)))

    def test_pure_black(self):
        self.assertTrue(self.check((0, 0, 0)))

    def test_red_logo_is_not_dark_ink(self):
        # (216,102,102) 红底图标：亮度 .496、chroma 114，铺白底反而难看
        self.assertFalse(self.check((216, 102, 102)))

    def test_blue_logo_is_not_dark_ink(self):
        self.assertFalse(self.check((39, 80, 192)))

    def test_light_grey_is_not_dark_ink(self):
        # (214,214,214)：无彩但够亮，深底上本来就清楚
        self.assertFalse(self.check((214, 214, 214)))

    def test_white_is_not_dark_ink(self):
        self.assertFalse(self.check((255, 255, 255)))

    def test_middle_grey_is_not_dark_ink(self):
        # 亮度 .5 左右的无彩灰：能看见，不该被铺白底
        self.assertFalse(self.check((128, 128, 128)))

    def test_threshold_is_strict(self):
        # 刚过亮度线（(77,77,77) 的 lum 约 .302）不算深色，边界要稳
        self.assertFalse(self.check((77, 77, 77)))
        self.assertTrue(self.check((76, 76, 76)))

    def test_saturated_dark_does_not_count(self):
        # 暗紫 (40,10,60)：亮度够低但彩度 50，是品牌色不是黑 logo
        self.assertFalse(self.check((40, 10, 60)))


class TestDarkInkSampling(unittest.TestCase):
    def test_no_document_returns_null(self):
        # Node 里没有 document：必须安静返回 null，绝不能抛
        self.assertIsNone(node_eval("c.darkInk({})"))

    def test_garbage_input_returns_null(self):
        self.assertIsNone(node_eval("c.darkInk(null)"))
        self.assertIsNone(node_eval("c.darkInk(undefined)"))


if __name__ == "__main__":
    unittest.main()
