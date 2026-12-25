"""地址栏输入 → 可导航 URL、新窗口请求的地址取舍，以及浏览器覆盖层的几何计算。

纯函数，不碰 Tk / WebView，单测直接钉分支（tests/test_native_host.py）。
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urlsplit

from app.config import CONFIG

_WIN_PATH = re.compile(r"^[a-zA-Z]:[\\/]")
_DRIVE_AFTER_SLASH = re.compile(r"^/[a-zA-Z]:")
_HOST_LIKE = re.compile(r"^[\w-]+(\.[\w-]+)+(:\d+)?([/?#].*)?$")
# 本机名（可带端口/路径）与 IPv4 字面量。两者都补 http 而不是 https：
# 证书签不了 IP，路由器 / NAS / 本地 dev server 基本只开 http，补成 https 会直接
# ERR_SSL_PROTOCOL_ERROR，用户看到的是「地址没错却打不开」。
_LOCAL_HOST = re.compile(r"^(?:localhost|\[::1\])(?::\d+)?([/?#].*)?$", re.I)
_IP_LITERAL = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?([/?#].*)?$")
_ABSOLUTE_SCHEME = re.compile(r"^[a-zA-Z][\w+.-]*://")
# 能交给内置浏览器当网页打开的本地后缀（其余会变成下载，不是「打开网页」）。
# 与 app/core/attachment_kind.py::PAGE_SUFFIXES 同口径——platform 层不许 import core，
# 所以这份只能各写一遍；改一处必须两处一起改（tests/test_attachment_open_page.py 钉着）。
_PAGE_SUFFIX = {"html", "htm", "xhtml", "shtml"}


def as_float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _as_file(text: str) -> str | None:
    """本地路径 → file:// URL；不像是路径或文件不存在时返回 None。"""
    looks = _WIN_PATH.match(text) or text.startswith((".", "/", "\\"))
    if not looks:
        return None
    try:
        path = Path(text).expanduser()
        return path.resolve().as_uri() if path.exists() else None
    except (OSError, ValueError):
        return None


def _host_url(raw: str) -> str | None:
    """像主机的输入 → 补 scheme；不像主机返回 None。

    顺序很重要：本机名 / IP 字面量先判，否则 127.0.0.1 会被 _HOST_LIKE 当域名补成
    https；而 localhost:8080 一个点都没有，压根进不了 _HOST_LIKE，会掉进搜索词
    ——那是「输入 localhost:8080 却跳到搜索引擎」的由来。
    """
    if _LOCAL_HOST.match(raw) or _IP_LITERAL.match(raw):
        return "http://" + raw
    if _HOST_LIKE.match(raw):
        return "https://" + raw
    return None


def normalize_url(text: str, cfg: dict | None = None) -> str:
    """地址栏输入 → 可导航 URL。

    顺序：空 → 首页；带 scheme → 原样；本地存在的路径 → file://；
    像主机（本机/内网 → http，域名 → https）→ 补 scheme；其余当搜索词。
    """
    conf = cfg or CONFIG["browser"]
    raw = (text or "").strip()
    if not raw:
        return conf["home_url"]
    if "://" in raw or raw.lower().startswith("about:"):
        return raw
    file_url = _as_file(raw)
    if file_url:
        return file_url
    host = _host_url(raw)
    if host:
        return host
    return conf["search_url"] + quote(raw)


def start_url(app_url: str, page: str = "start.html") -> str:
    """应用页地址 → 起始页地址（与 index.html 同级，同一份静态目录）。

    起始页必须走 http 而不是 file://：WebView2 在 http 文档里不允许自己跳 file://，
    而起始页里的搜索框就是普通页面内跳转。
    """
    base = str(app_url or "").rsplit("/", 1)[0]
    return f"{base}/{page}" if base else page


def display_url(url: str, start: str) -> str:
    """地址栏显示值：起始页当空页——它是应用自带页，不算用户去过的地址。"""
    text = str(url or "")
    return "" if start and (text == start or text.startswith(start + "#")) else text


def empty_page(url: str) -> bool:
    """这份文档算不算「什么都没有」：空串、`about:blank`、浏览器的错误页。

    导航还没提交时 WebView2 给的就是 `about:blank`，导航失败时是
    `chrome-error://chromewebdata/`。两者都不能当成「页面来了」：前者掀开是一块
    底色——用户 2026-12-13 报的「打不开页面就直接灰屏，什么显示都没有」就是这条路；
    后者会把地址栏与标签名写成 `chrome-error://…`。
    """
    text = str(url or "").strip().lower()
    return not text or text == "about:blank" or text.startswith("chrome-error://")


# 内置浏览器自己的失败页（与起始页同级、同一份本地静态目录）。导航真失败或
# 超时兜底用完时，宿主把这块 WebView2 切到这里，而不是让用户看见原生错误页
# 或莫名跳回起始页。
ERROR_PAGE = "browser-error.html"


def error_page_base(start: str) -> str:
    """失败页的地址（不带查询串）；起始页地址还没算出来时返回空串。"""
    base = str(start or "").rsplit("/", 1)[0]
    return f"{base}/{ERROR_PAGE}" if base else ""


def error_page_url(start: str, target: str, reason: str = "") -> str:
    """失败页地址：把打不开的原地址与原因（failed / timeout）带在查询串里。"""
    base = error_page_base(start)
    if not base:
        return ""
    query = urlencode({"url": str(target or ""), "reason": str(reason or "")})
    return f"{base}?{query}"


def is_error_page(url: str, start: str) -> bool:
    """这条地址是不是内置浏览器的失败页（同源、同路径，忽略查询串与锚点）。

    失败页自己也会走注入脚本上报 `reportUrl` / `reportLoaded`；宿主靠这条认出
    它，别把内部地址写进 `tab.url`（地址栏要留着用户原本要去的那个网址）。
    """
    base = error_page_base(start)
    if not base:
        return False
    raw = str(url or "").split("?", 1)[0].split("#", 1)[0]
    return raw == base


def reuse_index(urls, target: str, start: str) -> int | None:
    """内部页（起始页 / 收藏夹 / 预览）已经开着时，该切到哪一个标签。

    只认同源：外站链接点两次仍开两个标签（与 Chrome 一致），否则「再开一个」
    这个动作会突然变成「跳回去」。`urls` 是各标签的显示地址（起始页为空串）。
    """
    shown = str(target or "")
    if not shown or not _same_origin(shown, start):
        return None
    for at, url in enumerate(urls):
        if url == shown:
            return at
    return None


def _same_origin(a: str, b: str) -> bool:
    try:
        pa, pb = urlsplit(a), urlsplit(b)
    except ValueError:
        return False
    return bool(pa.scheme) and (pa.scheme, pa.netloc) == (pb.scheme, pb.netloc)


def tab_label(url: str) -> str:
    """标签上显示什么：文档标题还没到时先拿地址顶一下（主机名 / 本地文件名）。

    空地址就是起始页，叫“新标签页”——起始页自己的 document.title 是
    “起始页 · Hortus”，摆在标签上不像浏览器。
    """
    text = str(url or "").strip()
    if not text:
        return "新标签页"
    if text.lower().startswith("file:"):
        # file://server/share/x.html 的 path 是 /share/x.html：取末段文件名；
        # 旧实现按主机名切，标签上会显示共享主机名而不是文件名。
        try:
            name = unquote(urlsplit(text).path).rstrip("/").rsplit("/", 1)[-1]
        except ValueError:
            name = ""
        return name or "新标签页"
    bare = _ABSOLUTE_SCHEME.sub("", text)
    return bare.split("/")[0] or bare.rsplit("/", 1)[-1] or "新标签页"


def popup_url(uri: str) -> str:
    """新窗口请求里的地址 → 值得另开一个标签的地址；开不了的返回空串。

    只认 `scheme://` 形式的完整地址：window.open() 不带参数（先开空壳再往壳里
    写文档那类）交回来的是 about:blank，data:/blob: 同理，照着导航要么开出一个
    空白标签，要么被 normalize_url 当搜索词拼进查询串。

    `//host/path` 也在这里判空：笔记外链经 `browser.js::externalTarget` 用
    `new URL(node.href, location.href)` 绝对化后才进来，漏进来的裸相对地址属于
    调用方没做到位；浏览器标签那条链路的 `window.open('//…')` 由注入脚本
    `browser_report.py::popup` 绝对化后再上报，两边口径不能混。
    """
    text = str(uri or "").strip()
    return text if _ABSOLUTE_SCHEME.match(text) else ""


def _local_path(url: str) -> Path | None:
    """`file://` 地址 → 本地路径；不是 file:// 或解不出来返回 None。"""
    text = str(url or "").strip()
    if not text.lower().startswith("file://"):
        return None
    try:
        parts = urlsplit(text)
        raw = unquote(parts.path)
        if parts.netloc and parts.netloc.lower() != "localhost":
            raw = f"//{parts.netloc}{raw}"           # file://server/share/x
        elif _DRIVE_AFTER_SLASH.match(raw):
            raw = raw[1:]                            # file:///C:/x 的 path 是 /C:/x
        return Path(raw)
    except (OSError, ValueError):
        return None


def local_page(url: str) -> bool:
    """这条 `file://` 是否指向一个**真的存在**的本地网页。

    正文里的 `[原文](C:\\...\\示例网页.html)` 点开走的是这条路：只放行 HTML，
    其余后缀交给 WebView2 会变成下载而不是"打开网页"——那些走 `open_path`
    交系统默认程序。存在性也要查，否则会开出一个空白标签页。
    """
    path = _local_path(url)
    if path is None:
        return False
    try:
        return path.is_file() and path.suffix.lower().lstrip(".") in _PAGE_SUFFIX
    except OSError:
        return False


def openable(url: str) -> bool:
    """值不值得为这条地址开一个浏览器标签：网页，或本地存在的 HTML。

    宿主 `open_external` 的唯一闸门。空壳地址（about:blank / data: / blob:）与
    不存在的本地文件都过不去——前者会被当搜索词，后者会开出一个空白页。
    """
    text = str(url or "")
    return text.lower().startswith(("http://", "https://")) or local_page(text)


def overlay_rect(top_css: float, scale: float,
                 width: int, height: int) -> tuple[int, int, int, int]:
    """浏览器覆盖层的位置与尺寸（物理像素）：铺满宽度，从工具栏下沿到底边。"""
    top = int(round(max(0.0, as_float(top_css)) * (scale or 1.0)))
    return 0, top, max(1, int(width)), max(1, int(height) - top)
