"""静态资源条件缓存：size+mtime 的 ETag，未改动只回 304；带 Range 时回 206。

此前静态资源一律 no-store：每次开窗重传全部 js/css（194 个请求 / 1.48MB）。
改成 no-cache + ETag：浏览器每次仍来校验（改文件刷新即生效，开发手感不变），
但未改动时只回头部。附件另有 http_files 的一套（缩略图要真缓存），不混用。

2026-11-21 追加 Range：桌宠的 15 段 webm 要靠 `video.currentTime` 逐帧定位
（压扁循环 66~163、蓄力 164~190、弹起 191~208），而 Chromium 只有在响应带
`Accept-Ranges: bytes` 且真能拿到 206 时，才把媒体标记成可 seek。标准库 do_GET
从不发这两个 → `seekable` 恒为 `[0, 0]` → 所有 currentTime 赋值静默失败，
逐帧动画全退化成「从第 0 帧整段播」。实测见 tools/_pet_range_trial.py。
"""

from __future__ import annotations

import stat as stat_mod
from pathlib import Path

from .http_files import _open_read, _stream, parse_range


def etag_of(st) -> str:
    return '"%x-%x"' % (st.st_size, st.st_mtime_ns)


def send_range(handler, fs: Path, st, header: str) -> bool:
    """按 Range 输出一部分文件。返回 True 表示响应已发出，调用方不要再走标准库。

    坏头 / 非 bytes 单位 / 0 字节文件一律返回 False，交回标准库出整文件
    （`parse_range` 的整文件分支就是这么约定的）。
    """
    if not header:
        return False
    start, end, partial = parse_range(header, st.st_size)
    if not partial:
        return False
    length = end - start + 1
    try:
        fh = _open_read(fs)
    except OSError:
        handler.send_error(404, "File not found")
        return True
    handler.send_response(206)
    handler.send_header("Content-Type", handler.guess_type(fs.name))
    handler.send_header("Content-Range", f"bytes {start}-{end}/{st.st_size}")
    handler.send_header("Content-Length", str(length))
    handler.end_headers()
    try:
        _stream(handler, fh, start, length)   # 分块写 + 断连兜底，与附件下载同一套
    finally:
        fh.close()
    return True


def prepare_static(handler, path: str) -> bool:
    """super().do_GET() 之前登记 ETag / Range；命中 If-None-Match 直接发 304。

    返回 True 表示响应已发出，调用方不再走文件输出。目录 / 不存在的文件
    返回 False 且不登记，交回标准库原逻辑（目录重定向、404）。
    """
    fs = Path(handler.translate_path(path))
    try:
        st = fs.stat()
    except OSError:
        return False
    if not stat_mod.S_ISREG(st.st_mode):
        return False
    etag = etag_of(st)
    handler._etag = etag
    handler._cache_control = "no-cache"
    handler._accept_ranges = True          # 由 http_handler.end_headers 补成响应头
    match = handler.headers.get("If-None-Match") or ""
    if etag in [token.strip() for token in match.split(",")]:
        handler._etag = None               # 这里自己发，别让 end_headers 再补一遍（重复 ETag）
        handler.send_response(304)
        handler.send_header("ETag", etag)
        handler.end_headers()
        return True
    return send_range(handler, fs, st, handler.headers.get("Range") or "")
