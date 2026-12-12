"""无边框窗口的圆角：算一条 region 贴到窗口上。

为什么不走 DWM：Tk 的 overrideredirect 窗口（WS_POPUP）拿不到系统圆角，
`DWMWA_WINDOW_CORNER_PREFERENCE` 也只给固定的 8px，改不了半径。
窗口要和顶栏 logo 的圆角同心，只能自己按椭圆角裁。

几何口径（与 web/css/layout.css 对齐，改那边要同步这里）：
    .topbar { padding: 8px 16px }
    原口径 .tb-brand .logo { 22×22, border-radius:6 }
        ⇒ logo 左上角圆心在 (16+6, 8+6) = (22, 14)
        ⇒ 窗口左上角取 rx=22 ry=14 的椭圆角，两个圆心重合，弧线与 logo 圆角平行
        （两条边到 logo 的间隙 16/8 不等，用椭圆角才能让两个圆心重合；正圆做不到。）

    2026-11-14 傍晚：顶栏一度换成无底板的 SVG 像素花（没有 6px 圆角外框，上面那个
    圆心不存在了），当晚按用户要求换回带底板的图标，尺寸 22→24（见 .tb-brand .logo）。
    实测 logo 盒是 (16, 11.5) 24×24 —— 顶栏实际高 48.5px（被 tab 和搜索框撑起来，
    不由这里决定），垂直居中后比设计稿口径的 y=8 低了 3.5px。也就是说「椭圆圆心与
    图标圆角圆心重合」只在 padding 8 的理论口径下成立，实拍差 3px 上下；这不影响裁剪：
    x=16 处椭圆弧落到 y≈0.53，图标从 y=11.5 才开始，全程不切。rx=22 / ry=14 沿用未重算。
    再动 logo 尺寸或顶栏内边距时，这里重新算一遍。

代价：SetWindowRgn 是二值裁剪，边缘没有抗锯齿。半径 22/14 在深色窗口上
贴到浅色桌面时才看得出来，属于可以接受的范围；真要抗锯齿得换 DirectComposition，
不是这一层的活。
"""

from __future__ import annotations

import logging
import math

logger = logging.getLogger(__name__)

GA_ROOT = 2
_WINDING = 2          # 四条弧同向绕行，否则奇数环会被挖成洞

_ctypes_api = None    # (ctypes, user32, gdi32)，原型只设一次


def _api():
    """取 ctypes 与两个 DLL，顺便把原型固定下来（不设原型时 64 位句柄会被截断）。"""
    global _ctypes_api
    if _ctypes_api is not None:
        return _ctypes_api
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    user32.GetAncestor.restype = wintypes.HWND
    user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
    user32.SetWindowRgn.restype = ctypes.c_int
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.GetWindowRect.restype = wintypes.BOOL
    gdi32.CreatePolygonRgn.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi32.CreatePolygonRgn.restype = wintypes.HRGN
    _ctypes_api = (ctypes, user32, gdi32)
    return _ctypes_api


def _root(hwnd: int) -> int:
    """Tk 的 winfo_id 可能是子窗口，region 要贴到顶层外壳上。"""
    _, user32, _ = _api()
    return int(user32.GetAncestor(int(hwnd), GA_ROOT) or hwnd)


def _point_array(xs, ys):
    import ctypes

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    return (POINT * len(xs))(*[POINT(int(x), int(y)) for x, y in zip(xs, ys)])


def _arc(center, radii, start_deg: float, end_deg: float, seg: int = 16):
    """椭圆弧采样（角度沿屏幕坐标，y 向下），含两端点。"""
    cx, cy = center
    rx, ry = radii
    out = []
    for i in range(seg + 1):
        a = math.radians(start_deg + (end_deg - start_deg) * i / seg)
        out.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    return out


def window_size(hwnd: int) -> tuple[int, int]:
    """当前顶层窗口的物理宽高（GetWindowRect）。拿不到返回 (0, 0)。

    region 必须以窗口的**真实尺寸**为准：Tk 的 <Configure> 在拖拽缩放时会被
    合并/延后，用它算出來的尺寸可能落后于窗口实际大小，region 一旦比窗口小，
    右/下半截就被裁掉。
    """
    if not hwnd:
        return (0, 0)
    try:
        ctypes, user32, _ = _api()
        from ctypes import wintypes

        r = wintypes.RECT()
        if not user32.GetWindowRect(_root(hwnd), ctypes.byref(r)):
            return (0, 0)
        return (int(r.right - r.left), int(r.bottom - r.top))
    except (AttributeError, OSError) as exc:
        logger.debug("读取窗口尺寸失败：%s", exc)
        return (0, 0)


def _outline(w: int, h: int, rx: int, ry: int, seg: int = 16):
    """顺时针取一圈点：上边 → 右上 → 右 → 右下 → 下 → 左下 → 左 → 左上。"""
    rx = max(1.0, min(float(rx), w / 2.0))
    ry = max(1.0, min(float(ry), h / 2.0))
    pts = [(rx, 0.0)]
    pts += _arc((w - rx, ry), (rx, ry), -90, 0, seg)          # 右上
    pts += _arc((w - rx, h - ry), (rx, ry), 0, 90, seg)       # 右下
    pts += _arc((rx, h - ry), (rx, ry), 90, 180, seg)         # 左下
    pts += _arc((rx, ry), (rx, ry), 180, 270, seg)            # 左上
    return pts


def apply_round(hwnd: int, width: int, height: int, rx: int, ry: int) -> bool:
    """把窗口裁成椭圆角矩形。width/height/rx/ry 都是**物理像素**。"""
    if not hwnd or width <= 0 or height <= 0 or rx <= 0 or ry <= 0:
        return False
    try:
        ctypes, user32, gdi32 = _api()
        pts = _outline(width, height, rx, ry)
        arr = _point_array([p[0] for p in pts], [p[1] for p in pts])
        hrgn = gdi32.CreatePolygonRgn(ctypes.byref(arr), len(pts), _WINDING)
        if not hrgn:
            logger.warning("创建窗口 region 失败")
            return False
        # bRedraw=TRUE；region 交给系统所有，不要再 DeleteObject
        return bool(user32.SetWindowRgn(_root(hwnd), hrgn, True))
    except (AttributeError, OSError) as exc:
        logger.warning("窗口圆角失败：%s", exc)
        return False


def clear(hwnd: int) -> bool:
    """去掉 region，恢复矩形（最大化时必须去掉，否则四角会啃进屏幕边）。"""
    if not hwnd:
        return False
    try:
        _, user32, _ = _api()
        user32.SetWindowRgn(_root(hwnd), None, True)
        return True
    except (AttributeError, OSError) as exc:
        logger.debug("清除窗口 region 失败：%s", exc)
        return False
