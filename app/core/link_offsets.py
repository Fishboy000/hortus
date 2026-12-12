"""代码块遮罩与字面量定位：遮罩保长度，字符偏移不改。

`linktext.strip_code` 用空格「替换」代码块，长度会变，没法拿来做偏移定位。
这里改成**等长遮罩**：代码块 / 行内代码的每个字符换成空格（保留换行），
其余字符原样保留，因此遮罩串与原文逐字符对齐，`find` 得到的下标就是原文下标。

只处理字符串，不碰仓储，可 100% 单测。
"""

from __future__ import annotations

from app.core import linktext


def _overlaps(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    start, end = span
    return any(start < other_end and other_start < end
               for other_start, other_end in spans)


def code_spans(text: str) -> list[tuple[int, int]]:
    """围栏代码块与行内代码的区间（半开），按 start 排序并合并重叠。"""
    if not text:
        return []
    spans = [m.span() for m in linktext.FENCE_RE.finditer(text)]
    if "`" in text:
        spans += [m.span() for m in linktext.INLINE_RE.finditer(text)
                  if not _overlaps(m.span(), spans)]
    if not spans:
        return []
    spans.sort()
    merged = [spans[0]]
    for start, end in spans[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def mask_text(text: str) -> str:
    """把代码区间换成等长空格（换行保留），供偏移 / 行号类扫描使用。"""
    if not text:
        return ""
    spans = code_spans(text)
    if not spans:
        return text
    parts: list[str] = []
    last = 0
    for start, end in spans:
        parts.append(text[last:start])
        parts.append("".join("\n" if ch == "\n" else " " for ch in text[start:end]))
        last = end
    parts.append(text[last:])
    return "".join(parts)


def literal_starts(text: str, needle: str) -> list[int]:
    """`needle` 在代码块外出现的全部起点（左到右、非重叠）。

    与 `str.find` 的差别只有一条：整体落在代码块 / 行内代码里的命中不算。
    与代码区间部分重叠的命中也不收——它已经碰到代码了，不冒这个险。
    """
    if not text or not needle:
        return []
    spans = code_spans(text)
    starts: list[int] = []
    pos = 0
    while True:
        pos = text.find(needle, pos)
        if pos < 0:
            return starts
        if not _overlaps((pos, pos + len(needle)), spans):
            starts.append(pos)
            pos += len(needle)
        else:
            pos += 1


def link_spans(text: str) -> list[tuple[int, int, str]]:
    """代码块外的 [[目标]] → (起点, 终点, 去空白后的目标)，按出现顺序。

    offset 是 `[[` 在原文里的 0 基字符偏移；遮罩保长度，所以遮罩上的下标
    可以直接拿来定位原文。
    """
    if not text or "[[" not in text:
        return []
    out: list[tuple[int, int, str]] = []
    for match in linktext.LINK_RE.finditer(mask_text(text)):
        target = match.group(1).strip()
        if target:
            out.append((match.start(), match.end(), target))
    return out


def line_of(text: str, offset: int) -> int:
    """0 基字符偏移 → 1 基行号。"""
    return text.count("\n", 0, max(0, offset)) + 1


def snippet_at(text: str, start: int, end: int, limit: int = 60) -> str:
    """命中处所在行的一段文字，压成单行，超长只留命中附近。"""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    line = " ".join(text[line_start:line_end].split())
    if len(line) <= limit:
        return line
    head = max(0, start - line_start - limit // 2)
    body = " ".join(text[line_start:line_end][head:head + limit].split())
    return f"…{body}…"


def _scan_body(found: dict, wanted: set[str], names: dict[int, str],
               item: tuple[int, str]) -> None:
    """扫一篇正文里的全部链接，命中断链目标的记进 found。"""
    nid, body = item
    for start, end, target in link_spans(body):
        if target not in wanted or linktext.looks_like_code(target):
            continue
        found.setdefault(target, []).append({
            "id": nid, "name": names.get(nid, str(nid)),
            "offset": start, "line": line_of(body, start),
            "snippet": snippet_at(body, start, end), "end_offset": end,
        })


def locate_dangling(texts: dict[int, str], wanted: set[str],
                    names: dict[int, str]) -> dict[str, list[dict]]:
    """给断链目标补「哪篇、第几个字符、第几行、上下文」，代码块里的不算。"""
    found: dict[str, list[dict]] = {}
    for item in texts.items():
        _scan_body(found, wanted, names, item)
    return found
