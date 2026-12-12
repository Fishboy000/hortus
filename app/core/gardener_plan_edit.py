"""园丁二期编辑动作的形状校验与撤销决策（纯函数，不碰存储）。

三类动作：改名节点 / 改名附件 / 追加正文。撤销仍遵守全局规则：
现场与执行时不一致就报冲突，由调用方整批中止。
"""

from __future__ import annotations

from app.core import plan_text as pt

KIND_RENAME_NODE = "rename_node"
KIND_RENAME_ATT = "rename_attachment"
KIND_APPEND = "append_content"

KINDS = (KIND_RENAME_NODE, KIND_RENAME_ATT, KIND_APPEND)


def shape(kind: str, item: dict) -> tuple[dict, dict | None]:
    if kind == KIND_RENAME_NODE:
        return _shape_rename_node(item)
    if kind == KIND_RENAME_ATT:
        return _shape_rename_att(item)
    return _shape_append(item)


def _shape_rename_node(item: dict) -> tuple[dict, dict | None]:
    node_id = pt.pos_int(item.get("node_id"))
    name = pt.clean_name(item.get("name"))
    if node_id is None or not name:
        return {}, {"reason": "缺少 node_id 或新名字"}
    if len(pt.text(item.get("name"))) > pt.NAME_MAX_LEN:
        return {}, {"reason": f"新名字超过 {pt.NAME_MAX_LEN} 字"}
    return {"node_id": node_id, "name": name,
            "update_backlinks": bool(item.get("update_backlinks"))}, None


def _shape_rename_att(item: dict) -> tuple[dict, dict | None]:
    att_id = pt.text(item.get("attachment_id"))
    name = pt.clean_name(item.get("name"))
    if not att_id or not name:
        return {}, {"reason": "缺少 attachment_id 或新名字"}
    if len(pt.text(item.get("name"))) > pt.NAME_MAX_LEN:
        return {}, {"reason": f"新名字超过 {pt.NAME_MAX_LEN} 字"}
    return {"attachment_id": att_id, "name": name}, None


def _shape_append(item: dict) -> tuple[dict, dict | None]:
    node_id = pt.pos_int(item.get("node_id"))
    body = pt.clean_body(item.get("text"))
    if node_id is None or not body:
        return {}, {"reason": "缺少 node_id 或追加正文"}
    if len(body) > pt.APPEND_MAX_LEN:
        return {}, {"reason": f"追加正文超过 {pt.APPEND_MAX_LEN} 字"}
    return {"node_id": node_id, "text": body}, None


def signature(op: dict) -> tuple:
    kind = op.get("kind")
    if kind == KIND_RENAME_NODE:
        return (kind, op.get("node_id"), op.get("name"))
    if kind == KIND_RENAME_ATT:
        return (kind, op.get("attachment_id"), op.get("name"))
    return (kind, op.get("node_id"), op.get("text"))


def undo_step(op: dict, nodes: dict, attachments: dict,
              base: dict | None = None) -> tuple[dict | None, dict | None]:
    kind = op.get("kind")
    if kind == KIND_RENAME_NODE:
        return _undo_rename_node(op, nodes, base)
    if kind == KIND_RENAME_ATT:
        return _undo_rename_att(op, attachments)
    return _undo_append(op, nodes)


def _undo_rename_node(op: dict, nodes: dict,
                      base: dict | None = None) -> tuple[dict | None, dict | None]:
    node = nodes.get(op.get("node_id"))
    if node is None:
        return _conflict(op, "节点已不存在，无法撤回"), None
    if node.get("name") != op.get("name"):
        return _conflict(op, "节点后来又被改过名，不覆盖你的改动"), None
    old = (op.get("undo") or {}).get("name")
    if not old:
        return _conflict(op, "原名字未知，撤不回去"), None
    conflict = _backlink_conflict(op, nodes, base)
    if conflict:
        return conflict, None
    return None, {"op_id": op.get("id"), "kind": KIND_RENAME_NODE,
                  "node_id": op.get("node_id"), "name": old,
                  "new_name": op.get("name"),
                  "backlinks": op.get("backlinks") or []}


def _backlink_conflict(op: dict, nodes: dict, base: dict | None = None) -> dict | None:
    """联动正文只要有一篇对不上「本计划最后一次写下的结果」，就整批中止。

    同一篇被本计划多条改名命中时，现场是最后那条写下的样子，逐条比各自的
    after_hash 会误判；`base` 记的是每篇最后一次的哈希，缺它才回退到 after_hash。
    """
    for edit in op.get("backlinks") or []:
        state = nodes.get(edit.get("node_id"))
        if state is None:
            return _conflict(op, "被联动改写的节点已不存在，无法撤回")
        expected = (base or {}).get(str(edit.get("node_id"))) or edit.get("after_hash")
        if state.get("content_hash") != expected:
            return _conflict(op, "联动正文后来又被改过，不覆盖你的改动")
    return None



def _undo_rename_att(op: dict, attachments: dict) -> tuple[dict | None, dict | None]:
    entry = attachments.get(op.get("attachment_id"))
    if entry is None:
        return _conflict(op, "附件记录已不存在，无法撤回"), None
    if entry.get("name") != op.get("name"):
        return _conflict(op, "附件后来又被改过名，不覆盖你的改动"), None
    old = (op.get("undo") or {}).get("name")
    if not old:
        return _conflict(op, "原文件名未知，撤不回去"), None
    return None, {"op_id": op.get("id"), "kind": KIND_RENAME_ATT,
                  "attachment_id": op.get("attachment_id"), "name": old}


def _undo_append(op: dict, nodes: dict) -> tuple[dict | None, dict | None]:
    node = nodes.get(op.get("node_id"))
    if node is None:
        return _conflict(op, "节点已不存在，无法撤回"), None
    undo = op.get("undo") or {}
    if not undo.get("result_hash"):
        return _conflict(op, "没有本次追加的快照，撤不回去"), None
    if node.get("content_hash") != undo.get("result_hash"):
        return _conflict(op, "正文后来又被改过，不覆盖你的改动"), None
    return None, {"op_id": op.get("id"), "kind": KIND_APPEND,
                  "node_id": op.get("node_id"),
                  "before_len": undo.get("before_len", 0),
                  "result_hash": undo.get("result_hash")}


def _conflict(op: dict, message: str) -> dict:
    return {"op_id": op.get("id"), "kind": op.get("kind"), "message": message}
