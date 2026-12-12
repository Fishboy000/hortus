"""音乐流：`GET /music/<track_id>` → 本地音频文件，带 Range（前端 <audio> 拖进度）。

路径不由 URL 决定：URL 只带曲目 id，绝对路径由 MusicService.stream_path 按 id 查库
并校验仍落在登记的目录内——外部无法用 ../ 或绝对地址探到任意本机文件。

在线曲目走同一个入口：service.online_resolver 由装配层注入（在线 id → 上游直链），
命中就 302，不读曲库、不落盘。platform 层因此不 import 任何在线源模块，
「传任意 URL 让服务端去取」的口子在 resolver 内部的白名单里就关掉了（SSRF）。
"""

from __future__ import annotations

from app.platform.http_files import send_file

MUSIC_PREFIX = "/music/"


def _redirect(handler, location: str) -> None:
    """302 到上游音频。不缓存：outer 链的有效期由上游决定，缓存住反而播到过期地址。"""
    handler.send_response(302)
    handler.send_header("Location", location)
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()


def serve_music(handler, path: str) -> None:
    service = getattr(getattr(handler, "server", None), "music", None)
    if service is None:
        handler.send_error(404, "music disabled")
        return
    tail = path[len(MUSIC_PREFIX):].split("?", 1)[0]
    ident = tail.strip().strip("/")
    if not ident or "/" in ident or "\\" in ident:
        handler._send_json({"ok": False, "error": {"code": "INVALID_ARG",
                                                   "message": "无效曲目 id"}}, 400)
        return
    resolver = getattr(service, "online_resolver", None)
    if resolver is not None:
        url = resolver(ident)
        if url:
            _redirect(handler, url)
            return
    target = service.stream_path(ident)
    if target is None:
        handler._send_json({"ok": False, "error": {"code": "NOT_FOUND",
                                                   "message": f"曲目找不到或已移出目录：{ident}"}}, 404)
        return
    send_file(handler, target, ref=ident)
