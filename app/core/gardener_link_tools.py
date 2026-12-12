"""园丁的链接 / 结构 / 范围类只读工具。

从 gardener_tools.py 按职责拆出，只搬代码不改行为；本模块不 import 任何 service，
依赖（reference / node_service）仍由 GardenerTools 注入。
"""

from __future__ import annotations

from app.core import gardener_plan as gp
from app.core import node_query as nq
from app.core.gardener_read import MAX_FIND, MAX_LIST, MAX_ORPHAN, in_scope, paginate
from app.errors import invalid_arg


class LinkTools:
    def tool_get_links(self, args: dict, allowed) -> dict:
        node_id = gp.pos_int(args.get("id") or args.get("node_id"))
        if node_id is None:
            raise invalid_arg("缺少节点 id")
        back = [i for i in (self.reference.backlinks(node_id).get("items") or [])
                if in_scope(i.get("id"), allowed)]
        out = [i for i in (self.reference.outlinks(node_id).get("items") or [])
               if i.get("text")]
        return {"id": node_id,
                **self._side_page(back, args, "backlinks", self._back_row),
                **self._side_page(out, args, "outlinks",
                                  lambda i: self._out_row(i, allowed))}

    @staticmethod
    def _side_page(items: list, args: dict, prefix: str, build) -> dict:
        """一侧链接分页：默认仍是前 MAX_LIST 条，显式 offset / limit 才挪窗口。"""
        total = len(items)
        offset = max(0, gp.pos_int(args.get(f"{prefix}_offset")) or 0)
        limit = max(1, min(gp.pos_int(args.get(f"{prefix}_limit")) or MAX_LIST, MAX_LIST))
        rows = [build(i) for i in items[offset:offset + limit]]
        more = offset + len(rows) < total
        return {prefix: rows, f"{prefix}_total": total,
                f"{prefix}_offset": offset, f"{prefix}_limit": limit,
                f"{prefix}_has_more": more,
                f"{prefix}_next_offset": offset + len(rows) if more else None}

    @staticmethod
    def _back_row(i: dict) -> dict:
        return {"id": i.get("id"), "name": i.get("name")}

    @staticmethod
    def _out_row(i: dict, allowed) -> dict:
        return {"name": i.get("text"), "via": i.get("via"),
                "state": i.get("state"),
                "ids": [n for n in (i.get("ids") or []) if in_scope(n, allowed)],
                "hints": [] if allowed is not None
                else list(i.get("hints") or [])}

    def tool_find_nodes(self, args: dict, allowed) -> dict:
        try:
            rows = nq.find_nodes(self.node_service.nodes.all(),
                                 self.node_service.contents.all_texts(),
                                 self.attachments.count_map(), args, allowed)
        except ValueError as exc:
            raise invalid_arg(str(exc)) from exc
        return paginate(rows, args, MAX_LIST, MAX_FIND)

    def tool_list_descendants(self, args: dict, allowed) -> dict:
        node_id = gp.pos_int(args.get("node_id") or args.get("id"))
        if node_id is None:
            raise invalid_arg("缺少节点 id")
        if not in_scope(node_id, allowed):
            raise invalid_arg("这个节点在工作范围之外")
        rows = nq.descendants(self.node_service.nodes.all(),
                              self.node_service.contents.all_texts(),
                              self.attachments.count_map(), node_id, allowed)
        return paginate(rows, args, MAX_LIST, MAX_FIND)

    def tool_scope_overview(self, args: dict, allowed) -> dict:
        return nq.overview(self.node_service.nodes.all(),
                           self.node_service.contents.all_texts(),
                           self.attachments.count_map(), args, allowed)

    def tool_link_health(self, args: dict, allowed) -> dict:
        limit = max(1, min(int(args.get("dangling_limit") or 10), 20))
        data, dangling = self.reference.report(allowed, limit)
        page = paginate(data["isolated_items"], args, 20, MAX_ORPHAN)
        return {"nodes": data["nodes"], "linked_nodes": data["linked_nodes"],
                "links": data["links"], "dangling": data["dangling"],
                "ambiguous": data["ambiguous"], "isolated_total": data["isolated_total"],
                "referenced": data["referenced"], "top_linked": data["top_linked"],
                "isolated": page, "dangling_items": dangling["items"],
                "dangling_total": dangling["total"],
                "dangling_truncated": dangling["truncated"],
                "code_like": dangling["code_like"]}

    def tool_check_scope(self, args: dict, allowed) -> dict:
        ids = [gp.pos_int(item) for item in (args.get("ids") or [])]
        ids = [node_id for node_id in ids if node_id]
        if not ids:
            raise invalid_arg("缺少要检查的节点 id")
        return nq.scope_items(self.node_service.nodes.all(), ids, allowed)

    def tool_library_stats(self, args: dict, allowed) -> dict:
        return self.node_service.get_stats()
