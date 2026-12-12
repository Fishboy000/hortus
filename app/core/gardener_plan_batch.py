"""园丁计划的批量展开：node_ids / attachment_ids / target_ids。

从 gardener_plan 拆出，那边加完新建 / 删除 / 改写已越 300 行。纯函数、无 IO。
"""

from __future__ import annotations

from app.core import plan_text as pt

NODE_BATCH = ("move_node", "add_tag", "remove_tag")
REF_BATCH = ("add_node_ref", "add_att_ref", "add_att_refs")
CREATE = "create_node"


def expand_batches(raw_ops, names: dict | None = None, parents: dict | None = None):
    """把一条批量条目展开成逐条；展开后仍走逐条确认与逐条撤销。

    展开出的条目带上 `_idx`（模型原始 ops 下标，1 起）与 `_sub`（同一条展开出的
    第几条，1 起，仅多条时加），供 reject 回话定位；这些键在出计划前会被剥掉。
    """
    if not isinstance(raw_ops, list):
        return raw_ops
    out: list = []
    for idx, item in enumerate(raw_ops, start=1):
        parts = _expand_one(item, names or {}, parents or {})
        many = len(parts) > 1
        for sub, part in enumerate(parts, start=1):
            if isinstance(part, dict):
                part = dict(part)
                part["_idx"] = idx
            else:
                # 非对象条目也要记住原始下标；用占位字典带过去，shape 仍按「不是对象」拒。
                part = {"_bad_item": part, "_idx": idx}
            if many:
                part["_sub"] = sub
            out.append(part)
    _link_create_parents(out, names or {})
    return out


def _link_create_parents(items: list, names: dict) -> None:
    """名字型父节点：新建只认同批更早一条；移动还可落到全库唯一名。

    同名取最近一条新建；全库重名或查无此名时留给 shape 出可读的 reject。
    """
    seen: list[tuple[str, str]] = []
    by_name = _name_index(names)
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        kind = pt.text(item.get("kind"))
        if kind == CREATE:
            _link_create_one(item, index, seen)
        elif kind == "move_node":
            _link_move_parent(item, seen, by_name)


def _link_create_one(item: dict, index: int, seen: list) -> None:
    token = f"new{index}"
    item["aref"] = token
    raw = item.get("parent_id")
    if isinstance(raw, str) and raw.strip() and not raw.strip().isdigit():
        name = pt.clean_name(raw)
        hit = next((tok for old, tok in reversed(seen) if old == name), "")
        if hit:
            item["parent_ref"] = hit
            item["parent_ref_name"] = name
    name = pt.clean_name(item.get("name"))
    if name:
        seen.append((name, token))


def _name_index(names: dict) -> dict:
    out: dict[str, list] = {}
    for node_id, name in (names or {}).items():
        if name:
            out.setdefault(str(name), []).append(node_id)
    return out


def _link_move_parent(item: dict, seen: list, by_name: dict) -> None:
    raw = item.get("to_parent_id")
    if not (isinstance(raw, str) and raw.strip() and not raw.strip().isdigit()):
        return
    name = pt.clean_name(raw)
    item["to_parent_id"] = None
    hit = next((tok for old, tok in reversed(seen) if old == name), "")
    if hit:
        item["to_parent_ref"] = hit
        item["to_parent_ref_name"] = name
        return
    ids = by_name.get(name) or []
    if len(ids) == 1:
        item["to_parent_id"] = ids[0]
    elif ids:
        item["_move_problem"] = f"有 {len(ids)} 个同名节点「{name}」，请改用节点 id"
    else:
        item["_move_problem"] = f"没有叫「{name}」的节点；请改用节点 id"


def _expand_one(item, names: dict, parents: dict) -> list:
    if not isinstance(item, dict):
        return [item]
    if item.get("kind") == "move_attachment":
        return _by_attachment(item)
    ids = item.get("node_ids")
    if isinstance(ids, list) and ids:
        expanded = _by_node_kind(item, ids, names, parents)
        if expanded:
            return expanded
    targets = item.get("target_ids")
    if isinstance(targets, list) and targets and item.get("kind") in REF_BATCH:
        return _by_target(item, targets)
    return [item]


def _by_attachment(item: dict) -> list:
    ids = item.get("attachment_ids")
    if not isinstance(ids, list) or not ids:
        return [item]
    base = {key: value for key, value in item.items() if key != "attachment_ids"}
    return [{**base, "attachment_id": att_id} for att_id in ids]


def _by_node_kind(item: dict, ids: list, names: dict, parents: dict) -> list:
    kind = item.get("kind")
    if kind in NODE_BATCH:
        picked = _prune_ancestors(ids, parents) if kind == "move_node" else ids
        return _by_node(item, picked)
    if kind == "rename_node":
        return _by_rename(item, ids, names)
    return []


def _prune_ancestors(ids: list, parents: dict) -> list:
    """父子同时选中时只搬最上层：后代跟着父节点一起走，不再单独生成一条。"""
    selected = set(ids)
    return [node_id for node_id in ids
            if not _has_selected_ancestor(node_id, selected, parents)]


def _has_selected_ancestor(node_id, selected: set, parents: dict) -> bool:
    seen = set()
    cur = parents.get(node_id)
    while cur is not None and cur not in seen:
        if cur in selected:
            return True
        seen.add(cur)
        cur = parents.get(cur)
    return False


def _by_node(item: dict, ids: list) -> list:
    base = {key: value for key, value in item.items() if key != "node_ids"}
    return [{**base, "node_id": node_id} for node_id in ids]


def _by_target(item: dict, targets: list) -> list:
    base = {key: value for key, value in item.items() if key != "target_ids"}
    return [{**base, "target_id": target} for target in targets]


def _by_rename(item: dict, ids: list, names: dict) -> list:
    new_names = item.get("new_names")
    if isinstance(new_names, list) and new_names:
        return _by_new_names(item, ids, new_names)
    prefix = pt.text(item.get("name_prefix"))
    suffix = pt.text(item.get("name_suffix"))
    if not prefix and not suffix:
        return []
    base = {key: value for key, value in item.items()
            if key not in ("node_ids", "name_prefix", "name_suffix", "new_names")}
    return [{**base, "node_id": node_id,
             "name": f"{prefix}{names.get(node_id, '')}{suffix}".strip()}
            for node_id in ids]


def _by_new_names(item: dict, ids: list, new_names: list) -> list:
    """按 id 逐条配对：取不到名字或名字为空的条目照样返回，交给 shape 记进 rejects。

    全空仍沿用原口径（整条进 rejects），不拆成逐条。
    """
    base = {key: value for key, value in item.items()
            if key not in ("node_ids", "new_names", "name_prefix", "name_suffix")}
    names = [str(new_names[i]).strip() if i < len(new_names) else "" for i in range(len(ids))]
    if not any(names):
        return []
    return [{**base, "node_id": node_id, "name": name} for node_id, name in zip(ids, names)]
