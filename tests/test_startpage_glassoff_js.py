"""起始页 `web/js/start/glassoff.js` 的冒烟测试。

这个模块没有可 require 的纯函数——它整个就是「听运动、挂类、按时摘类」，所以
测试全在 `tools/_start_glassoff.js` 里用假 DOM + 假时钟跑，这里只负责把它挂进
`pytest`，顺手钉住两件回归：

1. 脚本还在 `start.html` 的加载清单里（它是独立的页面级模块，漏引不会报错，
   只会让 `.shot-busy` / `.rise-busy` / `.scrolling` 三条规则永远匹配不上，
   表现为「优化悄悄失效」）；
2. CSS 里那三条选择器跟模块挂的类名对得上（改类名只改一边同样静默失效）。
"""

from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SMOKE = ROOT / "tools" / "_start_glassoff.js"
START_HTML = ROOT / "web" / "start.html"
START_CSS = ROOT / "web" / "css" / "start-apps.css"


def _node() -> str:
    exe = shutil.which("node")
    if not exe:
        raise unittest.SkipTest("node 不在 PATH，跳过 JS 测试")
    return exe


class DomSmoke(unittest.TestCase):
    """`tools/_start_glassoff.js` 自己判对错，这里只要它退出 0。"""

    def test_smoke_passes(self) -> None:
        out = subprocess.run([_node(), str(SMOKE)],
                             capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0,
                         (out.stdout + out.stderr).strip()[-800:])
        self.assertIn("0 failed", out.stdout)


class Wiring(unittest.TestCase):
    def test_script_loaded(self) -> None:
        html = START_HTML.read_text(encoding="utf-8")
        self.assertIn('src="js/start/glassoff.js"', html)

    def test_css_matches_class_names(self) -> None:
        css = START_CSS.read_text(encoding="utf-8")
        for cls in ("shot-busy", "rise-busy", "scrolling"):
            self.assertRegex(css, r"\." + cls + r"[^{]*\.app-ico",
                             "start-apps.css 里没有 .%s 摘玻璃的规则" % cls)
        # 三条规则必须真的摘掉 backdrop-filter，否则类挂了也没用
        block = re.search(r"html\.shot-busy[^{]*\{[^}]*\}", css)
        self.assertIsNotNone(block, "找不到 shot-busy 规则块")
        self.assertIn("backdrop-filter: none", block.group(0))


if __name__ == "__main__":
    unittest.main()
