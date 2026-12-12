"""园丁的新建 / 删除 / 正文改写：现场校验与文案（不碰存储）。"""

from __future__ import annotations

from app.core import gardener_plan_links as lplan
from app.core import gardener_plan_patch as pplan
from app.core.node_naming import conflict_message, find_conflict
from app.core.tree import path_text
from app.errors import AI_BAD_PLAN, NODE_NAME_EXISTS, AppError


class GardenerContentPlan:
    def __init__(self, node_service, attachments):
        self.node_service = node_service
        self.attachments = attachments

    def create(self, ctx, op: dict) -> None:
        if op.get("parent_ref_name"):
            where = f"新建的「{op['parent_ref_name']}」（同批更早一条）"
        else:
            parent = ctx.node(op["parent_id"]) if op.get("parent_id") else None
            if parent is not None:
                self._guard(ctx, parent.id, "目标位置")
            conflict = find_conflict(op["name"], op.get("parent_id"), op["type"],
                                     ctx.index.values())
            if conflict:
                raise AppError(NODE_NAME_EXISTS, conflict_message(*conflict))
            where = path_text(ctx.index, parent.id) if parent else "根目录"
        op.update({
            "node_name": op["name"],
            "label": f"➕ 新建「{op['name']}」→ {where}",
            "from_text": f"位置：{where}",
            "to_text": f"新建节点：{op['name']}",
            "undo": {},
        })

    def delete(self, ctx, op: dict) -> None:
        node = ctx.node(op["node_id"])
        self._guard(ctx, node.id, "这个节点")
        kids = len(ctx.descendants(node.id))
        count = len(self._attachments_of(node))
        extra = f" · 连带 {kids} 个后代" if kids else ""
        extra += f" · {count} 个附件" if count else ""
        op.update({
            "node_name": node.name,
            "label": f"🗑 删除「{node.name}」{extra}",
            "from_text": path_text(ctx.index, node.id),
            "to_text": "回收站（可从计划撤销恢复）",
            "undo": {},
        })

    def replace(self, ctx, op: dict) -> None:
        node = ctx.node(op["node_id"])
        self._guard(ctx, node.id, "这个节点")
        if node.is_encrypted:
            raise AppError(AI_BAD_PLAN, "加密节点暂不支持自动改写")
        current = self.node_service.get_detail(node.id).get("content") or ""
        op.update({
            "node_name": node.name,
            "label": f"✍️ 改写「{node.name}」· {len(current)} → {len(op['text'])} 字",
            "from_text": f"当前正文 {len(current)} 字",
            "to_text": f"改写为 {len(op['text'])} 字",
            "undo": {}, "base_len": len(current),
        })

    def inline(self, ctx, op: dict) -> None:
        """定点改写 / 链接改写：加密节点直接拒，定位与目标校验交给各自模块。"""
        node = ctx.node(op["node_id"])
        self._guard(ctx, node.id, "这个节点")
        if node.is_encrypted:
            raise AppError(AI_BAD_PLAN, "加密节点暂不支持正文改写")
        current = self.node_service.get_detail(node.id).get("content") or ""
        if op["kind"] in lplan.KINDS:
            names = [item.name for item in self.node_service.nodes.all()]
            op.update(lplan.enrich(current, op, names, node.name))
        else:
            op.update(pplan.enrich(node.name, current, op))

    def _attachments_of(self, node) -> set:
        index = self.attachments.index_by_id()
        ids = {aid for aid, entry in index.items()
               if (entry.get("node_id") or entry.get("source_node_id")) == node.id}
        ids.update(a for a in (node.attachment_ids or []) if a in index)
        return ids

    @staticmethod
    def _guard(ctx, node_id: int, what: str) -> None:
        if ctx.allowed is not None and node_id not in ctx.allowed:
            raise AppError(AI_BAD_PLAN, f"{what}在工作范围之外")
