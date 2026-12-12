"""WebView2 首帧底色：把导航前/销毁瞬间的白色表面换成深灰。

tkwebview 不暴露背景色，但 webview 库的 BROWSER_CONTROLLER 原生句柄就是
ICoreWebView2Controller，可以直接改 DefaultBackgroundColor。

虚表槽位是本机 WebView2 实测出来的：26 是 get_DefaultBackgroundColor（往入参
指针里写值），27 才是 put_DefaultBackgroundColor。槽位写错会把颜色值当指针，
报 access violation，所以调用点必须兜异常。

控制器是异步就绪的：刚拿到 TkWebview 时句柄可能还是空的，这里短轮询重试。
"""

from __future__ import annotations

import ctypes
import logging
import os
import tkinter as tk

from app.config import CONFIG

logger = logging.getLogger(__name__)

BROWSER_CONTROLLER = 2
GET_DEFAULT_BACKGROUND = 26
PUT_DEFAULT_BACKGROUND = 27
RETRY_MS = 50
RETRY_TRIES = 40

# 外部拖放的坐标单位：WebView2 把 OLE 送上来的**物理像素**直接塞进 clientX/clientY，
# 而 DOM 一律按 CSS 像素解释。150% 缩放下落点整体右下偏 1.5 倍，树宽 264px 时
# x 超过 149 就落到树外 → 判「无落点」→ dropEffect 置 none → 松手连 drop 都不发
# （实测：88 条 dragenter/dragover 里 0 条 drop）。每个新文档里声明一次，
# 页面据此用 screenX/dpr 折回 CSS，见 web/js/components/attachdrop.js::pointOf。
DRAG_UNIT_JS = "window.__dgDragUnit='physical';"


class _Color(ctypes.Structure):
    """COREWEBVIEW2_COLOR：四个字节按 A/R/G/B 排列。"""

    _fields_ = [("a", ctypes.c_ubyte), ("r", ctypes.c_ubyte),
                ("g", ctypes.c_ubyte), ("b", ctypes.c_ubyte)]


def _color() -> _Color:
    value = CONFIG["window"]["loading_background"].lstrip("#")
    return _Color(255, int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def loading_hex() -> str:
    """首帧底色（`#RRGGBB`）。Runtime 环境变量与容器底漆共用这一处来源。"""
    return CONFIG["window"]["loading_background"]


# WebView2 的出厂表漆是白的，而 API 设色（`put_DefaultBackgroundColor`）管不住
# 控制器就绪之前的那一帧。微软文档原话：设色可能仍留一次白闪，**改用环境变量
# 才能解决**。环境变量在 Runtime 创建环境那一刻生效、只读一次，所以必须在第一块
# WebView2 创建之前设好。
#
# 值必须是 8 位 `AARRGGBB`：少于 8 位会被补 `00` 前缀 → 全透明，等于没设，
# 而且不报错（白闪照旧，只是没人知道为什么）。
ENV_BACKGROUND = "WEBVIEW2_DEFAULT_BACKGROUND_COLOR"
_env_set = False


def ensure_env() -> None:
    """把首帧底色交给 Runtime（见 `ENV_BACKGROUND` 的说明）。

    幂等：多个调用点、多次建 WebView2 都只写一次 env。外部已经显式指定时不覆盖
    ——调试时想临时换色，设环境变量就够，不必改代码。
    """
    global _env_set
    if _env_set:
        return
    _env_set = True
    if os.environ.get(ENV_BACKGROUND):
        return
    value = loading_hex().lstrip("#")
    if len(value) != 6:
        logger.warning("loading_background 不是 6 位色值，跳过首帧底色：%s", value)
        return
    os.environ[ENV_BACKGROUND] = f"FF{value.upper()}"


def is_alive(web) -> bool:
    """这块 WebView2 还在不在。

    `destroy_web` 会把 `pwebview` 置 None；tkwebview 自己的 destroy 在出错时
    不会置（所以那边才要替它置）。延时重试链（本模块的 `paint`、事件模块的
    `install`）每 50ms 摸一次句柄，标签关掉之后仍会跑到——不先问一句就直接
    `get_native_handle`，等于拿失效指针往 dll 里塞。
    """
    view = getattr(web, "webview", None)
    ptr = getattr(view, "pwebview", None) if view is not None else None
    if ptr is None:
        return False
    value = getattr(ptr, "value", ptr)
    return value is not None and value != 0


def _put(web, color: _Color) -> bool:
    """改 WebView2 默认底色；控制器还没建好或槽位不符时返回 False。

    返回 True 也用于「这块已经没了」——`paint` 见 True 就收链，不再往下摸。
    """
    if not is_alive(web):
        return True
    try:
        handle = web.webview.get_native_handle(BROWSER_CONTROLLER)
    except Exception as exc:                       # noqa: BLE001 - 拿不到就退回默认表面
        logger.debug("取 WebView2 控制器失败：%s", exc)
        return False
    if not handle:
        return False
    table = ctypes.cast(ctypes.c_void_p(handle),
                        ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    call = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, _Color)(
        table[PUT_DEFAULT_BACKGROUND])
    try:
        return call(handle, color) == 0
    except OSError as exc:                         # noqa: BLE001 - 槽位不符时把颜色当指针
        logger.debug("设置 WebView2 底色失败：%s", exc)
        return False


def paint(root, web, tries: int = 0) -> None:
    """控制器就绪后再改底色；最多重试 RETRY_TRIES 次，窗口销毁后静默结束。"""
    if not is_alive(web):
        return
    if _put(web, _color()) or tries >= RETRY_TRIES:
        return
    try:
        root.after(RETRY_MS, lambda: paint(root, web, tries + 1))
    except tk.TclError:
        pass


def create(root, master):
    """建一块 TkWebview，并在导航前把首帧底色刷成深灰。"""
    import tkwebview

    ensure_env()                     # 必须在第一块 WebView2 建起来之前
    from app.platform import ndm_extension
    ndm_extension.install()          # 扩展启动参数也必须在建环境之前设好
    web = tkwebview.TkWebview(master=master)
    paint(root, web)
    return web


def declare_drag_unit(web) -> bool:
    """给页面留一条旁证：外部拖放送进来的坐标是物理像素。

    这不是页面认落点的依据——attachdrop.js 每次都拿 clientX 和 screenX 互校，
    自己判宿主属于哪种口径。这条只在一种情况下用得上：光标贴着窗口左上边，
    两个来源的差值缩进容差以内，光看数值判不出来。所以写错也不至于全错，
    写不上也不影响正常拖动。

    必须走 init（AddScriptToExecuteOnDocumentCreated）：页面第一帧就要有这个值，
    晚于导航再补就只剩「第一次拖放用不上」。
    """
    if web is None:
        return False
    try:
        web.init(DRAG_UNIT_JS)
        return True
    except Exception as exc:                       # noqa: BLE001 - 声明失败只影响贴边那一档
        logger.warning("拖放坐标单位声明失败：%s", exc)
        return False
