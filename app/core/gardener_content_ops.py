"""园丁新建 / 删除 / 正文改写的执行与撤销（调用既有写路径，不另造规则）。"""

from __future__ import annotations

import hashlib

from app.core import gardener_plan_links as lplan
from app.core import gardener_plan_patch as pplan
from app.errors import AI_BAD_PLAN, AppError


class GardenerContentOps:
    def __init__(self, node_service, trash_service, reference):
        self.nodes = node_service
        self.trash = trash_service
        self.reference = reference

    # ---------------- 执行 ----------------
    def create(self, op: dict) -> None:
        if op.get("parent_ref_name") and op.get("parent_id") is None:
            raise AppError(AI_BAD_PLAN,
                           f"父节点「{op['parent_ref_name']}」这次没有先建好，"
                           "这条没有创建（不会退回落根目录）")
        res = self.nodes.create_node(op["name"], op.get("parent_id"), op.get("type") or "folder")
        op["undo"] = {"node_id": res["id"], "name": op["name"]}
        if op.get("text"):
            self.nodes.save_content(res["id"], op["text"])
            op["undo"]["result_hash"] = _hash(op["text"])

    def link_children(self, op: dict, ops: list) -> None:
        """父节点刚建好：把引用它令牌的子条目落成真实 id；只连一次，不猜。"""
        node_id = (op.get("undo") or {}).get("node_id")
        token = op.get("aref")
        if op.get("kind") != "create_node" or not node_id or not token:
            return
        for later in ops:
            if later.get("parent_ref") == token and not later.get("parent_id"):
                later["parent_id"] = node_id
            if later.get("to_parent_ref") == token and not later.get("to_parent_id"):
                later["to_parent_id"] = node_id

    def delete(self, op: dict) -> None:
        node = self.nodes.get_detail(op["node_id"])["node"]
        refs = [[op["node_id"], other.id]
                for other in self.nodes.nodes.all()
                if op["node_id"] in (other.referenced_node_ids or [])]
        self.nodes.delete_node(op["node_id"])
        entry = self._last_entry(op["node_id"])
        op["undo"] = {"node_id": op["node_id"], "name": node["name"],
                      "deleted_at": (entry or {}).get("deleted_at", ""), "refs": refs}

    def replace(self, op: dict) -> None:
        current = self.nodes.get_detail(op["node_id"]).get("content") or ""
        self.nodes.save_content(op["node_id"], op["text"])
        op["undo"] = {"node_id": op["node_id"], "before_text": current,
                      "before_hash": _hash(current), "result_hash": _hash(op["text"])}

    def read(self, node_id: int) -> str:
        return self.nodes.get_detail(node_id).get("content") or ""

    def inline_write(self, op: dict) -> None:
        """定点改写与链接改写共用入口：按 kind 选执行器，撤销结构相同。"""
        current = self.read(op["node_id"])
        if op.get("kind") in lplan.KINDS:
            result, undo = lplan.execute(current, op)
        else:
            result, undo = pplan.execute(current, op)
        self.nodes.save_content(op["node_id"], result)
        op["undo"] = undo

    # ---------------- 撤销 ----------------
    def undo_create(self, action: dict) -> None:
        self.nodes.delete_node(action["node_id"])

    def undo_replace(self, action: dict) -> None:
        self.nodes.save_content(action["node_id"], action.get("text", ""))

    def inline_undo(self, action: dict) -> None:
        current = self.read(action["node_id"])
        self.nodes.save_content(action["node_id"], pplan.revert(current, action))

    def undo_delete(self, action: dict) -> None:
        index = self._entry_index(action["node_id"], action.get("deleted_at"))
        if index is None:
            raise AppError(AI_BAD_PLAN, "删除快照已不在回收站，撤不回去")
        self.trash.restore(index)
        for source, target in action.get("refs") or []:
            self.reference.add_reference(source, target)

    # ---------------- 预检 ----------------
    def delete_conflicts(self, executed: list) -> list:
        """删除的撤销要先确认回收站里还有这次快照，由 runner 汇总进 conflicts。"""
        out = []
        for op in executed:
            if op.get("kind") != "delete_node":
                continue
            undo = op.get("undo") or {}
            if self._entry_index(op.get("node_id"), undo.get("deleted_at")) is None:
                out.append({"op_id": op.get("id"), "kind": "delete_node",
                            "message": "回收站里已找不到这次删除，撤不回去"})
        return out

    def _entries(self) -> list:
        raw = self.nodes.nodes.store.raw.get("trash")
        return raw if isinstance(raw, list) else []

    def _entry_index(self, node_id: int, deleted_at) -> int | None:
        for index, entry in enumerate(self._entries()):
            if not isinstance(entry, dict) or entry.get("root_id") != node_id:
                continue
            if deleted_at and entry.get("deleted_at") != deleted_at:
                continue
            return index
        return None

    def _last_entry(self, node_id: int) -> dict | None:
        for entry in reversed(self._entries()):
            if isinstance(entry, dict) and entry.get("root_id") == node_id:
                return entry
        return None


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
