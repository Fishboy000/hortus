"""内置浏览器的原生宿主：一个 Tk 无边框窗口 + 应用页与浏览器层两块 WebView2。

Chromium 不允许把第三方网页塞进 iframe（X-Frame-Options / CSP frame-ancestors），
而浏览器在产品上是同一个窗口里的一个标签页，所以自建宿主：底层应用页铺满，
上层浏览器层随 tab 显隐（不销毁，切回来还停在原页）。多标签归 `browser_tabs.py`。
线程模型别改：WebView2 的 JS 回调在 COM 线程，那里碰 Tk 会当场崩
（`PyEval_RestoreThread`），回调只 `post` 入队，Tk 全在主线程 `pump`。
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time

from app.config import CONFIG
from app.platform.browser_report import forward_action, forward_key
from app.platform.browser_tabs import BrowserTabs, PREWARM_MS, destroy_web, forget_web
from app.platform.browser_url import as_float, openable, popup_url, start_url
from app.platform.hang_watch import HangWatch
from app.platform.native_corner import NativeCornerMixin
from app.platform.boot_splash import hide as hide_splash, show as show_splash
from app.platform.tk_window import TkWindow, apply_icon, pin_icon, show_in_taskbar
from app.platform.webview_surface import create as create_webview
from app.platform.webview_surface import declare_drag_unit
from app.platform.win_focus import grab as grab_focus
from app.platform.window import APP_ICON, enable_dpi_awareness, minimize_window

logger = logging.getLogger(__name__)

# 浏览器标签条 + 工具栏下沿在页面里的 CSS 高度。真实值由前端 hostLayout 报上来
# （高度跟字号走，不能写死），这里只是「前端还没 loaded」时的兜底。
DEFAULT_TOP_CSS = 158
PUMP_MS = 60
WARMUP_MS = 200

# 关窗保险：WebView2 的 Close 是同步等渲染进程退出的，碰上渲染进程已经死了、
# 或者正卡在某个 COM 回调里，`tabs.destroy()` / `root.destroy()` 就再也回不来。
# 主线程一旦卡住，after 定时器也不会再跑，所以这条保险必须用独立线程。
CLOSE_GUARD_MS = 4000

class NativeHost(NativeCornerMixin):
    """应用页 + 浏览器页两层 WebView2 的宿主。所有 Tk 调用都在主线程。

    圆角 region 的防抖与贴角在 `native_corner.NativeCornerMixin`（只挪结构，行为不变）。
    """

    def __init__(self, root) -> None:
        self.root = root
        self.scale = 1.0
        self.top_css = float(DEFAULT_TOP_CSS)
        self.tab = "edit"
        self.closing = False
        self.pending: queue.Queue = queue.Queue()
        self.app_web = None
        self.hub = None                  # ws 连接池；绑上后推送不再走同步 eval
        self.tabs = BrowserTabs(self)      # 浏览器层懒创建，但启动后 PREWARM_MS 会预热一块
        self.start = ""
        self.hwnd = 0
        self.geom = {"x": 0, "y": 0, "w": 0, "h": 0}
        self.window: TkWindow | None = None
        self._close_guard: threading.Timer | None = None
        self._corner_key = None          # 上一次贴的 (宽,高,rx,ry)，尺寸没变就不重贴
        self._corner_job = None          # 待执行的 region 重贴（防抖句柄）
        self._beat_at, self._watch_stop = time.monotonic(), threading.Event()
        self._hang_watch = HangWatch(lambda: self._beat_at, self._watch_stop, lambda: self.closing)

    # ---------------- 建窗 ----------------
    def build(self, scale: float) -> None:
        win = CONFIG["window"]
        self.scale = scale or 1.0
        # Tk 的 geometry 只认物理像素（本进程声明了 DPI 感知），配置里是逻辑像素
        width = int(round(win["width"] * self.scale))
        height = int(round(win["height"] * self.scale))
        x = int(round(win["start_x"] * self.scale))
        y = int(round(win["start_y"] * self.scale))
        self.root.title(win["title"])
        apply_icon(self.root, APP_ICON)
        self.root.overrideredirect(True)
        pin_icon(self.root.winfo_id(), APP_ICON)   # map 之前先钉，按钮一出生就有图
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.configure(bg=win["loading_background"])
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Configure>", self.on_configure)
        self.hwnd = self.root.winfo_id()
        self.window = TkWindow(self.hwnd, self.post, self.geom)
        self.schedule_corner(0)          # 窗口 map 之后再按真实尺寸贴一次
        # 先把窗框给出去：建 WebView2 要半秒多，这期间桌面上不该什么都没有
        splash = show_splash(self.root, win["loading_background"])
        self._ensure_taskbar()       # 刚 map 就登记，别等 mainloop（WebView2 要几秒）
        self.open_app()
        hide_splash(splash)

    def _ensure_taskbar(self) -> None:
        """映射之后再设（Tk 在窗口 map 时会重刷成 WS_EX_TOOLWINDOW，先设会被覆盖）。

        图标也在这里补钉一次：`wm iconbitmap` 只写窗口类图标，窗口自己的
        WM_GETICON 是 0，任务栏拿不到就退回 pythonw.exe 的蛇形图标。
        """
        try:
            pin_icon(self.hwnd, APP_ICON)     # 先钉图标：任务栏登记按钮时就该有图
            show_in_taskbar(self.hwnd)
        except (AttributeError, OSError) as exc:
            logger.warning("任务栏入口设置失败：%s", exc)

    def open_app(self) -> None:
        self.app_web = create_webview(self.root, self.root)
        self.app_web.pack(fill="both", expand=True)
        declare_drag_unit(self.app_web)      # 拖放坐标是物理像素，见 webview_surface
        self.app_web.bindjs("hostTab", lambda tab: self.post("tab", str(tab)))
        self.app_web.bindjs("hostLayout", lambda top: self.post("layout", as_float(top)))
        self.app_web.bindjs("hostGo", lambda text: self.post("go", str(text or "")))
        self.app_web.bindjs("hostNav", lambda cmd: self.post("nav", str(cmd or "")))
        # 第三参是拖动调序的落点；默认参数让老的两参点击继续走同一条桥。
        self.app_web.bindjs("hostTabs",
                            lambda act, tid, to=0: self.post("btab", (str(act), tid, to)))
        self.app_web.bindjs("hostOpen", lambda url: self.post("openurl", str(url or "")))
        self.app_web.bindjs("hostOverlay",
                            lambda on: self.post("overlay", str(on).lower() in ("1", "true")))
        # AI 助手抽屉：让网页缩到抽屉左侧继续显示，而不是整块压到应用页底下
        # （那样网页那块只剩空白占位）。第二参是抽屉的 CSS 宽度。
        self.app_web.bindjs("hostDock",
                            lambda on, width: self.post("dock", (str(on).lower() in ("1", "true"),
                                                                  as_float(width))))
        # 工具栏收藏夹：面板画在网页内部（原始网页几何不动），这里只传开合与数据。
        # 网页里的动作从 reportBm 回来，再转给应用页执行。
        self.app_web.bindjs("hostBm",
                            lambda on, data: self.post("bm", (str(on).lower() in ("1", "true"),
                                                              str(data or ""))))
        # 星标「收藏至」卡片：同一条路子（画在网页里），动作走 reportFav。
        self.app_web.bindjs("hostFav",
                            lambda on, data: self.post("fav", (str(on).lower() in ("1", "true"),
                                                               str(data or ""))))
        # 工具栏「历史」浮层：与收藏夹同族（画在网页里），动作从 reportHistory 回来。
        self.app_web.bindjs("hostHistory",
                            lambda on, data: self.post("history",
                                                       (str(on).lower() in ("1", "true"),
                                                        str(data or ""))))
        self.tabs.translator.bind_app(self.app_web)   # 翻译：按钮/开关两条桥

    def load(self, url: str) -> None:
        self.start = start_url(url)
        self.app_web.navigate(url)

    # ---------------- 覆盖层显隐 ----------------
    def show_tab(self, tab) -> None:
        self.tab = str(tab)
        self.tabs.cancel_refresh()
        if self.tab != "browser":
            self.tabs.hide()
            return
        self.tabs.ensure()         # 首次进来先给起始页，而不是一块应用底下的白区
        self.tabs.place()

    def apply_layout(self, top_css) -> None:
        top = as_float(top_css)
        if top > 0:
            self.top_css = top
        self.tabs.cancel_refresh()
        self.tabs.refresh()

    def on_configure(self, event) -> None:
        if event.widget is not self.root:
            return
        previous = (self.geom["w"], self.geom["h"])
        self.geom.update({"x": event.x, "y": event.y, "w": event.width, "h": event.height})
        if (event.width, event.height) == previous:
            return                # 纯移动：覆盖层跟父窗一起走，不需要重铺
        if event.width > previous[0] or event.height > previous[1]:
            # 旧圆角 region 比新窗口小：先撤掉，否则长出去的右/下半截会被裁掉，
            # 手感就是「窗口不跟手，停稳后才突然变大」。缩小不用撤。
            self.drop_corner()
        self.schedule_corner()
        if self.tab == "browser":
            self.tabs.refresh()
        else:
            self.tabs.schedule_refresh()   # 预热层等停稳再补，隐藏时不逐帧铺

    # ---------------- 线程闸门 ----------------
    def post(self, kind: str, value) -> str:
        """WebView 回调（COM 线程）：只入队，绝不碰 Tk。"""
        if kind == "win" and value == "close":
            # 关窗保险在「请求进来」这一刻就武装，不等 close() 自己武装：
            # 关闭请求是排进 self.pending、由主线程 pump() 消化后才会走到 close()。
            # 主线程要是正卡在某个同步 COM 调用里，队列没人读，close() 连入口都到不了，
            # 保险也就永远不武装——2026-11-15 用户「点 X 完全没反应、窗口还在」的形状。
            # threading.Timer 不碰 Tk，从这条 COM 线程起是安全的。
            self._arm_close_guard()
        self.pending.put((kind, value))
        return "ok"

    def pump(self) -> None:
        """主线程：消费队列、把标签状态推给前端、续下一次。

        单条宿主指令（网页 / COM 回调送来的字符串）出错不能把 pump 打死：
        pump 一抛异常，下一次 after 就不会再排，之后所有标签切换、地址栏、
        快捷键推送都静默停摆，界面看着像卡死。这里逐条兜住并记日志。
        """
        self._beat_at = time.monotonic()
        try:
            while True:
                kind, value = self.pending.get_nowait()
                try:
                    self.handle(kind, value)
                except Exception:                       # noqa: BLE001 - 边界消息不可信
                    logger.exception("宿主指令处理失败：%s", kind)
        except queue.Empty:
            pass
        try:
            self.tabs.sync()
        except Exception:                               # noqa: BLE001 - 重铺失败不该停摆
            logger.exception("同步浏览器标签失败")
        if not self.closing:
            self.root.after(PUMP_MS, self.pump)

    def handle(self, kind: str, value) -> None:
        if kind == "download":
            downloads = getattr(self.tabs, "downloads", None)
            if downloads is not None:
                downloads.handle(value)
            return
        handler = {"tab": self.show_tab, "layout": self.apply_layout,
                   "go": self.tabs.open, "nav": self.tabs.nav, "retry": self.tabs.retry,
                   "url": self.tabs.page, "title": self.tabs.set_title, "loaded": self.tabs.loaded,
                   "health": lambda v: self.tabs.loading.health(v),
                   "popup": self.open_popup, "btab": self.tabs.command,
                   "openurl": self.open_external, "overlay": self.tabs.set_overlay,
                   "dock": self.tabs.set_dock, "bm": self.tabs.bm_panel,
                   "fav": self.tabs.fav_panel,
                   "history": self.tabs.history_panel,
                   "bmaction": self.on_bm_action, "favaction": self.on_fav_action,
                   "histaction": self.on_history_action,
                   "pluginaction": lambda text: self._forward_action("pluginmgr", text),
                   "xlate": self.tabs.translator.route,
                   "win": self.on_window,
                   "key": lambda v: forward_key(self.app_web, v, self.hub)}.get(kind)
        if handler is None:
            logger.warning("未知宿主指令：%s", kind)
            return
        handler(value)

    # ---------------- 外链 ----------------
    def on_bm_action(self, text) -> None:
        """网页里的收藏夹浮层发来的动作：原样转给应用页执行。"""
        self._forward_action("browserbm", text)

    def on_fav_action(self, text) -> None:
        """网页里的「收藏至」卡片发来的动作：同样转给应用页执行。"""
        self._forward_action("browserfav", text)

    def on_history_action(self, text) -> None:
        """网页里的历史浮层发来的动作：同一条传声筒，删/清/打开都由应用页执行。"""
        self._forward_action("browserhistory", text)

    def _forward_action(self, api: str, text) -> None:
        """把浮层动作转给应用页；实现与按键桥同放在 browser_report。

        为什么不在宿主里直接写库：写收藏要走应用页那套 afterWrite 闸门 + 写完重读 +
        星标缓存拉平，宿主再来一份就成了第二套真相。宿主只当传声筒。
        """
        forward_action(self.app_web, api, text)

    def open_external(self, url) -> None:
        """点外链 → 切「浏览器」tab 并另开一标签。`file://` 只放行本地存在的 HTML。"""
        target = popup_url(url)
        if not openable(target):
            logger.warning("外链地址不认识，已忽略：%r", url)
            return
        self.focus_browser()
        self.tabs.open(target, new=True)

    # 注意：**不要**给 app_web 装 webview_events——在应用页那块挂同一套 COM sink，
    # 点一个 target=_blank 就当场 access violation（tools/_extlink_probe.py 复现过）。
    # 应用页外链由前端 browser.js 拦下来走 open_external，拦不住的只有原生右键菜单。

    def open_popup(self, uri) -> None:
        """浏览器层里的 `_blank`：另开一个标签，顺便把顶栏切过去。

        地址由注入脚本报上来（REPORT_JS）走队列，事件派发里不再回调 COM（见 USE_COM_EVENTS）。
        """
        # 筛地址必须在这里：`tabs.popup` 只判空串，about:blank / data: 是真值，
        # 会走到 normalize_url 当搜索词——window.open() 无参时多出一个搜索标签。
        target = popup_url(uri)
        if not target:
            logger.info("新窗口请求不是网页，已忽略：%r", uri)
            return
        logger.info("新窗口请求：%s", target)
        self.focus_browser()          # 本来就在浏览器 tab，这次 eval 幂等
        self.tabs.popup(target)

    def focus_browser(self) -> None:
        """让前端顶栏切到「浏览器」。宿主只铺覆盖层，tab 高亮归前端——
        不切的话网页会盖在笔记上，顶栏还亮着「笔记编辑」，看着像串页了。"""
        if self.app_web is None:
            return
        self.app_web.eval("window.Garden && window.Garden.apptab"
                          " && window.Garden.apptab.switchTab('browser');")

    # ---------------- 窗口动作（主线程） ----------------
    def on_window(self, action) -> None:
        action = str(action)
        if action == "close":
            self.close()
            return
        if action == "minimize":
            minimize_window(self.hwnd)
        elif action in ("maximize", "restore"):
            self.root.state("zoomed" if action == "maximize" else "normal")

    def close(self) -> None:
        """先拆所有 WebView2（应用页 + 每个浏览器标签）再拆 Tk：顺序反了会留下无主子窗口。"""
        if self.closing:
            return
        self.closing = True
        self._watch_stop.set()
        if self._corner_job is not None:
            try:
                self.root.after_cancel(self._corner_job)
            except Exception:                      # noqa: BLE001
                pass
            self._corner_job = None
        self._arm_close_guard()                    # 排在 withdraw 之前：兜住 withdraw 本身卡住
        self.root.withdraw()                       # 先藏窗：销毁 WebView2 的帧不再露表面
        self.tabs.destroy()
        destroy_web(self.app_web)
        forget_web(self.app_web)
        try:
            self.root.destroy()
        except Exception as exc:                       # noqa: BLE001 - 关窗阶段不再抛
            logger.debug("销毁窗口时忽略：%s", exc)

    def _arm_close_guard(self) -> None:
        """收摊保险：CLOSE_GUARD_MS 之后还没退完就自己走。

        为什么不用 `root.after`：这条路要防的恰恰是「主线程卡在某个同步 COM 调用里」，
        那时候消息循环不跑，after 永远不会到期。daemon 线程不受主线程死活影响。

        不取消也不重排：正常关闭时进程早就没了，定时器随进程消失；真卡住时
        它才起作用。日志里留一行，下次能看到是收摊卡了而不是被用户强杀。
        """
        if self._close_guard is not None:
            return
        timer = threading.Timer(CLOSE_GUARD_MS / 1000.0, self._force_quit)
        timer.daemon = True
        timer.start()
        self._close_guard = timer

    def _force_quit(self) -> None:
        # 两种卡法要分得开：closing 还是 False = 主线程连收摊都没开始（关闭请求烂在队列里）；
        # True = 收摊走到一半被 WebView2 拖住。下次翻日志就能直接定位是哪一段。
        stuck = ("收摊卡在某个 WebView2 调用里" if self.closing
                 else "主线程没消化关闭请求（队列没人读）")
        logger.warning("关闭超时（%d ms），强制退出——%s", CLOSE_GUARD_MS, stuck)
        try:
            logging.shutdown()                     # 先把日志刷到磁盘再走
        except Exception:                          # noqa: BLE001
            pass
        os._exit(0)

    def run(self) -> int:
        self.root.after(WARMUP_MS, self._ensure_taskbar)
        self.root.after(WARMUP_MS, self.pump)
        self._hang_watch.start()
        # 窗口真正 map 之后再贴一次圆角（未 map 时贴的那次不一定生效）
        self.root.after(WARMUP_MS + 500, self.refresh_corner)
        # 再补一次：WebView2 挂上子窗口后 Tk 可能重刷窗口属性，图标会被打回
        self.root.after(WARMUP_MS + 1200, self._ensure_taskbar)
        self.root.after(PREWARM_MS, self.tabs.prewarm)
        self.root.after(0, lambda: grab_focus(self.root, self.hwnd, lambda: self.closing))
        self.root.mainloop()
        return 0

def create_host() -> NativeHost | None:
    """建原生宿主；tkwebview / tkinter 缺失或 Tk 起不来时返回 None。"""
    try:
        import tkinter as tk
        import tkwebview  # noqa: F401 - 只用来确认依赖可导入
    except ImportError as exc:
        logger.error("原生宿主不可用，缺少依赖：%s", exc)
        return None
    try:
        root = tk.Tk()
        host = NativeHost(root)
        host.build(enable_dpi_awareness())
    except Exception as exc:                           # noqa: BLE001 - 起不来只能降级
        logger.exception("原生宿主创建失败，回退浏览器：%s", exc)
        return None
    return host


def run_host(host: NativeHost) -> int:
    """进入 Tk 主循环；窗口关闭后返回 0。"""
    try:
        return host.run()
    except Exception as exc:                           # noqa: BLE001
        logger.exception("原生宿主异常退出：%s", exc)
        return 1
