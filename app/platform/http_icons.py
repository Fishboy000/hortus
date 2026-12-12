"""站点图标路由：`GET /icon/fetch?u=<站点地址>`。

由本机抓一次并缓存（见 `services/favicon_service.py`），前端 `<img>` 直接用这个
地址：能加载就显示站点图标，404 就触发 `onerror` 换成首字母色块。不经过 `/api`，
因为图标是页面并发加载的静态资源，不该排进接口队列，也不该被整库写锁串行化。

缓存响应给 7 天：站点换图标能在一周内自愈，又不必每次刷新都回源。
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from app.platform.http_files import send_file

ICON_PREFIX = "/icon/"
ICON_FETCH = "fetch"
CACHE_ICON = "private, max-age=604800"


def serve_icon(handler, path: str, prefix: str) -> None:
    service = getattr(getattr(handler, "server", None), "favicons", None)
    if service is None:
        handler.send_error(404, "favicons disabled")
        return
    if path[len(prefix):] != ICON_FETCH:
        handler.send_error(404, "unknown icon path")
        return
    query = parse_qs(urlparse(handler.path).query)
    target = (query.get("u") or [""])[0]
    icon = service.fetch(target)
    if icon is None:
        handler.send_error(404, "icon not found")
        return
    send_file(handler, icon, CACHE_ICON, icon.name)
