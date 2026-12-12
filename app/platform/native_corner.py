"""原生窗口的圆角 region：防抖、贴椭圆角、最大化时退回矩形。

从 native_host.py 拆出的 mixin，只挪结构不改行为。这组方法只碰 self.root / hwnd /
scale / _corner_key / _corner_job，与窗口其余逻辑解耦。

圆角 region 的重贴延时（ms）。拖拽缩放时窗口尺寸每帧都变，而 Tk 会把同一窗口
的 <Configure> 合并/延后处理：**在缩放中途逐帧贴 region，会停在某个中间尺寸上**
（窗口继续变大、region 没变，右/下半截被裁掉，内容看起来「挤在左上、右下露桌面」，
右上角的最大化/关闭按钮还会被裁到窗口外）。所以缩放期间不贴，等尺寸停稳 140ms
再按真实窗口尺寸贴一次。**但放大时不能把旧的小 region 留在窗口上**：Windows 会
按旧 region 裁掉长出去的右/下半截，表现正好是「拉出去一段、窗口不跟手，停稳后
突然变大」；`NativeHost.on_configure` 在尺寸变大的那一帧先 `drop_corner()` 撤掉
旧 region，缩小则保留（旧 region 比新窗口大，不会裁）等停稳再贴。
"""

from __future__ import annotations

from app.config import CONFIG
from app.platform import win_shape

CORNER_DEBOUNCE_MS = 140


class NativeCornerMixin:
    """窗口圆角：防抖重贴 + 最大化退回矩形。宿主需提供 root / hwnd / scale。"""

    def schedule_corner(self, delay: int = CORNER_DEBOUNCE_MS) -> None:
        """等尺寸停稳再贴 region（拖拽缩放期间一个都不贴）。

        不能在这里直接贴：Tk 对同一窗口的 <Configure> 会合并/延后，缩放拖拽时
        逐帧 SetWindowRgn 很容易停在中间尺寸上，留下一个比窗口小的 region，
        右/下半截就被裁掉。防抖到最后一帧，再用 GetWindowRect 的真实尺寸贴。
        """
        if self._corner_job is not None:
            try:
                self.root.after_cancel(self._corner_job)
            except Exception:                     # noqa: BLE001 - 窗口已销毁时忽略
                pass
            self._corner_job = None
        self._corner_job = self.root.after(delay, self._apply_corner_now)

    def _apply_corner_now(self) -> None:
        self._corner_job = None
        width, height = win_shape.window_size(self.hwnd)
        if width <= 0 or height <= 0:                 # 拿不到就用 Tk 的尺寸兜底
            width, height = self.root.winfo_width(), self.root.winfo_height()
        self.apply_corner(width, height)

    def apply_corner(self, width: int, height: int) -> None:
        """窗口圆角：贴一条与顶栏 logo 圆角同心的椭圆角 region（几何见 win_shape）。

        宽高是物理像素（GetWindowRect / winfo_width 都是），配置里的半径是 CSS px，
        只有半径需要乘 DPI 系数。最大化时清掉 region——否则四角会啃进屏幕边。
        """
        rx_css, ry_css = self._corner_css()
        if not self.hwnd or rx_css <= 0 or ry_css <= 0:
            return
        if self._zoomed():
            self.drop_corner()
            return
        rx = max(1, int(round(rx_css * self.scale)))
        ry = max(1, int(round(ry_css * self.scale)))
        key = (int(width), int(height), rx, ry)
        if key == self._corner_key:          # 尺寸没变就不重贴
            return
        ok = win_shape.apply_round(self.hwnd, int(width), int(height), rx, ry)
        if not ok:
            # 贴失败必须退回矩形：旧 region 比新窗口小的话，窗口右/下会被裁掉，
            # 表现为「内容挤在左上、右下露出桌面」——这比没有圆角严重得多。
            win_shape.clear(self.hwnd)
        # 没贴上就别记 key，下一次还能重试
        self._corner_key = key if ok else None

    def drop_corner(self) -> None:
        """恢复矩形：最大化和「关圆角」都走这里。"""
        if self._corner_job is not None:
            try:
                self.root.after_cancel(self._corner_job)
            except Exception:                     # noqa: BLE001
                pass
            self._corner_job = None
        if self._corner_key is None:
            return
        self._corner_key = None
        win_shape.clear(self.hwnd)

    def refresh_corner(self) -> None:
        """窗口 map 之后按真实尺寸重贴一次：未 map 时 SetWindowRgn 可能不生效。"""
        self._corner_key = None
        self.schedule_corner(0)

    @staticmethod
    def _corner_css() -> tuple[float, float]:
        corner = CONFIG["window"].get("corner") or {}
        return float(corner.get("x") or 0), float(corner.get("y") or 0)

    def _zoomed(self) -> bool:
        try:
            return self.root.state() == "zoomed"
        except Exception:                    # noqa: BLE001 - overrideredirect 下 state 不一定可用
            return False
