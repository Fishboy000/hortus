"""新标签的加载态：哪些标签还没交出第一份能看的页面。

用户看到的现象：点外链之后新标签要现场建块、再等网络，前台不该先摆出起始页或应用页里
那张旧占位，加载完也不该硬切一下。所以：加载中的标签照常铺好、但压在应用页下面（`place`
不掀），应用页上那张 `.browser-loading`（数字花朵 + 文案）顶在前面，标签条上对应的标签
同时转圈；等页面派发 `DOMContentLoaded`（`browser_report.REPORT_JS` 的 `reportLoaded`）
再掀标签、收起加载页。

兜底分三段：`PROBE_MS` 到点先**轻问一句**（页面已过 `loading` 就让它把 `reportLoaded` 重发一遍，
不重载、不动页面）；`LOAD_GUARD_MS` 还没等到就**重载这一块标签**、再给 `RELOAD_GUARD_MS`；
三段都没等来才收加载页。2026-12-13 的 B 站首页是这条的来由：首屏画出来了、`reportLoaded` 始终
没回来，页面停在半初始化——下面没铺内容、懒加载没接上、滚轮滚不动。当时标签标题是**真的**
（`reportTitle` 照常在上报），说明桥和注入都活着，只是丢了一条消息：所以先补「问一句」，
问不出来再重载；重载也只给一次，再不行就是站点自己的事，无限重载比露出半成品更糟。
这句在历史日志里反复出现过（B 站首页与视频页占大头），不是一次性事故。最像的解释是
`browser_report` 在 `DOMContentLoaded` 那一刻调 `window.reportLoaded`，而桥那一刻还没挂上，
`call` 静默返回 false、这条消息就丢了——没坐实，所以补的是「早问一句」而不是改上报时机。

只记状态与兜底定时器；铺窗口的层叠顺序仍归 `BrowserTabs.place`。搬出来是因为
`browser_tabs.py` 贴在 400 行红线上（见 PROJECT_MAP 的体量一节）。
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)

# 第一次「轻问」的时刻。正常页面这会儿早过了 `DOMContentLoaded`；页面还在 `loading`
# 就什么都不做（判断在页面里），所以这条对慢站零影响。
PROBE_MS = 3000

# 加载页最多顶多久。正常页面 `DOMContentLoaded` 都会提前把它换掉；这条只兜底——
# 真碰上不派发的页面（比如某些错误页），不能让加载页一直挂着、标签永远掀不开。
LOAD_GUARD_MS = 10000

# 兜底重载后再等多久。走到这一步说明这一趟导航多半半截死了（见模块开头的 B 站一例），
# 重载出来的新文档通常比首次还快，但别卡太紧，慢站也要给够。
RELOAD_GUARD_MS = 10000

# 兜底重载的额度。只给一次：第二次还不报就是站点自己的问题，收加载页让人看见东西，
# 比在那儿无限重载更像回事。
RELOAD_TRIES = 1


class Loading:
    """按标签 id 记加载态。宿主注入（要它的 `root` 排兜底定时器）。"""

    def __init__(self, tabs) -> None:
        self.tabs = tabs
        self.ids: set[int] = set()
        self._jobs: dict[int, object] = {}
        self._reloads: dict[int, int] = {}      # 这一趟已经重载过几次
        self._probes: dict[int, object] = {}    # 3 秒那一次的轻问
        self._probed: set[int] = set()          # 问过的标签（用来记「早问救回来」）

    def start(self, tid: int) -> None:
        """这个标签开始加载第一份文档：记下来并排兜底。"""
        self.ids.add(tid)
        self._reloads.pop(tid, None)            # 新导航按新额度算
        self._probed.discard(tid)
        self._arm_probe(tid)
        self._arm(tid, LOAD_GUARD_MS)

    def busy(self, tid: int | None = None) -> bool:
        """还没加载完吗？不传就看当前标签。"""
        return (self.tabs.active if tid is None else tid) in self.ids

    def done(self, tid) -> bool:
        """这块标签首帧可看了；返回要不要重铺一次窗口。"""
        if tid not in self.ids:
            return False
        if tid in self._probed:
            # 探问之后才回来的：这条线在生产日志里能数出「早问救回几个」
            logger.info("标签 %d 早期探问把它拉回来了", tid)
            self._probed.discard(tid)
        self._cancel(tid)
        self._cancel_probe(tid)
        self.ids.discard(tid)
        self._reloads.pop(tid, None)
        return True

    def drop(self, tid) -> None:
        """标签被关掉：连着兜底定时器一起清。"""
        self._cancel(tid)
        self._cancel_probe(tid)
        self.ids.discard(tid)
        self._reloads.pop(tid, None)
        self._probed.discard(tid)

    def health(self, value) -> None:
        """首帧体检（掀开 2.5 秒后页面自报）：只记一行，判据留给日志。

        2026-12-13 两次 B 站都是 `loaded` 按时到、加载页正常收，但页面只剩骨架
        （顶栏空、推荐流只有一批、文档高等于视口、滚不动）。这种「报了就绪没水合」
        在加载链里看不出来，只能让页面把视口 / dpr / 文档高 / 资源失败数报回来。
        """
        tid, text = value
        if self.tabs.find(tid) is None:
            return
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            return
        if not isinstance(data, dict):
            return
        logger.info("标签 %d 首帧体检：视口 %sx%s dpr=%s 文档高 %s（视口高 %s）"
                    "资源 %s 条 失败 %s",
                    tid, data.get("w"), data.get("h"), data.get("dpr"),
                    data.get("sh"), data.get("ch"), data.get("rs"), data.get("bad"))

    def clear(self) -> None:
        for tid in list(self._jobs):
            self._cancel(tid)
        for tid in list(self._probes):
            self._cancel_probe(tid)
        self.ids.clear()
        self._reloads.clear()
        self._probed.clear()

    def _cancel(self, tid) -> None:
        job = self._jobs.pop(tid, None)
        cancel = getattr(self.tabs.host.root, "after_cancel", None)
        if job is None or cancel is None:
            return
        try:
            cancel(job)
        except Exception:                      # noqa: BLE001 - 窗口已拆，取消不到
            pass

    def _arm_probe(self, tid) -> None:
        """排 3 秒那一次轻问。只是问，不问出东西也不耽误后面的兜底。"""
        self._cancel_probe(tid)
        after = getattr(self.tabs.host.root, "after", None)
        if after is None:
            return
        try:
            self._probes[tid] = after(PROBE_MS, lambda: self._probe(tid))
        except Exception:                      # noqa: BLE001 - 窗口已拆
            pass

    def _cancel_probe(self, tid) -> None:
        job = self._probes.pop(tid, None)
        cancel = getattr(self.tabs.host.root, "after_cancel", None)
        if job is None or cancel is None:
            return
        try:
            cancel(job)
        except Exception:                      # noqa: BLE001 - 窗口已拆，取消不到
            pass

    def _probe(self, tid) -> None:
        """轻问一句：页面早过了 `loading` 就让它把 `reportLoaded` 重发一遍。

        2026-12-13 那次 B 站，标题（`reportTitle`）一直在上报、`reportLoaded` 却丢了，
        说明桥是活的——所以先问一句，能把「等 10 秒再加一次重载」缩成 3 秒。
        判断放在页面里：还在 `loading` 就什么都不发，慢站照常等兜底。
        """
        self._probes.pop(tid, None)
        if tid not in self.ids:
            return
        tab = self.tabs.find(tid)
        web = getattr(tab, "web", None)
        if web is None:
            return
        self._probed.add(tid)                  # 问过就记：救回来时好留痕，判断这条值不值
        # `about:blank` 排除掉：块建好了、导航还没起来时它是 complete，问一句会掀出一张白纸。
        try:
            web.eval("if (document.readyState !== 'loading' "
                     "&& location.href !== 'about:blank' && window.reportLoaded) "
                     "{ window.reportLoaded(location.href); }")
        except Exception as exc:               # noqa: BLE001 - 句柄已失效
            logger.debug("标签 %d 早期探问失败：%s", tid, exc)

    def _arm(self, tid, delay: int) -> None:
        """排一次兜底。重载后要再排一次，所以从 `start` 里拎出来。"""
        self._cancel(tid)
        after = getattr(self.tabs.host.root, "after", None)
        if after is None:
            return
        try:
            self._jobs[tid] = after(delay, lambda: self._expire(tid))
        except Exception:                      # noqa: BLE001 - 窗口已拆
            pass

    def _reload(self, tid) -> bool:
        """兜底重载：这块标签还在就再走一遍导航。

        半截文档（`DOMContentLoaded` 没派发、页面自己的懒加载没接上）重载一遍基本
        都能自愈；标签刚关、句柄已经失效时返回 False，当作额度用完。
        """
        tab = self.tabs.find(tid)
        lib = getattr(getattr(tab, "web", None), "webview", None)
        if lib is None:
            return False
        try:
            lib.reload()
            return True
        except Exception as exc:               # noqa: BLE001 - 原生句柄已失效
            logger.debug("标签 %d 兜底重载失败：%s", tid, exc)
            return False

    def _expire(self, tid) -> None:
        self._jobs.pop(tid, None)
        if tid not in self.ids:
            return
        if self._reloads.get(tid, 0) < RELOAD_TRIES and self._reload(tid):
            self._reloads[tid] = self._reloads.get(tid, 0) + 1
            self._probed.discard(tid)          # 重载之后回来的不算「探问救的」
            logger.info("标签 %d 迟迟没报 DOMContentLoaded，重载一次再等", tid)
            self._arm(tid, RELOAD_GUARD_MS)
            return
        logger.info("标签 %d 两轮都没报 DOMContentLoaded，先把加载页收起来", tid)
        self.ids.discard(tid)
        self._reloads.pop(tid, None)
        self._probed.discard(tid)
        self.tabs.reveal()
