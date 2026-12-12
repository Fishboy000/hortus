"""视频封面：一帧静图，落盘后和照片缩略图走同一条路发出去。

为什么不在后端抽帧：这套运行时只装了 Pillow，没有 ffmpeg / OpenCV。正文附件卡
（`web/js/views/attachview.js::videoCover`）当初就是「借浏览器自己的解码器」，列表沿用同一套取舍。
差别在**缓存**：以前每次渲染都要现场解一遍——滚回来、切视图、重启应用都得重来，
所以看得见「转一下才出来」。现在抽到的那一帧由前端回传落盘，落在照片小图同一个
`data/cache/thumbs` 里（键规则完全相同：路径 + 宽 + size + mtime），第二眼开始就是
一张几 KB 的 JPEG，和照片缩略图彻底没区别。

环境里若恰好有 ffmpeg（PATH 里，或装了 imageio-ffmpeg），GET 侧直接生成，
前端连抽帧这步都省了——浏览器解不出的 HEVC 也能出图。
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.platform.http_files import (CACHE_THUMB, VIDEO_SUFFIX, send_file, thumb_path,
                                     thumb_width)

logger = logging.getLogger(__name__)

COVER_SUFFIX = "/cover"          # GET /attachment/<id>/cover?w=96
MAX_COVER_BYTES = 4 << 20        # 一帧 JPEG 正常几 KB，4MB 已经是在传别的东西了
FFMPEG_WAIT = 8                  # 抽帧卡住不能拖着请求不放
DEFAULT_WIDTH = 96

# 同一张封面只让一个线程去抽。实测 12 个并发 GET 同一视频时，之前 12 个 ffmpeg
# 抢着写同一个 tmp（名字只带 pid，线程间撞名），先完成的 replace 成功后其余几个
# 还攥着句柄 → Windows 报 WinError 5，异常一路冒到 handler，连接直接断。
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _key_lock(dst: Path) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(dst.name)
        if lock is None:
            lock = _LOCKS[dst.name] = threading.Lock()
        return lock


def cover_path(src: Path, width: int) -> Path:
    """封面和照片小图同一个键：一个文件要么是图、要么是视频，不会互相顶掉。"""
    return thumb_path(src, width)


def _ffmpeg_exe() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:                                   # 可选依赖：装了就能在服务端抽帧
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:                      # noqa: BLE001 - 没装是常态，不是故障
        return None


def _ffmpeg_frame(src: Path, dst: Path, width: int) -> bool:
    """用 ffmpeg 抽一帧写进缓存。没装 / 解不出 / 超时都返回 False，交给浏览器回传。"""
    exe = _ffmpeg_exe()
    if exe is None:
        return False
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    tmp = dst.with_name(f".{dst.name}.{uuid.uuid4().hex[:8]}.tmp.jpg")
    base = [exe, "-v", "error", "-y", "-i", str(src), "-frames:v", "1",
            "-vf", f"scale={width}:-2", "-q:v", "4"]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for seek in ("0.5", "0"):              # 开头就没内容（或短于一秒）再从 0 秒来一次
        try:
            subprocess.run(base[:3] + ["-ss", seek] + base[3:] + [str(tmp)],
                           timeout=FFMPEG_WAIT, check=False,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=flags)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("ffmpeg 抽帧失败：%s（%s）", src, exc)
            break
        if tmp.exists() and tmp.stat().st_size > 0:
            try:
                os.replace(tmp, dst)
            except OSError:
                # 目标被别人占着（另一个请求刚替换过）：算成功，让它去发那张图；
                # 真写不进去（权限）就清理 tmp 返回 False，调用方给 404。
                tmp.unlink(missing_ok=True)
                return dst.exists()
            return True
    if tmp.exists():
        tmp.unlink(missing_ok=True)
    return False


def cover_for(src: Path, width: int) -> Path | None:
    """已有封面直接返回；没有就让 ffmpeg 试一次（没装就 None，前端自己抽）。"""
    if src.suffix.lower() not in VIDEO_SUFFIX:
        return None                      # 图片有自己的 PIL 缩略图，别让封面顶掉它
    try:
        dst = cover_path(src, width)
    except OSError:
        return None
    if dst.exists():
        return dst
    with _key_lock(dst):
        if dst.exists():                 # 等锁期间别人已经抽好了，别再跑一遍 ffmpeg
            return dst
        return dst if _ffmpeg_frame(src, dst, width) else None


def save_cover(src: Path, width: int, blob: bytes) -> bool:
    """前端回传的 JPEG 落盘。不是 JPEG、太大、写不进去都算失败，调用方拿不到就当没缓存。"""
    if src.suffix.lower() not in VIDEO_SUFFIX:
        return False                     # 只收视频的帧：否则一次 POST 就能改掉照片缩略图
    if not blob or len(blob) > MAX_COVER_BYTES or not blob.startswith(b"\xff\xd8"):
        return False
    dst: Path | None = None
    tmp: Path | None = None
    try:
        dst = cover_path(src, width)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(f".{dst.name}.{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_bytes(blob)
        os.replace(tmp, dst)               # 原子换名：并发回传不会发出半张图
    except OSError as exc:
        logger.warning("封面写入失败：%s（%s）", src, exc)
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass                       # 清 tmp 是尽力而为，删不掉也不能再抛
        # 目标名由「源路径 + size + mtime」决定，存在的目标必然是这份源的封面：
        # 并发回传时另一个调用刚把它换上去、这次 replace 才撞了瞬时锁，按成功算
        # （与 _ffmpeg_frame 的 existing-target 口径一致），不是在放松校验。
        return dst is not None and dst.exists()
    return True


def _cover_target(handler, service, ref: str, query: dict) -> tuple[Path | None, int]:
    width = thumb_width(query) or DEFAULT_WIDTH
    file_path, _state = service.file_for(ref)
    return file_path, width


def _service_of(handler):
    return getattr(getattr(handler, "server", None), "attachments", None)


def serve_cover(handler, ref: str, query: dict) -> None:
    """GET：有封面发图，没有就 404 —— 绝不能回退原视频（`<img>` 只会白等一次下载）。"""
    service = _service_of(handler)
    if service is None:
        handler.send_error(404, "attachments disabled")
        return
    file_path, width = _cover_target(handler, service, ref, query)
    if file_path is None:
        handler._send_json({"ok": False, "error": {"code": "NOT_FOUND",
                                                   "message": f"附件找不到：{ref}"}}, 404)
        return
    cover = cover_for(file_path, width)
    if cover is None:
        handler._send_json({"ok": False, "error": {"code": "NO_COVER",
                                                   "message": "这张还没有封面"}}, 404)
        return
    send_file(handler, cover, CACHE_THUMB, ref)


def receive_cover(handler, path: str, prefix: str) -> bool:
    """POST /attachment/<id>/cover?w=96，body 是前端抽到的那一帧 JPEG。"""
    tail = path[len(prefix):]
    if not tail.endswith(COVER_SUFFIX):
        return False
    ref = tail[: -len(COVER_SUFFIX)]
    service = _service_of(handler)
    if service is None:
        handler._consume_body()
        handler.send_error(404, "attachments disabled")
        return True
    query = parse_qs(urlparse(handler.path).query)
    width = thumb_width(query) or DEFAULT_WIDTH
    file_path, _ = _cover_target(handler, service, ref, query)
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if file_path is None or length <= 0 or length > MAX_COVER_BYTES:
        # 只有「长度可信且不大」才值得读掉；声明的长度是负数或离谱大时，
        # read() 会一直等客户端把谎话补完（实测 -1 和「声明 1MB 只发 10 字节」
        # 都能把 handler 线程挂死）——回 400 后直接关连接。
        if 0 < length <= MAX_COVER_BYTES:
            handler._consume_body()
        else:
            handler.close_connection = True
        handler._send_json({"ok": False, "error": {"code": "BAD_COVER",
                                                   "message": "封面内容为空或过大"}}, 400)
        return True
    blob = handler.rfile.read(length)
    handler._send_json({"ok": save_cover(file_path, width, blob)})
    return True
