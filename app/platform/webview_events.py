"""内置浏览器的两个 WebView2 事件：新窗口拦截 + 文档标题。

新窗口不拦的后果（用户实测）：搜索引擎的结果链接几乎都是 `_blank`，一点就交给
系统默认浏览器，还自带最大化——内置浏览器等于形同虚设。拦下来之后地址交给宿主
另开一个标签（见 browser_tabs.py），这才是浏览器该有的样子。

标题为什么要走 COM 而不是注入脚本：`document.title` 常在 load 之后才被页面改写
（视频站的「(3) 标题」、SPA 路由切换），脚本只在导航那一刻读一次就会停在旧值。
DocumentTitleChanged 是 Chromium 自己发的，跟着页面走。

tkwebview 的 webview.dll 不暴露这些钩子（导出表里只有 create/navigate/eval
等 22 个符号），所以沿用 webview_surface 的路数直接摸 COM 虚表。槽位不是猜的：
按微软官方 IDL 生成的绑定（webview2-com-sys 0.38 的 *_Vtbl 字段序，
IUnknown 占 0-2）数出来——

    ICoreWebView2Controller::CoreWebView2                25
    ICoreWebView2::add_NewWindowRequested                44
    ICoreWebView2::add_DocumentTitleChanged              46
    ICoreWebView2::DocumentTitle                         48
    ICoreWebView2NewWindowRequestedEventArgs::Uri         3
    ICoreWebView2NewWindowRequestedEventArgs::SetHandled  6
    ICoreWebView2NewWindowRequestedEventArgs::IsUserInitiated 8

IID 同样取自那份绑定的 define_interface! 常量，抄错会以 E_NOINTERFACE 收场：
本机就踩过把 72227ef9… 当成 ICoreWebView2，QI 全否，一度误判成「这块句柄不是
WebView2 对象」。正确值——

    ICoreWebView2               76eceacb-0462-4d94-ac83-423a6793775e
    ICoreWebView2Controller     4d00c0d1-9434-4eb6-8078-8697a560334f

拿到 core 之后还要用 IID 做一次 QueryInterface 自证：问不通就当作「控制器还
没就绪」，绝不硬调下一个槽——越界调用是 access violation，探测时真把进程崩过
（segfault）。

线程闸门与宿主一致：Invoke 在 UI 线程上派发，读完只入队，动作由 Tk 主线程的
pump 执行。每个标签一对事件对象，`_KEEP` 得一直持有（COM 回调认的是裸地址，
Python 侧一回收就是野指针）；闭包只捕获标签 id 与宿主，不捕获标签本身，
所以关掉标签时那块 WebView2 照样能回收，留下的只是百来字节的事件壳。
"""

from __future__ import annotations

import ctypes
import logging
import tkinter as tk

from app.platform.browser_url import popup_url
from app.platform.webview_surface import is_alive

logger = logging.getLogger(__name__)

BROWSER_CONTROLLER = 2
CTRL_GET_CORE = 25
CORE_ADD_NEWWINDOW = 44
CORE_ADD_TITLE = 46
CORE_GET_TITLE = 48
ARGS_GET_URI = 3
ARGS_PUT_HANDLED = 6
ARGS_IS_USER_INITIATED = 8
IID_CORE = "76eceacb-0462-4d94-ac83-423a6793775e"

RETRY_MS = 50
RETRY_TRIES = 40

c = ctypes


class _Guid(c.Structure):
    _fields_ = [("l", c.c_uint32), ("w1", c.c_uint16), ("w2", c.c_uint16),
                ("b", c.c_ubyte * 8)]


_QI = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(_Guid), c.POINTER(c.c_void_p))
_GET_OUT = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(c.c_void_p))
_RELEASE = c.WINFUNCTYPE(c.c_ulong, c.c_void_p)
_ADD = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.c_void_p, c.POINTER(c.c_longlong))
_GET_TEXT = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(c.c_wchar_p))
_PUT_BOOL = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.c_int)
_GET_BOOL = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(c.c_int))
_H_QI = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.c_void_p, c.POINTER(c.c_void_p))
_H_REF = c.WINFUNCTYPE(c.c_ulong, c.c_void_p)
_H_INVOKE = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.c_void_p, c.c_void_p)


def _guid(text: str) -> _Guid:
    raw = text.replace("-", "")
    return _Guid(int(raw[0:8], 16), int(raw[8:12], 16), int(raw[12:16], 16),
                 (c.c_ubyte * 8)(*[int(raw[i:i + 2], 16)
                                   for i in range(16, 32, 2)]))


def _vtbl(obj: int):
    return c.cast(c.c_void_p(obj),
                 c.POINTER(c.POINTER(c.c_void_p))).contents


def _call(proto, obj: int, slot: int, *args):
    """按官方槽位调用；异常（越界、类型不符）一律当失败，不外抛。"""
    try:
        return proto(_vtbl(obj)[slot])(obj, *args)
    except (OSError, TypeError, ValueError):
        logger.debug("COM 槽位 %d 调用失败", slot)
        return None


def _query(obj: int, text: str) -> int:
    want = _guid(text)
    out = c.c_void_p()
    hr = _call(_QI, obj, 0, c.byref(want), c.byref(out))
    return out.value if hr == 0 else 0


def _release(obj: int) -> None:
    if obj:
        _call(_RELEASE, obj, 2)              # IUnknown::Release：借来的引用还回去


# ---------------- 最小 COM 事件对象：IUnknown + Invoke ----------------
class _Object(c.Structure):
    _fields_ = [("lpVtbl", c.POINTER(c.POINTER(c.c_void_p))),
                ("payload", c.py_object)]


_KEEP: list = []


def _h_qi(this, riid, out):
    out[0] = this
    return 0


def _h_ref(this):
    return 1


def _payload(this) -> object:
    try:
        return _Object.from_address(this).payload
    except (OSError, ValueError):
        return None


def _user_initiated(args) -> bool:
    """是不是用户点出来的。读不到就当真——宁可多开一个标签，也不能留「点了没反应」。

    判得出 False 的那些是页面自己定时 window.open（广告弹窗居多）：一律 Handle 掉
    不给开，也不导航——否则用户在笔记标签里干活会被莫名拽回浏览器。
    """
    val = c.c_int(1)
    if _call(_GET_BOOL, args, ARGS_IS_USER_INITIATED, c.byref(val)) != 0:
        return True
    return bool(val.value)


def _h_popup(this, sender, args):
    emit = _payload(this)
    if not args:
        return 0
    uri = popup_url(_read_text(args, ARGS_GET_URI)) if _user_initiated(args) else ""
    _call(_PUT_BOOL, args, ARGS_PUT_HANDLED, 1)        # 置了就不再开新窗
    if uri and emit:
        emit(uri)
    return 0


def _h_title(this, sender, args):
    """标题事件的 sender 就是 ICoreWebView2 本身，直接从它身上读槽 48。"""
    emit = _payload(this)
    if sender and emit:
        emit(_read_text(sender, CORE_GET_TITLE))
    return 0


def _read_text(obj: int, slot: int) -> str:
    """读一个 LPWSTR 属性并把 COM 分配的内存还回去（不还就是每次导航漏一份）。"""
    text = c.c_wchar_p()
    if _call(_GET_TEXT, obj, slot, c.byref(text)) != 0:
        return ""
    value = text.value or ""
    try:
        c.windll.ole32.CoTaskMemFree(c.cast(text, c.c_void_p))
    except OSError:                          # noqa: E501 - 释放失败只是漏一点内存
        pass
    return value


def _sink(invoke, payload) -> int:
    query = _H_QI(_h_qi)
    reference = _H_REF(_h_ref)
    callback = _H_INVOKE(invoke)           # thunk 必须随 sink 存活，否则第二次回调就是野指针
    vtbl = (c.c_void_p * 4)(
        c.cast(query, c.c_void_p).value,
        c.cast(reference, c.c_void_p).value,
        c.cast(reference, c.c_void_p).value,
        c.cast(callback, c.c_void_p).value)
    obj = _Object(c.cast(vtbl, c.POINTER(c.POINTER(c.c_void_p))), payload)
    _KEEP.extend([query, reference, callback, vtbl, obj])
    return c.addressof(obj)


def _core_handle(web) -> int:
    """控制器槽 25 → ICoreWebView2，并用官方 IID 自证；对不上就当作还没就绪。"""
    if not is_alive(web):
        return 0
    try:
        ctrl = web.webview.get_native_handle(BROWSER_CONTROLLER)
    except Exception as exc:                 # noqa: BLE001 - 窗口已销毁时静默
        logger.debug("取 WebView2 控制器失败：%s", exc)
        return 0
    if not ctrl:
        return 0
    out = c.c_void_p()
    if _call(_GET_OUT, ctrl, CTRL_GET_CORE, c.byref(out)) != 0 or not out.value:
        return 0
    core = _query(out.value, IID_CORE)
    _release(out.value)
    return core or 0


def _add(core: int, slot: int, handle: int) -> bool:
    token = c.c_longlong(0)
    return _call(_ADD, core, slot, handle, c.byref(token)) == 0


def _hook(core: int, hooks: dict) -> bool:
    ok = True
    for key, slot, invoke in (("popup", CORE_ADD_NEWWINDOW, _h_popup),
                              ("title", CORE_ADD_TITLE, _h_title)):
        emit = hooks.get(key)
        if emit:
            ok = _add(core, slot, _sink(invoke, emit)) and ok
    return ok


def install(root, web, hooks: dict, tries: int = 0) -> bool:
    """给一块浏览器层挂事件；控制器异步就绪，短轮询重试。

    hooks 认两个键：`popup(uri)` 收新窗口请求、`title(text)` 收文档标题，
    缺哪个就不挂哪个。全挂不上就退回默认行为（_blank 跳外部浏览器、标签只显
    网址）并告警——功能降级，不崩应用。
    """
    core = _core_handle(web)
    if core:
        ok = _hook(core, hooks)
        _release(core)
        if ok:
            logger.info("浏览器事件已挂上（新窗口槽 %d / 标题槽 %d）",
                        CORE_ADD_NEWWINDOW, CORE_ADD_TITLE)
            return True
    if not is_alive(web):
        return False                      # 标签已经关了，别再把重试链排下去
    if tries >= RETRY_TRIES:
        logger.warning("浏览器事件未生效：_blank 仍会跳外部浏览器，标签拿不到标题")
        return False
    try:
        root.after(RETRY_MS, lambda: install(root, web, hooks, tries + 1))
    except tk.TclError:
        pass
    return False


def available(web) -> bool:
    """只探测不挂：给单测和排查用（本机 WebView2 是否认这套槽位）。"""
    return bool(_core_handle(web))