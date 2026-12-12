"""计划撤销快照：节点 / 附件 / 正文哈希 / 回收站条目，统一从现场取一次。"""

from __future__ import annotations

import hashlib

from app.core import gardener_plan as gp
from app.core.tree import build_children_map


class GardenerSnapshot:
    def __init__(self, node_service, attachments):
        self.nodes = node_service
        self.attachments = attachments

    def build(self, ops: list) -> dict:
        all_nodes = self.nodes.nodes.all()
        nodes = self._node_states(ops, all_nodes)
        nodes["_created"] = sorted(self._created_ids(ops))
        nodes["_batch_nodes"] = sorted(_batch_nodes(ops))
        nodes["_sibling_changed"] = _sibling_changed(ops, build_children_map(all_nodes))
        return {
            "nodes": nodes,
            "attachments": self._attachment_states(ops),
            "trash": self._trash(ops),
        }

    def move_marks(self, op: dict) -> None:
        """移动执行前记下原父级下的同级显示序列，撤销时据此判断用户有没有重排。"""
        node = self.nodes.nodes.get(op["node_id"])
        ids = [item.id for item in self.nodes.nodes.children_of(node.parent_id)]
        op.setdefault("undo", {})["siblings"] = [i for i in ids if i != node.id]

    @staticmethod
    def _created_ids(ops: list) -> set:
        """本批新建出来的节点：撤销父节点时它们不算「后来被使用过」。"""
        return {(op.get("undo") or {}).get("node_id") for op in ops
                if op.get("kind") == "create_node"} - {None}

    def _node_states(self, ops: list, all_nodes: list) -> dict:
        node_ids = self._node_ids(ops)
        with_content = _content_ids(ops)
        batch = _batch_marks(ops)
        index = {node.id: node for node in all_nodes}
        return {nid: self._node_state(index.get(nid), with_content, all_nodes,
                                      batch.get(nid) or {})
                for nid in node_ids}

    @staticmethod
    def _node_ids(ops: list) -> set:
        ids = {op.get("node_id") or op.get("target_id")
               or (op.get("undo") or {}).get("node_id") for op in ops}
        ids |= {edit.get("node_id") for op in ops
                for edit in (op.get("backlinks") or [])}
        ids.discard(None)
        return ids

    def _attachment_states(self, ops: list) -> dict:
        att_ids = {op.get("attachment_id") for op in ops if op.get("attachment_id")}
        att_index = self.attachments.index_by_id()
        return {aid: self._att_state(att_index.get(aid)) for aid in att_ids}

    def _trash(self, ops: list) -> list:
        if not any(op.get("kind") == gp.KIND_DELETE for op in ops):
            return []
        return list(self.nodes.nodes.store.raw.get("trash") or [])

    def _node_state(self, node, with_content: set, all_nodes: list,
                    batch: dict) -> dict | None:
        if node is None:
            return None
        kids = [item.id for item in all_nodes if item.parent_id == node.id]
        state = {"parent_id": node.parent_id, "name": node.name,
                 "tags": list(node.tags),
                 "is_starred": node.is_starred,
                 "batch_tags": sorted(batch.get("tags") or ()),
                 "batch_refs": sorted(batch.get("refs") or ()),
                 "refs": list(node.referenced_node_ids or []),
                 "attachments": list(node.attachment_ids or []),
                 "child_ids": kids}
        if node.id in with_content:
            state["content_hash"] = _hash(self.nodes.get_detail(node.id).get("content") or "")
        return state

    @staticmethod
    def _att_state(entry: dict | None) -> dict | None:
        if entry is None:
            return None
        return {"node_id": entry.get("node_id") or entry.get("source_node_id"),
                "name": entry.get("original_name") or entry.get("name") or ""}


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _content_ids(ops: list) -> set:
    """需要比对正文哈希的节点：正文类操作、带 result_hash 的撤销、改名联动区间。"""
    ids = {op.get("node_id") for op in ops
           if op.get("kind") in gp.CONTENT_KINDS}
    ids |= {(op.get("undo") or {}).get("node_id") for op in ops
            if (op.get("undo") or {}).get("result_hash")}
    ids |= {edit.get("node_id") for op in ops
            for edit in (op.get("backlinks") or [])}
    return ids


def _batch_marks(ops: list) -> dict:
    """本批自己留下的痕迹：标签取 add 减 remove 的净增量，引用取 add_node_ref 的来源。

    撤销预检只看一张「执行后」快照，同批加的标签还没被逆序撤掉；
    这里把它们标出来，`_undo_create` 才能区分「同批自己加的」和「用户后来加的」。
    """
    marks: dict = {}
    for op in ops:
        _mark_op(marks, op)
    for mark in marks.values():
        mark["tags"] = mark.get("add_tags", set()) - mark.get("del_tags", set())
    return marks


def _mark_op(marks: dict, op: dict) -> None:
    kind = op.get("kind")
    if kind == gp.KIND_ADD_TAG:
        _mark(marks, op.get("node_id"), "add_tags", op.get("tag"))
    elif kind == gp.KIND_REMOVE_TAG:
        _mark(marks, op.get("node_id"), "del_tags", op.get("tag"))
    elif kind == gp.KIND_ADD_NODE_REF:
        _mark(marks, op.get("target_id"), "refs", op.get("source_id"))


def _mark(marks: dict, node_id, key: str, value) -> None:
    if node_id is None or value is None:
        return
    marks.setdefault(node_id, {}).setdefault(key, set()).add(value)


def _batch_nodes(ops: list) -> set:
    """同批结构改动的节点（移动 / 新建 / 删除）：兄弟增减不算用户重排，比对时排除。"""
    ids = {op.get("node_id") for op in ops
           if op.get("kind") in (gp.KIND_MOVE_NODE, gp.KIND_DELETE)}
    ids |= {(op.get("undo") or {}).get("node_id") for op in ops
            if op.get("kind") == gp.KIND_CREATE}
    ids.discard(None)
    return ids


def _sibling_changed(ops: list, groups: dict) -> dict:
    """逐条移动比对「执行时的同级序列」与「撤销前现场」；变了就算用户重排过。"""
    batch = _batch_nodes(ops)
    changed: dict = {}
    for op in ops:
        undo = op.get("undo") or {}
        if op.get("kind") != gp.KIND_MOVE_NODE or undo.get("siblings") is None:
            continue
        now = [node.id for node in groups.get(undo.get("parent_id"), ())]
        changed[op.get("id")] = _strip(undo["siblings"], batch) != _strip(now, batch)
    return changed


def _strip(ids: list, batch: set) -> list:
    return [i for i in ids if i not in batch]
