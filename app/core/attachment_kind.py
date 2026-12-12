"""附件类型分组：后缀 → 图片 / 影音 / 文档 / 其它。纯函数，无 IO。

筛选条要的是"一眼能看懂的四类"，不是 MIME——真实库 778 图 / 280 影音 /
21 文档 / 7 其它，四条粗分类就够把范围砍掉一个数量级。
音频并进影音：它和视频一样"要播放才看得见内容"，单开一条筛选不值当。
"""

from __future__ import annotations

IMAGE = "image"
VIDEO = "video"
DOCUMENT = "document"
OTHER = "other"
ALL = "all"
KINDS = (IMAGE, VIDEO, DOCUMENT, OTHER)
LABELS = {IMAGE: "图片", VIDEO: "影音", DOCUMENT: "文档", OTHER: "其它"}

# 能当「网页」打开的本地后缀。与 app/platform/browser_url.py 的 `_PAGE_SUFFIX` 同口径：
# 那份管「宿主该不该为这条 file:// 开标签」，这份管「附件要不要交给内置浏览器」。
# 必须各写一遍——platform 层不许 import core（见 tools/map_check.py 的 ALLOWED_EDGES）。
PAGE_SUFFIXES = frozenset({"html", "htm", "xhtml", "shtml"})

# 能**由我们自己**渲染成一页的本地后缀。与 PAGE_SUFFIXES 是两件事：
# 网页是「浏览器自己会渲染」，Markdown 是「浏览器不会渲染」（Chromium 没有 .md 渲染器，
# 直接 file:// 打开是纯文本或下载），得先过 `/preview` 拼成一页再由前端 markdown.js 排版。
MARKDOWN_SUFFIXES = frozenset({"md", "markdown"})

_GROUPS = {
    IMAGE: frozenset({
        "jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "avif", "heic", "heif",
        "tif", "tiff", "ico", "raw",
    }),
    VIDEO: frozenset({
        "mp4", "avi", "mov", "mkv", "wmv", "flv", "webm", "m4v", "mpg", "mpeg", "3gp",
        "mp3", "wav", "m4a", "flac", "aac", "ogg", "wma",
    }),
    DOCUMENT: frozenset({
        "doc", "docx", "txt", "md", "pdf", "html", "htm", "rtf", "odt", "epub",
        "xls", "xlsx", "csv", "ppt", "pptx", "py", "js", "json", "sql", "canvas",
    }),
}


def kind_of(suffix: str) -> str:
    """后缀（带不带点都行）→ 大类；认不出的一律 other。"""
    clean = (suffix or "").strip().lower().lstrip(".")
    for kind, suffixes in _GROUPS.items():
        if clean in suffixes:
            return kind
    return OTHER


def kind_of_item(item: dict) -> str:
    """对 `_brief` 出的条目判类型：它已经算好 suffix，不再拆一次文件名。"""
    return kind_of(item.get("suffix") or "")


def is_page(suffix: str) -> bool:
    """后缀（带不带点、大小写都行）是不是一张能直接渲染的网页。"""
    return (suffix or "").strip().lower().lstrip(".") in PAGE_SUFFIXES


def is_markdown(suffix: str) -> bool:
    """后缀是不是 Markdown（要经 `/preview` 渲染，不能直接 file:// 打开）。"""
    return (suffix or "").strip().lower().lstrip(".") in MARKDOWN_SUFFIXES


def counts(items: list[dict]) -> dict:
    """整批命中 → 各类型条数（含 all 总数）。"""
    out = {ALL: 0, **{kind: 0 for kind in KINDS}}
    for item in items:
        out[ALL] += 1
        out[kind_of_item(item)] += 1
    return out


def pick(items: list[dict], kind: str = "") -> list[dict]:
    """按类型取子集；空 / all 表示全部。未知值不做兜底——接口层已先把它拦成参数错误。"""
    if not kind or kind == ALL:
        return list(items)
    return [item for item in items if kind_of_item(item) == kind]


def page(items: list[dict], kind: str = "") -> dict:
    """筛选条要的两样东西：命中的子集 + 各类型条数。

    条数按**整批命中**算，不随选中项缩水——否则点开「图片」之后，
    影音/文档的数字会跟着掉，看起来像"筛完之后别的东西还是不是命中"被改了。
    """
    return {"items": pick(items, kind), "counts": counts(items)}
