"""园丁的附件类只读工具：附件列表、重复检测与分布统计。

从 gardener_tools.py 按职责拆出，只搬代码不改行为；本模块不 import 任何 service，
依赖（attachments / node_service）仍由 GardenerTools 注入。
"""

from __future__ import annotations

from app.core import attachment_text
from app.core import gardener_plan as gp
from app.core import node_query as nq
from app.core.attachment import base_name
from app.core.attachment import in_scope as att_in_scope
from app.core.attachment import refs_by_node, refs_of_scope
from app.core.gardener_read import MAX_LIST, MAX_ORPHAN, note_window, paginate
from app.core.tree import build_children_map, build_index, path_text, scope_ids
from app.errors import invalid_arg

ATT_NAME_CHARS = 60
MAX_REF_TARGETS = 5           # 行上最多列几个「已经引用该附件的节点」


def clip_name(name) -> str:
    """单个附件名限长：超长名字不该把整个工具结果挤出回灌预算。"""
    text = str(name or "")
    return text if len(text) <= ATT_NAME_CHARS else text[:ATT_NAME_CHARS - 1] + "…"


def refs_in_scope(node_refs: dict, allowed) -> dict:
    """引用方只留范围内的节点，与 get_links 的候选口径一致。"""
    if allowed is None:
        return node_refs
    return {nid: ids for nid, ids in node_refs.items() if nid in allowed}


def _read_reason(exc: OSError) -> str:
    """读盘失败的原因，给模型 / 用户看的话都要能行动。"""
    if isinstance(exc, PermissionError):
        return "没有读取权限（文件可能被占用或被系统保护）"
    return exc.strerror or str(exc)


class AttachmentTools:
    def tool_find_duplicates(self, args: dict, allowed) -> dict:
        """只读：默认按「同名 + 同字节数」零成本分组；deep 才在候选组内读内容算哈希。"""
        return self.attachments.find_duplicates(deep=bool(args.get("deep")),
                                                scope=allowed)

    def tool_list_attachments(self, args: dict, allowed) -> dict:
        node_id = gp.pos_int(args.get("node_id"))
        keyword = str(args.get("keyword") or "").strip()
        nodes = self.node_service.nodes.all()
        node_refs = refs_by_node(nodes)
        rows = self._scoped_rows(
            self.attachments.list_all(node_id, recursive=True, keyword=keyword),
            allowed, node_refs)
        if args.get("orphan_only"):
            rows = [r for r in rows if self._owner_of(r) is None]
            page = paginate(rows, args, MAX_ORPHAN, MAX_ORPHAN)
            page["items"] = [{"id": r.get("id"), "name": clip_name(r.get("name")),
                              "exists": r.get("exists")} for r in page["items"]]
            return page
        page = paginate(rows, args, MAX_LIST, MAX_LIST)
        page["node_id"] = node_id
        subtree = (set() if node_id is None else
                   scope_ids(nodes, node_id, True))
        refs = refs_in_scope(node_refs, allowed)
        page["items"] = [self._list_row(r, node_id, subtree, refs)
                         for r in page["items"]]
        return page

    def tool_read_attachment(self, args: dict, allowed) -> dict:
        """读一个 .md / .txt 附件的正文片段；按需读，不提供批量或目录级入口。"""
        nodes = self.node_service.nodes.all()
        entry = self._text_entry(args, allowed, nodes)
        path, state = self.attachments.file_for(entry["id"])
        if path is None:
            raise invalid_arg(f"附件文件不在了（{state}）")
        return self._text_result(self._with_owner(entry, nodes), path, args)

    def _text_entry(self, args: dict, allowed, nodes: list) -> dict:
        """att id → 可读的文本附件；四道校验集中在这里，失败都给可行动的话。"""
        aid = str(args.get("attachment_id") or "").strip()
        if not aid:
            raise invalid_arg("缺少 attachment_id（att_ 开头，从 list_attachments 取）")
        entry = self.attachments.index_by_id().get(aid)
        if entry is None:
            raise invalid_arg("没有这个附件；attachment_id 要用 att_ 开头的 id（从 list_attachments 取）")
        if not self._att_visible(entry, allowed, nodes):
            raise invalid_arg("这个附件在工作范围之外")
        name = entry.get("original_name") or base_name(entry.get("relative_path") or "")
        if not attachment_text.is_text(attachment_text.suffix_of(name)):
            raise invalid_arg(f"只能读 .md / .txt 附件，「{name}」不是纯文本")
        return entry

    def _att_visible(self, entry: dict, allowed, nodes: list) -> bool:
        """范围内节点主归属，或被范围内某个节点引用（与 list_attachments 同口径）。"""
        if allowed is None:
            return True
        if self._owner_of(entry) in allowed:
            return True
        refs = refs_of_scope(refs_by_node(nodes), allowed)
        return entry.get("id") in refs

    def _with_owner(self, entry: dict, nodes: list) -> dict:
        """补上归属节点名：记录里只有 node_id，读结果给模型看时要有名字。"""
        owner = self._owner_of(entry)
        name = next((n.name for n in nodes if n.id == owner), "")
        return {**entry, "node_name": name} if name else entry

    def _text_result(self, entry: dict, path, args: dict) -> dict:
        """读盘 + 切窗口；越界、非法 limit、读不出来都转成可读的 INVALID_ARG。"""
        try:
            size = path.stat().st_size
            text, cut = attachment_text.read_text(path)
            window = note_window(text, args, attachment_text.DEFAULT_READ)
        except ValueError as exc:
            raise invalid_arg(str(exc)) from exc
        except OSError as exc:
            raise invalid_arg(f"读不出来：{_read_reason(exc)}") from exc
        name = entry.get("original_name") or base_name(entry.get("relative_path") or "")
        suffix = attachment_text.suffix_of(name)   # 限长前先取后缀，别把 .md 截掉
        out = {"id": entry.get("id"), "name": clip_name(name),
               "suffix": suffix, "size": size,
               "node_id": self._owner_of(entry), "node_name": entry.get("node_name"),
               "content_len": len(text.strip()), **window}
        if cut:
            out["file_truncated"] = True
        return out

    def _scoped_rows(self, rows: list[dict], allowed, node_refs=None) -> list[dict]:
        """allowed 非空时只留工作范围内的行（原件与范围内节点引用的都算）。"""
        if allowed is None:
            return rows
        refs = refs_of_scope(node_refs or refs_by_node(self.node_service.nodes.all()),
                             allowed)
        return [r for r in rows if att_in_scope(r, allowed, refs)]

    def _list_row(self, r: dict, node_id, subtree: set, refs: dict) -> dict:
        owner = self._owner_of(r)
        return {"id": r.get("id"), "name": clip_name(r.get("name")), "node_id": owner,
                "node_name": r.get("node_name"),
                "via": "" if node_id is None else (
                    "ref" if owner not in subtree else "owner"),
                "exists": r.get("exists"), **self._ref_targets(r.get("id"), owner, refs)}

    @staticmethod
    def _ref_targets(att_id, owner, refs: dict) -> dict:
        """已经引用这个附件的其它节点：加引用前先看它，避免重复挂。"""
        holders = sorted(nid for nid, ids in refs.items()
                         if att_id in ids and nid != owner)
        if not holders:
            return {}
        out = {"ref_node_ids": holders[:MAX_REF_TARGETS], "ref_count": len(holders)}
        if len(holders) > MAX_REF_TARGETS:
            out["ref_more"] = len(holders) - MAX_REF_TARGETS
        return out

    @staticmethod
    def _owner_of(row: dict):
        """主归属：node_id 优先，老数据回退 source_node_id（与附件视图同口径）。"""
        return row.get("node_id") or row.get("source_node_id")

    def tool_attachment_overview(self, args: dict, allowed) -> dict:
        """按笔记统计附件数：回答「某目录之外还有哪些零散附件」这类分布问题。

        主归属按 node_id 优先、缺失回退 source_node_id（与附件视图同口径）；
        引用关系不算；两字段都为空的才算游离附件，单独一桶并可分页。
        """
        nodes = self.node_service.nodes.all()
        index = build_index(nodes)
        groups = build_children_map(nodes)
        exclude = gp.pos_int(args.get("exclude_node_id"))
        if exclude is not None and exclude not in index:
            raise invalid_arg("要排除的节点不存在")
        excluded = self._subtree_ids(groups, exclude) if exclude is not None else set()
        max_per = max(1, min(int(args.get("max_per_node") or 2), 50))
        counts, orphans = self._overview_counts(index, excluded, allowed)
        over_limit = sum(1 for rows in counts.values() if len(rows) > max_per)
        matched = self._overview_items(index, counts, max_per)
        page, opage, mpage = self._overview_pages(args, nodes, matched, orphans)
        return {"excluded_node_id": exclude, "max_per_node": max_per,
                "matched_nodes": page["total"],
                "total_attachments": len(self.attachments.entries()),
                "nodes_over_limit": over_limit,
                "offset": page["offset"], "limit": page["limit"],
                "has_more": page["has_more"],
                "items": page["items"], "orphans": opage,
                "multi_referenced": mpage}

    def _overview_pages(self, args: dict, nodes: list, matched: list,
                        orphans: list) -> tuple:
        page = paginate(matched, args, 20, MAX_LIST)
        opage = paginate(orphans, {"limit": args.get("orphan_limit"),
                                   "offset": args.get("orphan_offset")},
                         20, MAX_ORPHAN)
        mpage = paginate(nq.multi_refs(nodes, self.attachments.entries()),
                         {"limit": args.get("multi_limit"),
                          "offset": args.get("multi_offset")}, 20, MAX_ORPHAN)
        return page, opage, mpage

    def _overview_counts(self, index: dict, excluded: set,
                         allowed) -> tuple[dict, list[dict]]:
        """节点 id → 附件行；无归属的进 orphans 桶，不计入任何节点。"""
        counts: dict[int, list[dict]] = {}
        orphans: list[dict] = []
        for row in self.attachments.list_all(None, recursive=True):
            brief = {"id": row.get("id"), "name": row.get("name")}
            owner = self._owner_of(row)
            if owner is None:
                orphans.append(brief)
                continue
            if owner in excluded or owner not in index:
                continue
            if allowed is not None and owner not in allowed:
                continue
            counts.setdefault(owner, []).append(brief)
        return counts, orphans

    def _overview_items(self, index: dict, counts: dict, max_per: int) -> list[dict]:
        items = [self._overview_item(index, owner, rows)
                 for owner, rows in counts.items() if len(rows) <= max_per]
        items.sort(key=lambda item: (item["count"], item["path"]))
        return items

    @staticmethod
    def _subtree_ids(groups: dict, root: int) -> set[int]:
        """root 及其全部子孙节点 id；用显式栈防环。"""
        out: set[int] = set()
        stack = [root]
        while stack:
            cur = stack.pop()
            if cur in out:
                continue
            out.add(cur)
            stack.extend(node.id for node in groups.get(cur, []))
        return out

    @staticmethod
    def _overview_item(index: dict, owner: int, rows: list[dict]) -> dict:
        node = index[owner]
        return {"id": owner, "name": node.name, "type": node.type,
                "path": path_text(index, owner), "count": len(rows),
                "attachments": rows}
