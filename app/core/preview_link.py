"""Markdown 预览页的地址：磁盘路径 → `/preview?p=<绝对路径>`。

为什么放在 core：拼地址的是 services 层（`app/services/attachment_ops.py`），真正
接这个地址的是 platform 层（`app/platform/http_preview.py`）；这两层互相不许 import
（见 `tools/map_check.py` 的 ALLOWED_EDGES），能共用的位置只剩 core。platform 那边
另写一份 `PREVIEW_PATH` 常量，`tests/test_markdown_preview.py` 钉着两边不漂。

为什么是**相对**地址：http 端口是启动时系统分配的（`config` 里 `port=0`，还会绕开
浏览器封禁端口），services 层根本不知道自己挂在哪个端口上；前端 `location.origin`
一定是对的，让它补协议与端口。
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

PREVIEW_PATH = "/preview"

# 能进预览页的后缀。与 `app/core/attachment_kind.py::MARKDOWN_SUFFIXES` 同口径，
# 那份管「哪个入口该走预览」，这份管「预览页收不收」。
SUFFIXES = frozenset({"md", "markdown"})


def preview_url(path: Path | str) -> str:
    """绝对路径 → 预览页地址。中文 / 空格 / `#` 全部百分号编码。

    `quote()` 默认不转义 `\` 以外的安全字符，Windows 路径里的反斜杠会变成 `%5C`，
    到服务端 `unquote` 后照样是 `C:\\...`；`#` 必须编码，否则会被当成锚点、
    表现是「打开了但只显示半页」。
    """
    return f"{PREVIEW_PATH}?p={quote(str(path))}"
