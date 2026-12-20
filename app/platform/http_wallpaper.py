"""起始页壁纸的 HTTP：只读 `/wallpaper/<文件名>` 与上传 `/upload/wallpaper`。

只读路由不放进静态目录，就是为了让壁纸只能经服务端文件名校验后出去：请求里
只认单层文件名，带目录的写法一律拒绝。视频要能被 `<video>` 拖动进度，所以复用
`send_file` 的 Range / ETag，不另写一套流式输出。

上传走流式落盘（与附件上传同一套路），不用 base64 塞 JSON：一段几十 MB 的 mp4
转成 base64 会把请求体和内存一起撑爆。

临时文件直接建在壁纸目录里：同盘才能用 `os.replace` 原子换名，跨盘会失败。
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from app.config import CONFIG
from app.errors import AppError
from app.platform.http_files import send_file

logger = logging.getLogger(__name__)

WALLPAPER_PREFIX = "/wallpaper/"
UPLOAD_WALLPAPER_PATH = "/upload/wallpaper"
WALLPAPER_PROGRESS_PATH = "/wallpaper/__progress"
CACHE_WALLPAPER = "private, max-age=3600"
UPLOAD_CHUNK = 1 << 20

# 上传中的转码进度（uid → {phase, percent}）：上传是同步请求，前端在请求未返回时
# 另开 GET 轮询这里，才能把「服务端正在压缩 1080p」的真空期讲清楚。单进程内存表，
# 请求收尾（无论成功失败）都会删掉，不落盘。
_PROGRESS: dict[str, dict] = {}
_PROGRESS_LOCK = threading.Lock()


def _progress_set(uid: str, phase: str, percent=None) -> None:
    if not uid:
        return
    item = {"phase": str(phase or "encode")}
    if percent is not None:
        item["percent"] = max(0, min(100, int(percent)))
    with _PROGRESS_LOCK:
        _PROGRESS[uid] = item


def _progress_drop(uid: str) -> None:
    if not uid:
        return
    with _PROGRESS_LOCK:
        _PROGRESS.pop(uid, None)


def _reporter(uid: str):
    if not uid:
        return None
    return lambda phase, percent=None: _progress_set(uid, phase, percent)


def serve_wallpaper_progress(handler) -> None:
    """给前端轮询当前上传的转码进度；还没收到回调时回 preparing。"""
    query = parse_qs(urlparse(handler.path).query)
    uid = (query.get("uid") or [""])[0][:64]
    with _PROGRESS_LOCK:
        item = dict(_PROGRESS.get(uid) or {})
    if not item:
        item = {"phase": "preparing"}
    handler._send_json({"ok": True, "data": item})


def serve_wallpaper(handler, path: str, prefix: str) -> None:
    if path == WALLPAPER_PROGRESS_PATH:
        serve_wallpaper_progress(handler)
        return
    service = _service(handler)
    if service is None:
        handler.send_error(404, "wallpaper disabled")
        return
    name = unquote(path[len(prefix):])
    file_path = service.file_for(name)
    if file_path is None:
        handler._send_json({"ok": False, "error": {
            "code": "NOT_FOUND", "message": f"壁纸找不到：{name}"}}, 404)
        return
    send_file(handler, file_path, CACHE_WALLPAPER, name)


def receive_wallpaper_upload(handler) -> None:
    handler.close_connection = True
    # 长度要在任何提前拒绝之前取：超限时得把请求体读掉再回信，否则浏览器还在
    # 发 200MB body，服务端回 413 就关连接 → TCP reset → 前端 fetch 拿到的是
    # "Failed to fetch"，中文原因根本送不到，界面上看着就是「没反应」。
    length = _length(handler)
    service = _service(handler)
    if service is None:
        _drain(handler, length)
        _reply(handler, "NOT_FOUND", "壁纸功能未启用", 404)
        return
    query = parse_qs(urlparse(handler.path).query)
    name = (query.get("name") or [""])[0]
    uid = (query.get("uid") or [""])[0][:64]
    suffix = Path(name).suffix.lower()
    if suffix not in CONFIG["startpage_wallpaper_suffixes"]:
        _drain(handler, length)
        _reply(handler, "INVALID_ARG", "只支持图片或 mp4 / webm 视频", 415)
        return
    limit = int(CONFIG["startpage_wallpaper_max_mb"]) * 1024 * 1024
    if length <= 0:
        _reply(handler, "INVALID_ARG", "上传内容为空或缺少长度", 400)
        return
    if length > limit:
        logger.warning("壁纸上传被拒：%s，%d 字节超过 %d 字节上限",
                       name, length, limit)
        _drain(handler, length)
        _reply(handler, "INVALID_ARG",
               f"壁纸不能超过 {CONFIG['startpage_wallpaper_max_mb']} MB", 413)
        return
    temp = service.temp_path(suffix)
    try:
        _read_body(handler, temp, length)
        _progress_set(uid, "received", 0)
        payload = {"ok": True, "data": service.save_upload(
            temp, name, progress=_reporter(uid))}
    except AppError as exc:
        logger.warning("壁纸上传被拒：%s", exc.message)
        payload = {"ok": False, "error": exc.to_dict()}
    except Exception as exc:                       # noqa: BLE001 - 转统一错误信封
        logger.exception("壁纸上传失败：%s", name)
        payload = {"ok": False, "error": {"code": "UPLOAD_FAILED", "message": str(exc)}}
    finally:
        temp.unlink(missing_ok=True)
        _progress_drop(uid)
    handler._send_json(payload)


def _service(handler):
    return getattr(getattr(handler, "server", None), "startpage", None)


def _length(handler) -> int:
    raw = handler.headers.get("Content-Length")
    try:
        return int(raw) if raw is not None else -1
    except (TypeError, ValueError):
        return -1


def _read_body(handler, temp: Path, length: int) -> None:
    with temp.open("wb") as out:
        left = length
        while left > 0:
            chunk = handler.rfile.read(min(left, UPLOAD_CHUNK))
            if not chunk:
                raise OSError("上传中断：收到的字节少于 Content-Length")
            out.write(chunk)
            left -= len(chunk)


def _drain(handler, length: int) -> None:
    """提前拒绝时把 unread 的请求体读到空，让错误信封能完整送到浏览器。

    关键不是省事，是 TCP 语义：回 413 就关连接、body 还留在内核缓冲区时，
    客户端下一次 send 会吃 RST，fetch 直接以 Failed to fetch 拒绝——那句
    「壁纸不能超过 200 MB」再准确也没人看得到。读空之后两端都到了报文边界，
    关闭是干净的 FIN，前端 check() 才能抛真正的业务错误。
    """
    left = length
    while left > 0:
        chunk = handler.rfile.read(min(left, UPLOAD_CHUNK))
        if not chunk:
            break
        left -= len(chunk)


def _reply(handler, code: str, message: str, status: int) -> None:
    handler._send_json({"ok": False, "error": {"code": code, "message": message}}, status)
