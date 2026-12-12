"""园丁计划：形状校验（纯函数）+ 撤销决策（纯函数）。

分两层是刻意的：
- 这里只做「参数长得对不对」「现场还对不对」这类可单测的判断，不碰存储；
- 节点是否存在、目标是否合法、范围是否覆盖，由 service 带着现场数据来问，
  或者由 service 自己查完再调这里。

撤销的核心规则：**先预检、全通过才动手**。任何一条现场被用户手动改过，
整批中止并列出冲突，绝不强行覆盖。
"""

from __future__ import annotations

from typing import Any

from app.core import gardener_plan_edit as eplan
from app.core import gardener_plan_refs as rplan
from app.core import gardener_plan_content as cplan
from app.core import gardener_plan_links as lplan
from app.core import gardener_plan_patch as pplan
from app.core import plan_rejects as prj
from app.core import plan_text as pt
from app.core.gardener_plan_batch import expand_batches

_text = pt.text
pos_int = pt.pos_int

KIND_MOVE_NODE = "move_node"
KIND_MOVE_ATT = "move_attachment"
KIND_ADD_TAG = "add_tag"
KIND_REMOVE_TAG = "remove_tag"
KIND_RENAME_NODE = eplan.KIND_RENAME_NODE
KIND_RENAME_ATT = eplan.KIND_RENAME_ATT
KIND_APPEND = eplan.KIND_APPEND
KIND_ADD_NODE_REF = rplan.KIND_ADD_NODE_REF
KIND_ADD_ATT_REF = rplan.KIND_ADD_ATT_REF
KIND_ADD_ATT_REFS = rplan.KIND_ADD_ATT_REFS
KIND_CREATE = cplan.KIND_CREATE
KIND_DELETE = cplan.KIND_DELETE
KIND_REPLACE = cplan.KIND_REPLACE
KIND_PATCH = pplan.KIND_PATCH
KIND_FIX_LINK = lplan.KIND_FIX_LINK
KIND_ADD_LINK = lplan.KIND_ADD_LINK
KIND_REMOVE_LINK = lplan.KIND_REMOVE_LINK
CONTENT_KINDS = (KIND_APPEND, KIND_REPLACE) + pplan.KINDS + lplan.KINDS

KINDS = ((KIND_MOVE_NODE, KIND_MOVE_ATT, KIND_ADD_TAG, KIND_REMOVE_TAG)
         + eplan.KINDS + rplan.KINDS + cplan.KINDS + pplan.KINDS + lplan.KINDS)
TAG_MAX_LEN = 60
REASON_MAX_LEN = 120


def clean_tag(value: Any) -> str:
    tag = _text(value).lstrip("#").strip()
    tag = tag.replace("\n", " ").strip()
    if len(tag) > TAG_MAX_LEN:
        tag = tag[:TAG_MAX_LEN].strip()
    return tag


# ---------------- 出计划前的检索门槛 ----------------
def pure_create_plan(raw_ops) -> bool:
    """全是新建、父节点为空或同批名字：没有任何既有 id，检索过也用不上，可直接提交。

    只要混入一个别的操作，或 create 用了数字 parent_id（可能来自记忆），仍然要求先检索，
    避免凭记忆编 id。
    """
    if not isinstance(raw_ops, list) or not raw_ops:
        return False
    for item in raw_ops:
        if not isinstance(item, dict) or _text(item.get("kind")) != "create_node":
            return False
        parent = item.get("parent_id")
        if parent in (None, "", 0, "0"):
            continue
        if isinstance(parent, str) and parent.strip() and not parent.strip().isdigit():
            continue
        return False
    return True


# ---------------- 形状校验 ----------------
def sanitize_ops(raw: Any, max_ops) -> tuple[list[dict], list[dict]]:
    """把模型给的 ops 洗成受控形状。

    `max_ops` 可以是整数（两类共用），也可以是 {"content":60,"structure":200}
    的分类型上限。正文类改一篇正文的成本远高于移动一条，不能一刀切。
    返回 (可用条目, 被拒条目)。被拒的**不丢弃**，要原样显示给用户看，
    否则用户会以为模型少给了东西（"我明明让它移 10 篇"）。
    """
    if not isinstance(raw, list):
        return [], [{"reason": "ops 不是数组"}]
    limits = _limits(max_ops)
    usable: list[dict] = []
    rejects: list[dict] = []
    counts = {"content": 0, "structure": 0}
    seen: set[tuple] = set()
    for index, item in enumerate(raw, start=1):
        problem = _shape_problem(item, counts, limits)
        if problem:
            rejects.append(dict(prj.locate(item, index), **problem))
            continue
        op, problem = _shape_one(item)
        if problem:
            rejects.append(dict(prj.locate(item, index), **problem))
            continue
        sig = signature(op)
        if sig in seen:
            rejects.append(dict(prj.locate(item, index), kind=op["kind"],
                                reason=cplan.dup_reason(op["kind"])))
            continue
        seen.add(sig)
        op["id"] = f"op{len(usable) + 1}"
        if isinstance(item, dict) and "_idx" in item:
            op["_idx"] = item["_idx"]
            if "_sub" in item:
                op["_sub"] = item["_sub"]
        usable.append(op)
        counts["content" if op["kind"] in CONTENT_KINDS else "structure"] += 1
    return usable, rejects


def op_limits(config: dict) -> dict:
    """分类型上限：正文类改一篇正文的成本远高于移动一条，不能一刀切。"""
    return {"content": int(config["ai_max_ops_content"]),
            "structure": int(config["ai_max_ops_structure"])}


def _limits(max_ops) -> dict:
    if isinstance(max_ops, dict):
        return {"content": int(max_ops.get("content", 60)),
                "structure": int(max_ops.get("structure", 200))}
    return {"content": int(max_ops), "structure": int(max_ops)}


def _shape_problem(item: Any, counts: dict, limits: dict) -> dict | None:
    """先挡掉「根本不是条目」「超上限」「类型不认识」这三种，剩下去 _shape_one。"""
    if not isinstance(item, dict) or "_bad_item" in item:
        return {"reason": "条目不是对象"}
    kind = _text(item.get("kind"))
    if kind not in KINDS:
        return {"kind": kind, "reason": "不支持的操作类型"}
    group = "content" if kind in CONTENT_KINDS else "structure"
    if counts[group] >= limits[group]:
        return {"kind": kind,
                "reason": f"超出单次上限 {limits[group]} 条（{'正文类' if group == 'content' else '结构类'}）"}
    return None


def _shape_one(item: dict) -> tuple[dict, dict | None]:
    kind = _text(item.get("kind"))
    op: dict = {"kind": kind, "reason": _text(item.get("reason"))[:REASON_MAX_LEN]}
    fields, problem = _shape_fields(kind, item)
    if problem:
        return op, dict(problem, kind=kind)
    op.update(fields)
    return op, None


def _shape_fields(kind: str, item: dict) -> tuple[dict, dict | None]:
    if kind == KIND_MOVE_NODE:
        return _shape_move_node(item)
    if kind == KIND_MOVE_ATT:
        return _shape_move_att(item)
    if kind in eplan.KINDS:
        return eplan.shape(kind, item)
    if kind in rplan.KINDS:
        return rplan.shape(kind, item)
    if kind in cplan.KINDS:
        return cplan.shape(kind, item)
    if kind in pplan.KINDS:
        return pplan.shape(kind, item)
    if kind in lplan.KINDS:
        return lplan.shape(kind, item)
    return _shape_tag(item)


def _shape_move_node(item: dict) -> tuple[dict, dict | None]:
    node_id = pos_int(item.get("node_id"))
    ref = _text(item.get("to_parent_ref"))
    name = pt.clean_name(item.get("to_parent_ref_name"))
    if node_id is None:
        return {}, {"reason": "缺少 node_id"}
    if ref:
        return {"node_id": node_id, "to_parent_id": None, "to_parent_ref": ref,
                "to_parent_ref_name": name or "新建节点"}, None
    problem = _text(item.get("_move_problem"))
    if problem:
        return {}, {"reason": problem}
    raw_parent = item.get("to_parent_id")
    is_null = raw_parent in (None, "", 0, "0")
    to_parent = None if is_null else pos_int(raw_parent)
    if to_parent is None and not is_null:
        return {}, {"reason": "to_parent_id 不是有效的节点 id，也不是同批新建节点的名字"}
    return {"node_id": node_id, "to_parent_id": to_parent}, None


def _shape_move_att(item: dict) -> tuple[dict, dict | None]:
    att_id = _text(item.get("attachment_id"))
    to_node = pos_int(item.get("to_node_id"))
    if not att_id or to_node is None:
        return {}, {"reason": "缺少 attachment_id 或 to_node_id"}
    return {"attachment_id": att_id, "to_node_id": to_node}, None


def _shape_tag(item: dict) -> tuple[dict, dict | None]:
    node_id = pos_int(item.get("node_id"))
    tag = clean_tag(item.get("tag"))
    if node_id is None or not tag:
        return {}, {"reason": "缺少 node_id 或 tag"}
    return {"node_id": node_id, "tag": tag}, None


def signature(op: dict) -> tuple:
    kind = op.get("kind")
    if kind == KIND_MOVE_NODE:
        return (kind, op.get("node_id"),
                op.get("to_parent_ref") or op.get("to_parent_id"))
    if kind == KIND_MOVE_ATT:
        return (kind, op.get("attachment_id"), op.get("to_node_id"))
    if kind in eplan.KINDS:
        return eplan.signature(op)
    if kind in rplan.KINDS:
        return rplan.signature(op)
    if kind in cplan.KINDS:
        return cplan.signature(op)
    if kind in pplan.KINDS:
        return pplan.signature(op)
    if kind in lplan.KINDS:
        return lplan.signature(op)
    return (kind, op.get("node_id"), op.get("tag"))


# ---------------- 撤销决策 ----------------
def decide_undo(executed: list[dict], snapshot: dict,
                base: dict | None = None) -> tuple[list[dict], list[dict]]:
    """预检 + 生成反向动作。返回 (冲突, 反向动作)；有冲突时调用方必须整批中止。

    snapshot 是现场快照：{"nodes": {id: {"parent_id": x, "tags": [...]}},
                        "attachments": {att_id: {"node_id": x}}}
    `base` 是计划记下的「每篇正文最后一次写下的哈希」：同一篇被本批多条改名命中时，
    现场只有最后那条的结果，逐条比各自快照会误判。
    只检查「这条还在不在原样」；已经不存在的节点算冲突，因为撤不回去了。
    """
    conflicts: list[dict] = []
    actions: list[dict] = []
    nodes = snapshot.get("nodes") or {}
    attachments = snapshot.get("attachments") or {}
    for op in reversed(executed):
        conflict, action = _undo_step(op, nodes, attachments, base)
        if conflict:
            conflicts.append(conflict)
        elif action:
            actions.append(action)
    return conflicts, actions


def _undo_step(op: dict, nodes: dict, attachments: dict,
               base: dict | None = None) -> tuple[dict | None, dict | None]:
    kind = op.get("kind")
    if kind == KIND_MOVE_NODE:
        return _undo_move_node(op, nodes)
    if kind == KIND_MOVE_ATT:
        return _undo_move_att(op, attachments)
    if kind in eplan.KINDS:
        return eplan.undo_step(op, nodes, attachments, base)
    if kind in rplan.KINDS:
        return rplan.undo_step(op, nodes, attachments)
    if kind in cplan.KINDS:
        return cplan.undo_step(op, nodes, attachments)
    if kind in pplan.KINDS:
        return pplan.undo_step(op, nodes, attachments)
    if kind in lplan.KINDS:
        return lplan.undo_step(op, nodes, attachments)
    if kind == KIND_ADD_TAG:
        return _undo_tag(op, nodes, remove=True)
    if kind == KIND_REMOVE_TAG:
        return _undo_tag(op, nodes, remove=False)
    return None, None


def _undo_move_node(op: dict, nodes: dict) -> tuple[dict | None, dict | None]:
    node_id, undo = op.get("node_id"), op.get("undo") or {}
    current = nodes.get(node_id)
    if current is None:
        return {"op_id": op.get("id"), "kind": KIND_MOVE_NODE, "message": "节点已不存在，无法撤回"}, None
    if current.get("parent_id") != op.get("to_parent_id"):
        return {"op_id": op.get("id"), "kind": KIND_MOVE_NODE, "message": "这篇后来被移走过，不覆盖你的改动"}, None
    if (nodes.get("_sibling_changed") or {}).get(op.get("id")):
        return {"op_id": op.get("id"), "kind": KIND_MOVE_NODE, "message": "原位置的同级顺序已被改动，不按旧位置插回"}, None
    return None, {"op_id": op.get("id"), "kind": KIND_MOVE_NODE, "node_id": node_id,
                  "to_parent_id": undo.get("parent_id"), "index": undo.get("order")}


def _undo_move_att(op: dict, attachments: dict) -> tuple[dict | None, dict | None]:
    att_id = op.get("attachment_id")
    current = attachments.get(att_id)
    if current is None:
        return {"op_id": op.get("id"), "kind": KIND_MOVE_ATT,
                "message": "附件记录已不存在，无法撤回"}, None
    if current.get("node_id") != op.get("to_node_id"):
        return {"op_id": op.get("id"), "kind": KIND_MOVE_ATT,
                "message": "附件后来被移到别处，不覆盖你的改动"}, None
    back_to = (op.get("undo") or {}).get("node_id")
    if back_to is None:
        return {"op_id": op.get("id"), "kind": KIND_MOVE_ATT,
                "message": "原归属未知，撤不回去"}, None
    return None, {"op_id": op.get("id"), "kind": KIND_MOVE_ATT,
                  "attachment_id": att_id, "to_node_id": back_to}


def _undo_tag(op: dict, nodes: dict, remove: bool) -> tuple[dict | None, dict | None]:
    """加标签撤销是摘、摘标签撤销是加回；`undo.present` 为空转的一边则不再动它。"""
    present = (op.get("undo") or {}).get("present")
    tags = (nodes.get(op.get("node_id")) or {}).get("tags") or []
    if remove and (present is True or op.get("tag") not in tags):
        return None, None
    if not remove and present is False:
        return None, None
    return None, {"op_id": op.get("id"), "kind": KIND_REMOVE_TAG if remove else KIND_ADD_TAG,
                  "node_id": op.get("node_id"), "tag": op.get("tag")}


def plan_view(plan: dict) -> dict:
    """计划对外的统一形状。执行/撤销状态都在这里收口，前端只认这一种。"""
    return {
        "id": plan.get("id"), "title": plan.get("title", ""), "agent_id": plan.get("agent_id"),
        "summary": plan.get("summary", ""), "scope_text": plan.get("scope_text", ""),
        "created_at": plan.get("created_at", ""), "status": plan.get("status", "pending"),
        "ops": [dict(op) for op in plan.get("ops", [])], "rejects": list(plan.get("rejects", [])),
        "executed_at": plan.get("executed_at", ""),
        "executed_op_ids": list(plan.get("executed_op_ids") or []),
        "apply_errors": list(plan.get("apply_errors") or []),
        "undo_conflicts": list(plan.get("undo_conflicts") or []),
        "undo_errors": list(plan.get("undo_errors") or []), "undone_at": plan.get("undone_at", ""),
        "undo_skipped": list(plan.get("undo_skipped") or []),
    }
