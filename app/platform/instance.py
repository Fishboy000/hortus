"""单实例标记：同一份数据只允许一个进程在跑。

判定依据是「pid 还活着 + 服务还能应答」，而不是锁文件是否存在——
崩溃或强杀留下的僵尸标记必须能自愈，否则第二次双击就再也打不开了。
启动期的互斥闸门在 `instance_lock.py`；这里只管标记与探活。

放在 platform 层而不是 main.py：平台层只依赖标准库，入口只负责装配。
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

# 探活接口：不写盘、不碰业务数据，只证明服务线程还在
PROBE_API = "nodes_stats"
PROBE_TIMEOUT = 2.0
# 判定「卡死」前重试几次：一次不应答可能只是撞上一次长 GC，不足以定罪
STUCK_PROBES = 2


def instance_dir() -> Path:
    """单实例标记目录。

    GARDEN_HOME 设置时（演示/测试实例）落在自己的 .runtime 下，
    不和正式版共用 LOCALAPPDATA\\DigitalGardenV2 的 instance.json。
    """
    home = os.environ.get("GARDEN_HOME")
    if home:
        path = Path(home) / ".runtime"
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        path = Path(base) / "DigitalGardenV2"
    path.mkdir(parents=True, exist_ok=True)
    return path


def instance_file() -> Path:
    return instance_dir() / "instance.json"


def _pid_alive(pid: int) -> bool:
    """不引第三方依赖：OpenProcess 能拿到句柄就说明活着。"""
    import ctypes
    PROCESS_QUERY_LIMITED = 0x1000
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED, False, pid)
    if not handle:
        return False
    ctypes.windll.kernel32.CloseHandle(handle)
    return True


def _exe_name(pid: int) -> str:
    """进程映像名（小写）。pid 会被系统复用，判「卡死」时必须再核一次身份。"""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, pid)      # QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(handle)


# 本应用的宿主解释器：pythonw（双击）/ python（控制台）。pid 复活成别的程序时不能当成我们。
OWN_EXES = frozenset({"python.exe", "pythonw.exe"})


def _probe(url: str, attempts: int = 1) -> bool:
    """服务是否还在应答。崩在半路时 pid 可能被系统复用，光看 pid 不够。"""
    for i in range(max(1, attempts)):
        if _probe_once(url):
            return True
        if i + 1 < max(1, attempts):
            time.sleep(PROBE_TIMEOUT / 2)
    return False


def _probe_once(url: str) -> bool:
    base = url.rsplit("/index.html", 1)[0]
    try:
        req = urllib.request.Request(
            f"{base}/api/{PROBE_API}", data=b"{}", method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=PROBE_TIMEOUT) as resp:
            return resp.status == 200
    except OSError as exc:
        logger.debug("单实例探活失败：%s", exc)
        return False


def _read_marker() -> dict | None:
    """读标记。缺失 / 只写了一半 / 缺字段，一律当不存在——崩溃会留下半截文件。"""
    try:
        info = json.loads(instance_file().read_text("utf-8"))
        return {"pid": int(info["pid"]), "url": str(info["url"]),
                "mode": str(info.get("mode", "edge"))}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        logger.debug("单实例标记不可用：%s", exc)
        return None


def find_running() -> dict | None:
    """已有实例且服务还活着，返回 {"pid","url","mode"}；否则 None。

    mode 区分 Edge 应用窗口（edge）与原生宿主（native）：后者再开一个 Edge
    窗口只会得到同一份数据的第二个界面，容易看花眼，直接提示切回原窗口。
    """
    info = _read_marker()
    if info is None or not _pid_alive(info["pid"]) or not _probe(info["url"]):
        return None
    return info


def find_stuck() -> dict | None:
    """进程还在、服务却不应答 —— 上一个实例卡死了，返回它的标记；否则 None。

    这个分支以前被归进「没开」：旧版只看 pid + 探活，探活一失败就当作没有实例，
    于是再双击又起一整套进程。两份进程会同时写 `data/startpage.json`、各开一块
    WebView2。2026-11-16 06:37 整机内存见底那次，应用侧就是这样反复叠加的。

    探活失败先重试，再复查一次 pid：如果这几秒里进程自己退掉了，那是「正在关闭」
    而不是「卡死」，不能拦着用户重开。

    最后核一次映像名：pid 会被系统复用，复用到别的程序上还判「卡死」的话，用户就再也
    打不开了——宁可放过（当成没开），也不能把人挡在门外。
    """
    info = _read_marker()
    if info is None or not _pid_alive(info["pid"]):
        return None
    if _probe(info["url"], attempts=STUCK_PROBES):
        return None
    if not _pid_alive(info["pid"]):
        return None
    if _exe_name(info["pid"]) not in OWN_EXES:
        logger.debug("单实例标记的 pid 已不是本应用（可能是 pid 复用），当作没开")
        return None
    return info


def claim_instance(url: str, mode: str = "edge") -> None:
    try:
        instance_file().write_text(
            json.dumps({"pid": os.getpid(), "url": url, "mode": mode}),
            encoding="utf-8")
    except OSError as exc:
        logger.warning("写单实例标记失败：%s", exc)


def wake_window(pid: int, title: str) -> bool:
    """把某个进程的顶层窗口叫回前台（最小化则先还原）。找不到返回 False。

    进程内的原生窗口没有「按地址拉起来」的办法，第二次启动只能按标题找窗口；
    必须校验 PID，否则会命中别的进程的同名窗口。
    """
    import ctypes
    import ctypes.wintypes as wt

    if not pid or not title:
        return False
    user32 = ctypes.windll.user32
    hwnd = int(user32.FindWindowW(None, title) or 0)
    if not hwnd:
        return False
    owner = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
    if int(owner.value) != pid:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)                # SW_RESTORE
    user32.SetForegroundWindow(hwnd)              # 前台锁可能拦住，还原本身仍算成功
    return True


def release_instance() -> None:
    """只删自己的标记：后启动的实例可能已经改写它。"""
    try:
        info = json.loads(instance_file().read_text("utf-8"))
        if int(info.get("pid", 0)) == os.getpid():
            instance_file().unlink(missing_ok=True)
    except (OSError, ValueError) as exc:
        logger.debug("清理单实例标记跳过：%s", exc)
