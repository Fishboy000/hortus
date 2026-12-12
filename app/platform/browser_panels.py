"""网页内浮层的宿主侧：桥与开合。

三块浮层（收藏夹 / 「收藏至」/ 历史）都画在网页自己的 shadow DOM 里，动作从
`reportBm` / `reportFav` / `reportHistory` 回到宿主，再由宿主转给应用页执行。
放在单独的 mixin 里，是因为 `browser_tabs.py` 贴着 400 行红线：开合与转发的代码
留在这边，「哪块标签、何时复位」仍归标签管理器。
"""

from __future__ import annotations

from app.platform import browser_bm_page as bm_page


def bind(web, host) -> None:
    """把网页浮层的四条动作桥挂到这块 WebView2 上（每建一个标签调一次）。"""
    web.bindjs("reportBm", lambda text: host.post("bmaction", str(text or "")))
    web.bindjs("reportFav", lambda text: host.post("favaction", str(text or "")))
    web.bindjs("reportHistory", lambda text: host.post("histaction", str(text or "")))
    web.bindjs("reportPlugin", lambda text: host.post("pluginaction", str(text or "")))


class BrowserPanelsMixin:
    def bm_panel(self, value) -> None:
        """工具栏收藏夹浮层：开（带一份数据）/ 关。画在网页里，不动网页几何。"""
        tab = self.current()
        if tab is None:
            return
        on, data = value
        if on:
            self.bm_on = True
            bm_page.show(tab, str(data or ""))
        else:
            self.bm_on = False
            bm_page.hide(tab)

    def history_panel(self, value) -> None:
        """工具栏「历史」浮层：开（带一份数据）/ 关。与收藏夹同一条注入通道。"""
        tab = self.current()
        if tab is None:
            return
        on, data = value
        if on:
            self.hist_on = True
            bm_page.history_show(tab, str(data or ""))
        else:
            self.hist_on = False
            bm_page.history_hide(tab)

    def fav_panel(self, value) -> None:
        """星标「收藏至」卡片：开（带一份数据）/ 关。同样画在网页里，不动网页几何。"""
        tab = self.current()
        if tab is None:
            return
        on, data = value
        if on:
            self.fav_on = True
            bm_page.fav_show(tab, str(data or ""))
        else:
            self.fav_on = False
            bm_page.fav_hide(tab)
