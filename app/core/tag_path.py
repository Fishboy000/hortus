"""标签路径解析与前缀匹配——纯函数。

旧数据标签形如 `情绪/正面/愉悦`，三级以 `/` 分隔。
"""

from __future__ import annotations

SEP = "/"


def parse_tag_path(path: str) -> list[str]:
    """`情绪/正面/愉悦` → ['情绪', '正面', '愉悦']，忽略空段。"""
    if not path:
        return []
    return [p.strip() for p in str(path).split(SEP) if p.strip()]


def join_tag_path(parts: list[str]) -> str:
    return SEP.join(p for p in parts if p)


def match_prefix(tag: str, prefix: str) -> bool:
    """tag 是否等于 prefix 或以 `prefix/` 开头。

    必须按路径段匹配而非字符串前缀——否则 `情绪/正` 会误匹配 `情绪/正面`。
    """
    if not prefix:
        return True
    if tag == prefix:
        return True
    return tag.startswith(prefix + SEP)


def count_by_prefix(tags: list[str], prefix: str) -> int:
    return sum(1 for t in tags if match_prefix(t, prefix))


def build_tag_tree(all_tags: list[str], emotion_order: list[str] | None = None) -> list[dict]:
    """构造三级标签树。

    返回节点：{name, path, count, children}
    - count = 该前缀下的标签出现总次数（含子级）
    - 情绪子类按 emotion_order 固定排序（正面/中性/负面），其余按名称
    """
    order = emotion_order or []
    root: dict = {}

    for tag in all_tags:
        parts = parse_tag_path(tag)
        if not parts:
            continue
        cur = root
        for i, part in enumerate(parts):
            node = cur.setdefault(part, {"count": 0, "children": {}})
            node["count"] += 1
            cur = node["children"]

    return _to_list(root, "", order)


def _to_list(level: dict, prefix: str, order: list[str]) -> list[dict]:
    """把一层 {名称: {count, children}} 递归转成排好序的树节点列表。"""
    items: list[dict] = []
    for name, data in level.items():
        path = join_tag_path([prefix, name]) if prefix else name
        kids = _to_list(data["children"], path, order)
        items.append({
            "name": name,
            "path": path,
            "count": data["count"],
            "children": kids,
        })
    items.sort(key=lambda x: _rank(x["name"], order))
    return items


def _rank(name: str, order: list[str]) -> tuple:
    """固定顺序表里的词按表序，其余按名称排在后面。"""
    if name in order:
        return (0, order.index(name), name)
    return (1, 0, name)
