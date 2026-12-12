"""园丁读工具的两个公共口径：范围判定与分页。纯函数，无 IO。"""

from __future__ import annotations

import json

from app.core.tree import path_text

MAX_NOTE_READ = 6000          # 单次区间读上限；受 ai_tool_result_chars=8000 约束
MAX_LIST = 25                 # 通用列表分页上限：附件 / 链接 / 标签类工具共用
MAX_ORPHAN = 50               # 游离附件、多引用、断链等旁路列表上限
MAX_FIND = 50                 # find_nodes / list_descendants 单页上限
MAX_ROW_REFS = 3              # 层级 / 后代行上每条最多预览几个引用节点
MAX_NOTE_REFS = 10            # get_note 单节点最多返回几个引用节点
MAX_ROW_TAGS = 8              # 检索 / 层级行上每条最多预览几个标签
TAG_TEXT_MAX = 40             # 单个标签名在行上的字符上限


def tag_brief(node) -> dict:
    """行上的标签：让模型做加 / 摘标签前能直接看到现状，不必逐篇 get_note。

    默认全带；超长标签截断并标 tag_more，避免一篇长标签把整行预算吃光。
    """
    tags = [str(tag) for tag in (getattr(node, "tags", None) or [])]
    shown = [tag if len(tag) <= TAG_TEXT_MAX else tag[:TAG_TEXT_MAX - 1] + "…"
             for tag in tags[:MAX_ROW_TAGS]]
    out = {"tags": shown}
    if len(tags) > MAX_ROW_TAGS:
        out["tag_more"] = len(tags) - MAX_ROW_TAGS
    return out


def note_window(text: str, args: dict, default: int) -> dict:
    """把 get_note 的正文切成一段：默认仍是前 default 字，显式 offset/limit 才分段。

    长度与偏移都按去掉首尾空白后的正文计算，与 content_len 同口径；
    越界与非法参数抛 ValueError，由调用方转成可读的 INVALID_ARG。
    """
    text = (text or "").strip()
    total = len(text)
    start = _count(args.get("offset"), "offset", 0)
    raw_limit = args.get("limit")
    limit = _count(raw_limit, "limit", default)
    if start < 0:
        raise ValueError("offset 不能为负数")
    if limit <= 0:
        raise ValueError("limit 必须是正整数")
    if raw_limit not in (None, "") and limit > MAX_NOTE_READ:
        raise ValueError(f"limit 最多 {MAX_NOTE_READ} 字；长文请用 offset 分段读")
    if start > total:
        raise ValueError(f"offset 超出正文长度（共 {total} 字）")
    end = min(start + limit, total)
    return {"offset": start, "limit": end - start, "content": text[start:end],
            "truncated": end < total,
            "next_offset": end if end < total else None}


def _count(value, name: str, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} 必须是整数")


def in_scope(node_id, allowed) -> bool:
    """allowed 为 None 表示全库；否则目标必须落在集合内。"""
    return allowed is None or (node_id is not None and node_id in allowed)


def walk_tree(walker: dict, parent, level: int) -> None:
    """把一层节点写进 walker["rows"]，再递归下一层；`depth` / 行数上限都在这里收口。

    除真实子节点外，每个节点持有的引用（referenced_node_ids）也作为它的
    虚拟子节点出一行（via=ref），只出一行、不再展开目标自己的子树。
    """
    rows = walker["rows"]
    if level > walker["depth"]:
        return
    for node in sorted(walker["groups"].get(parent, []), key=lambda n: n.name):
        # 每层都查：黑名单会把子树从 allowed 里整棵挖掉，若只在根层判断，
        # 挂在可见父节点下的屏蔽节点会从缝里漏出来。
        if not in_scope(node.id, walker["allowed"]):
            continue
        walker["total"] += 1
        if len(rows) < walker["max_rows"]:
            rows.append(_row(node, walker, level, node.parent_id))
        ref_rows(node, walker, level + 1)
        walk_tree(walker, node.id, level + 1)


def _row(node, walker: dict, level: int, parent_id) -> dict:
    refs, ref_more, ref_dangling = ref_preview(
        node, walker["index"], MAX_ROW_REFS, walker["allowed"])
    return {
        "id": node.id, "name": node.name, "type": node.type,
        "parent_id": parent_id, "level": level,
        "content_len": len(walker["texts"].get(node.id, "").strip()),
        "attachment_count": int(walker["counts"].get(str(node.id), 0) or 0),
        "ref_count": len(node.referenced_node_ids or []),
        "refs": refs, "ref_more": ref_more, "ref_dangling": ref_dangling,
        "locked": bool(node.is_encrypted), **tag_brief(node),
    }


def ref_rows(node, walker: dict, level: int) -> None:
    """引用行挂在引用方名下，路径按引用方拼接；目标已删或不在范围内的不出行。"""
    if level > walker["depth"]:
        return
    rows, index = walker["rows"], walker["index"]
    for ref_id in node.referenced_node_ids or []:
        target = index.get(ref_id)
        if target is None or target.id == node.id:
            continue
        if not in_scope(target.id, walker["allowed"]):
            continue
        walker["total"] += 1
        if len(rows) >= walker["max_rows"]:
            continue
        row = _row(target, walker, level, node.id)
        row.update({"via": "ref",
                    "path": f"{path_text(index, node.id)} / {target.name}"})
        rows.append(row)


def count_rows(walker: dict, parent) -> int:
    """整棵子树的总行数（不受 depth 限制）：真实节点 + 引用虚拟行。

    口径与 walk_tree 一致：只在根层按 allowed 过滤；引用目标须存在、非自引、
    在范围内才计一行。用于把「因深度截断未展开」的行也算进 total_rows。
    """
    seen, stack, total = {parent}, [parent], 0
    while stack:
        total += _expand_row(stack.pop(), walker, seen, stack)
    return total


def _expand_row(current, walker: dict, seen: set, stack: list) -> int:
    """count_rows 的一步：当前节点的引用行 + 尚未走过的真实子节点行。"""
    index, groups, allowed = walker["index"], walker["groups"], walker["allowed"]
    total = _count_refs(index.get(current), index, allowed)
    kids = [k for k in groups.get(current, [])
            if in_scope(k.id, allowed) and k.id not in seen]
    seen.update(k.id for k in kids)
    stack.extend(k.id for k in kids)
    return total + len(kids)


def _count_refs(node, index: dict, allowed) -> int:
    if node is None:
        return 0
    return sum(1 for ref_id in node.referenced_node_ids or []
               if (target := index.get(ref_id)) is not None
               and target.id != node.id and in_scope(target.id, allowed))


def ref_preview(node, index: dict, limit: int, allowed=None) -> tuple[list[dict], int, int]:
    """引用预览：(可见项, ref_more, ref_dangling)，三者之和恒等于引用总数。

    ref_more 是目标可读但超过 limit 未列出的；ref_dangling 是目标已删、自引或
    不在范围内的。范围外目标一并计入 dangling，名字不漏出去。
    """
    refs = node.referenced_node_ids or []
    readable = [t for t in (index.get(ref_id) for ref_id in refs)
                if t is not None and t.id != node.id and in_scope(t.id, allowed)]
    shown = [{"id": t.id, "name": t.name} for t in readable[:limit]]
    return shown, len(readable) - len(shown), len(refs) - len(readable)


def tree_page(args: dict, ctx: dict, max_chars: int) -> dict:
    """按 offset / limit 切页；超过回灌上限时从尾部收行，保证结果仍是合法 JSON。"""
    rows, available, full = ctx["rows"], ctx["available"], ctx["full"]
    limit = max(1, min(_count(args.get("limit") or MAX_LIST, "limit", MAX_LIST), MAX_LIST))
    offset = max(0, _count(args.get("offset"), "offset", 0))
    items = rows[offset:offset + limit]
    while True:
        shown = len(items)
        more = offset + shown < available
        page = {"parent_id": ctx["parent"], "depth": ctx["depth"],
                "total_rows": full, "available_rows": available,
                "deeper_rows": max(0, full - available),
                "offset": offset, "limit": limit, "returned": shown,
                "has_more": more,
                "next_offset": offset + shown if more else None,
                "omitted": max(0, full - shown),
                "truncated": full > shown, "items": items}
        if not items or len(json.dumps(page, ensure_ascii=False)) <= max_chars:
            return page
        items = items[:-1]


def paginate(rows: list, args: dict, default: int, maximum: int) -> dict:
    """把一批结果切成页：统一返回 total / offset / limit / has_more / items。"""
    total = len(rows)
    limit = max(1, min(_count(args.get("limit") or default, "limit", default), maximum))
    offset = max(0, _count(args.get("offset"), "offset", 0))
    return {"total": total, "offset": offset, "limit": limit,
            "has_more": offset + limit < total,
            "items": rows[offset:offset + limit]}
