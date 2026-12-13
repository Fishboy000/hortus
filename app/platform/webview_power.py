"""隐藏的 WebView2 少占内存：内存目标档位（`ICoreWebView2_19`）。

为什么不是 `TrySuspend`：它要求 controller 的 `IsVisible` 先置 FALSE，否则直接
`E_INVALID_STATE`；而我们的标签是「层层盖住 / `place_forget`」不是真隐藏，这条前提
守不住。`MemoryUsageTargetLevel` 不要求可见性、脚本照常跑、连接不断，正对
「切走但还在放歌 / 轮询」这条设计（见模块手册 §四）。两条不要混用，文档明说。

槽位不是猜的：从 nuget 上 `Microsoft.Web.WebView2 1.0.2903.40` 的 `WebView2.h`
按接口声明顺序逐槽累加得出（`get` 119 / `put` 120、`_19` 的 IID 见下）；同一份头文件
推出的 `get/put_DefaultBackgroundColor` = 26/27，与 `webview_surface` 里实测过的
槽位对得上，所以这套算法本身是对的。

调用点照样兜异常：控制器是异步就绪的，标签也可能已经不在了。
"""

from __future__ import annotations

import ctypes
import logging
import uuid

from app.platform.webview_surface import is_alive

logger = logging.getLogger(__name__)

BROWSER_CONTROLLER = 2
GET_CORE_WEBVIEW = 25            # ICoreWebView2Controller::get_CoreWebView2
IID_CORE_WEBVIEW2_19 = "{6921f954-79b0-437f-a997-c85811897c68}"
GET_MEMORY_LEVEL = 119           # ICoreWebView2_19::get_MemoryUsageTargetLevel
PUT_MEMORY_LEVEL = 120           # ICoreWebView2_19::put_MemoryUsageTargetLevel

LEVEL_NORMAL = 0
LEVEL_LOW = 1


class _GUID(ctypes.Structure):
    """COM 的 GUID：前三段小端，末段是字节数组。"""

    _fields_ = [("data1", ctypes.c_uint32), ("data2", ctypes.c_uint16),
                ("data3", ctypes.c_uint16), ("data4", ctypes.c_ubyte * 8)]


def _guid(text: str) -> _GUID:
    value = uuid.UUID(text.strip("{}"))
    raw = value.bytes_le
    return _GUID.from_buffer_copy(raw)


def _table(handle: int):
    """对象指针 → 虚表。槽位都按 IUnknown 占 0-2 之后的绝对下标算。"""
    return ctypes.cast(ctypes.c_void_p(handle),
                       ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents


def _controller(web):
    """拿到 controller 指针；块没了或还没就绪返回 None。"""
    if not is_alive(web):
        return None
    try:
        return web.webview.get_native_handle(BROWSER_CONTROLLER)
    except Exception as exc:                       # noqa: BLE001 - 句柄拿不到就当没有
        logger.debug("取 WebView2 控制器失败：%s", exc)
        return None


def _core(handle: int):
    """controller → CoreWebView2 指针（`get_CoreWebView2` 是 out 参数）。"""
    call = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                              ctypes.POINTER(ctypes.c_void_p))(
        _table(handle)[GET_CORE_WEBVIEW])
    out = ctypes.c_void_p()
    if call(handle, ctypes.byref(out)) != 0 or not out.value:
        return None
    return out.value


def _level_iface(core: int):
    """CoreWebView2 → ICoreWebView2_19（旧运行时没有这层接口就返回 None）。"""
    query = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                               ctypes.POINTER(_GUID),
                               ctypes.POINTER(ctypes.c_void_p))(_table(core)[0])
    out = ctypes.c_void_p()
    iid = _guid(IID_CORE_WEBVIEW2_19)
    if query(core, ctypes.byref(iid), ctypes.byref(out)) != 0 or not out.value:
        return None
    return out.value


def get_level(web):
    """当前档位（0 正常 / 1 省内存）；拿不到就 None。"""
    handle = _controller(web)
    if not handle:
        return None
    core = _core(handle)
    if not core:
        return None
    iface = _level_iface(core)
    if not iface:
        return None
    call = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                              ctypes.POINTER(ctypes.c_int))(
        _table(iface)[GET_MEMORY_LEVEL])
    level = ctypes.c_int(-1)
    try:
        if call(iface, ctypes.byref(level)) != 0:
            return None
    except OSError as exc:                         # noqa: BLE001 - 槽位不符时兜住
        logger.debug("读 WebView2 内存档位失败：%s", exc)
        return None
    return level.value if level.value in (LEVEL_NORMAL, LEVEL_LOW) else None


def set_level(web, low: bool) -> bool:
    """把这块 WebView2 调成省内存 / 恢复正常；成不成看返回。

    先读一次再写：读不到（运行时太旧、接口对不上、块已销毁）就什么都不做——
    这是「槽位算错也别把进程送走」的那道闸。
    """
    want = LEVEL_LOW if low else LEVEL_NORMAL
    now = get_level(web)
    if now is None or now == want:
        return now == want
    handle = _controller(web)
    core = _core(handle) if handle else None
    iface = _level_iface(core) if core else None
    if not iface:
        return False
    call = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int)(
        _table(iface)[PUT_MEMORY_LEVEL])
    try:
        return call(iface, want) == 0
    except OSError as exc:                         # noqa: BLE001 - 槽位不符
        logger.debug("设置 WebView2 内存档位失败：%s", exc)
        return False


SLEEP_MS = 60000                 # 藏够一分钟才值得降档：来回切不该惊动 COM


class TabSleepMixin:
    """谁该睡、谁该醒：`place()` 末尾跟一遍，`close()` 里撤表。

    标签集合、档位表 `_levels` 与待睡表 `_sleep_jobs` 都由 `BrowserTabs` 持有；档位
    只有五个值——缺省（没睡）/ `pending`（排了）/ `low` / `normal` / `off`（这台机器
    降不了，记下来不再问）。为什么不暂停页面、槽位怎么来的，见本模块顶部。
    """

    def _power_follow(self) -> None:
        """亮着的立刻回正常档，藏起来的到点转省内存。"""
        for tab in self.tabs:
            if tab.id == self.active:
                self._wake(tab)
            else:
                self._sleep_later(tab)

    def _wake(self, tab) -> None:
        """正在看的这块：撤销待睡、已经睡了就立刻叫回来。"""
        self._cancel_sleep(tab.id)
        if self._levels.get(tab.id) != "low":
            return                         # 没睡过就别白跑一趟 COM
        if set_level(tab.web, low=False):
            self._levels[tab.id] = "normal"

    def _sleep_later(self, tab) -> None:
        """藏起来的这块排一次「到点睡觉」；排过就不再排。"""
        if self._levels.get(tab.id) in ("pending", "low", "off"):
            return
        after = getattr(self.host.root, "after", None)
        if after is None:
            return
        self._levels[tab.id] = "pending"
        try:
            self._sleep_jobs[tab.id] = after(SLEEP_MS, lambda: self._fall_asleep(tab))
        except Exception:                  # noqa: BLE001 - 窗口已拆
            self._levels.pop(tab.id, None)

    def _fall_asleep(self, tab) -> None:
        """到点了：还藏着才降档。降不了就记「不做」，别每分钟再问一次。"""
        self._sleep_jobs.pop(tab.id, None)
        still_here = any(one is tab for one in self.tabs)
        if tab.id == self.active or not still_here:
            self._levels.pop(tab.id, None)
            return
        self._levels[tab.id] = "low" if set_level(tab.web, low=True) else "off"

    def _cancel_sleep(self, tid) -> None:
        job = self._sleep_jobs.pop(tid, None)
        if job is None:
            return
        try:
            self.host.root.after_cancel(job)
        except Exception:                  # noqa: BLE001 - 窗口已销毁时忽略
            pass
