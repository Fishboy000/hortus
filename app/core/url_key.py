"""地址判重口径：收藏与浏览历史共用一份。

从 `bookmark_rules` 提出来是因为浏览历史也要按同一口径认「同一页」：两边各写
一遍，迟早漂成「收藏说已收、历史说没来过」。`bookmark_rules.url_key` 仍原样
re-export，既有调用点与测试一处都不用改。

纯函数：不碰磁盘、不读配置。
"""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


def url_key(url: str) -> str:
    """判重用的地址键：同一篇文档换个写法不该算两个地址。

    忽略协议（http / https 视为同一站点）、主机大小写、默认端口、末尾斜杠与 #锚点；
    query 保留 —— 同一页面的不同查询串是不同内容。畸形地址（端口不是数字）按原串比。
    """
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return url
    # urlsplit 的 hostname 会剥掉 IPv6 的方括号；拼回 netloc 时必须补上，
    # 否则 [::1]:8080 会变成 ::1:8080，和真正的 IPv6 地址 [::1:8080] 撞键。
    if ":" in host:
        host = f"[{host}]"
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("", netloc, path, parts.query, ""))
