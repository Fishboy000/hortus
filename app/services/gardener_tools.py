"""园丁的只读工具：检索、目录与标签在这里，附件与链接类工具在兄弟模块。

依赖由 bootstrap 注入（search / tag / attachments / reference），
本文件**不 import 任何其它 service**（R3：service 之间禁止互相 import）。
"""

from __future__ import annotations

import logging

from app.config import CONFIG
from app.core import gardener_plan as gp
from app.core import node_query as nq
from app.core.ai_tools import fit_note, fit_page
from app.core.attachment import base_name
from app.core.gardener_attach_tools import AttachmentTools, clip_name
from app.core.gardener_link_tools import LinkTools
from app.core.gardener_read import (MAX_LIST, MAX_NOTE_REFS, count_rows, in_scope,
                                    note_window, paginate, ref_preview, ref_rows,
                                    tree_page, walk_tree)
from app.core.tree import (build_children_map, build_index, path_text)
from app.errors import invalid_arg

logger = logging.getLogger(__name__)
MAX_SEARCH = 15
ATTACH_NAMES_SHOWN = 5
LINK_PREVIEW = 20

READ_TOOLS = {
    "search_notes": "tool_search", "get_note": "tool_get_note",
    "list_tree": "tool_list_tree", "list_tags": "tool_list_tags",
    "find_by_tag": "tool_find_by_tag", "list_attachments": "tool_list_attachments",
    "read_attachment": "tool_read_attachment",
    "attachment_overview": "tool_attachment_overview",
    "find_duplicate_attachments": "tool_find_duplicates",
    "get_links": "tool_get_links", "library_stats": "tool_library_stats",
    "find_nodes": "tool_find_nodes", "list_descendants": "tool_list_descendants",
    "scope_overview": "tool_scope_overview", "link_health": "tool_link_health",
    "check_scope": "tool_check_scope",
}


def _child_count(nodes: list, node_id: int, allowed) -> int:
    return sum(1 for n in nodes if n.parent_id == node_id and in_scope(n.id, allowed))


def _ref_count(full, allowed) -> int:
    if full is None:
        return 0
    return sum(1 for i in (full.referenced_node_ids or []) if in_scope(i, allowed))


class GardenerTools(AttachmentTools, LinkTools):
    def __init__(self, parts: dict):
        self.node_service = parts["node"]
        self.search = parts["search"]
        self.tag = parts["tag"]
        self.attachments = parts["attachments"]
        self.reference = parts["reference"]

    # ---------------- 分派 ----------------
    def run(self, name: str, args: dict, allowed) -> dict:
        method = READ_TOOLS.get(name)
        if method is None:
            raise invalid_arg(f"没有这个工具：{name}")
        try:
            return getattr(self, method)(args or {}, allowed)
        except ValueError as exc:
            # 分页 / 数值参数写错时给出具体字段名，别让上层兜底成「执行出错」。
            raise invalid_arg(str(exc)) from exc

    # ---------------- 检索 ----------------
    def tool_search(self, args: dict, allowed) -> dict:
        keyword = str(args.get("q") or args.get("keyword") or "").strip()
        if not keyword:
            raise invalid_arg("检索词不能为空")
        nodes = self.node_service.nodes.all()
        hits = [h for h in self.search.query(
                    keyword, limit=len(nodes) or 1,
                    literal=args.get("literal", True),
                    case_sensitive=args.get("case_sensitive", False))
                if in_scope(h["id"], allowed)]
        index = build_index(nodes)
        hits = nq.search_filter(hits, index, args)
        page = paginate(hits, args, 10, MAX_SEARCH)
        texts = self.node_service.contents.all_texts()
        counts = self.attachments.count_map()
        groups = build_children_map(nodes)
        page["items"] = [
            {"id": h["id"], "name": h["name"], "type": h["type"],
             "path": path_text(index, h["id"]), "matched_in": h["matched_in"],
             "snippet": h.get("snippet", ""),
             **nq.metrics(index[h["id"]], texts, counts, groups)}
            for h in page["items"]]
        return fit_page({"keyword": keyword, **page}, CONFIG["ai_tool_result_chars"])

    def tool_get_note(self, args: dict, allowed) -> dict:
        node_id = gp.pos_int(args.get("id") or args.get("node_id"))
        if node_id is None:
            raise invalid_arg("缺少节点 id")
        if not in_scope(node_id, allowed):
            raise invalid_arg("这个节点在工作范围之外")
        detail = self.node_service.get_detail(node_id)
        text = detail.get("content") or ""
        try:
            window = note_window(text, args, CONFIG["ai_note_read_chars"])
        except ValueError as exc:
            raise invalid_arg(str(exc)) from exc
        locked = detail.get("locked", False)
        result = {**self._note_attrs(node_id, detail, allowed),
                  "locked": locked, **window,
                  **self._link_items(node_id, locked, allowed)}
        return fit_note(result, CONFIG["ai_tool_result_chars"])

    def _note_attrs(self, node_id: int, detail: dict, allowed=None) -> dict:
        nodes = self.node_service.nodes.all()
        index = build_index(nodes)
        full = index.get(node_id)
        refs, ref_more, ref_dangling = (ref_preview(full, index, MAX_NOTE_REFS, allowed)
                                        if full else ([], 0, 0))
        node = detail["node"]
        out = {
            "id": node_id, "name": node["name"], "type": node.get("type"),
            "path": " / ".join(p["name"] for p in detail.get("path") or []),
            "tags": node.get("tags") or [],
            "content_len": len((detail.get("content") or "").strip()),
            "child_count": _child_count(nodes, node_id, allowed),
            "attachment_count": self._attachment_count(node_id),
            "ref_count": _ref_count(full, allowed),
            "refs": refs, "ref_more": ref_more, "ref_dangling": ref_dangling,
        }
        names, omitted = self._attachment_names(node_id, full)
        if names:
            out["attachment_names"] = names
            if omitted:
                out["attachment_names_omitted"] = omitted
        return out

    def _attachment_count(self, node_id: int) -> int:
        return int(self.attachments.count_map().get(str(node_id), 0))

    def _link_items(self, node_id: int, locked: bool, allowed=None) -> dict:
        """正文里的 [[名字]]：只带名字 / 状态 / 候选 id，上下文片段留给 get_links。"""
        if locked:
            return {"links": [], "links_total": 0, "links_truncated": False,
                    "links_locked": True}
        items = [it for it in (self.reference.outlinks(node_id).get("items") or [])
                 if it.get("via") == "link"]
        rows = [{"name": it.get("text"), "state": it.get("state"),
                 "ids": [n for n in (it.get("ids") or []) if in_scope(n, allowed)][:5]}
                for it in items[:LINK_PREVIEW]]
        return {"links": rows, "links_total": len(items),
                "links_truncated": len(items) > LINK_PREVIEW}

    def _attachment_names(self, node_id: int, full) -> tuple[list[str], int]:
        """名下附件名，与 count_map 同一集合（node_id 归属 + 节点 attachment_ids 引用）。"""
        refs = set(getattr(full, "attachment_ids", ()) or ())
        owned = [e for e in self.attachments.entries()
                 if e.get("node_id") == node_id or e.get("id") in refs]
        names = [self._clip_name(e.get("original_name")
                                 or base_name(e.get("relative_path") or ""))
                 for e in owned[:ATTACH_NAMES_SHOWN]]
        return names, max(0, len(owned) - ATTACH_NAMES_SHOWN)

    @staticmethod
    def _clip_name(name: str) -> str:
        """单名限长：5 个名字 + 6000 字正文必须仍在 ai_tool_result_chars 以内。"""
        return clip_name(name)

    def tool_list_tree(self, args: dict, allowed) -> dict:
        parent = gp.pos_int(args.get("parent_id"))
        if parent is not None and not in_scope(parent, allowed):
            raise invalid_arg("这个节点在工作范围之外")
        depth = max(0, min(int(args.get("depth") or 0), 2))
        nodes = self.node_service.nodes.all()
        index = build_index(nodes)
        walker = {"groups": build_children_map(nodes), "index": index,
                  "depth": depth, "allowed": allowed, "rows": [], "total": 0,
                  "texts": self.node_service.contents.all_texts(),
                  "counts": self.attachments.count_map(), "max_rows": 10 ** 9}
        if parent is not None and parent in index:
            ref_rows(index[parent], walker, 0)      # 当前层自己的引用也算它的子节点
        walk_tree(walker, parent, 0)
        rows = walker["rows"]
        ctx = {"parent": parent, "depth": depth, "rows": rows,
               "available": len(rows), "full": count_rows(walker, parent)}
        return tree_page(args, ctx, CONFIG["ai_tool_result_chars"])

    # ---------------- 标签 / 附件 / 链接 ----------------
    def tool_list_tags(self, args: dict, allowed) -> dict:
        prefix = str(args.get("prefix") or "").strip()
        counts = self.tag.counts(allowed)
        items = [{"tag": t, "count": c} for t, c in counts.items() if t.startswith(prefix)]
        items.sort(key=lambda x: (-x["count"], x["tag"]))
        return {"prefix": prefix, **paginate(items, args, 30, 60)}

    def tool_find_by_tag(self, args: dict, allowed) -> dict:
        tags = [gp.clean_tag(t) for t in (args.get("tags") or [])]
        tags = [t for t in tags if t]
        if not tags:
            raise invalid_arg("缺少标签")
        nodes = self.node_service.nodes.all()
        index = build_index(nodes)
        ids = self._tag_ids(tags, args.get("excluded") or [], allowed, index)
        page = paginate(ids, args, MAX_LIST, MAX_LIST)
        texts = self.node_service.contents.all_texts()
        counts = self.attachments.count_map()
        groups = build_children_map(nodes)
        page["items"] = [
            {"id": i, "name": index[i].name, "path": path_text(index, i),
             **nq.metrics(index[i], texts, counts, groups)}
            for i in page["items"]]
        return fit_page({"tags": tags, **page}, CONFIG["ai_tool_result_chars"])

    def _tag_ids(self, tags: list, excluded: list, allowed, index: dict) -> list:
        blocked = [gp.clean_tag(t) for t in excluded]
        blocked = [t for t in blocked if t]
        return [i for i in self.tag.filter_ids(tags, blocked)
                if in_scope(i, allowed) and i in index]
