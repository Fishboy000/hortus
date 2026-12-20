"""壁纸视频的落盘转码：探测 → 判断 → 调一次 ffmpeg。

放 data 层：这里全是子进程与文件 IO；「该不该转、转成什么样」在
`app/core/wallpaper_video.py`，账号与列表规则在 startpage_service。
"""

from __future__ import annotations

import logging
from pathlib import Path
from uuid import uuid4

from app.core import media_compress as mc
from app.core import wallpaper_video as wv
from app.data.media_encode import encode
from app.data.media_probe import ffmpeg_exe, probe_video

logger = logging.getLogger(__name__)


def _noop(*_args):
    """没有进度订阅者时的回调占位，避免 shrink_video 里堆分支。"""
    return None


def _output_ok(dst: Path) -> bool:
    """产物存在且非空（stat 失败按没有产出处理）。"""
    try:
        return Path(dst).stat().st_size > 0
    except OSError:
        return False


def compact(src: Path, folder: Path, on_progress=None) -> Path:
    """把刚上传的壁纸视频换成 1080p 小份，返回最终该留下的那个文件。

    守三条：不需要转的（已是 1080p H.264）原样返回；转码失败 / 抛异常 / 产出
    反而更大，一律删掉半成品、保留原片——上传不能因为转码而失败；成功后原片
    立即删掉，别在壁纸目录里留一份 128 MB 的 4K。

    on_progress(phase, percent)：给上传进度轮询用（probe / encode / saving），
    可选；不传时行为与原来完全一致。
    """
    src = Path(src)
    out = Path(folder) / f".shrink-{uuid4().hex}.mp4"
    try:
        if on_progress is None:
            ok, note = shrink_video(src, out)
        else:
            ok, note = shrink_video(src, out, on_progress)
    except Exception as exc:                   # noqa: BLE001 - 转码不能挡住上传
        logger.warning("壁纸视频转码异常，按原片保存：%s", exc)
        ok, note = False, str(exc)
    if not ok:
        out.unlink(missing_ok=True)
        logger.info("壁纸视频未转码（%s）：%s", note, src.name)
        return src
    try:
        smaller = out.stat().st_size < src.stat().st_size
    except OSError:
        smaller = False
    if not smaller:
        out.unlink(missing_ok=True)
        logger.info("壁纸转码后反而更大，保留原片：%s", src.name)
        return src
    src.unlink(missing_ok=True)
    if on_progress is not None:
        on_progress("saving", 100)
    logger.info("壁纸视频已转 1080p：%s → %s（%s）", src.name, out.name, note)
    return out


def shrink_video(src: Path, dst: Path, on_progress=None) -> tuple[bool, str]:
    """把壁纸视频转成 1080p / H.264 / 无音轨；返回 (是否产出, 说明)。

    失败一律返回 False 并让调用方保留原文件：壁纸上传不能因为转码失败就失败，
    那张片子最差也就是按原样播（费点 GPU，但看得见）。
    """
    report = on_progress or _noop
    report("probe", None)
    try:
        probe = probe_video(Path(src))
    except Exception as exc:                       # noqa: BLE001 - 探测失败按未知处理
        logger.debug("壁纸探测失败，原样保留：%s", exc)
        return False, "探测失败"
    need, why = wv.should_shrink(probe)
    if not need:
        return False, why
    exe = ffmpeg_exe()
    if not exe:
        return False, "没有可用的 ffmpeg"
    long_edge = max(int(probe.get("width") or 0), int(probe.get("height") or 0))
    cmd = wv.encode_cmd(exe, src, dst, long_edge)
    report("encode", 0)
    ok, error = encode(cmd, Path(dst), float(probe.get("duration") or 0),
                       lambda pct: report("encode", pct), mc.ENCODE_TIMEOUT)
    if not ok:
        return False, error
    if not _output_ok(Path(dst)):
        return False, "转码没有产出文件"
    return True, why