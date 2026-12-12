"""本机入口校验与安全响应头。

「只监听回环地址」不等于「只有本机页面能调」：
  - DNS rebinding：攻击者域名解析到 127.0.0.1，浏览器仍把攻击者域名写进 Host；
  - 跨站写请求：任意网页都能向 127.0.0.1 POST（form/text 不触发预检）；
  - WebSocket 不受同源策略约束，不查 Origin 的话任意网站都能连上来调完整 API。

这些判断与 http_preview 原有的 Host / Sec-Fetch-Site 双闸同口径，集中在这里共用。
"""

from __future__ import annotations

from urllib.parse import urlparse

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def host_name(headers) -> str:
    """Host 头里的主机名（去掉端口，IPv6 保留方括号）。"""
    host = (headers.get("Host") or "").strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        return host.split("]", 1)[0] + "]"
    return host.rsplit(":", 1)[0]


def local_host(headers) -> bool:
    """Host 必须是回环名。没有 Host（curl / 测试）放行。"""
    name = host_name(headers)
    return not name or name in LOOPBACK_HOSTS


def local_origin(headers) -> bool:
    """Origin 存在时必须是本机页面；Origin: null 一律拒绝。

    WebSocket 握手没有浏览器同源策略保护，这一道是防「任意网页借用户浏览器
    连本机 ws」的关键；不带 Origin 的是本地脚本 / 测试，放行。
    """
    origin = (headers.get("Origin") or "").strip()
    if not origin:
        return True
    if origin.lower() == "null":
        return False
    parsed = urlparse(origin)
    return parsed.scheme in ("http", "https") and parsed.hostname in LOOPBACK_HOSTS


def cross_site(headers) -> bool:
    return (headers.get("Sec-Fetch-Site") or "").strip().lower() == "cross-site"


def content_security_policy(host: str) -> str:
    """主文档的 CSP。

    不写 script-src 'unsafe-inline'：应用没有内联脚本与 onclick 属性，正文里的
    注入即使漏过转义也执行不了。样式仍需 unsafe-inline（大量 style="" 与 JS 设样式）。
    """
    connect = "'self'" + (f" ws://{host}" if host else "")
    return ("default-src 'self'; script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob: http: https:; "
            "media-src 'self' blob: http: https:; "
            "font-src 'self' data:; "
            f"connect-src {connect}; "
            "frame-src 'none'; object-src 'none'; "
            "base-uri 'none'; form-action 'self'")
