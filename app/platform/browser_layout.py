"""内置浏览器的覆盖层铺放：哪一块 WebView2 铺在哪、掀不掀。

从 browser_tabs.py 拆出的 mixin，只挪结构不改行为。这些方法只碰 self.host 的几何
与 self 的 overlay/dock/tabs/active/loading 状态，不参与标签的增删；留在 BrowserTabs
里纯属历史堆积，拆出来让两个文件都退回红线内。

覆盖层铺多大仍归宿主（browser_url.overlay_rect），这里只决定铺给谁、掀不掀。
线程闸门同宿主：所有方法只在主线程 pump 里跑。
"""

from __future__ import annotations

import json

from app.platform import browser_bm_page as bm_page
from app.platform import webview_power
from app.platform.browser_url import as_float, overlay_rect

# AI 助手抽屉让位时，网页至少留这么宽（CSS px）；窗口比这还窄就只按可用宽度收，
# 不再把内容挤成一条竖线。
DOCK_MIN_CSS = 360

# 隐藏的预热层不必逐帧跟手：窗口尺寸停稳后再补铺一次。
LAYOUT_SETTLE_MS = 160

# 切走多久才转省内存。太短会让「来回翻两个标签」每次都在换入换出，反而更慢；
# 一分钟足够把「随手切」和「放着不管」分开。切回来立刻恢复，不懒这一下。

class BrowserLayoutMixin(webview_power.TabSleepMixin):
    """覆盖层显隐与让位：铺当前标签、响应浮层开合、抽屉让位、窗口几何变化。"""

    def place(self, lift: bool = True) -> None:
        """只把当前标签铺上去，其余藏起来（不销毁，切回来还停在原页）。

        `lift=False` 给预热与加载中用：铺成真实几何但排在应用页下面（`lower` 必须在
        `place` 之前，否则新 map 的窗口默认在上层、会在应用页上闪一下）。应用页浮层
        开着时默认不掀：浮层是页面 DOM，WebView2 是原生窗口，永远盖在 DOM 之上；
        只有助手抽屉走 `set_dock` 让位（网页收进左侧、不盖抽屉）时才照常掀。
        加载中的标签也只铺不掀——应用页那张 `.browser-loading` 顶在前面。
        """
        host = self.host
        # 助手抽屉是「让位」不是「压下去」：网页仍掀在应用页之上，只是宽度让出
        # 抽屉那一条。其它浮层（设置 / 收藏小窗）继续走压层，语义不变。
        lift = lift and (not self.overlay or self.dock > 0) and not self.loading.busy()
        x, y, w, h = overlay_rect(host.top_css, host.scale,
                                  host.root.winfo_width(), host.root.winfo_height())
        if self.dock > 0:
            scale = host.scale or 1.0
            room = max(0.0, w / scale - DOCK_MIN_CSS)
            w = max(1, w - int(round(min(self.dock, room) * scale)))
        self._place_all((x, y, w, h), lift)
        self._power_follow()

    def _place_all(self, rect, lift: bool) -> None:
        """铺当前标签；`lift=False` 时只铺不掀（预热 / 加载中 / 浏览器标签没亮着）。"""
        x, y, w, h = rect
        for tab in self.tabs:
            if tab.id != self.active:
                tab.holder.place_forget()
                continue
            if not lift:
                tab.holder.lower()
            tab.holder.place(x=x, y=y, width=w, height=h)
            if lift:
                tab.holder.lift()

    def set_overlay(self, on) -> None:
        """应用页浮层开合：重铺一次，让浏览器层跟着升降。"""
        self.overlay = bool(on)
        self.refresh()

    def set_dock(self, value) -> None:
        """AI 助手抽屉让位宽度（CSS px）。0 = 关掉让位，恢复铺满整窗。

        抽屉开合会同时发 overlay 与 dock：overlay 先到先把网页压下去，dock 到了
        立刻重铺成左侧窄条并掀回来，两条都在同一轮 pump 里消化，不会闪两帧。
        """
        if isinstance(value, (tuple, list)):
            on, width = value
        else:
            on, width = True, value
        self.dock = max(0.0, as_float(width)) if on else 0.0
        self.refresh()

    def refresh(self) -> None:
        """几何变了就重铺一次；预热那块虽一直隐藏，尺寸也得跟上新几何，
        否则第一次掀开是错的尺寸、再被 layout 事件拽回去——另一种「闪一下」。"""
        if not self.tabs:
            return
        self.place(lift=(self.host.tab == "browser"))

    def schedule_refresh(self, delay: int = LAYOUT_SETTLE_MS) -> None:
        """隐藏层等尺寸停稳再补铺：拖动缩放时别逐帧 place_forget / place。"""
        self.cancel_refresh()
        self._layout_job = self.host.root.after(delay, self._refresh_later)

    def _refresh_later(self) -> None:
        self._layout_job = None
        if not getattr(self.host, "closing", False):
            self.refresh()

    def cancel_refresh(self) -> None:
        """取消还没跑的补铺；切标签、改工具栏、关窗都要清掉它。"""
        job = getattr(self, "_layout_job", None)
        self._layout_job = None
        if job is None:
            return
        try:
            self.host.root.after_cancel(job)
        except Exception:                 # noqa: BLE001 - 窗口已销毁时忽略
            pass

    def hide(self) -> None:
        for tab in self.tabs:
            tab.holder.place_forget()

    def plugin_panel(self, info) -> None:
        """插件管理浮层：同收藏面板画在网页里，网页几何一动不动。"""
        tab = self.current()
        if tab is not None:
            bm_page.plugin_show(tab, json.dumps(info or {}, ensure_ascii=False))

    def drop_panels(self) -> None:
        """换标签 / 开新标签 / 关标签之前，把当前页那两层面板收掉。

        收藏夹与「收藏至」都画在**那一页**的网页里，数据也绑那一页的地址。留着不管就是
        悬空的：应用页那边的 `dlg` 已经复位，从旧面板点「完成 / 移除」会落到新标签的
        当前页上（删错一条收藏）；切回来它还会自己冒出来。关标签时 DOM 跟着 webview
        一起没了，更得把记账清掉。
        """
        tab = self.current()
        if tab is None:
            return
        if self.bm_on:
            bm_page.hide(tab)
        if self.fav_on:
            bm_page.fav_hide(tab)
        self.bm_on = self.fav_on = False

    def plugin_state(self, info) -> None:
        """插件偏好变了：只给已注入的面板重画，不重新打开浮层。"""
        tab = self.current()
        if tab is not None:
            bm_page.plugin_state(tab, json.dumps(info or {}, ensure_ascii=False))

    def plugin_menu(self, x, y) -> None:
        """顶栏翻译图标右键：在网页里弹语种菜单，坐标由应用页给。"""
        tab = self.current()
        if tab is not None:
            bm_page.plugin_menu(tab, x, y)
