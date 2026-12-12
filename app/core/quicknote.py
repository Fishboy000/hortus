"""快捷记录的纯逻辑：模板骨架、占位符、标题派生、正文收尾。

这里没有 IO，也不认识节点与路径。模板正文里只有四种占位符会参与渲染：

    {date} / {date:year|month|day|weekday|hour|minute|second|month_name}
    {content} / {cursor}   —— 光标落点（渲染时删掉，只留位置）
    {title}                —— 提交时才替换，打开面板时原样保留供选中

认不出的花括号（例如 Markdown 里的 `{foo}`）原样保留；这一点与旧版
`str.format` 不同——旧版遇到任意字面量花括号就会抛 KeyError，整条记录打不开。
"""

from __future__ import annotations

import re
from datetime import datetime

DEFAULT_TEMPLATES = (
    {"id": "blank", "name": "空白", "target_node_id": None, "body": ""},
    {"id": "default", "name": "默认模板", "target_node_id": None,
     "body": "# {title}\n\n{content}\n\n---\n创建时间：{date}"},
    {"id": "diary", "name": "日记", "target_node_id": None,
     "body": "# {date:year}.{date:month}.{date:day}（{date:weekday}）\n---\n{content}"},
    {"id": "excerpt", "name": "读书摘录", "target_node_id": None,
     "body": "## {title}\n\n{content}\n\n> ——《书名》\n\n{date}"},
)

TOKEN_RE = re.compile(r"\{(date(?::[a-z_]+)?|content|cursor|title)\}")
TITLE_TOKEN = "{title}"
UNDERSCORE_HEADING = re.compile(r"^#{1,6}\s+")
LIST_MARK = re.compile(r"^[-*>]\s+")
EMPHASIS = re.compile(r"[*_`]")
SEPARATOR = re.compile(r"[-—=]+")
WEEKDAYS = ("星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六")
MONTHS_CN = ("一月", "二月", "三月", "四月", "五月", "六月",
             "七月", "八月", "九月", "十月", "十一月", "十二月")


def default_templates() -> list[dict]:
    """内置模板的副本。target_node_id=None 表示「默认收件箱」。"""
    return [dict(item) for item in DEFAULT_TEMPLATES]


def render_template(body: str, now: datetime | None = None) -> dict:
    """把模板正文渲染成骨架，返回 `{skeleton, caret, title_index}`。

    `{content}` / `{cursor}` 只留第一个的位置；`{title}` 保留字面量，
    前端据此选中它，用户直接打字就是标题。
    """
    body = body or ""
    now = now or datetime.now()
    out = ""
    caret = -1
    last = 0
    for match in TOKEN_RE.finditer(body):
        out += body[last:match.start()]
        token = match.group(1)
        if token in ("content", "cursor"):
            if caret < 0:
                caret = len(out)
        elif token == "title":
            out += TITLE_TOKEN
        else:
            out += _date_value(token, now)
        last = match.end()
    out += body[last:]
    if caret < 0:
        caret = len(out)

    text, caret = _normalize_around_caret(out, caret)
    return {"skeleton": text, "caret": caret, "title_index": text.find(TITLE_TOKEN)}


def derive_title(body: str, limit: int) -> str:
    """从正文第一行有意义的内容派生标题；没有就返回空串。"""
    for raw in (body or "").splitlines():
        line = _title_line(raw)
        if not line or line == TITLE_TOKEN or SEPARATOR.fullmatch(line):
            continue
        return line if len(line) <= limit else line[:limit] + "…"
    return ""


def tidy(body: str) -> str:
    """收尾：去行尾空白、折叠 3 个以上换行、去掉首尾空行。"""
    text = re.sub(r"[ \t]+$", "", body or "", flags=re.MULTILINE)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip("\n")


def _date_value(token: str, now: datetime) -> str:
    """日期占位符；未知子键原样返回，绝不让模板整体失败。"""
    if token == "date":
        return f"{now.year:04d}-{now.month:02d}-{now.day:02d}"
    part = _date_part(token[5:], now)
    return part if part is not None else "{" + token + "}"


def _date_part(key: str, now: datetime) -> str | None:
    if key == "year":
        return f"{now.year:04d}"
    if key == "month":
        return f"{now.month:02d}"
    if key == "day":
        return f"{now.day:02d}"
    if key == "weekday":
        return WEEKDAYS[(now.weekday() + 1) % 7]
    if key == "hour":
        return f"{now.hour:02d}"
    if key == "minute":
        return f"{now.minute:02d}"
    if key == "second":
        return f"{now.second:02d}"
    if key == "month_name":
        return MONTHS_CN[now.month - 1]
    return None


def _normalize_around_caret(text: str, caret: int) -> tuple[str, int]:
    """去掉 `{content}` 留下的空行：光标前最多 1 个换行，光标后 2 个。"""
    raw_left, raw_right = text[:caret], text[caret:]
    left = re.sub(r"\n{3,}", "\n\n", re.sub(r"\n+$", "\n", raw_left))
    right = raw_right
    if raw_left:
        right = re.sub(r"^\n+", "\n\n", right)
    right = re.sub(r"\n{3,}", "\n\n", right)
    return left + right, len(left)


def _title_line(raw: str) -> str:
    line = UNDERSCORE_HEADING.sub("", raw.strip())
    line = LIST_MARK.sub("", line)
    return EMPHASIS.sub("", line).strip()
