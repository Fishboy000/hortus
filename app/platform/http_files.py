"""附件文件的 HTTP 输出：Range 解析 + 分块写盘 + 缩略图。

从 `platform/http_server.py` 拆出（原文件 >300 行红线，`_send_file` 也超嵌套/复杂度）。
越界校验不在这一层——`AttachmentService.file_for()` 只返回 attachments 根目录内的文件，
这里拿到的一定是已验证过的路径；`..` 的显式拒绝在 `serve_attachment` 里先做一遍。

缩略图：列表里 38px 的框以前塞原图，一张 12MP 照片要传几 MB、解码成 48MB 位图，
滚出视图被回收后还会重新下载。现在 `?w=<宽>` 走本地小图缓存（data/cache/thumbs），
缓存键含 size+mtime，源文件换了自动换 key；两种响应都带 ETag，未改动只回 304。
"""

from __future__ import annotations

import errno
import hashlib
import logging
import mimetypes
import os
import threading
from email.utils import formatdate
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.config import CONFIG, data_path

logger = logging.getLogger(__name__)

CHUNK = 256 * 1024

# 附件默认不跟静态资源一起 no-store：改图后最迟 5 分钟内失效，滚动回来直接命中缓存。
CACHE_ORIGINAL = "private, max-age=300"
CACHE_THUMB = "private, max-age=600"

_THUMB_LOCK = threading.Lock()
# 缓存只增不减：键里带源文件 size+mtime，附件改一次就多一个新键，旧图再没人取。
# 实测攒到 1370 张 / 17MB，没有任何回收路径。按生成次数抽检而不是每次生成都扫目录
# （扫一遍 1370 个文件要几毫秒，而单张生成本来就是几毫秒的量级）。
_THUMB_BUILDS = 0
THUMB_PRUNE_EVERY = 64

# 视频封面：`/attachment/<id>/cover?w=96`。常量在这里只为分发时少一次导入，
# 真正的读写在 platform/http_covers.py（那边反过来要用本模块的缓存键与 send_file）。
COVER_SUFFIX = "/cover"

# 视频交给 Pillow 只会白解一遍再失败，直接跳过（封面由 http_covers 负责）。
VIDEO_SUFFIX = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi",
                ".wmv", ".flv", ".ogg", ".ogv", ".3gp", ".ts", ".mts"}


def parse_range(header: str, size: int) -> tuple[int, int, bool]:
    """`Range: bytes=a-b` → (start, end, 是否部分)。坏头一律退回整文件。

    整文件分支返回 `end = size - 1`，**0 字节文件因此得到 end=-1 → 长度 0**。
    旧写法 `max(size - 1, 0)` 让空文件算出长度 1：响应头写 `Content-Length: 1`
    却一个字节也写不出来，浏览器判 ERR_CONTENT_LENGTH_MISMATCH（上传端早就放行
    0 字节附件，下载端没跟上）。
    """
    if not header.startswith("bytes=") or size <= 0:
        return 0, size - 1, False
    part = header[len("bytes="):].split(",")[0].strip()
    low, _, high = part.partition("-")
    try:
        if low:
            start = int(low)
            end = int(high) if high else size - 1
        else:
            start = max(0, size - int(high)) if high else 0
            end = size - 1
    except ValueError:
        return 0, size - 1, False
    start = max(0, min(start, size - 1))
    end = max(start, min(end, size - 1))
    return start, end, True


def _etag(stat: os.stat_result) -> str:
    return f'"{stat.st_size:x}-{stat.st_mtime_ns:x}"'


def _not_modified(handler, etag: str) -> bool:
    seen = handler.headers.get("If-None-Match") or ""
    return etag in [part.strip() for part in seen.split(",")]


def _open_read(path: Path):
    """打开待发送的文件。单独成函数是为了让测试能替掉「打不开」这条分支。"""
    return open(path, "rb")


def _stream(handler, fh, start: int, length: int) -> None:
    """按块写出，避免 17GB 里的蓝光 mp4 一次读进内存。

    客户端中途断开（视频 seek / 换页 / 关窗口）会在 wfile.write 抛
    ConnectionError——那是浏览器的正常作息不是故障，安静停发即可；
    不接的话 socketserver 会把原始栈打进日志，壁纸是视频流时天天刷屏。
    """
    fh.seek(start)
    left = length
    try:
        while left > 0:
            chunk = fh.read(min(CHUNK, left))
            if not chunk:
                break
            handler.wfile.write(chunk)
            left -= len(chunk)
    except ConnectionError:
        pass


def _fail(handler, ref: str, exc: OSError) -> None:
    """文件打不开：按原因给 403 / 404，绝不发「200 + 空 body」。

    实测坑：NTFS 上被别的账户 ACL 拒读的文件，stat 成功（is_file 也是 True）、
    但 open 抛 PermissionError。以前是先发 200 头再 open，结果浏览器收到
    「Content-Length: 148414、实收 0 字节」→ 正文里就是一张破图 + 服务端
    traceback，两边都看不出真正原因。
    """
    if exc.errno == errno.EACCES or exc.errno == errno.EPERM:
        code, message = "FORBIDDEN", f"附件无读取权限：{ref}"
        status = 403
    else:
        code, message = "NOT_FOUND", f"附件找不到：{ref}"
        status = 404
    logger.warning("附件发送失败(%s)：%s", code, ref)
    handler._send_json({"ok": False, "error": {"code": code, "message": message}}, status)


def send_file(handler, path: Path, cache: str = CACHE_ORIGINAL,
              ref: str | None = None) -> None:
    """把文件吐出去，带 Range（`<video>` 拖进度需要 206）与 ETag（未改动回 304）。

    先 open 再发响应头：打不开的文件要回明确的 4xx，不能先谎报 200 再吐空。
    """
    try:
        stat = path.stat()
    except OSError:
        handler.send_error(404, "attachment gone")
        return
    etag = _etag(stat)
    # 基类 end_headers 默认写 no-store，这里先登记本次响应的策略
    handler._cache_control = cache
    if _not_modified(handler, etag):
        handler.send_response(304)
        handler.send_header("ETag", etag)
        handler.end_headers()
        return
    try:
        fh = _open_read(path)
    except OSError as exc:
        _fail(handler, ref or path.name, exc)
        return
    with fh:
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        start, end, partial = parse_range(handler.headers.get("Range") or "", stat.st_size)
        length = max(end - start + 1, 0)
        handler.send_response(206 if partial else 200)
        handler.send_header("Content-Type", ctype)
        handler.send_header("Content-Length", str(length))
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header("ETag", etag)
        handler.send_header("Last-Modified", formatdate(stat.st_mtime, usegmt=True))
        if partial:
            handler.send_header("Content-Range", f"bytes {start}-{end}/{stat.st_size}")
        handler.end_headers()
        _stream(handler, fh, start, length)


def thumb_width(query: dict) -> int | None:
    """`?w=` 只认白名单宽度，其余当没传（照旧发原图）。"""
    raw = (query.get("w") or [""])[0]
    if not raw.isdigit():
        return None
    width = int(raw)
    return width if width in CONFIG["attachment_thumb_widths"] else None


def thumb_path(src: Path, width: int) -> Path:
    stat = src.stat()
    key = hashlib.sha1(str(src).encode("utf-8")).hexdigest()[:16]
    name = f"{key}-{width}-{stat.st_size:x}-{stat.st_mtime_ns:x}.jpg"
    return data_path("attachment_thumb_dir") / name


def _flatten(Image, im):
    """透明图铺白底（否则存 JPEG 变黑块），其余统一成 RGB。"""
    if im.mode in ("RGBA", "LA", "P"):
        alpha = im.convert("RGBA")
        bg = Image.new("RGB", alpha.size, "white")
        bg.paste(alpha, mask=alpha.split()[-1])
        return bg
    return im if im.mode == "RGB" else im.convert("RGB")


def _build_thumb(src: Path, dst: Path, width: int, image_mod) -> bool:
    Image, ImageOps = image_mod
    try:
        with Image.open(src) as im:
            im.draft("RGB", (width, width))     # JPEG 按需半尺寸解码，大图快一个量级
            im = ImageOps.exif_transpose(im)
            im.thumbnail((width, width))
            out = _flatten(Image, im)
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
            out.save(tmp, "JPEG", quality=CONFIG["attachment_thumb_quality"])
            os.replace(tmp, dst)
    except Exception as exc:                    # noqa: BLE001 - 坏图不该拖垮整个列表
        logger.warning("缩略图生成失败，回退原图：%s（%s）", src, exc)
        return False
    return True


def prune_thumbs(limit: int | None = None) -> int:
    """按 mtime 淘汰最旧的缩略图，直到回到上限；返回删掉的张数。

    删了不影响显示：下一次请求会按同一个键重新生成（几毫秒）。上限取
    `attachment_thumb_max_files`，测试里直接传 limit。
    """
    cap = CONFIG["attachment_thumb_max_files"] if limit is None else limit
    folder = data_path("attachment_thumb_dir")
    stamps: list[tuple[int, Path]] = []
    for path in folder.glob("*.jpg"):
        try:
            stamps.append((path.stat().st_mtime_ns, path))
        except OSError:                     # 并发删除 / 文件被占用：这轮跳过
            continue
    if len(stamps) <= cap:
        return 0
    stamps.sort()
    removed = 0
    for _, path in stamps[: len(stamps) - cap]:
        try:
            path.unlink()
            removed += 1
        except OSError as exc:
            logger.debug("淘汰缩略图失败：%s（%s）", path.name, exc)
    if removed:
        logger.info("缩略图缓存淘汰 %d 张（上限 %d）", removed, cap)
    return removed


def _maybe_prune() -> None:
    """每 THUMB_PRUNE_EVERY 次生成抽检一次（调用方已持 `_THUMB_LOCK`）。"""
    global _THUMB_BUILDS
    _THUMB_BUILDS += 1
    if _THUMB_BUILDS % THUMB_PRUNE_EVERY == 0:
        prune_thumbs()


def make_thumb(src: Path, width: int) -> Path | None:
    """原图 → 缓存小图。Pillow 缺席 / 不是图片 / 解码失败都返回 None，调用方回退原图。"""
    if src.suffix.lower() in VIDEO_SUFFIX:
        return None                  # 视频没有 PIL 缩略图；封面走 http_covers
    try:
        from PIL import Image, ImageOps
    except ImportError:                    # 少装依赖不该让人看不了图
        return None
    try:
        dst = thumb_path(src, width)
    except OSError:
        return None
    if dst.exists():
        return dst
    with _THUMB_LOCK:
        if dst.exists():                   # 并发请求只让第一个生成，其余直接命中
            return dst
        if not _build_thumb(src, dst, width, (Image, ImageOps)):
            return None
        _maybe_prune()
    return dst


def serve_attachment(handler, path: str, prefix: str) -> None:
    """`GET /attachment/<att_id>[?w=<宽>]` 或 `/attachment/ref?p=<引用>`。

    引用形态（id / 相对路径 / 仅文件名）全部交给 `AttachmentService.file_for`，
    它保证返回的文件一定落在 attachments 根目录内。
    """
    service = getattr(getattr(handler, "server", None), "attachments", None)
    if service is None:
        handler.send_error(404, "attachments disabled")
        return
    tail = path[len(prefix):]
    query = parse_qs(urlparse(handler.path).query)
    if tail.endswith(COVER_SUFFIX):          # 视频封面，实现见 platform/http_covers.py
        from app.platform.http_covers import serve_cover    # 循环导入：真用到才引
        serve_cover(handler, tail[: -len(COVER_SUFFIX)], query)
        return
    ref = query.get("p", [""])[0] if tail == "ref" else tail
    if ".." in ref.replace("\\", "/"):
        handler._send_json({"ok": False, "error": {"code": "FORBIDDEN",
                                                   "message": "附件只允许在 attachments 目录内"}}, 403)
        return
    file_path, _state = service.file_for(ref)
    if file_path is None:
        handler._send_json({"ok": False, "error": {"code": "NOT_FOUND",
                                                   "message": f"附件找不到：{ref}"}}, 404)
        return
    width = thumb_width(query)
    if width:
        thumb = make_thumb(file_path, width)
        if thumb is not None:
            send_file(handler, thumb, CACHE_THUMB, ref)
            return
    send_file(handler, file_path, CACHE_ORIGINAL, ref)
