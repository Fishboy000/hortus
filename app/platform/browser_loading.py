"""新标签的加载态：哪些标签还没交出第一份能看的页面。

用户看到的现象：点外链之后新标签要现场建块、再等网络，前台不该先摆出起始页或应用页里
那张旧占位，加载完也不该硬切一下。所以：加载中的标签照常铺好、但压在应用页下面（`place`
不掀），应用页上那张 `.browser-loading`（数字花朵 + 文案）顶在前面，标签条上对应的标签
同时转圈；等页面派发 `DOMContentLoaded`（`browser_report.REPORT_JS` 的 `reportLoaded`）
再掀标签、收起加载页。

只记状态与兜底定时器；铺窗口的层叠顺序仍归 `BrowserTabs.place`。搬出来是因为
`browser_tabs.py` 贴在 400 行红线上（见 PROJECT_MAP 的体量一节）。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# 加载页最多顶多久。正常页面 `DOMContentLoaded` 都会提前把它换掉；这条只兜底——
# 真碰上不派发的页面（比如某些错误页），不能让加载页一直挂着、标签永远掀不开。
LOAD_GUARD_MS = 10000


class Loading:
    """按标签 id 记加载态。宿主注入（要它的 `root` 排兜底定时器）。"""

    def __init__(self, tabs) -> None:
        self.tabs = tabs
        self.ids: set[int] = set()
        self._jobs: dict[int, object] = {}

    def start(self, tid: int) -> None:
        """这个标签开始加载第一份文档：记下来并排兜底。"""
        self.ids.add(tid)
        self._cancel(tid)
        after = getattr(self.tabs.host.root, "after", None)
        if after is not None:
            self._jobs[tid] = after(LOAD_GUARD_MS, lambda: self._expire(tid))

    def busy(self, tid: int | None = None) -> bool:
        """还没加载完吗？不传就看当前标签。"""
        return (self.tabs.active if tid is None else tid) in self.ids

    def done(self, tid) -> bool:
        """这块标签首帧可看了；返回要不要重铺一次窗口。"""
        if tid not in self.ids:
            return False
        self._cancel(tid)
        self.ids.discard(tid)
        return True

    def drop(self, tid) -> None:
        """标签被关掉：连着兜底定时器一起清。"""
        self._cancel(tid)
        self.ids.discard(tid)

    def clear(self) -> None:
        for tid in list(self._jobs):
            self._cancel(tid)
        self.ids.clear()

    def _cancel(self, tid) -> None:
        job = self._jobs.pop(tid, None)
        cancel = getattr(self.tabs.host.root, "after_cancel", None)
        if job is None or cancel is None:
            return
        try:
            cancel(job)
        except Exception:                      # noqa: BLE001 - 窗口已拆，取消不到
            pass

    def _expire(self, tid) -> None:
        self._jobs.pop(tid, None)
        if tid not in self.ids:
            return
        logger.info("标签 %d 迟迟没报 DOMContentLoaded，先把加载页收起来", tid)
        self.ids.discard(tid)
        self.tabs.reveal()
