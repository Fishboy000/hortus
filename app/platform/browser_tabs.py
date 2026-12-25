"""内置浏览器的多标签：一个标签一块 WebView2，切走只藏不销毁。

为什么不共用一块 WebView2 来回 navigate：那等于每次切标签都重新加载，登录态、
滚动位置、填了一半的表单全丢——那是历史记录，不是标签页。代价是每块都有自己的
渲染进程（内存实打实地涨），所以标签数封顶 MAX_TABS；满了就明说，不偷偷回收
用户正开着的页。

分工：覆盖层铺多大仍归宿主（`browser_url.overlay_rect`），这里只决定铺放与显隐；
标签画面归前端，状态只在真变了时推送。COM 与 JS 回调只 `post`，Tk 动作都在主线程。
"""

from __future__ import annotations

import json
import logging
import tkinter as tk

from app.platform import browser_bm_page as bm_page
from app.platform import browser_panels
from app.platform import webview_events
from app.platform.browser_layout import BrowserLayoutMixin
from app.platform.browser_nav import BrowserNavMixin
from app.platform.browser_loading import Loading
from app.platform.browser_order import BrowserOrderMixin
from app.platform.browser_panels import BrowserPanelsMixin
from app.platform.browser_report import REPORT_JS
from app.platform.browser_url import (display_url, empty_page, is_error_page,
                                      normalize_url, reuse_index, tab_label)
from app.platform.webview_surface import create as create_webview, loading_hex
from app.platform.webview_downloads import DownloadManager
from app.platform.translator_hub import TranslatorHub

logger = logging.getLogger(__name__)

MAX_TABS = 12

# 启动后多久预热浏览器层：应用页自己开机要 1.4 秒，抢在它前面建第二块 WebView2
# 只会把启动拖得更久；2.5 秒跨过那段，又赶在大多数人点「浏览器」标签之前。
PREWARM_MS = 2500

# 新块的第一次导航晚这么久发。注入（`web.init` / `bindjs`）走的是
# `AddScriptToExecuteOnDocumentCreated`，异步：微软文档要求等异步完成才保证脚本
# 在后续导航里跑，wry 就是等 completion 再导航。tkwebview 不给回调，只能让出一拍
# 让那几条 COM 先落地——日志里每个新标签要连发 8 条，抢在导航前是常事。
# 注入脚本（地址 / 标题 / 新窗口 / 加载完成四件上报）在同目录 `browser_report.py`。

# 新窗口与标题都不再挂 WebView2 的 COM 事件。
#
# 原来直接摸 COM 虚表读 Uri / Title；用户实测「打开链接就卡死崩退」，WER 指明
# `_ctypes.pyd` 的 c0000005。出站调野地址能转 OSError，原生回调进 Python 却没有
# SEH 接手，一次就带走进程。应用页挂同一套 sink 也曾当场 access violation。
#
# 换成注入脚本后宿主只 `post(...)` 入队；代价是标题最多晚 700ms、子 frame 弹窗
# 拦不住。要回老路排查，先读 tools/_extlink_probe.py，别直接改 True。
USE_COM_EVENTS = False


def _target(text: str, start: str) -> str:
    """地址栏输入 → 要导航的地址；空壳地址（`about:blank` 一类）一律换成起始页。"""
    url = normalize_url(text) if str(text or "").strip() else start
    return start if empty_page(url) else url


def destroy_web(web) -> None:
    """拆一块 WebView2。关窗与关标签共用，失败只告警——收摊阶段不再抛。

    **这个函数体保持与历史逐字一致，别在里面加 try/finally 或改变量名。**
    这份 `webview.dll` 的 `webview_destroy` 在 WebView2 状态不干净时有未定义行为：
    正常关窗时它返回 0xc000001d（日志里三次），而同一个调用只要 Python 栈帧布局
    变一点（同样的逻辑、只把变量名从 `view` 改成 `holder_view`，或者多一个 `finally`
    块），就当场 SIGSEGV——实测 3/3 崩 vs 3/3 过，翻转得很干净。
    所以「出错后清 pwebview」不在这里做，见下面的 `forget_web`。
    """
    if web is None:
        return
    try:
        web.webview.destroy()
    except Exception as exc:                       # noqa: BLE001
        logger.warning("销毁 WebView2 失败：%s", exc)


def forget_web(web) -> None:
    """拆完之后的兜底：把 `pwebview` 清空，断掉 `__del__` 的第二次野调用。

    为什么必须单列一个函数：tkwebview 的 destroy 是

        if self.pwebview:
            _ = webview_destroy(self.pwebview)   # 抛异常就从这里跳出去
            self.pwebview = None                 # ← 清不到了

    而 `TkWebview.__del__` 又调 `self.destroy()`；`webview_destroy` 返回 0xc000001d
    后，同一个失效指针会被反复调用，时机落在 GC 上，可能卡在收摊半途。

    放「之后」而不是「destroy 内部」：见 `destroy_web` 的说明，那一路碰不得。
    """
    if web is None:
        return
    view = getattr(web, "webview", None)
    if view is None or getattr(view, "pwebview", None) is None:
        return
    try:
        view.pwebview = None
    except Exception:                              # noqa: BLE001
        pass

class Tab:
    """一块浏览器层：Tk 容器 + WebView2 + 这一标签自己的地址与标题。"""

    def __init__(self, tid: int, holder, web) -> None:
        self.id = tid
        self.holder = holder
        self.web = web
        self.url = ""
        self.title = ""
        self.fails = 0          # 已切过一次失败页（失败页自己失败时不再循环，见 Loading.fail）


class BrowserTabs(BrowserNavMixin, BrowserLayoutMixin, BrowserOrderMixin, BrowserPanelsMixin):
    """标签集合。宿主注入进来（要它的 root / scale / start / post / app_web）；
    `factory` 只为单测留口，真机走 `_build`。

    铺放 / 让位 / 浮层升降在 `browser_layout.BrowserLayoutMixin`（只挪结构，行为不变）；
    拖动调序与标签条动作分派在 `browser_order.BrowserOrderMixin`。
    """

    def __init__(self, host, factory=None) -> None:
        self.host = host
        self.tabs: list[Tab] = []
        self.active = 0
        self.overlay = False          # 应用页有浮层（设置 / 助手抽屉）压着浏览器层
        self.dock = 0.0               # 助手抽屉宽（CSS px）；>0 时网页缩到左侧、不再压下去
        self.bm_on = False            # 收藏夹浮层是否亮着（网页导航后面板会消失）
        self.fav_on = False           # 星标「收藏至」卡片是否亮着（同上）
        self.hist_on = False          # 浏览历史浮层是否亮着（同上）
        self.notice = ""
        self.loading = Loading(self)  # 哪些标签还没交出第一份能看的页面
        self._levels: dict[int, str] = {}       # 隐藏标签的内存档位（见 browser_layout）
        self._sleep_jobs: dict[int, object] = {}  # 到点转省内存的定时器
        self._nav_jobs: dict[int, object] = {}  # 晚一拍还没发出去的导航
        self._awake = None                     # 壁纸视频「谁在放」：标签 id 或 None
        self._seq = 0
        self._pushed = ""
        self._create = factory or self._build
        self.translator = TranslatorHub(self)      # 自动翻译状态与事件路由
        self.downloads = None

    # ---------------- 建标签 ----------------
    def _build(self) -> Tab:
        host = self.host
        if self.downloads is None:
            self.downloads = DownloadManager(host.root, host)
        self._seq += 1
        # 底色跟首帧一致：WebView2 的子窗口铺满之前（建块到控制器就绪那几十毫秒）
        # 露出来的是这个 Frame。Tk 默认是系统浅灰，深色主题下比白闪还扎眼。
        holder = tk.Frame(host.root, bg=loading_hex())
        web = create_webview(host.root, holder)
        web.pack(fill="both", expand=True)
        tab = Tab(self._seq, holder, web)
        web.bindjs("reportPopup",
                   lambda uri: host.post("popup", str(uri or "")))
        web.bindjs("reportKey", lambda combo: host.post("key", str(combo or "")))  # 网页组合键→应用页
        web.bindjs("reportRetry", lambda url: host.post(
            "retry", (tab.id, str(url or ""))))  # 失败页「重试」→宿主重导航
        # 收藏夹 / 收藏至 / 历史 / 插件管理的浮层动作从这四条桥回来（见 browser_panels）
        browser_panels.bind(web, host)
        for name, kind in (("reportUrl", "url"), ("reportTitle", "title"),
                           ("reportLoaded", "loaded"), ("reportHealth", "health")):
            web.bindjs(name, lambda text, kind=kind: host.post(
                kind, (tab.id, str(text or ""))))
        web.init(REPORT_JS)
        bm_page.install(tab)                 # 收藏夹浮层空壳（隐藏），等宿主推数据
        self.translator.install(tab)
        self.downloads.install(tab)
        if USE_COM_EVENTS:
            webview_events.install(host.root, web, {
                "popup": lambda uri: host.post("popup", uri),
                "title": lambda text: host.post("title", (tab.id, text)),
            })
        logger.info("浏览器标签 %d 已创建", tab.id)
        return tab

    def _reuse(self, url: str) -> bool:
        """同源内部页（收藏夹 / 预览 / 起始页）已经开着就切过去，不叠第二个标签。"""
        at = reuse_index([one.url for one in self.tabs],
                         display_url(url, self.host.start), self.host.start)
        if at is None:
            return False
        self.pick(self.tabs[at].id)
        return True

    def _spawn(self) -> Tab:
        self.drop_panels()                  # 新标签接手前，旧标签那层不能跟着过来
        tab = self._create()
        self.tabs.append(tab)
        self.active = tab.id
        return tab

    def find(self, tid) -> Tab | None:
        """按 id 认领标签。id 来自 JS 桥，认不出就当没点（不抛回 Tk）。"""
        try:
            want = int(tid)
        except (TypeError, ValueError):
            return None
        return next((t for t in self.tabs if t.id == want), None)

    def current(self) -> Tab | None:
        return self.find(self.active)

    def ensure(self) -> Tab:
        """浏览器视图第一次露面：给一块起始页，而不是一块应用底下的白区。"""
        tab = self.current()
        if tab is None:
            tab = self._spawn()
            tab.web.navigate(self.host.start)
        return tab

    def prewarm(self) -> None:
        """提前把第一块浏览器 WebView2 起好、停在起始页，压在应用页底下画首帧。

        懒创建时第一次点「浏览器」要现场建块（约 0.5 秒），且 `place()` 掀上来时
        表面还没画过——出厂表漆是白的，深灰底色要等控制器就绪（`webview_surface.paint`
        的 50ms 重试）才刷得动，「白闪一下」就是这段。预热挪到启动后的空闲时刻做。
        """
        if self.tabs or self.host.tab == "browser" or not self.host.start:
            return
        self.ensure()
        self.place(lift=False)

    # ---------------- 导航 ----------------
    def open(self, text: str, new: bool = False) -> None:
        """地址栏回车（new=False，在当前标签里走）/ 新建与弹窗（new=True）；空输入回起始页。"""
        url = _target(text, self.host.start)
        if new and self._reuse(url):
            return
        tab = self.current()
        fresh = new or tab is None
        if fresh:
            tab = self._new_tab(url)
            if tab is None:
                return
        tab.url = display_url(url, self.host.start)
        tab.title = ""
        tab.fails = 0
        self._navigate(tab, url, fresh)
        self.host.show_tab("browser")

    def _new_tab(self, url: str):
        """建一块新标签；封顶或建不出来返回 None。外链先亮加载页再建块。"""
        if len(self.tabs) >= MAX_TABS:
            self.notice = f"标签页已满（{MAX_TABS} 个），关掉一个再开"
            return None
        track = self._loading_target(url)
        if track:
            self._announce_loading(url)         # 建块要半秒，先亮加载页
        tab = self._spawn()
        if track:
            self.loading.start(tab.id)
        return tab

    def _loading_target(self, url: str) -> bool:
        """要不要为这个地址亮加载页：起始页是本地静态页，闪一下反而像坏了。"""
        return bool(display_url(url, self.host.start))

    def _announce_loading(self, url: str) -> None:
        """先让应用页亮出加载页：新标签还没建出来，那半秒不该露出旧占位。

        这里直接 eval 而不是等 `sync()`：sync 要等 pump，pump 又卡在建块这一步。
        """
        app = self.host.app_web
        if app is None:
            return
        app.eval("window.Garden && window.Garden.browserloading"
                 f" && window.Garden.browserloading.set(true, {json.dumps(url)});")

    def loaded(self, value) -> None:
        """页面首帧可看（DOMContentLoaded）：收掉加载页，把这块标签掀上来。"""
        tid, url = value
        tab = self.find(tid)
        if tab is None or self.loading.shell(tid, url):
            return
        internal = is_error_page(url, self.host.start)
        if not internal:
            tab.fails = 0                   # 正常页面来了：失败页额度重新算
            tab.url = display_url(url, self.host.start)
        else:
            tab.fails = 1                   # 正停在失败页：刷新＝重试原地址，也防自身失败时循环
            if not tab.title:
                tab.title = "无法打开页面"
        if self.bm_on or self.fav_on or self.hist_on:
            # 新文档里没有注入的那三块 DOM：面板随导航一起没了，叫应用页把按钮态复位
            self.bm_on = self.fav_on = self.hist_on = False
            self.host.app_web.eval("window.Garden && window.Garden.browserbm"
                                   " && window.Garden.browserbm.onHostGone();"
                                   "window.Garden && window.Garden.browserfav"
                                   " && window.Garden.browserfav.onHostGone();"
                                   "window.Garden && window.Garden.browserhistory"
                                   " && window.Garden.browserhistory.onHostGone();")
        if self.loading.done(tid) or internal:
            self.reveal()
        # 首帧到了：新文档的壁纸默认不播，这里按当前可见性重新通知一遍
        self.media_reset()

    def reveal(self) -> None:
        """加载态变了要重铺一次；但浏览器标签没亮着时绝不能铺——那就是「加载完的网页
        自己盖到应用页上」（用户实测：切走一会儿，页面出来把软件盖住）。"""
        if self.host.tab == "browser":
            self.place()

    def popup(self, uri: str) -> None:
        """_blank / window.open：另起一个标签。地址已由 webview_events 过了筛。"""
        if uri:
            self.open(uri, new=True)

    def pick(self, tid) -> None:
        tab = self.find(tid)
        if tab is None or tab.id == self.active:
            return
        self.drop_panels()                  # 面板绑的是页，切走就收（回来时不该又是它）
        self.active = tab.id
        self.place()

    def close(self, tid) -> None:
        """关标签才真拆 WebView2。关到零补一块起始页，不留空舞台；
        关的是当前标签就接住邻居（优先右边那个，和浏览器一致）。"""
        tab = self.find(tid)
        if tab is None:
            return
        if tab.id == self.active:
            self.drop_panels()              # 面板就在这块 webview 里，拆之前先把记账清掉
        self.loading.drop(tab.id)
        self._cancel_nav(tab.id)         # 还没发出去的那次导航跟着标签一起作废
        self._cancel_sleep(tab.id)       # 待睡的那块先撤表，别对着拆掉的句柄降档
        self._levels.pop(tab.id, None)
        if self._awake == tab.id:
            self._awake = None       # 拆掉的那块别再被当成「正在放壁纸」
        index = self.tabs.index(tab)
        self.tabs.remove(tab)
        tab.holder.place_forget()
        if self.downloads is not None:
            self.downloads.detach(tab.id)
        destroy_web(tab.web)
        forget_web(tab.web)          # 拆失败也得断掉句柄，否则 __del__ 再拆一遍
        tab.holder.destroy()
        if not self.tabs:
            self.ensure()
        elif self.active == tab.id:
            self.active = self.tabs[min(index, len(self.tabs) - 1)].id
        self.reveal()                # 浏览器标签没亮着时别把层掀到应用页上

    # ---------------- 页面回报 ----------------
    def page(self, value) -> None:
        tid, url = value
        tab = self.find(tid)
        if tab is not None and not empty_page(url) \
                and not is_error_page(url, self.host.start):
            tab.url = display_url(url, self.host.start)

    def set_title(self, value) -> None:
        tid, text = value
        tab = self.find(tid)
        if tab is not None and str(text or "").strip():
            tab.title = str(text).strip()

    # ---------------- 推给前端 ----------------
    def _row(self, tab: Tab) -> dict:
        name = "新标签页" if not tab.url else (tab.title or tab_label(tab.url))
        return {"id": tab.id, "name": name, "url": tab.url}

    def sync(self) -> None:
        """状态真变了才 eval：pump 每 60ms 一轮，无脑推等于每轮打断前端一次。

        `loading` 是还在等第一份文档的标签：标签条据此转圈、显示区据此亮加载页。
        """
        rows = [self._row(t) for t in self.tabs]
        state = {"tabs": rows, "active": self.active,
                 "full": len(self.tabs) >= MAX_TABS, "notice": self.notice,
                 "loading": sorted(self.loading.ids)}
        # 指纹用基本类型元组，省掉「变没变」那一遍序列化：pump 每 60ms 跑一次
        key = (tuple((r["id"], r["name"], r["url"]) for r in rows), self.active,
               state["full"], self.notice, tuple(state["loading"]))
        if key == self._pushed or self.host.app_web is None:
            return
        self._pushed = key
        self.notice = ""                 # 提示只发一次，下一轮推的是清空后的状态
        call = json.dumps(state, ensure_ascii=False)
        self.host.app_web.eval("window.Garden && window.Garden.browsertabs"
                               f" && window.Garden.browsertabs.render({call});")

    # ---------------- 收摊 ----------------
    def destroy(self) -> None:
        self.cancel_refresh()             # 补铺定时器不能留到窗口拆完后再跑
        self.loading.clear()             # 兜底定时器不能留到窗口拆完后再跑
        if self.downloads is not None:
            self.downloads.shutdown()
        for tab in self.tabs:
            tab.holder.place_forget()
            destroy_web(tab.web)
            forget_web(tab.web)
        self.tabs.clear()