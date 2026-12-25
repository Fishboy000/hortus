"""收藏夹浮层：画在**网页内部**的那一版（宿主侧只有注入与开合）。

为什么必须画进网页：内置网页是铺在 browser-stage 上的原生 WebView2，应用页 DOM
永远盖不过它。「面板浮在网页上、网页一点不动」只有一条路——用 `tab.web.init` /
`eval` 把一层 shadow DOM 注入网页自己（与翻译器、NDM 气泡同一条通道）。压层会让
网页整块消失（用户报的「挤空白」），让位会把网页挤窄，两条路都不对。

分工：
- 页面侧（`web/js/bm/panel.js` + `panel-form.js` + `web/css/bm-panel.css`）只管画，
  数据由应用页推、动作 `reportBm(json)` 交回宿主；
- 口径层 `web/js/bm/model.js` 原样拼在最前面，分组 / 过滤 / 排序只有一份实现；
- 这里只做「拼脚本、注入、开、关」。数据从哪儿来、写完怎么重读，全是应用页的事
  （`web/js/components/browser-bm.js`）。

导航到新文档后注入的 DOM 自然消失（`web.init` 会补一个隐藏的空壳），面板状态由
`BrowserTabs.loaded` 复位并通知应用页。
"""

from __future__ import annotations

import json

from app.config import WEB_DIR
from app.platform.browser_url import as_float

_MODEL = WEB_DIR / "js" / "bm" / "model.js"
_HISTORY_MODEL = WEB_DIR / "js" / "bm" / "history-model.js"
_HOVER = WEB_DIR / "js" / "bm" / "hover.js"
_PANEL = WEB_DIR / "js" / "bm" / "panel.js"
_HISTORY = WEB_DIR / "js" / "bm" / "history-panel.js"
_FORM = WEB_DIR / "js" / "bm" / "panel-form.js"
_SAVE = WEB_DIR / "js" / "bm" / "save-panel.js"
_PLUGIN = WEB_DIR / "js" / "bm" / "plugin-panel.js"
_CSS = WEB_DIR / "css" / "bm-panel.css"


def _read(path) -> str:
    return path.read_text(encoding="utf-8")


def _source() -> str:
    """拼出完整注入脚本：口径层 → 收藏夹浮层（表单插进闭包）→ 「收藏至」卡片。

    两个面板各自一个 IIFE，共用同一份 CSS（`__BM_CSS__` 处替换）；`panel-form.js`
    必须替换进 `panel.js` 的占位里而不是拼在后面——它是裸函数，离开那个闭包就读不到
    st / ui。
    """
    css = json.dumps(_read(_CSS))
    panel = (_read(_PANEL)
             .replace("__BM_CSS__", css)
             .replace("__BM_FORM__", _read(_FORM)))
    return "\n".join([
        _read(_MODEL),
        _read(_HISTORY_MODEL),
        _read(_HOVER),
        panel,
        _read(_SAVE).replace("__BM_CSS__", css),
        _read(_PLUGIN).replace("__BM_CSS__", css),
        # 历史浮层与收藏夹同族：外壳 / 变量 / 玻璃共用同一份 CSS，只多三种行结构
        _read(_HISTORY).replace("__BM_CSS__", css),
    ])


def install(tab) -> None:
    """常驻注入：每个新文档里先备好两个空壳（都不显示），等宿主推数据才亮。"""
    tab.web.init(_source())


def _eval(tab, js: str) -> bool:
    try:
        tab.web.eval(js)
        return True
    except Exception:                       # noqa: BLE001 - 页面刚关就静默
        return False


def show(tab, data_json: str) -> bool:
    """亮收藏夹浮层并推一份数据（空对象只亮骨架，应用页随后会补一次 render）。"""
    return _eval(tab, "window.__gardenBm && window.__gardenBm.render(%s);"
                 % (data_json or "{}"))


def hide(tab) -> bool:
    return _eval(tab, "window.__gardenBm && window.__gardenBm.close();")


def history_show(tab, data_json: str) -> bool:
    """亮历史浮层：数据（entries + limits）由应用页推下来，页面只画。"""
    return _eval(tab, "window.__gardenHistory && window.__gardenHistory.render(%s);"
                 % (data_json or "{}"))


def history_hide(tab) -> bool:
    return _eval(tab, "window.__gardenHistory && window.__gardenHistory.close();")


def fav_show(tab, data_json: str) -> bool:
    """亮「收藏至」卡片（星标面板）：位置与名单都由应用页算好推下来。"""
    return _eval(tab, "window.__gardenFav && window.__gardenFav.open(%s);"
                 % (data_json or "{}"))


def fav_hide(tab) -> bool:
    return _eval(tab, "window.__gardenFav && window.__gardenFav.close();")


def plugin_show(tab, data_json: str) -> bool:
    """亮「插件管理」浮层：状态由宿主算好推下来（与应用页弹层不同，网页不动）。"""
    return _eval(tab, "window.__gardenPlugin && window.__gardenPlugin.open(%s);"
                 % (data_json or "{}"))


def plugin_state(tab, data_json: str) -> bool:
    """偏好变了只重画已开的面板，不重新 open——工具栏图标点一下不该弹窗。"""
    return _eval(tab, "window.__gardenPlugin && window.__gardenPlugin.state(%s);"
                 % (data_json or "{}"))


def plugin_menu(tab, x, y) -> bool:
    """顶栏翻译图标右键：把语种菜单画进网页里（盖得住网页，又不压掉网页）。"""
    return _eval(tab, "window.__gardenPlugin && window.__gardenPlugin.menuAt(%s, %s);"
                 % (as_float(x), as_float(y)))
