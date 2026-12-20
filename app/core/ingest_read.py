"""Ingest 的读侧：结构视图、单篇、附件清单、回收站。

从 `ingest_service.py` 拆出来，一是控制单文件行数，二是读写两侧的依赖不同：
写侧要 node_service/附件导入/审计，读侧只要结构索引和范围。`IngestService` 继承它，
所以 `api` / 测试仍按原方法名调用。

范围模式下可见位置统一由 `app/core/agent_tree.py::display_paths` 给：真实可读
子树里的节点走真实路径；只经引用可见的节点挂在引用方名下的映射位置，不暴露
范围外的真实祖先。引用节点与真实子节点在语义上是同一层子项（见 `agent_tree`）。
"""

from __future__ import annotations

import logging

from app.core.agent_tree import (VIEW_MAX_DEPTH, build_view, chain_text, child_pairs,
                                 closure_ids, display_paths, path_reaches)
from app.core.models import TYPE_FOLDER
from app.core.tree import build_children_map, build_index, path_text
from app.errors import AppError, invalid_arg
from app.core.ingest_models import TreeQuery

logger = logging.getLogger(__name__)


class IngestReadMixin:
    def _attachment_total(self) -> int:
        if self.attachment_view is None:
            return 0
        try:
            return int(self.attachment_view.total())
        except Exception:                    # noqa: BLE001 - 自检不该因附件层失败而报错
            logger.debug("附件条数读取失败", exc_info=True)
            return 0

    # ---------------- 读：结构视图 ----------------
    def tree(self, query: TreeQuery) -> dict:
        """读结构：不传参就是全库顶层；`path` 可以按「A / B / C」落到某处。

        为什么不直接用 `nodes_get_tree`：那个一次给全库、每个节点带标签星标，
        外部 agent 只需要认路——按层取、可只列目录，还能顺着 path 一步到位。
        引用节点与真实子节点并列出现（带 `via="ref"`），按子节点同样认路。

        有范围时，不传 `under/path` 返回的是「范围合成根」：`parent=null`，
        `items` 是每个可读范围根；每个节点的 `writable` 告诉 agent 这里能否落笔。
        """
        if query.under is not None and query.path.strip():
            raise invalid_arg("under 与 path 只能给一个")
        if self.scope is None:
            return self._tree_unscoped(query)
        return self._scoped_tree(query)

    def _scoped_tree(self, query: TreeQuery) -> dict:
        policy, read_ids, write_ids = self.scope.allowed()
        chains = self._chains(policy, read_ids)
        if query.under is not None:
            self.scope.require_read(query.under)
            return self._annotate(self._tree_at(query.under, query, chains), write_ids)
        if query.path.strip():
            return self._tree_by_path(query, chains, write_ids)
        return self._scope_root_view(policy, (read_ids, write_ids), query, chains)

    def _tree_by_path(self, query: TreeQuery, chains: dict, write_ids: set[int]) -> dict:
        """按路径定位：只认可见树里的来路（真实位置在范围外、拼真实祖先的不算）。"""
        hit = self.node_service.find_by_path(query.path)
        if hit is None:
            raise AppError("NODE_NOT_FOUND", f"路径不存在：{query.path}")
        if hit.id not in chains:
            self.scope.require_read(hit.id)      # 不在可读范围：照旧报越界
        nodes = self.node_service.nodes.all()
        if not path_reaches(nodes, chains, hit.id, query.path):
            raise AppError("NODE_NOT_FOUND", f"路径不存在：{query.path}")
        return self._annotate(self._tree_at(hit.id, query, chains), write_ids)

    def _chains(self, policy: dict, read_ids: set[int]) -> dict:
        roots = [row["id"] for row in policy["scopes"] if row["read"]]
        return display_paths(self.node_service.nodes.all(), roots, read_ids)

    def _tree_unscoped(self, query: TreeQuery) -> dict:
        parent_id = query.under
        if query.path.strip():
            hit = self.node_service.find_by_path(query.path)
            parent_id = hit.id if hit is not None else None
        return self.node_service.get_view(parent_id, query.depth, query.folders_only)

    def _tree_at(self, node_id: int, query: TreeQuery, chains: dict | None = None) -> dict:
        return self.node_service.get_view(node_id, query.depth, query.folders_only,
                                          chains=chains)

    def _scope_root_view(self, policy: dict, allowed_ids: tuple[set[int], set[int]],
                         query: TreeQuery, chains: dict) -> dict:
        """合成根：把每个可读范围根当作顶层项，深度口径与 `build_view` 对齐。"""
        read_ids, write_ids = allowed_ids
        nodes = self.node_service.nodes.all()
        groups, index = build_children_map(nodes), build_index(nodes)
        depth = max(1, min(int(query.depth or 2), VIEW_MAX_DEPTH))
        tree = (nodes, groups, index, chains)
        items, cut = [], False
        for root in readable_roots(policy, groups, index):
            item, child_cut = self._scope_item(root, depth, query.folders_only, tree)
            item["scope_root"] = True
            items.append(item)
            cut = cut or child_cut
        out = {"parent": None, "items": items,
               "total": sum(1 for nid in read_ids if nid in index),
               "shown": sum(_count(item) for item in items),
               "depth": depth, "folders_only": bool(query.folders_only),
               "cut": cut,
               "scope": {"empty": not policy["scopes"],
                         "roots": len(policy["scopes"])}}
        return self._annotate(out, write_ids)

    def _scope_item(self, node, depth: int, folders_only: bool, tree: tuple):
        nodes, groups, index, chains = tree
        kids = child_pairs(node, groups, index)
        path = chain_text(chains[node.id]) if node.id in chains else path_text(index, node.id)
        item = {"id": node.id, "name": node.name, "type": node.type,
                "path": path,
                "children_count": len(kids),
                "notes_count": sum(1 for k, _ in kids if k.type != TYPE_FOLDER)}
        child_view = build_view(nodes, node.id, max(1, depth - 1), folders_only, chains)
        if depth > 1 and kids:
            item["children"] = child_view["items"]
        elif kids:
            item["has_more"] = True
        cut = bool(child_view["cut"]) or (depth <= 1 and bool(kids))
        return item, cut

    def _annotate(self, view: dict, write_ids: set[int]) -> dict:
        """给每个层级节点补 `writable`；读接口不改库，只补一个布尔。"""
        if view.get("parent"):
            view["parent"]["writable"] = view["parent"]["id"] in write_ids
        _mark_writable(view.get("items") or [], write_ids)
        return view

    # ---------------- 读：单篇 / 附件 / 回收站 ----------------
    def _display_chain(self, node_id: int) -> list[dict] | None:
        """范围模式下该节点的可见位置链；无范围时 None（调用方沿用真实路径）。"""
        if self.scope is None:
            return None
        policy, read_ids, _ = self.scope.allowed()
        return self._chains(policy, read_ids).get(node_id)

    def note_get(self, node_id: int) -> dict:
        """读一篇的完整详情；范围外的 id 一律按越界拒绝，不泄露是否存在。

        引用进来的节点（真实父级在范围外）的 `path` / `parent_id` 写成可见位置
        ——挂在引用方名下，不暴露出它原本落在哪。
        """
        if self.scope is not None:
            self.scope.require_read(node_id)
        detail = self.node_service.get_detail(node_id)
        chain = self._display_chain(node_id)
        if chain:
            detail["path"] = chain
            detail["node"]["parent_id"] = chain[-2]["id"] if len(chain) > 1 else None
        return detail

    def attachments_of(self, node_id: int) -> dict:
        """某节点名下的附件（含引用）；先过范围，再交给附件视图。"""
        if self.scope is not None:
            self.scope.require_read(node_id)
        if self.attachment_view is None:
            return {"items": []}
        return {"items": self.attachment_view.node_attachments(node_id)}

    def trash_list(self) -> dict:
        """回收站列表：外部只能看到「根或后代落在可读范围」的条目。"""
        if self.trash is None:
            return {"total": 0, "items": []}
        allowed = None if self.scope is None else self.scope.allowed()[1]
        return self.trash.list_entries(allowed=allowed)


def _count(item: dict) -> int:
    return 1 + sum(_count(child) for child in item.get("children") or [])


def readable_roots(policy: dict, groups: dict, index: dict) -> list:
    """作为顶层项展示的可读范围根：被别的可读根的闭包（真实子树 + 引用）含住的跳过。

    父子同选、或一个根引用了另一个根时，不重复顶成第二棵树；**互相引用成环**时
    按范围列表先后留第一个，否则两边都判「被对方含住」、顶层会空。不存在的
    节点（管理器里已标失效）也跳过，不让树撒谎。
    """
    rows = [row for row in policy["scopes"] if row["read"]]
    closures = {row["id"]: set(closure_ids(groups, index, row["id"])) for row in rows}
    order = {row["id"]: pos for pos, row in enumerate(rows)}
    out = []
    for row in rows:
        node = index.get(row["id"])
        if node is None:
            continue
        rid = row["id"]
        covered = any(
            rid in ids and not (other in closures[rid] and order[other] > order[rid])
            for other, ids in closures.items() if other != rid)
        if not covered:
            out.append(node)
    return out


def _mark_writable(items: list[dict], write_ids: set[int]) -> None:
    for item in items:
        item["writable"] = item.get("id") in write_ids
        _mark_writable(item.get("children") or [], write_ids)