"""统一日志配置。

禁区 5 的配套：禁止 print 调试残留，各模块一律 logger = logging.getLogger(__name__)。

原生崩溃另外留一份口供：ctypes 摸 COM 虚表那条路（`app/platform/webview_events.py`、
`webview_surface.py`）一旦摸到失效指针，进程当场 access violation，Python 的
logging 一行都来不及写——2026-11-16 那次「打开链接就崩」的日志就停在
「浏览器标签 1 已创建」，只能靠 WER 报告反推是 `_ctypes.pyd`。`faulthandler`
在同一个进程里装的是**系统级**异常钩子，能把 Python 栈 dump 出来：
哪个线程、哪一行、在调什么。`logs/crash.log` 就是这个用途。
"""

from __future__ import annotations

import faulthandler
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_CONFIGURED = False

# faulthandler 只认文件对象；这个引用必须一直活着，被 GC 回收等于把它的输出口关了。
_FAULT_FILE = None


def _enable_faulthandler(log_dir: Path) -> None:
    """把致命信号（SEGV / access violation）的栈写到 `logs/crash.log`。

    追加模式：崩一次不该抹掉上一次的口供，那恰是最值钱的一份。失败也不拦启动——
    取证是加分项，不是运行前提。
    """
    global _FAULT_FILE
    if _FAULT_FILE is not None:
        return
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        _FAULT_FILE = open(log_dir / "crash.log", "a", encoding="utf-8")  # noqa: SIM115
        faulthandler.enable(file=_FAULT_FILE, all_threads=True)
    except (OSError, ValueError, RuntimeError):     # 无写权限 / 已经装过别人的钩子
        _FAULT_FILE = None


def setup_logging(level: str = "INFO", log_dir: Path | None = None) -> None:
    """配置根 logger：控制台 + 轮转文件。重复调用只生效一次。"""
    global _CONFIGURED
    if _CONFIGURED:
        return

    root = logging.getLogger()
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)-28s | %(message)s",
        datefmt="%H:%M:%S",
    )

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    root.addHandler(console)

    if log_dir is not None:
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(
            Path(log_dir) / "garden.log", maxBytes=2_000_000,
            backupCount=3, encoding="utf-8",
        )
        fh.setFormatter(fmt)
        root.addHandler(fh)
        _enable_faulthandler(Path(log_dir))

    _CONFIGURED = True
