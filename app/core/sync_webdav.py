"""云端同步的 WebDAV 传输层：纯 stdlib（urllib + ElementTree），不碰业务数据。

只实现云端同步真正需要的五个方法：PROPFIND（列目录）/ GET / PUT / MKCOL / DELETE，
不依赖 ETag / If-Match / LOCK / MOVE 这些各家 WebDAV 支持不一致的高级特性。
鉴权用 HTTP Basic（坚果云等用「应用密码」）；网络类错误退避重试，鉴权类错误不重试。
`allow_missing` 下把 404 与 409 都视为「路径尚不存在」：坚果云在父目录不存在时返回 409
（而不是 404）；基础地址的路径做 percent-encode，支持 `我的坚果云` 这类中文目录。

调用方：app/core/sync_cloud.py（云端布局）→ app/services/cloud_sync.py（同步编排）。
错误码：CLOUD_AUTH_FAILED / CLOUD_NETWORK_FAILED / CLOUD_HTTP_FAILED。
"""

from __future__ import annotations

import base64
import http.client
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from app.errors import AppError, invalid_arg

AUTH_FAILED = "CLOUD_AUTH_FAILED"
NETWORK_FAILED = "CLOUD_NETWORK_FAILED"
HTTP_FAILED = "CLOUD_HTTP_FAILED"
DEFAULT_TIMEOUT = 30.0
RETRY_DELAYS = (0.4, 1.0, 2.0)
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
OK_WRITE = (200, 201, 204)
DAV = "{DAV:}"
PROPFIND_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:getcontentlength/></d:prop></d:propfind>'
).encode("utf-8")
USER_AGENT = "Hortus-CloudSync/1"


@dataclass(frozen=True)
class DavEntry:
    name: str
    is_dir: bool
    size: int = 0


def normalize_base_url(raw: str) -> str:
    """把用户填的网盘地址规范成以 / 结尾的 http(s) 根地址；不合法抛 invalid_arg。"""
    text = str(raw or "").strip()
    if not text:
        raise invalid_arg("请填写 WebDAV 地址（例如 https://dav.jianguoyun.com/dav/我的坚果云/）")
    if "://" not in text:
        text = "https://" + text
    parts = urllib.parse.urlsplit(text)
    if (parts.scheme not in ("http", "https") or not parts.netloc or not parts.hostname
            or any(ch.isspace() for ch in parts.netloc)):
        raise invalid_arg("WebDAV 地址格式不对，应为 http(s)://主机/路径/")
    path = parts.path if parts.path.endswith("/") else parts.path + "/"
    path = urllib.parse.quote(urllib.parse.unquote(path), safe="/:@!$&'()*+,;=-._~")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, "", ""))


class WebDAVClient:
    def __init__(self, base_url: str, username: str = "", password: str = ""):
        self.base_url = normalize_base_url(base_url)
        self.timeout = DEFAULT_TIMEOUT
        self.retry_delays = None             # 退出兜底可覆盖成更短的退避；None 跟随模块常量
        token = base64.b64encode(f"{username or ''}:{password or ''}".encode("utf-8")).decode("ascii")
        self._auth = "Basic " + token

    # ---------------- 公开操作 ----------------
    def list_dir(self, rel: str) -> list[DavEntry] | None:
        """列目录下一层；目录不存在返回 None。"""
        resp = self._call("PROPFIND", rel, {
            "data": PROPFIND_BODY, "allow_missing": True, "ok": (200, 207), "read_body": True,
            "headers": {"Depth": "1", "Content-Type": "application/xml; charset=utf-8"}})
        if resp is None:
            return None
        self_path = self._norm_path(urllib.parse.urlsplit(self._url(rel)).path)
        return [e for e in _parse_multistatus(resp, self_path) if e.name]

    def get(self, rel: str) -> bytes | None:
        return self._call("GET", rel, {"allow_missing": True, "read_body": True})

    def put(self, rel: str, data: bytes) -> None:
        self.ensure_dir(_parent(rel))
        self._call("PUT", rel, {"data": data, "ok": OK_WRITE,
                                "headers": {"Content-Type": "application/octet-stream"}})

    def ensure_dir(self, rel: str) -> None:
        parts = [p for p in str(rel or "").strip("/").split("/") if p]
        for i in range(1, len(parts) + 1):
            self._call("MKCOL", "/".join(parts[:i]), {"ok": (200, 201, 204, 405)})

    def delete(self, rel: str) -> None:
        self._call("DELETE", rel, {"ok": (200, 204, 404), "allow_missing": True})

    # ---------------- 传输与错误映射 ----------------
    def _call(self, method: str, rel: str, opts: dict | None = None):
        opts = opts or {}
        delays = RETRY_DELAYS if self.retry_delays is None else self.retry_delays
        attempts = len(delays) + 1
        last: AppError | None = None
        for attempt in range(attempts):
            try:
                resp = self._once(method, rel, opts)
                return _read_body(resp) if opts.get("read_body") else resp
            except _Missing:
                if opts.get("allow_missing"):
                    return None
                raise AppError(HTTP_FAILED, f"云端路径不存在：{rel}") from None
            except _Retryable as exc:
                last = exc.error
                if attempt < attempts - 1:
                    time.sleep(delays[attempt])
        raise last or AppError(NETWORK_FAILED, "云端同步网络请求失败")

    def _once(self, method: str, rel: str, opts: dict):
        ok = opts.get("ok") or OK_WRITE
        req = urllib.request.Request(self._url(rel), data=opts.get("data"), method=method)
        req.add_header("Authorization", self._auth)
        req.add_header("User-Agent", USER_AGENT)
        for key, value in (opts.get("headers") or {}).items():
            req.add_header(key, value)
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout)
            if resp.status not in ok:
                raise AppError(HTTP_FAILED, f"云端同步请求失败（HTTP {resp.status}）：{method} {rel}")
            return resp
        except urllib.error.HTTPError as exc:
            if exc.code in ok:               # MKCOL 已存在返回 405：属于可接受状态
                return exc
            if exc.code == 409 and opts.get("allow_missing"):
                raise _Missing() from None
            raise _map_http(exc, method, rel) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            raise _Retryable(AppError(NETWORK_FAILED, f"连不上云端网盘，请检查网络或地址：{exc}")) from None

    def _url(self, rel: str) -> str:
        quoted = "/".join(urllib.parse.quote(seg, safe="") for seg in str(rel or "").strip("/").split("/") if seg)
        return self.base_url + quoted

    @staticmethod
    def _norm_path(path: str) -> str:
        return urllib.parse.unquote(path).rstrip("/") or "/"


class _Missing(Exception):
    pass


class _Retryable(Exception):
    def __init__(self, error: AppError):
        super().__init__(error.message)
        self.error = error


def _read_body(resp) -> bytes:
    """响应体读取也纳入网络重试：连接被提前截断时抛 _Retryable。"""
    try:
        return resp.read()
    except (http.client.HTTPException, OSError) as exc:
        raise _Retryable(AppError(NETWORK_FAILED, f"读取云端响应中断，请重试：{exc}")) from None


def _map_http(exc: urllib.error.HTTPError, method: str, rel: str):
    status = int(exc.code or 0)
    if status == 404:
        return _Missing()
    if status in (401, 403):
        return AppError(AUTH_FAILED, "网盘账号或应用密码不对（若用坚果云，请确认填的是「应用密码」并在安全选项里开启第三方应用访问）")
    if status in RETRYABLE_STATUS:
        return _Retryable(AppError(HTTP_FAILED, f"云端网盘暂时不可用（HTTP {status}），稍后重试：{method} {rel}"))
    if status == 409:
        return AppError(HTTP_FAILED, f"云端目录不存在（HTTP 409）：{method} {rel}")
    return AppError(HTTP_FAILED, f"云端同步请求失败（HTTP {status}）：{method} {rel}")


def _parent(rel: str) -> str:
    text = str(rel or "").strip("/")
    return text.rsplit("/", 1)[0] if "/" in text else ""


def _parse_multistatus(data: bytes, self_path: str) -> list[DavEntry]:
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError):
        raise AppError(HTTP_FAILED, "网盘返回的目录列表格式不认识（不是合法的 WebDAV 响应）") from None
    return [e for e in (_parse_entry(item, self_path) for item in root.findall(f"{DAV}response")) if e]


def _parse_entry(item, self_path: str) -> DavEntry | None:
    href = (item.findtext(f"{DAV}href") or "").strip()
    if not href:
        return None
    raw_path = urllib.parse.unquote(urllib.parse.urlsplit(href).path)
    if (raw_path.rstrip("/") or "/") == self_path:
        return None
    is_dir, size = _parse_props(item)
    return DavEntry(name=raw_path.rstrip("/").rsplit("/", 1)[-1], is_dir=is_dir, size=size)


def _parse_props(item) -> tuple[bool, int]:
    for propstat in item.findall(f"{DAV}propstat"):
        if " 200 " not in (propstat.findtext(f"{DAV}status") or ""):
            continue
        prop = propstat.find(f"{DAV}prop")
        if prop is None:
            continue
        is_dir = prop.find(f"{DAV}resourcetype/{DAV}collection") is not None
        return is_dir, _int_text(prop.findtext(f"{DAV}getcontentlength"))
    return False, 0


def _int_text(text) -> int:
    try:
        return int(str(text or "0").strip() or 0)
    except ValueError:
        return 0