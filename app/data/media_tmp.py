"""压缩任务的临时文件与子进程收尾。

单独放 data：这两件事都是「碰文件 / 碰进程」的 IO，不属于判定口径（core），
也不该把 media_compress_service 撑过 400 行红线（R3 也只禁 services 互引）。

为什么需要它们：编码中途崩掉（真库上被 `out_time_us=N/A` 的 ValueError 带崩过一次）
时，ffmpeg 已经往 `.xxx.tmp` 写了几百 MB；没人收就既占盘又留着活进程。
"""

from __future__ import annotations

import logging
import subprocess
import time
from pathlib import Path

logger = logging.getLogger(__name__)


def sweep_stale(out_dir: Path, max_age: float) -> int:
    """清掉压缩目录里过期的半成品（`.名字.tmp`）。

    只看隐藏临时文件、只清 mtime 早于 max_age 的，正在编码的 Job 每写一段都会刷新
    mtime，不会被误删。目录不存在时直接返回 0。
    """
    cutoff = time.time() - max_age
    removed = sum(1 for path in Path(out_dir).glob(".*.tmp") if _drop(path, cutoff))
    if removed:
        logger.info("清理压缩半成品：%d 个", removed)
    return removed


def _drop(path: Path, cutoff: float) -> bool:
    """过期且确实是文件的半成品才删；被占用/没权限就留着下次再说。"""
    try:
        if not path.is_file() or path.stat().st_mtime >= cutoff:
            return False
        path.unlink()
        return True
    except OSError:
        return False


def abort(proc, tmp: Path) -> None:
    """异常收尾：先杀仍在写字节的子进程，再删半成品，最后关管道。"""
    if proc.poll() is None:
        proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    if proc.stdout is not None:
        proc.stdout.close()
    Path(tmp).unlink(missing_ok=True)
