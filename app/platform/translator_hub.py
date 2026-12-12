"""翻译功能的运行时状态与事件路由。

分三块：
- 桥：应用页的按钮、标签页的状态与网络请求都汇到宿主队列；
- 状态：自动翻译开关/目标语种（跨导航保留在 Python 侧，不依赖页面缓存）；
- 线程纪律：桥回调跑在 COM 线程，只 `post`；eval 一律在主线程 `pump` 里做。

除了翻译，这里也承接插件偏好、主题与 NDM 开关：它们都是标签页级能力，
共用同一条宿主队列（kind 仍是 `xlate`），宿主文件因此不必再长。
"""
from __future__ import annotations

import json
import logging
import threading

from app.platform import ndm_extension, page_skin, translators

logger = logging.getLogger(__name__)

DEFAULT_LANG = "chinese_simplified"


class TranslatorHub:
    """一个宿主共用一个实例，状态对全部标签页生效。"""

    def __init__(self, tabs) -> None:
        self.tabs = tabs
        self.auto_translate = False
        self.auto_lang = DEFAULT_LANG
        self.ndm_enabled = True          # NDM 气泡闸门（扩展本身启动时已加载）
        self.prefs: dict = {}            # 插件面板的 enabled/shown 偏好（真相在应用页）
        self.theme = ""                  # 应用主题色（页面气泡换肤用，JSON 串）

    # ---------------- 安装 ----------------
    def install(self, tab) -> None:
        """给一块标签页 WebView2 装翻译与 NDM 气泡主题能力。"""
        try:
            translators.install_on_tab(
                tab,
                on_status=lambda payload: self._post("status", (tab.id, payload)),
                on_request=lambda req_id, payload: self._post(
                    "req", (tab.id, req_id, payload)))
            page_skin.install(tab)
            page_skin.apply_plugin(tab, self.ndm_enabled)
            if self.theme:
                page_skin.apply(tab, self.theme)
            logger.info("页面能力已注入标签 %d", tab.id)
        except Exception as exc:                       # noqa: BLE001 - 缺资源不影响浏览
            logger.warning("页面能力注入失败(标签 %d): %s", tab.id, exc)

    def bind_app(self, app_web) -> None:
        """应用页入口：翻译开关、主题与插件管理。"""
        app_web.bindjs("hostTranslate", lambda lang: self._post("on", str(lang or "")))
        app_web.bindjs("hostTranslateOff", lambda: self._post("off", ""))
        app_web.bindjs("hostPageTheme",
                       lambda payload: self._post("theme", str(payload or "")))
        app_web.bindjs("hostPlugins", lambda payload: self._post("plugins", str(payload or "")))
        app_web.bindjs("hostPluginState",
                       lambda payload: self._post("pstate", str(payload or "")))
        app_web.bindjs("hostPluginGate",
                       lambda pid, on: self._post("pgate", (str(pid or ""), bool(on))))
        app_web.bindjs("hostPluginMenu",
                       lambda x, y: self._post("pmenu", (x, y)))

    def _post(self, action: str, data) -> None:
        self.tabs.host.post("xlate", (action, data))

    # ---------------- 主线程事件 ----------------
    def route(self, value) -> None:
        """宿主队列统一入口：action 决定走哪条腿。"""
        action, data = value
        handler = {"on": self.enable, "off": lambda _v: self.disable(),
                   "status": lambda v: self.status(*v), "req": self.request,
                   "res": self.resolve,
                   "theme": lambda v: self.set_theme(v),
                   "plugins": self.plugins,
                   "pstate": self.plugin_state,
                   "pgate": lambda v: self.plugin_gate(*v),
                   "pmenu": self.plugin_menu}.get(action)
        if handler is None:
            logger.warning("未知页面事件：%s", action)
            return
        handler(data)

    def enable(self, lang: str = "") -> None:
        """开启自动翻译：当前页立刻翻，之后每个新文档由 status 的 page_ready 触发。"""
        if str(lang or "").strip():
            self.auto_lang = str(lang)
        self.auto_translate = True
        self._translate(self.tabs.current())

    def disable(self) -> None:
        self.auto_translate = False
        tab = self.tabs.current()
        if tab is not None:
            self._eval(tab, "window.__gardenTranslateReset"
                           " && window.__gardenTranslateReset();")

    def status(self, tid, payload) -> None:
        """标签页回传：page_ready 驱动自动翻译，其余转给应用页更新 UI。"""
        status = ""
        try:
            status = json.loads(payload or "{}").get("status") or ""
        except (TypeError, ValueError):
            status = ""
        if status == "page_ready":
            self._page_ready(tid)
            return
        app_web = getattr(self.tabs.host, "app_web", None)
        if app_web is None:
            return
        app_web.eval("window.Garden && window.Garden.browsertab"
                     " && window.Garden.browsertab.onTranslateStatus(%s);"
                     % json.dumps(str(payload or "")))

    def _page_ready(self, tid) -> None:
        """新文档就绪：重新应用自动翻译、NDM 气泡状态与主题。"""
        tab = self.tabs.find(tid)
        if tab is None:
            return
        if self.auto_translate:
            self._translate(tab)
        page_skin.apply_plugin(tab, self.ndm_enabled)
        if self.theme:
            page_skin.apply(tab, self.theme)

    def request(self, data) -> None:
        """页面要发翻译请求：后台线程代发，结果回队列再交给页面。"""
        tid, req_id, payload = data

        def work():
            result = translators.perform_request(payload)
            self._post("res", (tid, req_id, result))

        threading.Thread(target=work, daemon=True).start()

    def resolve(self, data) -> None:
        tid, req_id, result = data
        tab = self.tabs.find(tid)
        if tab is None:
            return
        self._eval(tab, "window.__gardenResolveTranslate"
                       " && window.__gardenResolveTranslate(%s, %s);"
                       % (json.dumps(req_id), json.dumps(result)))

    # ---------------- 插件管理 ----------------
    @staticmethod
    def _parse_prefs(payload) -> dict:
        """应用页推来的偏好：非对象 / 坏 JSON 一律当没填，逐字段回落。"""
        data = payload
        if isinstance(data, str):
            try:
                data = json.loads(data or "{}")
            except (TypeError, ValueError):
                return {}
        return data if isinstance(data, dict) else {}

    def _pref(self, pid: str) -> dict:
        value = self.prefs.get(pid)
        return value if isinstance(value, dict) else {}

    def _plugin_info(self) -> dict:
        """面板唯一数据源：宿主实测状态 + 应用页偏好（enabled / shown）。

        translate 的开关真相在宿主（auto_translate，由 hostTranslate/Off 维护），
        shown 与应用页偏好走同一条；语种清单和当前语种由应用页随偏好推下来，
        面板右键菜单与顶栏图标右键菜单共用这份数据，不在网页里另抄一份。 """
        prefs = {
            "translate": {"enabled": self.auto_translate,
                          "shown": bool(self._pref("translate").get("shown", True))},
            "ndm": {"enabled": self.ndm_enabled,
                    "shown": bool(self._pref("ndm").get("shown"))},
        }
        # currentLang 优先用应用页推来的（翻译没开时换语种不会下发宿主，auto_lang
        # 此刻还是旧的；打勾必须跟着用户刚选的走），没有才回落到宿主记录。
        pushed = self.prefs.get("currentLang") if isinstance(self.prefs, dict) else ""
        return {"ndm": ndm_extension.status(),
                "ndm_icon": ndm_extension.icon_data_url(),
                "prefs": prefs,
                "langs": self._pref_langs(),
                "currentLang": pushed or self.auto_lang or DEFAULT_LANG}

    def _pref_langs(self) -> list:
        """应用页推来的语种表（[[code,label],…]）；没有就给空表，面板会提示未就绪。"""
        value = self.prefs.get("langs") if isinstance(self.prefs, dict) else None
        return value if isinstance(value, list) else []

    def plugins(self, payload="") -> None:
        """插件管理：状态交给宿主，画在网页里——应用页弹层会把网页整块压掉。"""
        data = self._parse_prefs(payload)
        if data:
            self.prefs = data
        self.tabs.plugin_panel(self._plugin_info())

    def plugin_state(self, payload="") -> None:
        """偏好变了只重画面板，不重新开窗（工具栏图标点一下就在这个桥上同步）。"""
        self.prefs = self._parse_prefs(payload)
        self.tabs.plugin_state(self._plugin_info())

    def plugin_gate(self, pid: str, on: bool) -> None:
        """NDM 运行时开关：内容脚本与后台一起停发，普通下载回原生。"""
        if str(pid or "") != "ndm":
            return
        self.ndm_enabled = bool(on)
        for tab in list(self.tabs.tabs):
            page_skin.apply_plugin(tab, self.ndm_enabled)

    def plugin_menu(self, data) -> None:
        """顶栏翻译图标右键：语种菜单画进当前网页。

        应用页 DOM 盖不过原生 WebView2，压层又会让网页整块变空白，所以走网页
        自己的 shadow DOM（与插件面板同一层），网页几何一动不动。
        """
        try:
            x, y = data
        except (TypeError, ValueError):
            return
        self.tabs.plugin_menu(x, y)

    # ---------------- 主题 / 换肤 ----------------
    def set_theme(self, payload) -> None:
        """应用页主题变了：记下来并同步给所有标签页。"""
        self.theme = str(payload or "")
        if not self.theme:
            return
        for tab in list(self.tabs.tabs):
            page_skin.apply(tab, self.theme)

    # ---------------- 小工具 ----------------
    def _translate(self, tab) -> None:
        if tab is None:
            return
        if not translators.translate_tab(tab, self.auto_lang):
            logger.info("当前标签 %d 未安装翻译能力", tab.id)

    def _eval(self, tab, js: str) -> None:
        try:
            tab.web.eval(js)
        except Exception as exc:                       # noqa: BLE001 - 页面刚关就忽略
            logger.info("翻译指令下发失败：%s", exc)
