"""新块的首帧导航晚一拍：让注入的那批异步注册先落地。

`bindjs` / `init` 走 `AddScriptToExecuteOnDocumentCreated`，在 WebView2 里是**异步
注册**；同一栈里紧跟着 `navigate` 会抢在注册落地之前建文档，`DOMContentLoaded` 时
`window.reportLoaded` 还没挂上，`call()` 静默返回 false——丢的不是一条回调，是整套
注入（地址栏跟随、新窗口接管、Ctrl+Tab 旁听、中键开标签、标题上报）。微软文档要求
等 `IAsyncOperation` 完成才算数（wry 就是 `wait_for_async_operation` 之后才继续），
`tkwebview` 不暴露 completion handler，只能让出一拍。40ms 是启发式，3 秒探问与
10 秒兜底仍留着（`browser_loading`），真丢了还能拉回来。
"""

from __future__ import annotations

import logging

from app.platform.browser_url import display_url

logger = logging.getLogger(__name__)

NAV_DELAY_MS = 40


class BrowserNavMixin:
    """从 `BrowserTabs` 拆出：只放「什么时候把地址发下去」，标签集合仍归那边。"""

    def _navigate(self, tab, url: str, fresh: bool) -> None:
        """新块的第一次导航晚一拍发，别让导航抢在注入前面。

        旧标签（地址栏回车）直接走：那块的桥几百毫秒前就挂好了，没什么好等的。
        """
        self._cancel_nav(tab.id)             # 同一个标签后来的导航总更算数
        if not fresh:
            tab.web.navigate(url)
            return
        after = getattr(self.host.root, "after", None)
        if after is None:
            tab.web.navigate(url)
            return

        def go() -> None:
            self._nav_jobs.pop(tab.id, None)
            if not any(one is tab for one in self.tabs):
                return                       # 这一拍里标签被关了
            try:
                tab.web.navigate(url)
            except Exception:                # noqa: BLE001 - 块刚被拆，导航不下去就不导
                logger.debug("标签 %d 延迟导航时块已失效", tab.id)

        try:
            self._nav_jobs[tab.id] = after(NAV_DELAY_MS, go)
        except Exception:                    # noqa: BLE001 - 窗口已拆
            tab.web.navigate(url)

    def nav(self, cmd: str) -> None:
        """前进后退刷新都只作用于当前标签——各标签的历史本来就是各算各的。

        失败页上按刷新等于重试原地址（页面自己不在历史里）；后退 / 前进是另一次
        导航，把失败页额度清掉，落到错误页时仍能看见内置失败页。
        """
        tab = self.current()
        if tab is None:
            return
        if cmd == "reload" and getattr(tab, "fails", 0):
            self.retry((tab.id, ""))
            return
        if cmd in ("back", "forward"):
            tab.fails = 0
        lib = tab.web.webview
        action = {"back": lib.go_back, "forward": lib.go_forward,
                  "reload": lib.reload, "stop": lib.stop}.get(cmd)
        if action is not None:
            action()

    def retry(self, value) -> None:
        """失败页的「重试」：带着原地址重新走一遍导航（失败页额度重新算）。"""
        try:
            tid, url = value
        except (TypeError, ValueError):
            return
        tab = self.find(tid)
        target = str(url or getattr(tab, "url", "") or "")
        if tab is None or not target:
            return
        tab.fails = 0
        tab.url = display_url(target, self.host.start)
        tab.title = ""
        self._navigate(tab, target, fresh=False)
        self.host.show_tab("browser")

    def _cancel_nav(self, tid) -> None:
        """撤掉还没发的那次导航：同一个标签后来的导航总是更算数。"""
        job = self._nav_jobs.pop(tid, None)
        if job is None:
            return
        try:
            self.host.root.after_cancel(job)
        except Exception:                    # noqa: BLE001 - 窗口已销毁时忽略
            pass
