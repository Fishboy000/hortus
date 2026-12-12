"""回收站的恢复计划：把一条 trash 条目算成「要加回的 Node + 正文」。纯计算，不碰仓储。

两种结构分流：嵌套（v2 写的，一个条目含整棵子树）与扁平（旧数据遗留，一条一个节点）。

**id 冲突必须整批重编号**：快照里的 id 可能已经被新节点占用（用户删完之后又建了
新笔记，id 会被复用到同一个数），直接覆盖会毁掉现存节点并串掉正文。
"""

from __future__ import annotations

from app.core.models import Node
from app.core.trashview import as_int, is_tree

TRASH_ONLY = {
    "deleted_at", "original_parent_id", "child_ids", "children",
    "original_id", "parent_in_trash", "content",
}


def plan_restore(entry: dict, taken: set[int], next_id: int):
    """返回 (要加回的 Node 列表, {节点 id: 正文})。"""
    if is_tree(entry):
        return _plan_tree(entry, taken, next_id)
    return _plan_flat(entry, taken, next_id)


def _plan_tree(entry: dict, taken: set[int], next_id: int):
    pairs = _tree_pairs(entry)
    if not pairs:
        return [], {}
    id_map = assign_ids([raw["id"] for raw, _ in pairs], taken, next_id)
    root_parent = live_parent(entry.get("parent_id"), taken)
    nodes, texts = [], {}
    for raw, text in pairs:
        old = raw["id"]
        raw = dict(raw)
        raw["id"] = id_map[old]
        raw["parent_id"] = id_map.get(raw["parent_id"], root_parent)
        nodes.append(Node.from_dict(raw))
        if text:
            texts[id_map[old]] = text
    return nodes, texts


def _tree_pairs(entry: dict) -> list[tuple[dict, str]]:
    """把 items 摊成 [(干净节点字典, 正文)]；结构不对的条目跳过不崩。"""
    pairs: list[tuple[dict, str]] = []
    for item in entry.get("items") or []:
        if not isinstance(item, dict):
            continue
        raw = node_dict(item.get("node"))
        if raw is None:
            continue
        pairs.append((raw, str(item.get("content") or "")))
    return pairs


def _plan_flat(entry: dict, taken: set[int], next_id: int):
    """旧结构：一条一个节点，正文内联在 content 字段。"""
    raw = node_dict(entry)
    if raw is None:
        return [], {}
    old = raw["id"]
    new_id = old if old not in taken else next_id
    raw["id"] = new_id
    raw["parent_id"] = live_parent(
        entry.get("original_parent_id", entry.get("parent_id")), taken)
    text = str(entry.get("content") or "")
    return [Node.from_dict(raw)], ({new_id: text} if text else {})


def node_dict(source) -> dict | None:
    """剥掉回收站专有字段，留下干净节点字典；没有合法 id 就返回 None。"""
    if not isinstance(source, dict):
        return None
    node_id = as_int(source.get("id"))
    if node_id is None:
        return None
    raw = {k: v for k, v in source.items() if k not in TRASH_ONLY}
    raw["id"] = node_id
    raw["parent_id"] = as_int(raw.get("parent_id"))
    return raw


def live_parent(parent_id, taken: set[int]) -> int | None:
    """父节点还在就挂回去，否则落根——回收站里父级可能已被彻底删掉。"""
    pid = as_int(parent_id)
    return pid if pid in taken else None


def assign_ids(old_ids: list[int], taken: set[int], next_id: int) -> dict[int, int]:
    """id 与现存节点不冲突就原样保留（保住正文引用），冲突则整批重编号。"""
    if not (set(old_ids) & taken):
        return {old: old for old in old_ids}
    cursor = max(next_id, max(old_ids, default=0) + 1)
    mapping: dict[int, int] = {}
    for old in old_ids:
        mapping[old] = cursor
        cursor += 1
    return mapping
