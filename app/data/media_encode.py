"""媒体输出：图片按格式落盘、视频跑一次 ffmpeg 并折出进度。

放 data 是因为这里全是 IO 与子进程；「用哪个档位」「算不算变小」在 core，
「什么时候压、失败怎么回滚」在 service。`-progress pipe:1` 的行按微秒解析，
`out_time_us=N/A`（还没产出带时间戳的帧）交给 core 的 line_percent 跳过。
"""

from __future__ import annotations

import logging
import subprocess
import time
from pathlib import Path

from PIL import Image

from app.core import media_compress as mc
from app.data.media_probe import flags
from app.data.media_tmp import abort

logger = logging.getLogger(__name__)


def save_image(img: Image.Image, tmp: Path, mode: str = mc.DEFAULT_MODE) -> None:
    """按原格式存：JPEG 走档位质量 + 渐进式，PNG 走无损，WebP 同理。

    质量取自档位表（画质优先 92 / 82，与老口径一致），不在这里另立一套数字。
    """
    m = mc.mode_of(mode)
    ext = mc.suffix(Path(tmp).name)
    if ext in ("jpg", "jpeg"):
        rgb = img.convert("RGB")               # RGBA / P 模式不能直接存 JPEG
        rgb.save(tmp, format="JPEG", quality=m.jpeg,
                 optimize=True, progressive=True)
        return
    if ext == "webp":
        img.save(tmp, format="WEBP", quality=m.webp, method=6)
        return
    img.save(tmp, format=img.format or ext.upper())


def encode(cmd: list[str], tmp: Path, duration: float, on_progress,
           timeout: float) -> tuple[bool, str]:
    """跑一次 ffmpeg 编码，返回 (是否成功, 失败原因)。

    任何异常都在这里收掉：杀进程、等它退出、删半成品（`media_tmp.abort`）——只
    kill 不 wait 的话，Windows 上子进程还握着 .tmp 的句柄，紧接着删会 WinError 32，
    半成品就留在盘上了（真库上出过两次几百 MB 的孤儿文件）。
    """
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL, text=True, creationflags=flags())
    try:
        _pump(proc, duration, on_progress, timeout)
        code = _wait(proc)
    except Exception:                          # noqa: BLE001 - 收尾后给可读原因
        logger.warning("视频编码中断：%s", cmd[-1], exc_info=True)
        abort(proc, Path(tmp))
        return False, "视频编码中断（详见运行日志）"
    if code != 0:
        return False, "视频编码失败（源文件可能损坏或超时）"
    return True, ""


def _pump(proc, duration: float, on_progress, timeout: float) -> None:
    """把进度行读干净（不读会堵住管道）；超时直接杀掉，剩下的交给调用方判定。"""
    started = time.monotonic()
    last = -1
    for line in proc.stdout:
        if time.monotonic() - started > timeout:
            proc.kill()
            break
        pct = mc.line_percent(line, duration)
        if pct is None or pct == last:
            continue
        last = pct
        on_progress(pct)


def _wait(proc) -> int:
    try:
        return proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        return -1
    finally:
        proc.stdout.close()
