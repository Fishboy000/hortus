"""内置浏览器加载页的接线：宿主亮/收的那一下，前端得有地方落。

网页本体在原生层：加载中的标签照常掀着（压在应用页下面会让 Chromium 按不可见节流，
见 app/platform/browser_loading.py），加载页只在建块前那一瞬露出、标签条上继续转圈。
不起窗口——这里钉的是 DOM 骨架、脚本接线与样式口径。
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def source(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


class TestLoadingPageWiring(unittest.TestCase):
    def test_index_has_the_loading_layer(self):
        html = source("web/index.html")
        for anchor in ('id="browserLoading"', 'id="bLoadingFlower"',
                       'id="bLoadingHost"', "css/browser-loading.css",
                       "js/components/browser-loading.js", "js/components/flower.js"):
            self.assertIn(anchor, html)

    def test_loading_page_reuses_the_brand_flower(self):
        page = source("web/js/components/browser-loading.js")
        self.assertIn("G.browserloading", page)
        self.assertIn("G.flower.svg('bf-load')", page)
        # 花只有一份：SVG 只在 components/flower.js 定义；欢迎页 11-30 起不画花，
        # 但也不许自己内联第二份（要恢复就取 G.flower.svg，见模块手册附录 A）
        self.assertIn("G.flower = { svg }", source("web/js/components/flower.js"))
        self.assertNotIn("<svg", source("web/js/views/welcome.js"))

    def test_tab_strip_marks_loading_tabs(self):
        tabs = source("web/js/views/browser-tabs.js")
        self.assertIn("state.loading", tabs)
        self.assertIn("btab-spin", tabs)
        self.assertIn("G.browserloading.set(", tabs)

    def test_styles_are_in_their_own_file(self):
        css = source("web/css/browser-loading.css")
        block = css[css.index(".browser-loading {"):]
        self.assertIn("position: absolute", block[:200])
        self.assertIn("inset: 0", block[:200])
        # 标签条那一圈与花的循环动效也钉住：只改接线不改样式等于没做动画
        self.assertIn("btab-spin", source("web/css/browser-tabs.css"))
        self.assertIn(".bf-load", source("web/css/brandflower.css"))


if __name__ == "__main__":
    unittest.main()
