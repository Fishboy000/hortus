"""浏览器标签的「落地元素与注入脚本」结构断言。

从 test_browser_tabs.py 拆出：那两个类只钉字符串与前端源码，不依赖标签集合的
Fake 工厂，单独成文件。浏览器层是铺在 browser-stage 上的原生 WebView2，应用页里
fixed 的 #toast 永远盖不过它——提示必须落在标签条自己的 DOM 上。
"""

import unittest
from pathlib import Path

from app.platform.browser_tabs import REPORT_JS


class TestReportLinkGate(unittest.TestCase):
    """宿主注入脚本里「什么算点了一个链接」（起始页图标盘真机踩出来的两条）。

    不拿假 DOM 跑这段：它依赖 host 桥与真 addEventListener，字符串钉结构更稳。
    ① 只认左键 / 中键——Chromium 右键也发 auxclick(button=2)，不挡就是「右键
       图标也把站点开出来」（用户报的现象）；
    ② `<a>` 里套着的按钮 / 菜单项不算链接——宿主挂在捕获阶段，认成链接就
       preventDefault + stopPropagation，里面的按钮再也收不到 click。
    """

    def test_right_button_never_opens_a_tab(self):
        self.assertIn("e.button !== 0 && e.button !== 1", REPORT_JS)

    def test_controls_inside_a_link_are_not_links(self):
        self.assertIn("button,input,textarea,select,label,[contenteditable]", REPORT_JS)
        self.assertIn('[role="menuitem"]', REPORT_JS)

    def test_both_click_and_auxclick_are_watched(self):
        self.assertIn("['click','auxclick']", REPORT_JS)

    def test_ready_is_reported_so_the_loading_page_can_close(self):
        """收加载页的依据：DOMContentLoaded（不等图片 / 广告下完）。"""
        self.assertIn("addEventListener('DOMContentLoaded'", REPORT_JS)
        self.assertIn("reportLoaded", REPORT_JS)

    def test_ready_retries_when_the_bridge_is_not_up_yet(self):
        """桥比这条消息晚落地时不能静默丢：发不出去要再试几次。

        2026-12-13 B 站首页就是「标题一直在报、这条没回来」——桥是活的，只是这一
        刻还没挂上。宿主 3 秒那声探问是最后一道，页面自己先补几拍。
        """
        self.assertIn("if (call('reportLoaded', location.href)) {", REPORT_JS)
        self.assertIn("setTimeout(sendReady, 150 * readyTries)", REPORT_JS)

    def test_ready_also_reports_when_domcontentloaded_never_fires(self):
        """注入了扩展的页面 readyState 停在 interactive、不派发 DOMContentLoaded。

        这种页面不能干等宿主兜底：自己盯 readyState，一过 loading 就报。
        """
        self.assertIn("readyWatch = setInterval(function(){", REPORT_JS)
        self.assertIn("if (document.readyState === 'loading') return;", REPORT_JS)
        self.assertIn("clearInterval(readyWatch);", REPORT_JS)

    def test_ready_is_sent_once(self):
        self.assertIn("if (readySent) return;", REPORT_JS)

    def test_first_frame_health_goes_back_to_the_host(self):
        """掀开 2.5 秒后报一行体量：视口 / dpr / 文档高 / 资源失败数。

        B 站那两次「有骨架没水合」里 `loaded` 是按时到的，加载链看不出问题，只能靠
        这一行在日志里留下现场。
        """
        self.assertIn("call('reportHealth'", REPORT_JS)
        self.assertIn("performance.getEntriesByType('resource')", REPORT_JS)
        self.assertIn("document.documentElement.scrollHeight", REPORT_JS)
        self.assertIn("}, 2500);", REPORT_JS)


class TestFullNoticeOnStrip(unittest.TestCase):
    """标签满员的提示必须落在标签条上。

    浏览器层是铺在 browser-stage 上的原生 WebView2，应用页里 fixed 的 #toast 永远
    盖不过它——只发 toast 等于用户什么都没看到，表现成「点 ＋ 没反应」。
    所以要求：① 有 #bTabsNote 这落地元素；② notice 走 showNote；③ ＋ 灰掉时带上
    原因 title（禁用按钮连 click 都不派发，没有 title 就完全没有解释）。
    """

    ROOT = Path(__file__).resolve().parent.parent

    def _src(self, rel: str) -> str:
        return (self.ROOT / rel).read_text(encoding="utf-8")

    def test_notice_lands_on_strip_not_only_toast(self):
        src = self._src("web/js/views/browser-tabs.js")
        self.assertIn("bTabsNote", src)
        hit = src.index("if (state && state.notice)")
        seg = src[hit:hit + 220]
        self.assertIn("showNote(", seg, "notice 必须落到标签条上，不能只 toast")

    def test_full_tab_button_explains_why(self):
        src = self._src("web/js/views/browser-tabs.js")
        self.assertIn("els.add.title", src)
        self.assertRegex(src, r"title\s*=\s*full\s*\?")

    def test_strip_has_note_element_and_does_not_grow(self):
        html = self._src("web/index.html")
        self.assertIn('id="bTabsNote"', html)
        css = self._src("web/css/browser-tabs.css")
        # 绝对定位：标签条高度是覆盖层顶边的依据，多一行会把网页顶边推下去
        at = css.index("\n.btabs-note {")
        seg = css[at:css.index("}", at)]
        self.assertIn("position: absolute", seg)


if __name__ == "__main__":
    unittest.main()
