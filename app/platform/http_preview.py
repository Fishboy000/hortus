"""`GET /preview?p=<绝对路径>`：把本地 Markdown 拼成一页，交给内置浏览器。

**为什么后端不渲染 Markdown**：全仓库唯一的渲染器是 `web/js/markdown.js`，requirements
里故意没有 Markdown 库（只留五个必要项）。在这里再写一份 Python 版就是两套口径——
同一段正文在正文区与预览页排版不一样，是最难查的那类 bug。所以这一层只做三件事：
校验路径、把原文安全地塞进页面、让页面用同一个 markdown.js 渲染。

**为什么不直接开 `file:///x.md`**：Chromium 没有 .md 渲染器，`file://` 打开的是一屏
纯文本（或者直接下载）。预览页要的是排版，不是源码。

**内容为什么走 JSON 而不是拼进 HTML**：原文里出现 `</script>` 就会提前闭合脚本块，
把后半篇正文当 HTML 执行。`json.dumps` + 把 `</` 转成 `<\/` 是 JSON 的合法转义，
`JSON.parse` 还原后仍是原文，同时不可能闭合标签。

安全边界（只读、只本机）：
  - 只认绝对路径 + 已存在的**文件**，后缀白名单只有 md/markdown；
  - 只发文本，不执行、不写盘、不回目录；
  - 挡 DNS rebinding：Host 必须是回环名，且 `Sec-Fetch-Site` 不能是 cross-site
    （否则任意网页都能用 iframe 把本机 .md 读给用户看）。
"""

from __future__ import annotations

import json
import logging
from html import escape
from pathlib import Path
from urllib.parse import unquote

from app.platform.http_guard import cross_site, local_host

logger = logging.getLogger(__name__)

PREVIEW_PATH = "/preview"
# 与 app/core/preview_link.py 的 SUFFIXES 同口径（那边无点、这边带点，因为这里直接
# 比 Path.suffix）。两处都写是因为 platform 不许 import core；测试钉着两边不漂。
SUFFIXES = {".md", ".markdown"}
MAX_BYTES = 4 * 1024 * 1024        # 4 MB：正经笔记远到不了，防的是误指到日志/转储

# 首帧底色，与 web/css/tokens.css 的 --bg 两处同值（默认主题包「峡湾」；测试钉着不漂）。
# 另两套主题包的底色在下面的 BOOT_PACK_BG，按 localStorage 的 dg-accent 取。
BOOT_BG = {"light": "#f7f8fa", "dark": "#151a20"}
BOOT_PACK_BG = {
    "paper": {"light": "#fbf9f4", "dark": "#1c1814"},
    "broadsheet": {"light": "#f8f8f6", "dark": "#1f1f1e"},
}

# 必须内联在 `<link>` **之前**、由 parser 同步执行：
# 外链 CSS 是 render-blocking 的，但在它到达之前浏览器会先按默认白铺一帧——深色
# 主题下那道光就是用户说的「闪白」。这里同步读主题偏好（同源 localStorage 读得到，
# 隐私模式下读不到就跟系统），把根节点底色先定死；CSS 到了再由 `html{background}`
# 接管（DOMContentLoaded 时清掉内联，避免它压过变量）。
_BOOT_THEME = """<script>
(function () {
  var root = document.documentElement;
  var theme = '';
  var pack = '';
  try {
    theme = localStorage.getItem('dg-theme') || '';
    pack = localStorage.getItem('dg-accent') || '';
  } catch (e) { /* 存储被禁：按默认 */ }
  if (theme !== 'dark') { theme = 'light'; }   /* 与 app-shell.js 同一默认：light */
  var bg = {
    fjord: { light: '__FJORD_L__', dark: '__FJORD_D__' },
    paper: { light: '__PAPER_L__', dark: '__PAPER_D__' },
    broadsheet: { light: '__BROADSHEET_L__', dark: '__BROADSHEET_D__' }
  };
  if (!Object.prototype.hasOwnProperty.call(bg, pack)) { pack = 'fjord'; }   /* 历史 tone 值回落默认包 */
  root.setAttribute('data-theme', theme);
  root.setAttribute('data-accent', pack);
  root.style.colorScheme = theme;
  root.style.backgroundColor = bg[pack][theme];
  document.addEventListener('DOMContentLoaded', function () {
    root.style.backgroundColor = '';
  });
})();
</script>"""
_BOOT_THEME = (_BOOT_THEME
               .replace("__FJORD_L__", BOOT_BG["light"]).replace("__FJORD_D__", BOOT_BG["dark"])
               .replace("__PAPER_L__", BOOT_PACK_BG["paper"]["light"])
               .replace("__PAPER_D__", BOOT_PACK_BG["paper"]["dark"])
               .replace("__BROADSHEET_L__", BOOT_PACK_BG["broadsheet"]["light"])
               .replace("__BROADSHEET_D__", BOOT_PACK_BG["broadsheet"]["dark"]))

_SHELL = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{TITLE}}</title>
{{BOOT}}
<link rel="stylesheet" href="/css/tokens.css">
<link rel="stylesheet" href="/css/theme-packs.css">
<link rel="stylesheet" href="/css/markdown.css">
<link rel="stylesheet" href="/css/preview.css">
</head>
<body>
<div class="pv-head">
  <span class="pv-name">{{NAME}}</span>
  <span class="pv-path">{{PATH}}</span>
</div>
<main class="pv-body"><article id="doc" class="md"></article></main>
<script src="/js/ui.js"></script>
<!-- markdown.js 顶层就解构 G.ui.esc。直接加载正片 ui.js，不再在预览页维护一份
     转义替身——替身漏掉引号转义过一次，两套口径迟早继续分叉。 -->
<script type="application/json" id="doc-src">{{PAYLOAD}}</script>
<script src="/js/markdown-table.js"></script>
<script src="/js/markdown-media.js"></script>
<script src="/js/markdown.js"></script>
<script src="/js/preview.js"></script>
</body>
</html>
"""

_NOTICE = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{{TITLE}}</title>
{{BOOT}}
<link rel="stylesheet" href="/css/tokens.css">
<link rel="stylesheet" href="/css/theme-packs.css">
<link rel="stylesheet" href="/css/preview.css"></head>
<body><main class="pv-body pv-notice">
<p class="pv-notice-title">{{TITLE}}</p>
<p class="pv-notice-text">{{TEXT}}</p>
</main></body></html>
"""


def _send_html(handler, html: str, status: int = 200) -> None:
    body = html.encode("utf-8")
    try:
        handler.send_response(status)
        handler.send_header("Content-Type", "text/html; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        handler.close_connection = True


def _notice(handler, title: str, text: str, status: int) -> None:
    _send_html(handler, _NOTICE.replace("{{TITLE}}", escape(title))
               .replace("{{TEXT}}", escape(text))
               .replace("{{BOOT}}", _BOOT_THEME), status)


def _local_only(handler) -> bool:
    """Host 与 Sec-Fetch-Site 两道：拦的是「别的网站借浏览器读本机文件」。

    判断本身在 http_guard，与 /api、/ws 同口径（IPv6 的 Host 也一并认）。
    """
    if not local_host(handler.headers):
        logger.warning("预览页拒绝了非回环 Host：%s", handler.headers.get("Host"))
        return False
    if cross_site(handler.headers):
        logger.warning("预览页拒绝了跨站请求（Sec-Fetch-Site: cross-site）")
        return False
    return True


def _read_text(path: Path) -> tuple[str, bool]:
    """读正文。返回 (文本, 是否被截断)。

    编码：先 UTF-8（带 BOM 的记事本文件很多），再 GBK（中文 Windows 的老文件）。
    截断按字节切，可能切断多字节字符——最后一步用 replace 兜住，宁可丢一个字符，
    也不能让整个预览页因为一个坏字节变成错误页。

    **先看大小再读**：`read_bytes()` 会把整个文件吞进内存，误指到一个几百 MB 的
    日志时就是一次 OOM；这里最多只读 `MAX_BYTES`。
    """
    truncated = path.stat().st_size > MAX_BYTES
    with open(path, "rb") as fh:
        data = fh.read(MAX_BYTES)
    for enc in ("utf-8-sig", "gbk"):
        try:
            return data.decode(enc), truncated
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace"), truncated


def serve_preview(handler, query: dict) -> None:
    """`GET /preview?p=` 的入口，由 http_server.do_GET 分发。"""
    if not _local_only(handler):
        _notice(handler, "这个地址不从外部页面开放", "预览页只接受本机窗口的直接访问。", 403)
        return
    raw = unquote((query.get("p") or [""])[0]).strip()
    if not raw:
        _notice(handler, "缺少文件路径", "用法：/preview?p=<绝对路径>", 400)
        return
    path = Path(raw).expanduser()
    if not path.is_absolute():
        _notice(handler, "只支持绝对路径", f"收到的是：{raw}", 400)
        return
    if path.suffix.lower() not in SUFFIXES:
        _notice(handler, "这个后缀不预览", "预览页只渲染 Markdown（.md / .markdown）。", 400)
        return
    if not path.is_file():
        _notice(handler, "文件不在了", f"找不到：{path}", 404)
        return
    try:
        text, truncated = _read_text(path)
    except OSError as exc:
        logger.warning("预览读取失败(%s)：%s", path, exc)
        _notice(handler, "读不出来", f"{path.name}：{exc.strerror or exc}", 500)
        return
    if truncated:
        text += f"\n\n---\n\n**（文件超过 {MAX_BYTES // 1024 // 1024} MB，只显示了开头一段）**\n"
    payload = json.dumps({"name": path.name, "path": str(path), "text": text},
                         ensure_ascii=False).replace("</", "<\\/")
    html = (_SHELL.replace("{{TITLE}}", escape(path.name))
            .replace("{{NAME}}", escape(path.name))
            .replace("{{PATH}}", escape(str(path)))
            .replace("{{BOOT}}", _BOOT_THEME)
            .replace("{{PAYLOAD}}", payload))
    _send_html(handler, html)
