"""链接文本解析：从正文里认出 [[节点名]]，并判断它像不像真链接。

纯函数，无 IO、不碰仓储，可 100% 单测。放 core 层是因为它只处理字符串——
「这个目标到底指向哪个节点」的解析在 services/reference_service.py。

判据全部来自真实数据实测，不是臆想：
- 节点 767「18 笔记怎么管」在 ```markdown 块里写 [[张三]] [[支付系统]]，
  节点 462「3.0 老代码」直接贴了 f"[[{current_name}]]" —— 都不是链接。
- 早期 31 个断链里 5 个属于代码/模板残留，混进清单会让人没法下手。
- 节点 932「示例笔记」6 处 [[返回目录]](# 目录) 是 Markdown 锚点链接，
  不是节点引用：`]]` 后紧跟 `(` 一律让给 Markdown，不报断链、也不参与改名联动。
"""

from __future__ import annotations

import difflib
import re

from app.core.models import Node

# `]]` 后紧跟 `(` 说明这是 Markdown 链接的双方括号写法（[[文字]](# 目录)、
# [[x]](url "标题")、[[x]](<url>)、[[x]](url#anchor)、![[图]](url)），不是双链；
# 只有后面没有 `(` 的 [[名字]] 才算节点引用。前端 web/js/markdown.js 同口径。
LINK_RE = re.compile(r"\[\[([^\[\]\n]{1,120})\]\](?!\()")
FENCE_RE = re.compile(r"```.*?```|~~~.*?~~~", re.S)
INLINE_RE = re.compile(r"`[^`\n]*`")
# 命中任一个字符就当代码/模板，而不是笔记名
CODE_CHARS = frozenset("'\"(){};=<\\|`$")
HINT_CUTOFF = 0.5
HINT_MAX = 3
# 推荐排序按 0.1 分桶：桶内不再比 ratio，改比长度接近度（见 name_hints）
HINT_BUCKET = 0.1


def strip_code(text: str) -> str:
    """去掉围栏代码块和行内代码：里面的 [[x]] 是语法示例，不是链接。"""
    if not text:
        return ""
    if "```" in text or "~~~" in text:
        text = FENCE_RE.sub(" ", text)
    if "`" in text:
        text = INLINE_RE.sub(" ", text)
    return text


def extract_links(text: str) -> list[str]:
    """按出现顺序抽取 [[目标]]，保序去重。已排除代码块与 Markdown 链接。"""
    if not text or "[[" not in text:
        return []
    out: list[str] = []
    for raw in LINK_RE.findall(strip_code(text)):
        name = raw.strip()
        if name and name not in out:
            out.append(name)
    return out


def looks_like_code(target: str) -> bool:
    """目标更像代码或占位模板吗？真断链要修，代码残留只该被忽略。"""
    if not target:
        return True
    if target.startswith("{") and target.endswith("}"):
        return True
    return any(ch in CODE_CHARS for ch in target)


def _score_hint(target: str, name: str) -> tuple[int, int] | None:
    """单个候选的排序键 (分桶, 长度差)；不够相似返回 None。

    先用 real_quick/quick 快筛——大部分名字在这一步就被排除，不用算精确比率。
    """
    if not name:
        return None
    matcher = difflib.SequenceMatcher(None, target, name)
    if matcher.real_quick_ratio() < HINT_CUTOFF or matcher.quick_ratio() < HINT_CUTOFF:
        return None
    ratio = matcher.ratio()
    if ratio < HINT_CUTOFF:
        return None
    return -int(ratio / HINT_BUCKET), abs(len(target) - len(name))


def name_hints(target: str, names: list[str], limit: int = HINT_MAX) -> list[str]:
    """给断链找最相近的已有节点名。「老张」应当推荐出「老陈」。

    没有直接用 difflib.get_close_matches：它按 ratio 纯排序，而 2M/(la+lb) 会让
    「扩展名」占优——实测「老张」的第一建议变成「老张的宝贝」（ratio .57），
    正确答案「老陈」只有 .50 被挤到后面。改法是把 ratio 按 0.1 分桶，桶内改按
    长度接近度排，让短名优先。
    """
    if not target or not names:
        return []
    scored: list[tuple[int, int, str]] = []
    for name in names:
        key = _score_hint(target, name)
        if key is not None:
            scored.append((*key, name))
    scored.sort()
    return [name for _, _, name in scored[:limit]]


def link_snippet(text: str, target: str, length: int = 60) -> str:
    """取 [[target]] 出现处的前后文，压成一行。"""
    needle = f"[[{target}]]"
    pos = text.find(needle)
    if pos < 0:
        return ""
    start = max(0, pos - length // 2)
    end = min(len(text), pos + len(needle) + length // 2)
    body = " ".join(text[start:end].split())
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{body}{suffix}"


def scan_links(nodes: list[Node], texts: dict[int, str]) -> dict[int, list[str]]:
    """一次扫完所有正文 → {节点 id: [链接目标]}。没有 [[]] 的直接跳过。"""
    out: dict[int, list[str]] = {}
    for node in nodes:
        links = extract_links(texts.get(node.id, ""))
        if links:
            out[node.id] = links
    return out


def backlink_via(other: Node, node: Node, scanned: dict[int, list[str]],
                 texts: dict[int, str]) -> tuple[str, str] | None:
    """other 是怎么引用 node 的：(via, snippet)；没引用返回 None。

    via = "link"（正文写了 [[node.name]]）或 "ref"（referenced_node_ids 里有 node.id）。
    真实数据里两条路都在用，只认一条会漏掉近一半关系。
    """
    if other.id == node.id:
        return None
    if node.name in scanned.get(other.id, []):
        return "link", link_snippet(texts.get(other.id, ""), node.name)
    if node.id in (other.referenced_node_ids or []):
        return "ref", ""
    return None


def link_pairs(scanned: dict[int, list[str]]):
    """把 {节点 id: [目标]} 摊平成 (id, 目标) 序列，便于单层遍历。"""
    for nid, links in scanned.items():
        for target in links:
            yield nid, target


def collect_dangling(scanned: dict[int, list[str]],
                     index: dict[str, list[Node]],
                     by_id: dict[int, Node]) -> tuple[dict[str, list[dict]], int]:
    """分出真断链（目标名不在库里）与代码/模板类，后者只计数不入清单。

    写成 if + continue 而不是 if/elif：elif 在 AST 里是 If 的嵌套子节点，
    会被 tools/map_check.py 的嵌套检查多算一层。
    """
    sources: dict[str, list[dict]] = {}
    code_like = 0
    for nid, target in link_pairs(scanned):
        if looks_like_code(target):
            code_like += 1
            continue
        if target not in index:
            source = by_id[nid].name if nid in by_id else str(nid)
            sources.setdefault(target, []).append({"id": nid, "name": source})
    return sources, code_like
