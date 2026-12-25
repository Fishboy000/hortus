"""pywebview 窗口创建与生命周期。

pywebview 缺失时不抛崩：记录明确错误并返回 None，由 main 决定降级（--serve-only）。

尺寸口径（重要）：
    config 里的 width/height/min_width/min_height 一律按**逻辑像素**（CSS px）写，
    与前端 getBoundingClientRect / window.innerWidth 同一口径，也与设计稿一致。
    Win32 的 CreateWindow / SetWindowPos 只认**物理像素**，所以这里统一乘 DPI 缩放
    系数后再交给 pywebview。

    不做这层换算的后果（本机实测）：系统 DPI=144（150%），窗口按 1280x820 物理像素
    创建 → 逻辑视口只有 853x547；而布局是按 1280 逻辑宽设计的（侧栏 332 + 右栏 180
    = 512，正文应得 768），正文被压到 341px，表现为"文本区随内容变窄/跳动"。
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# 应用图标（web/assets/app.ico，由 tools/make_brand_icon.py 生成）。
# 不传的话 pywebview 走 ExtractIconW(sys.executable)，任务栏 / Alt-Tab 上是
# 蓝黄双色的 pythonw.exe 图标，一眼看不出这是 Hortus。
APP_ICON = Path(__file__).resolve().parents[2] / "web" / "assets" / "app.ico"

# 任务栏认的「应用身份」。没有它，pythonw.exe 起的窗口在 Win11 任务栏上
# 一律画 Python 蛇——窗口图标设得再对也没用（见 ensure_taskbar_identity）。
APP_AUMID = "ShuziHuayuan.Garden.V2"


def _versioned_icon(icon: Path) -> Path:
    """按内容指纹复制一份图标并返回副本路径；失败就退回原路径。

    AUMID 的 IconUri 指向固定路径的话，换了图 Explorer 还会拿缓存里的旧位图；
    路径带上 md5 前缀，换图即换路径，缓存自然失效（和 tools/make_shortcut.py 同一套思路）。
    """
    import hashlib
    import shutil

    try:
        digest = hashlib.md5(icon.read_bytes()).hexdigest()[:8]
        target = icon.parent / "_shortcut" / f"app-{digest}{icon.suffix}"
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(icon, target)
        return target
    except OSError:
        return icon


def ensure_taskbar_identity(aumid: str = APP_AUMID,
                            icon: Path = APP_ICON) -> bool:
    """给进程设独立 AppUserModelID，并在 HKCU 登记它的图标，返回是否成功。

    Win11 任务栏按钮按「应用身份」取图标：pythonw.exe 起的窗口没有显式 AUMID 时，
    身份落到 pythonw.exe 上，按钮永远画 Python 蛇——实测窗口自身的 WM_GETICON
    已经是我们的叶子，按钮照样不变。设了 AUMID 并登记 IconUri 之后，任务栏才会
    去读 Hortus 的图标。

    必须在建窗之前调用（身份是进程级的，窗口已存在就不会重新归组）。
    只写 HKCU 下自己这一枚键；任何一步失败都只记 warning，绝不挡住启动。
    """
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(aumid)
    except (AttributeError, OSError) as exc:
        logger.warning("设置 AppUserModelID 失败：%s", exc)
        return False
    try:
        import winreg
        key_path = "Software\\Classes\\AppUserModelId\\" + aumid
        icon_uri = _versioned_icon(icon)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0,
                                winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "Hortus")
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(icon_uri))
    except OSError as exc:
        logger.warning("登记 AUMID 图标失败：%s", exc)
        return False
    return True


def _win32():
    """取 (user32, shcore)；非 Windows 返回 (None, None)，调用方按无换算处理。"""
    try:
        import ctypes
        return ctypes.windll.user32, ctypes.windll.shcore
    except (ImportError, AttributeError, OSError):
        return None, None


def enable_dpi_awareness() -> float:
    """声明进程为 Per-Monitor DPI Aware，返回系统 DPI 缩放系数（1.0=96 DPI）。

    不声明时系统会做 DPI 虚拟化：GetSystemMetrics / GetDpiForWindow 一律按 96 回报，
    窗口被拉伸放大、文字发虚，且这里拿不到真实的 1.5 倍系数去换算尺寸。
    已经声明过（如解释器自带 manifest）时 API 会返回失败码，忽略即可。
    """
    user32, shcore = _win32()
    if user32 is None:
        return 1.0
    try:
        # PER_MONITOR_AWARE_V2 = -4，Windows 10 1703+ 支持
        if not user32.SetProcessDpiAwarenessContext(-4):
            shcore.SetProcessDpiAwareness(2)         # PROCESS_PER_MONITOR_DPI_AWARE
    except (AttributeError, OSError):
        try:
            shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass
    try:
        dpi = user32.GetDpiForSystem()
    except (AttributeError, OSError):
        dpi = 96
    return (dpi / 96.0) if dpi else 1.0


SW_MINIMIZE = 6
GA_ROOT = 2


def minimize_window(hwnd: int) -> bool:
    """最小化指定窗口。

    无边框（overrideredirect）窗口没有系统标题栏，Tk 的 iconify 不一定生效，
    走 Win32 更可靠。hwnd 可能是子窗口，先取顶层。

    必须用 ShowWindowAsync：ShowWindow 会在调用线程上同步派发 WM_SIZE /
    WM_ACTIVATE，WebView2 的窗口过程会就此回调页面桥；ctypes 调用期间 GIL
    是释放的，回调再进 Python 就把线程状态打空（PyEval_RestoreThread 致命
    错误，0xc0000409）。异步版只把请求投进窗口消息队列，派发回到 Tk 主循环，
    那里 GIL 和线程状态都是好的。
    """
    user32, _ = _win32()
    if user32 is None:
        return False
    try:
        handle = int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd)
        show = getattr(user32, "ShowWindowAsync", None) or user32.ShowWindow
        show(handle, SW_MINIMIZE)
        return True
    except (AttributeError, OSError) as exc:
        logger.warning("最小化失败：%s", exc)
        return False


def is_minimized(hwnd: int) -> bool:
    """窗口现在是最小化吗？非 Windows / 取不到句柄一律当「没最小化」。

    无边框窗口用 `ShowWindowAsync(SW_MINIMIZE)` 最小化，Tk 的 `wm state`
    不一定跟着变，所以问 Win32 的 `IsIconic`——壁纸暂停要靠它判断「这块现在没人看」。
    """
    user32, _ = _win32()
    if user32 is None:
        return False
    try:
        handle = int(user32.GetAncestor(int(hwnd), GA_ROOT) or hwnd)
        return bool(user32.IsIconic(handle))
    except (AttributeError, OSError):
        return False


def logical_to_physical(w: int, h: int, scale: float) -> tuple[int, int]:
    """逻辑像素 → 物理像素。scale<=1 时原样返回（96 DPI 屏无换算必要）。"""
    if not scale or scale <= 1.0:
        return int(w), int(h)
    return int(round(w * scale)), int(round(h * scale))


def workarea_logical(scale: float) -> tuple[int, int]:
    """主显示器工作区（已扣任务栏）的逻辑像素尺寸。拿不到时退回 1280x800。"""
    try:
        import ctypes
        from ctypes import wintypes
        r = wintypes.RECT()
        # SPI_GETWORKAREA = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
            s = scale if scale and scale > 0 else 1.0
            return int((r.right - r.left) / s), int((r.bottom - r.top) / s)
    except (ImportError, AttributeError, OSError):
        pass
    return 1280, 800


def _resolve_sizes(cfg: dict, scale: float) -> tuple[int, int, int, int]:
    """config → (宽, 高, 最小宽, 最小高)，**一律逻辑像素**。

    这一层绝不能先乘 DPI：pywebview 6.x 的 create_window 把 width/height 当逻辑像素，
    内部再按窗口 DPI 乘一次。本机实测先乘后传会被二次放大（配置 1280x820 开出
    2564x1570 物理的窗口），顶到屏幕上限后右边与底边的缩放热区都落到屏幕外，
    表现为「右边框拉不动、高度缩不了」。

    尺寸还要夹进工作区（留 40px 余量）：窗口一出生就必须四边可见，
    否则边缘热区根本点不到。
    """
    aw, ah = workarea_logical(scale)
    w = min(int(cfg.get("width", 1280)), max(320, aw - 40))
    h = min(int(cfg.get("height", 820)), max(240, ah - 40))
    mw = min(int(cfg.get("min_width", 900)), w)
    mh = min(int(cfg.get("min_height", 600)), h)
    return w, h, mw, mh


def _spawn(webview, api, url: str, cfg: dict, sizes: tuple) -> object:
    """按**逻辑像素**尺寸交给 pywebview 建窗（DPI 换算由 pywebview 自己完成）。"""
    w, h, mw, mh = sizes
    return webview.create_window(
        title=cfg.get("title", "Hortus · 数字花园"),
        url=url,
        js_api=api,
        width=w,
        height=h,
        min_size=(mw, mh),
        background_color=cfg.get("background", "#F7F8FA"),
        frameless=True,
        easy_drag=False,
        # pywebview 默认 text_select=False，会向页面注入
        #   body{-webkit-user-select:none;user-select:none;cursor:default}
        # 结果：正文预览态整页拖不出选区、也复制不了（textarea 里打字不受影响，
        # 所以看起来像"只有预览不能选"）。必须显式开成 True。
        text_select=True,
    )


def create_window(api, url: str, cfg: dict):
    """创建窗口。返回 window 对象；pywebview 不可用时返回 None。"""
    try:
        import webview
    except ImportError:
        logger.error("未安装 pywebview，无法创建窗口。可先 pip install pywebview，"
                     "或使用 --serve-only 在浏览器中打开")
        return None
    scale = enable_dpi_awareness()
    sizes = _resolve_sizes(cfg, scale)
    window = _spawn(webview, api, url, cfg, sizes)
    pw, ph = logical_to_physical(sizes[0], sizes[1], scale)
    aw, ah = workarea_logical(scale)
    logger.info("窗口已创建 逻辑 %dx%d → 物理 %dx%d（DPI %.2f，最小逻辑 %dx%d，工作区逻辑 %dx%d）",
                sizes[0], sizes[1], pw, ph, scale, sizes[2], sizes[3], aw, ah)
    return window


def run_loop(debug: bool = False) -> None:
    """进入 GUI 事件循环（阻塞）。

    private_mode=True 是硬要求，不是可选项：
    默认的持久 user data folder 在本机会让 WebView2 进程起不来
    （BrowserProcessId 为空 → loaded 事件永不触发 → 窗口白屏且不可交互）。
    InPrivate 模式用临时 folder，稳定可用；副作用是无持久缓存，
    前端改完重启必拉最新，正好符合开发期需要。
    """
    import webview

    # 图标走 WM_SETICON（WinForms Form.Icon），任务栏按钮与 Alt-Tab 都认它。
    # 文件缺失时不传，退回 pywebview 默认（pythonw 图标），绝不因图标缺失起不来。
    icon = str(APP_ICON) if APP_ICON.is_file() else None
    webview.start(debug=debug, private_mode=True, icon=icon)
