"""引用类操作：把节点或附件作为「引用」放到指定节点名下。

节点引用写 `target.referenced_node_ids`，附件引用写 `target.attachment_ids`；
原件、主归属与磁盘文件都不动，撤销只摘掉本次添加的那条引用。
批量附件引用（`add_att_refs`）按源节点展开成一组附件 id，一次写完、一次撤完。
"""

from __future__ import annotations

from app.core import plan_text as pt

KIND_ADD_NODE_REF = "add_node_ref"
KIND_ADD_ATT_REF = "add_att_ref"
KIND_ADD_ATT_REFS = "add_att_refs"

KINDS = (KIND_ADD_NODE_REF, KIND_ADD_ATT_REF, KIND_ADD_ATT_REFS)


def shape(kind: str, item: dict) -> tuple[dict, dict | None]:
    if kind == KIND_ADD_NODE_REF:
        return _shape_node_ref(item)
    if kind == KIND_ADD_ATT_REFS:
        return _shape_att_refs(item)
    return _shape_att_ref(item)


def _shape_node_ref(item: dict) -> tuple[dict, dict | None]:
    source = pt.pos_int(item.get("source_id") or item.get("node_id"))
    target = pt.pos_int(item.get("target_id"))
    if source is None or target is None:
        return {}, {"reason": "缺少 source_id 或 target_id"}
    if source == target:
        return {}, {"reason": "不能引用节点自己"}
    return {"source_id": source, "target_id": target}, None


def _shape_att_ref(item: dict) -> tuple[dict, dict | None]:
    att_id = pt.text(item.get("attachment_id"))
    target = pt.pos_int(item.get("target_id"))
    if not att_id or target is None:
        return {}, {"reason": "缺少 attachment_id 或 target_id"}
    return {"attachment_id": att_id, "target_id": target}, None


def _shape_att_refs(item: dict) -> tuple[dict, dict | None]:
    source = pt.pos_int(item.get("source_id") or item.get("node_id"))
    target = pt.pos_int(item.get("target_id"))
    if source is None or target is None:
        return {}, {"reason": "批量引用需要 source_id（源节点）与 target_id"}
    if source == target:
        return {}, {"reason": "不能引用节点自己名下的附件"}
    return {"source_id": source, "target_id": target}, None


def signature(op: dict) -> tuple:
    kind = op.get("kind")
    if kind in (KIND_ADD_NODE_REF, KIND_ADD_ATT_REFS):
        return (kind, op.get("source_id"), op.get("target_id"))
    return (kind, op.get("attachment_id"), op.get("target_id"))


def undo_step(op: dict, nodes: dict, attachments: dict) -> tuple[dict | None, dict | None]:
    kind = op.get("kind")
    if kind == KIND_ADD_NODE_REF:
        return _undo_node_ref(op, nodes)
    if kind == KIND_ADD_ATT_REFS:
        return _undo_att_refs(op, nodes)
    return _undo_att_ref(op, nodes)


def _undo_node_ref(op: dict, nodes: dict) -> tuple[dict | None, dict | None]:
    target = nodes.get(op.get("target_id"))
    if target is None:
        return _conflict(op, "引用目标已不存在，撤不回去"), None
    if op.get("source_id") not in (target.get("refs") or []):
        return None, None                    # 引用早已被手动摘掉，不用再动
    return None, {"op_id": op.get("id"), "kind": KIND_ADD_NODE_REF,
                  "source_id": op.get("source_id"), "target_id": op.get("target_id")}


def _undo_att_ref(op: dict, nodes: dict) -> tuple[dict | None, dict | None]:
    target = nodes.get(op.get("target_id"))
    if target is None:
        return _conflict(op, "引用目标已不存在，撤不回去"), None
    if op.get("attachment_id") not in (target.get("attachments") or []):
        return None, None
    return None, {"op_id": op.get("id"), "kind": KIND_ADD_ATT_REF,
                  "attachment_id": op.get("attachment_id"),
                  "target_id": op.get("target_id")}


def _undo_att_refs(op: dict, nodes: dict) -> tuple[dict | None, dict | None]:
    target = nodes.get(op.get("target_id"))
    if target is None:
        return _conflict(op, "引用目标已不存在，撤不回去"), None
    live = [aid for aid in op.get("attachment_ids") or []
            if aid in (target.get("attachments") or [])]
    if not live:
        return None, None
    return None, {"op_id": op.get("id"), "kind": KIND_ADD_ATT_REFS,
                  "attachment_ids": live, "target_id": op.get("target_id")}


def _conflict(op: dict, message: str) -> dict:
    return {"op_id": op.get("id"), "kind": op.get("kind"), "message": message}
