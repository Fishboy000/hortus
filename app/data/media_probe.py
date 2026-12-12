"""媒体探测的 IO：调 ffmpeg / Pillow 读文件头部元数据，不判断「该不该压」。

放 data 层的理由：这是「把信息读出来」，与 download / scan_disk 同类；services 层
两个服务都要用（probe 服务扫描、compress 服务复查），若放在任一 service 里就会
形成 services→services import（R3 禁令）。判定规则本身在 core/media_compress。

探测失败 / 超时一律返回空字典，调用方按「未知、跳过」处理——不让一个坏文件拖垮
全库扫描。
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from PIL import Image

from app.core import media_compress as mc

logger = logging.getLogger(__name__)


def ffmpeg_exe() -> str | None:
    """优先系统 ffmpeg，退回 imageio-ffmpeg 自带的二进制（requirements 已含）。"""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:                              # noqa: BLE001 - 没装是常态
        return None


def flags() -> int:
    """Windows 下不弹控制台窗口；其他平台为 0。"""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def probe_image(path: Path) -> dict:
    """Pillow 只读取头部：尺寸 + 格式，不解码像素。"""
    try:
        with Image.open(path) as img:
            return {"codec": (img.format or "").lower(),
                    "width": img.size[0], "height": img.size[1],
                    "kbps": 0, "duration": 0.0}
    except Exception as exc:                       # noqa: BLE001 - 坏图跳过
        logger.debug("图片探测失败 %s：%s", path, exc)
        return {}


def probe_video(path: Path) -> dict:
    """ffmpeg -i 读头部元数据；超时/失败返回空，调用方按「未知」跳过。"""
    exe = ffmpeg_exe()
    if not exe:
        return {}
    try:
        run = subprocess.run([exe, "-hide_banner", "-i", str(path)],
                             capture_output=True, text=True, timeout=mc.PROBE_TIMEOUT,
                             stdin=subprocess.DEVNULL, creationflags=flags())
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("视频探测失败 %s：%s", path, exc)
        return {}
    return mc.parse_probe(run.stderr or "")
