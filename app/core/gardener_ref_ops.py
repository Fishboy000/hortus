"""园丁的引用类校验：节点引用、单附件引用、批量附件引用。

从 `gardener_service.py` 拆出——那边加完三类引用已越过 300 行红线。
只做「现场还对不对」的判断并补文案 / 撤销快照，不碰存储；
执行与撤销仍在 gardener_runner.py，形状校验在 core/gardener_plan_refs.py。
"""

from __future__ import annotations

from app.core.tree import path_text
from app.errors import AI_BAD_PLAN, AppError, not_found


class GardenerRefOps:
    def __init__(self, attachments):
        self.attachments = attachments

    def enrich_node_ref(self, ctx, op: dict) -> None:
        """把节点（笔记或文件夹，文件夹可带附件）挂到目标节点的引用清单。"""
        source = ctx.node(op["source_id"])
        target = ctx.node(op["target_id"])
        self._guard(ctx, source.id, "这个节点")
        self._guard(ctx, target.id, "引用目标")
        if source.id in (target.referenced_node_ids or []):
            raise AppError(AI_BAD_PLAN, f"「{source.name}」已经在「{target.name}」的引用里")
        count = len(self._att_ids_of_node(source))
        extra = f"（{count} 个附件）" if count else ""
        op.update({
            "node_name": source.name,
            "label": f"🔗 {source.name}{extra} → 引用到 {target.name}",
            "from_text": f"原始位置：{path_text(ctx.index, source.id)}{extra}",
            "to_text": f"引用位置：{path_text(ctx.index, target.id)}",
            "undo": {"source_id": source.id, "target_id": target.id},
        })

    def enrich_att_ref(self, ctx, op: dict) -> None:
        entry = ctx.att_index.get(op["attachment_id"])
        if entry is None:
            raise not_found("附件", op["attachment_id"])
        target = ctx.node(op["target_id"])
        self._guard(ctx, target.id, "引用目标")
        owner_id = self._owner_id(entry)
        if owner_id == target.id:
            raise AppError(AI_BAD_PLAN, "它就是原件，不需要再引用到自己名下")
        if op["attachment_id"] in (target.attachment_ids or []):
            raise AppError(AI_BAD_PLAN, f"「{_att_name(entry)}」已经在「{target.name}」的引用里")
        owner = ctx.index.get(owner_id)
        if owner is not None:
            self._guard(ctx, owner.id, "这个附件")
        elif ctx.allowed is not None:
            raise AppError(AI_BAD_PLAN, "游离附件不在当前工作范围内")
        op.update({
            "node_name": _att_name(entry),
            "label": f"🔗 {_att_name(entry)} → 引用到 {target.name}",
            "from_text": f"原件归属：{owner.name if owner else '未归类'}",
            "to_text": f"引用位置：{path_text(ctx.index, target.id)}",
            "undo": {"attachment_id": op["attachment_id"], "target_id": target.id},
        })

    def enrich_att_refs(self, ctx, op: dict) -> None:
        """按源节点展开成一组附件 id，一次写完、一次撤完。"""
        source = ctx.node(op["source_id"])
        target = ctx.node(op["target_id"])
        self._guard(ctx, source.id, "源节点")
        self._guard(ctx, target.id, "引用目标")
        ids = self._att_ids_to_add(ctx, source, target)
        if not ids:
            raise AppError(AI_BAD_PLAN,
                           f"「{source.name}」名下没有可引用的附件（或已在目标里）")
        op.update({
            "node_name": source.name,
            "attachment_ids": ids,
            "label": f"🔗 {source.name} · {len(ids)} 个附件 → 引用到 {target.name}",
            "from_text": f"源节点：{path_text(ctx.index, source.id)}（{len(ids)} 个附件）",
            "to_text": f"引用位置：{path_text(ctx.index, target.id)}",
            "undo": {"attachment_ids": ids, "target_id": target.id},
        })

    def _att_ids_of_node(self, node) -> set[str]:
        """节点名下全部附件：记录主归属 + 节点自己的 attachment_ids（引用型）。"""
        index = self.attachments.index_by_id()
        ids = {aid for aid, entry in index.items() if self._owner_id(entry) == node.id}
        ids.update(a for a in (node.attachment_ids or []) if a in index)
        return ids

    def _att_ids_to_add(self, ctx, source, target) -> list[str]:
        """批量引用的候选：排除目标已有的、目标自己名下的、以及主归属在范围外的。"""
        taken = set(target.attachment_ids or [])
        index = self.attachments.index_by_id()
        out = []
        for aid in sorted(self._att_ids_of_node(source)):
            owner = self._owner_id(index.get(aid))
            if not aid or aid in taken or owner == target.id:
                continue
            if ctx.allowed is not None and (owner is None or owner not in ctx.allowed):
                continue
            out.append(aid)
        return out

    @staticmethod
    def _guard(ctx, node_id: int, what: str) -> None:
        if ctx.allowed is not None and node_id not in ctx.allowed:
            raise AppError(AI_BAD_PLAN, f"{what}在工作范围之外")

    @staticmethod
    def _owner_id(entry) -> int | None:
        return (entry or {}).get("node_id") or (entry or {}).get("source_node_id")


def _att_name(entry: dict) -> str:
    return entry.get("original_name") or entry.get("name") or entry.get("id") or "附件"
