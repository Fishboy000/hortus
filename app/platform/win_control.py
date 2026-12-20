"""frameless 窗口的拖动 / 缩放 / 控制指令（Win32 + pywebview 双路径）。

坐标口径：一律逻辑像素（= CSS px = JS 的 screenX/Y）。pywebview 的
width/height/x/y 在高 DPI 下是物理像素，与前端坐标系差一个缩放系数，
直接混用会越拖越偏——Windows 路径统一走 GetWindowRect/SetWindowPos
并按窗口 DPI 换算。非 Windows 直接用 pywebview 自带方法（无 DPI 问题）。

使用约束（前端 titlebar.js 依赖）：
- move(x, y)：只动位置；
- set_rect(x, y, w, h)：位置+尺寸一次原子设定。缩放左/上边缘必须用这个，
  分两步「先 move 再 resize」会互相覆盖导致窗口被拖走（夏蝉实测踩过的坑）。

边界夹取：位置与尺寸都会被夹在屏幕内，保证窗口永远有一部分留在屏幕上，
不会拖丢（夏蝉 set_rect 同款做法）。
"""

from __future__ import annotations

import logging
import os
import sys

from app.config import CONFIG

logger = logging.getLogger(__name__)

_WIN = sys.platform == "win32"
if _WIN:
    import ctypes
    import ctypes.wintypes as _wt

_SWP_NOSIZE = 0x0001
_SWP_NOZORDER = 0x0004
_GA_ROOT = 2                                # GetAncestor：取顶层祖先窗口
_SPI_GETWORKAREA = 0x0030                   # SystemParametersInfo：主屏工作区（扣任务栏）


class WinControl:
    """包住 pywebview window，暴露逻辑坐标系的窗口操作。"""

    def __init__(self, window):
        self._w = window
        self._hwnd = 0
        self._warned = False

    def _native_hwnd(self) -> int:
        """懒加载**顶层**窗口原生句柄（不缓存失败）。

        attach_window 在 webview.start() 之前执行，那时 window.native 还是 None
        （WinForms 窗体尚未创建）；等前端第一次真正调用 rect/move 时窗口已 shown，
        native 才可用。所以每次调用时若还没拿到就重试一次，拿到即缓存；
        不因 __init__ 时的一次失败就永久退回 pywebview 坐标分支。

        为什么非要拿顶层句柄：pywebview 的 window.resize() 在 WinForms 上不可靠——
        本机实测窗口接近屏幕上限时请求 +200 逻辑像素只长了 22 物理像素，第二次
        干脆不动；而直接 SetWindowPos 同一个窗口精确生效。缩放全靠 resize，
        所以必须绕开它。
        """
        if self._hwnd or not _WIN:
            return self._hwnd
        hwnd = self._hwnd_from_native() or self._hwnd_by_title()
        if hwnd:
            self._hwnd = hwnd
        elif not self._warned:                    # 只警告一次，避免拖动时每帧刷屏
            self._warned = True
            logger.warning("拿不到窗口原生句柄，DPI 换算退回 pywebview 坐标")
        return self._hwnd

    def _hwnd_from_native(self) -> int:
        """从 pywebview 的 native 对象取句柄。native 可能是 Form，也可能是子控件，
        统一再走一次 GetAncestor(GA_ROOT) 保证拿到的是顶层窗口。"""
        try:
            native = getattr(self._w, "native", None)
            if native is None:
                return 0
            hwnd = int(native.Handle.ToInt64())
            if not hwnd:
                return 0
            root = int(ctypes.windll.user32.GetAncestor(hwnd, _GA_ROOT) or 0)
            return root or hwnd
        except Exception:                         # noqa: BLE001 - native 形态因后端而异
            return 0

    def _hwnd_by_title(self) -> int:
        """兜底：按窗口标题找句柄，并校验 PID，避免误命中别的进程同名窗口。"""
        title = getattr(self._w, "title", "") or ""
        if not title:
            return 0
        try:
            user32 = ctypes.windll.user32
            hwnd = int(user32.FindWindowW(None, title) or 0)
            if not hwnd:
                return 0
            pid = _wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return hwnd if int(pid.value) == os.getpid() else 0
        except Exception:                         # noqa: BLE001
            return 0

    # ---------------- 查询 ----------------
    def rect(self) -> dict:
        """逻辑像素窗口矩形 {x, y, w, h, max}。

        max 一起返回：前端拖拽/缩放要知道窗口是不是处在最大化态——最大化时
        rect 是整屏尺寸，拿它当拖拽起点会把窗口挪到屏幕中间（视图偏移）。
        """
        if _WIN and self._native_hwnd():
            left, top, w, h = self._rect_logical()
            return {"x": left, "y": top, "w": w, "h": h, "max": self.maximized()}
        wd = self._w
        return {"x": int(wd.x), "y": int(wd.y),
                "w": int(wd.width), "h": int(wd.height),
                "max": self.maximized()}

    def maximized(self) -> bool:
        if _WIN and self._native_hwnd():
            return bool(ctypes.windll.user32.IsZoomed(self._native_hwnd()))
        return getattr(self._w, "state", "") == "maximized"

    # ---------------- 操作（入参一律逻辑像素） ----------------
    def move(self, x: int, y: int) -> None:
        """只挪位置，不改尺寸。"""
        x, y = self._clamp_pos(x, y, self._current_size())
        if _WIN and self._native_hwnd():
            s = self._scale()
            self._set_pos(int(round(x * s)), int(round(y * s)), None, None)
            return
        self._w.move(int(round(x)), int(round(y)))

    def set_rect(self, x: int, y: int, w: int, h: int) -> None:
        """位置 + 尺寸原子设定。缩放左/上边缘必须走这里。"""
        w, h = self._clamp_size(w, h)
        x, y = self._clamp_pos(x, y, {"w": w, "h": h})
        if _WIN and self._native_hwnd():
            s = self._scale()
            self._set_pos(int(round(x * s)), int(round(y * s)),
                          int(round(w * s)), int(round(h * s)))
            return
        self._w.move(int(round(x)), int(round(y)))
        self._w.resize(int(round(w)), int(round(h)))

    def minimize(self) -> None:
        self._w.minimize()

    def toggle_max(self) -> None:
        if self.maximized():
            self._w.restore()
        else:
            self._w.maximize()

    def close(self) -> None:
        self._w.destroy()

    # ---------------- Win32 细节 ----------------
    def _scale(self) -> float:
        try:
            dpi = ctypes.windll.user32.GetDpiForWindow(self._native_hwnd())
            return dpi / 96.0 if dpi else 1.0
        except Exception:                         # noqa: BLE001 - 老系统无此 API
            return 1.0

    def _current_size(self) -> dict:
        """只取当前尺寸（夹位置用）。不走 rect()：那会额外查一次最大化状态，
        拖动时每帧都查没必要。"""
        if _WIN and self._native_hwnd():
            _, _, w, h = self._rect_logical()
            return {"w": w, "h": h}
        return {"w": int(self._w.width), "h": int(self._w.height)}

    def _rect_logical(self) -> tuple[int, int, int, int]:
        r = _wt.RECT()
        ctypes.windll.user32.GetWindowRect(self._native_hwnd(), ctypes.byref(r))
        s = self._scale()
        return (round(r.left / s), round(r.top / s),
                round((r.right - r.left) / s), round((r.bottom - r.top) / s))

    def _set_pos(self, px: int, py: int, pw: int | None, ph: int | None) -> None:
        """物理像素 SetWindowPos；pw/ph 为 None 时尺寸不动。

        flags 语义（易错点）：给尺寸时**不能**加 SWP_NOMOVE——那会让位置被忽略，
        缩放左/上边缘时窗口就钉在原地不跟手（夏蝉 set_rect 用「位置+尺寸一起给」
        的写法，正是为此）。
        """
        flags = _SWP_NOZORDER
        if pw is None:
            flags |= _SWP_NOSIZE
        ctypes.windll.user32.SetWindowPos(self._native_hwnd(), 0, px, py, pw or 0, ph or 0, flags)

    def _clamp_size(self, w: float, h: float) -> tuple[int, int]:
        win_cfg = CONFIG.get("window", {})
        min_w = int(win_cfg.get("min_width", 900))
        min_h = int(win_cfg.get("min_height", 600))
        return max(min_w, int(round(w))), max(min_h, int(round(h)))

    def _sys_scale(self) -> float:
        """系统 DPI 缩放（拿不到窗口句柄时的兜底，与 GetDpiForWindow 同口径）。"""
        try:
            dpi = ctypes.windll.user32.GetDpiForSystem()
            return dpi / 96.0 if dpi else 1.0
        except (AttributeError, OSError):
            return 1.0

    def _screen_logical(self) -> tuple[float, float]:
        """**工作区**（已扣任务栏）的逻辑尺寸。

        用工作区而不是整屏：窗口高度的可用上限就是工作区高度，按它夹取才能保证
        底边（s 热区）始终在屏幕内点得到。原先无句柄时硬编码 (1920,1080) 是错的
        ——本机 DPI 1.5、物理 2560x1600，逻辑工作区只有 1706x1018，
        按 1920x1080 夹取会把窗口放到屏幕外面去。
        """
        if not _WIN:
            return (1280.0, 800.0)
        u = ctypes.windll.user32
        s = self._scale() if self._native_hwnd() else self._sys_scale()
        r = _wt.RECT()
        if u.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(r), 0):
            return ((r.right - r.left) / s, (r.bottom - r.top) / s)
        return (u.GetSystemMetrics(0) / s, u.GetSystemMetrics(1) / s)

    def _clamp_pos(self, x: int, y: int, size: dict) -> tuple[int, int]:
        """把窗口位置夹在屏幕内：横向至少留 80px、纵向留 60px 在屏上，防止拖丢。

        move() 与 set_rect() 用**同一条**规则——两条规则不一致时，
        「先拖到 y=-20 再缩一下」就会把窗口弹回，手感上是跳变。
        纵向不小于 0（标题栏始终留在屏幕上可抓），横向允许探出左沿，
        只要右边还留着 80px 可见（夏蝉 set_rect 同款做法）。
        size 传 {"w": .., "h": ..}；调用方给的是**目标**尺寸，缩放时用它算边界。
        """
        sw, sh = self._screen_logical()
        w = max(int(size.get("w") or 0), 1)
        x = min(max(int(x), -w + 80), int(sw - 80))
        y = min(max(int(y), 0), int(sh - 60))
        return x, y
