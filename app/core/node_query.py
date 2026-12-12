"""园丁的节点查询纯逻辑：全库属性筛选、后代扁平列表、节点总览、附件多处引用。

只接收已加载的 nodes / texts / counts（由 tools 传入），不碰存储，
也就能在 core 里被 100% 单测。范围过滤按 allowed 集合做。
"""

from __future__ import annotations

from app.core.gardener_read import MAX_ROW_REFS, ref_preview, tag_brief
from app.core.tag_path import match_prefix
from app.core.tree import build_children_map, build_index, path_text


def count_arg(value, name: str = "") -> int | None:
    """区间参数：接受 0；空值表示不限；传 name 时非法值报参数错误，否则沿用宽松口径。"""
    if value is None or value == "":
        return None
    try:
        num = int(value)
    except (TypeError, ValueError):
        if name:
            raise ValueError(f"{name} 必须是整数") from None
        return None
    return max(0, num)


def _bounds(args: dict, low: str, high: str) -> tuple[int | None, int | None]:
    return count_arg(args.get(low), low), count_arg(args.get(high), high)


def _in_range(value: int, low: int | None, high: int | None) -> bool:
    if low is not None and value < low:
        return False
    return not (high is not None and value > high)


def metrics(node, texts: dict, counts: dict, groups: dict) -> dict:
    return {
        "content_len": len((texts.get(node.id) or "").strip()),
        "attachment_count": int(counts.get(str(node.id), 0) or 0),
        "child_count": len(groups.get(node.id, [])),
        "ref_count": len(node.referenced_node_ids or []),
        **tag_brief(node),
    }


def find_nodes(nodes: list, texts: dict, counts: dict, args: dict, allowed) -> list[dict]:
    """按正文长度 / 附件数 / 子节点数 / 引用数的区间组合筛范围内的节点。"""
    index = build_index(nodes)
    groups = build_children_map(nodes)
    spans = {
        "content": _bounds(args, "content_min", "content_max"),
        "attachment": _bounds(args, "attachment_min", "attachment_max"),
        "child": _bounds(args, "child_min", "child_max"),
        "ref": _bounds(args, "ref_min", "ref_max"),
    }
    if args.get("empty"):
        spans["content"] = spans["attachment"] = spans["child"] = (0, 0)
    rows: list[dict] = []
    for node in nodes:
        if allowed is not None and node.id not in allowed:
            continue
        row_metrics = metrics(node, texts, counts, groups)
        if not all(_in_range(row_metrics[f"{key}_count"] if key != "content"
                             else row_metrics["content_len"], *span)
                   for key, span in spans.items()):
            continue
        rows.append({
            "id": node.id, "name": node.name, "type": node.type,
            "path": path_text(index, node.id),
            **row_metrics,
        })
    rows.sort(key=lambda row: (row["path"], row["name"]))
    return rows


def descendants(nodes: list, texts: dict, counts: dict, root_id: int, allowed) -> list[dict]:
    """从 root 往下 BFS，扁平返回全部后代（不含 root），带层级与四项指标。

    引用节点作为引用方的虚拟子节点一并列出（via=ref），只出一行、
    不展开目标自己的子树，避免互引成环和列表膨胀。
    """
    index = build_index(nodes)
    groups = build_children_map(nodes)
    if root_id not in index:
        return []
    seen = {root_id}
    queue = [(root_id, 0)]
    rows: list[dict] = []
    ctx = {"index": index, "texts": texts, "counts": counts,
           "groups": groups, "allowed": allowed}
    while queue:
        current, depth = queue.pop(0)
        for child in groups.get(current, []):
            if child.id in seen:
                continue
            seen.add(child.id)
            queue.append((child.id, depth + 1))
            if allowed is not None and child.id not in allowed:
                continue
            row = {
                "id": child.id, "name": child.name, "type": child.type,
                "parent_id": current, "depth": depth + 1,
                "path": path_text(index, child.id),
                **metrics(child, texts, counts, groups),
            }
            row["refs"], row["ref_more"], row["ref_dangling"] = ref_preview(
                child, index, MAX_ROW_REFS, allowed)
            rows.append(row)
            _ref_rows(rows, child, ctx, depth + 2)
    rows.sort(key=lambda row: (row["depth"], row["path"], row["name"]))
    return rows


def _ref_rows(rows: list, child, ctx: dict, depth: int) -> None:
    """把 child 持有的引用写成它的虚拟子行；目标已删、自引或范围外的不出行。"""
    index, texts = ctx["index"], ctx["texts"]
    counts, groups = ctx["counts"], ctx["groups"]
    allowed = ctx["allowed"]
    seen: set[int] = set()
    for ref_id in child.referenced_node_ids or []:
        target = index.get(ref_id)
        if target is None or target.id == child.id or ref_id in seen:
            continue
        if allowed is not None and target.id not in allowed:
            continue
        seen.add(ref_id)
        row = {
            "id": target.id, "name": target.name, "type": target.type,
            "parent_id": child.id, "depth": depth, "via": "ref",
            "path": f"{path_text(index, child.id)} / {target.name}",
            **metrics(target, texts, counts, groups),
        }
        row["refs"], row["ref_more"], row["ref_dangling"] = ref_preview(
            target, index, MAX_ROW_REFS, allowed)
        rows.append(row)


def overview(nodes: list, texts: dict, counts: dict, args: dict, allowed: int | None) -> dict:
    """节点总览：各层数量、正文 / 附件分布、子项最多的节点、空节点数。"""
    groups = build_children_map(nodes)
    index = build_index(nodes)
    top_n = max(1, min(count_arg(args.get("top")) or 10, 30))
    depths: dict[int, int] = {}
    content_buckets = {"0": 0, "1-100": 0, "101-1000": 0, "1000+": 0}
    att_buckets = {"0": 0, "1": 0, "2-5": 0, "6+": 0}
    empty = 0
    children: list[dict] = []
    total = 0
    for node in nodes:
        if allowed is not None and node.id not in allowed:
            continue
        total += 1
        depth = _depth(node, index)
        depths[depth] = depths.get(depth, 0) + 1
        row_metrics = metrics(node, texts, counts, groups)
        content_buckets[_content_bucket(row_metrics["content_len"])] += 1
        att_buckets[_att_bucket(row_metrics["attachment_count"])] += 1
        if not row_metrics["content_len"] and not row_metrics["attachment_count"] \
                and not row_metrics["child_count"]:
            empty += 1
        if row_metrics["child_count"]:
            children.append({"id": node.id, "name": node.name,
                             "path": path_text(index, node.id),
                             "child_count": row_metrics["child_count"]})
    children.sort(key=lambda row: (-row["child_count"], row["path"]))
    return {
        "nodes": total,
        "by_depth": dict(sorted(depths.items())),
        "content_len": content_buckets,
        "attachment_count": att_buckets,
        "empty_nodes": empty,
        "top_children": children[:top_n],
    }


def _depth(node, index: dict) -> int:
    depth = 0
    seen = set()
    cur = node
    while cur.parent_id is not None and cur.parent_id in index and cur.id not in seen:
        seen.add(cur.id)
        depth += 1
        cur = index[cur.parent_id]
    return depth


def _content_bucket(length: int) -> str:
    if not length:
        return "0"
    if length <= 100:
        return "1-100"
    return "101-1000" if length <= 1000 else "1000+"


def _att_bucket(count: int) -> str:
    if not count:
        return "0"
    if count == 1:
        return "1"
    return "2-5" if count <= 5 else "6+"


def scope_items(nodes: list, ids: list, allowed) -> dict:
    """检查一批 id 是否存在、是否在 allowed 里；给 check_scope 工具用。"""
    index = build_index(nodes)
    items = []
    for node_id in ids:
        node = index.get(node_id)
        items.append({"id": node_id, "name": node.name if node else "",
                      "exists": node is not None,
                      "in_scope": allowed is None or node_id in allowed})
    return {"scope_nodes": None if allowed is None else len(allowed),
            "total": len(items), "items": items}


def multi_refs(nodes: list, entries: list) -> list[dict]:
    """被主归属之外的节点引用的附件清单：同一附件被多处引用时列出来。"""
    from app.core.attachment import refs_by_node
    refs = refs_by_node(nodes)
    names = {node.id: node.name for node in nodes}
    rows = [row for entry in entries
            if (row := _multi_row(entry, refs, names)) is not None]
    rows.sort(key=lambda row: (-row["ref_count"], row["name"]))
    return rows


def _multi_row(entry: dict, refs: dict, names: dict) -> dict | None:
    aid = entry.get("id")
    owner = entry.get("node_id") or entry.get("source_node_id")
    holders = sorted(nid for nid, ids in refs.items() if aid in ids and nid != owner)
    if not aid or not holders:
        return None
    return {
        "id": aid, "name": entry.get("original_name") or entry.get("name") or aid,
        "owner_node_id": owner, "owner_name": names.get(owner, ""),
        "ref_count": len(holders), "ref_node_ids": holders[:10],
        "ref_node_names": [names.get(nid, "") for nid in holders[:10]],
    }


def search_filter(hits: list[dict], index: dict, args: dict) -> list[dict]:
    """给关键词命中加标签 / 类型 / 更新时间过滤；都按「有值才筛」处理。"""
    tags = [str(t).strip().lstrip("#") for t in (args.get("tags") or []) if str(t).strip()]
    kind = str(args.get("type") or "").strip()
    after = _day(args.get("updated_after"))
    before = _day(args.get("updated_before"))
    return [hit for hit in hits
            if _hit_ok(index.get(hit.get("id")), tags, kind, after, before)]


def _hit_ok(node, tags: list, kind: str, after: str, before: str) -> bool:
    if node is None:
        return False
    return _meta_ok(node, tags, kind) and _date_ok(node, after, before)


def _meta_ok(node, tags: list, kind: str) -> bool:
    if tags and not all(any(match_prefix(t, tag) for t in node.tags) for tag in tags):
        return False
    return not (kind in ("note", "folder") and node.type != kind)


def _date_ok(node, after: str, before: str) -> bool:
    day = (node.updated_at or "")[:10]
    if after and day and day < after:
        return False
    return not (before and day and day > before)


def _day(value) -> str:
    text = str(value or "").strip()
    return text[:10] if text else ""
