"""新标签的加载态：哪些标签还没交出第一份能看的页面。

用户看到的现象：点外链之后新标签要现场建块、再等网络，前台不该先摆出起始页或应用页里
那张旧占位，加载完也不该硬切一下。加载中的标签照常铺好并**立刻掀到最上面**：压在
应用页下面会被 Chromium 按不可见节流，导航可能一直停在 `about:blank`（日志与用户实测：
页面放到最上层才加载）。应用页那张 `.browser-loading` 只在建块前那一瞬顶在前面
（掀上来后由网页层盖住，同一份状态在标签条上继续转圈）；等页面派发 `DOMContentLoaded`
（`browser_report.REPORT_JS` 的 `reportLoaded`）收起加载态。

兜底分三段：`PROBE_MS` 到点先**轻问一句**（页面已过 `loading` 就让它把 `reportLoaded` 重发一遍，
不重载、不动页面）；`LOAD_GUARD_MS` 还没等到就**重载这一块标签**、再给 `RELOAD_GUARD_MS`；
三段都没等来才收加载页；收之前看一眼文档是不是还空着——空壳就换到内置失败页
（`web/browser-error.html`，带原地址与原因；用户 2026-12-13 报的「打不开页面就直接灰屏」
与 2026-12-21 问的「失败后直接回起始页」都是这条路）。

导航真失败（WebView2 给出 `chrome-error://chromewebdata/`）同样切到内置失败页，不再把
Chromium 自己的错误页露出来；失败页自己加载失败（本地服务没了）时交回原生错误页，
最多让 `fail()` 切一次，绝不来回导航。

2026-12-13 的 B 站首页是这条的来由：首屏画出来了、`reportLoaded` 始终没回来，页面停在
半初始化——下面没铺内容、懒加载没接上、滚轮滚不动。当时标签标题是**真的**
（`reportTitle` 照常在上报），说明桥和注入都活着，只是丢了一条消息：所以先补「问一句」，
问不出来再重载；重载也只给一次，再不行就是站点自己的事，无限重载比露出半成品更糟。
这句在历史日志里反复出现过（B 站首页与视频页占大头），不是一次性事故。最像的解释是
`browser_report` 在 `DOMContentLoaded` 那一刻调 `window.reportLoaded`，而桥那一刻还没挂上，
`call` 静默返回 false、这条消息就丢了——没坐实，所以补的是「早问一句」而不是改上报时机。

只记状态与兜底定时器；铺窗口的层叠顺序仍归 `BrowserTabs.place`（加载中照常掀）。
搬出来是因为 `browser_tabs.py` 贴在 400 行红线上（见 PROJECT_MAP 的体量一节）。
"""

from __future__ import annotations

import json
import logging

from app.platform.browser_url import empty_page, error_page_url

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

    def shell(self, tid, url) -> bool:
        """报来的是空壳文档吗？True = 别当首帧处理。

        导航还没提交时文档停在 `about:blank`，照它掀标签只会露出 webview 的底色——
        2026-12-13 用户报的「打不开页面就直接灰屏，什么显示都没有」就是这条路；
        导航失败时是 `chrome-error://chromewebdata/`，不再露 Chromium 自己的错误页，
        切到内置失败页（地址与标签名都不写成它，`tab.url` 留着原本要去的那个）。
        """
        if not empty_page(url):
            return False
        if not str(url).lower().startswith("chrome-error://"):
            logger.info("标签 %d 报的还是空文档（%s），继续等真正的页面", tid, url)
            return True
        logger.info("标签 %d 打不开（%s），改走内置失败页", tid, url)
        if not self.fail(tid, "failed"):
            if self.done(tid):
                self.tabs.reveal()            # 失败页也切不过去：至少别卡在加载态
        return True

    def fail(self, tid: int, reason: str = "failed") -> bool:
        """打不开：把这块标签切到内置失败页（原地址与原因随查询串带过去）。

        `tab.url` 保持原地址不动，地址栏留着用户原本要去的那个；失败页自身报上来
        的地址由 `browser_url.is_error_page` 拦掉（见 `browser_tabs.loaded/page`）。
        每个标签最多切一次：失败页自己也加载失败（本地服务没了）时由调用方放行
        原生错误页，不来回导航（额度由 `BrowserTabs.open` / `retry` 重置）。
        """
        tab = self.tabs.find(tid)
        if tab is None:
            return False
        target = str(tab.url or "")
        url = error_page_url(str(getattr(self.tabs.host, "start", "") or ""),
                             target, reason)
        if not target or not url or tab.fails:
            return False
        tab.fails = 1
        was_loading = self.done(tid)          # 收掉加载态：标签条不再转圈
        try:
            tab.web.navigate(url)
        except Exception as exc:              # noqa: BLE001 - 块刚被拆，导航不下去
            logger.debug("标签 %d 切失败页失败：%s", tid, exc)
            return False
        logger.info("标签 %d 打开失败（%s），已切到失败页：%s", tid, reason, target)
        if was_loading:
            self.tabs.reveal()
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
        self._rescue(tid)
        self.tabs.reveal()

    def _rescue(self, tid) -> None:
        """收加载页之前补一句：文档还是空的就换到内置失败页，别留一块底色。

        用户 2026-12-13 报的「打不开页面就直接灰屏，什么显示都没有」走的就是这条路：
        导航迟迟不提交，文档停在 `about:blank`，两轮兜底用完、加载页一收，露出来的是
        webview 自己的底色。原来这里换回起始页（用户 2026-12-21 问「失败后直接回欢迎
        页」），现在换成失败页并带上原地址与 `reason=timeout`；判断放在页面里（宿主读
        不到返回值）：真空白才换页，已经画出东西的那些（只是没报 `DOMContentLoaded`）
        原样留着。

        只看 `innerText` 不够：PDF、canvas、视频这类页面没有文字，却有可见画面；
        失了上报的 PDF 标签不能因为「没文字」就被换成失败页。所以再排除一遍
        有实际尺寸的图片 / canvas / 视频 / 嵌入对象。
        """
        tab = self.tabs.find(tid)
        web = getattr(tab, "web", None)
        target = str(getattr(tab, "url", "") or "")
        url = error_page_url(str(getattr(self.tabs.host, "start", "") or ""),
                             target, "timeout")
        if web is None or not target or not url or getattr(tab, "fails", 0):
            return
        try:
            web.eval(
                "var vis = false;"
                "try { vis = Array.prototype.some.call("
                "document.querySelectorAll('img,canvas,video,embed,object,iframe'),"
                "function (e) { var r = e.getBoundingClientRect();"
                " return r.width > 2 && r.height > 2; }); } catch (e) {}"
                "if (!document.body || location.href === 'about:blank' ||"
                " (!document.body.innerText.trim() && !vis))"
                f"{{ location.replace({json.dumps(url)}); }}")
            logger.info("标签 %d 已让空文档去失败页（有内容的不动）", tid)
        except Exception as exc:               # noqa: BLE001 - 句柄已失效
            logger.debug("标签 %d 收尾换页失败：%s", tid, exc)
