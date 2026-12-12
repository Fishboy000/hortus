"""园丁的新建 / 删除 / 正文改写：形状校验与撤销决策（纯函数）。

删除的撤销要回回收站里找快照，这一步在执行器侧预检（runner 汇总 conflicts）；
本模块只负责「其余两类能不能撤」的判断。
"""

from __future__ import annotations

from app.core import plan_text as pt

KIND_CREATE = "create_node"
KIND_DELETE = "delete_node"
KIND_REPLACE = "replace_content"

KINDS = (KIND_CREATE, KIND_DELETE, KIND_REPLACE)
MISSING_PARENT = "父节点必须是真实 id 或同批更早一条新建的名字"


def shape(kind: str, item: dict) -> tuple[dict, dict | None]:
    if kind == KIND_CREATE:
        return _shape_create(item)
    if kind == KIND_DELETE:
        return _shape_delete(item)
    return _shape_replace(item)


def _create_fields(item: dict) -> tuple[dict, dict | None]:
    name = pt.clean_name(item.get("name"))
    if not name:
        return {}, {"reason": "新建节点必须给名字"}
    node_type = pt.text(item.get("type")) or "folder"
    if node_type not in ("folder", "note"):
        return {}, {"reason": "type 只能是 folder 或 note"}
    parent, problem = _create_parent(item)
    if problem:
        return {}, problem
    fields: dict = {"name": name, "type": node_type, **parent}
    if pt.text(item.get("aref")):
        fields["aref"] = pt.text(item["aref"])
    return fields, None


def _create_parent(item: dict) -> tuple[dict, dict | None]:
    """父节点三种写法：空 = 根、数字 = 真实 id、非数字 = 同批更早一条新建的名字。"""
    raw = item.get("parent_id")
    if raw in (None, "", 0, "0"):
        return {"parent_id": None}, None
    if isinstance(raw, str) and raw.strip() and not raw.strip().isdigit():
        return _create_parent_by_name(item, raw.strip())
    parent = pt.pos_int(raw)
    if parent is None:
        return {}, {"reason": "parent_id 非法"}
    return {"parent_id": parent}, None


def _create_parent_by_name(item: dict, name: str) -> tuple[dict, dict | None]:
    ref = pt.text(item.get("parent_ref"))
    if not ref:
        return {}, {"reason": MISSING_PARENT}
    display = pt.clean_name(item.get("parent_ref_name")) or pt.clean_name(name)
    return {"parent_id": None, "parent_ref": ref, "parent_ref_name": display}, None


def _create_body(item: dict, node_type: str) -> tuple[str, dict | None]:
    body = pt.clean_body(item.get("text")) if "text" in item else ""
    if body and node_type == "folder":
        return "", {"reason": "新建文件夹不能带正文；要写入内容请把 type 设为 note"}
    if len(body) > pt.REPLACE_MAX_LEN:
        return "", {"reason": f"新建正文一次最多 {pt.REPLACE_MAX_LEN} 字"}
    return body, None


def _shape_create(item: dict) -> tuple[dict, dict | None]:
    op, problem = _create_fields(item)
    if problem:
        return {}, problem
    body, problem = _create_body(item, op["type"])
    if problem:
        return {}, problem
    if body:                                # 空正文与旧行为一致：建空节点
        op["text"] = body
    return op, None


def _shape_delete(item: dict) -> tuple[dict, dict | None]:
    node_id = pt.pos_int(item.get("node_id"))
    if node_id is None:
        return {}, {"reason": "删除必须指定 node_id"}
    return {"node_id": node_id}, None


def _shape_replace(item: dict) -> tuple[dict, dict | None]:
    node_id = pt.pos_int(item.get("node_id"))
    if node_id is None:
        return {}, {"reason": "改写正文必须指定 node_id"}
    if "text" not in item:
        return {}, {"reason": "改写正文必须给 text"}
    body = pt.clean_body(item.get("text"))
    if len(body) > pt.REPLACE_MAX_LEN:
        return {}, {"reason": f"一次最多改写 {pt.REPLACE_MAX_LEN} 字"}
    return {"node_id": node_id, "text": body}, None


def dup_reason(kind: str) -> str:
    """重复提案的拒因：新建按真实键说明，其余操作还是笼统的「与前面的条目重复」。"""
    if kind == KIND_CREATE:
        return "与前面的同父同名同类型条目重复"
    return "与前面的条目重复"


def signature(op: dict) -> tuple:
    kind = op.get("kind")
    if kind == KIND_REPLACE:
        return (kind, op.get("node_id"), op.get("text"))
    if kind == KIND_CREATE:
        ref = op.get("parent_ref_name")
        if ref:                 # 名字父节点按名字判重，同一父下同名同类型仍算重复
            return (kind, "new:" + ref, op.get("name"), op.get("type"))
        parent = op.get("parent_id")
        if parent is None:      # 同批新建的父节点还没有 id，无从判重，一律不算重复
            return (kind, "new", id(op))
        return (kind, parent, op.get("name"), op.get("type"))
    return (kind, op.get("node_id"))


def undo_step(op: dict, nodes: dict, attachments: dict) -> tuple[dict | None, dict | None]:
    """删除返回动作，由 runner 统一预检回收站；新建 / 改写在这里判现场。"""
    kind = op.get("kind")
    if kind == KIND_DELETE:
        return None, {"op_id": op.get("id"), "kind": KIND_DELETE,
                      "node_id": op.get("node_id"),
                      "deleted_at": (op.get("undo") or {}).get("deleted_at"),
                      "refs": (op.get("undo") or {}).get("refs") or []}
    if kind == KIND_CREATE:
        return _undo_create(op, nodes)
    return _undo_replace(op, nodes)


def _undo_create(op: dict, nodes: dict) -> tuple[dict | None, dict | None]:
    undo = op.get("undo") or {}
    node_id = undo.get("node_id")
    state = nodes.get(node_id)
    if state is None:
        return None, None                    # 已经被手动删掉，无需再动
    if state.get("name") != undo.get("name"):
        return _conflict(op, "新建的节点后来改过名，不能自动撤销"), None
    want = undo.get("result_hash")
    if want and state.get("content_hash") != want:
        return _conflict(
            op, "这篇创建后被改过，撤销会连同你的改动一起删掉，已停止；要删请手动删"), None
    if (_leftover_kids(state, nodes.get("_created"), nodes.get("_batch_nodes"))
            or state.get("attachments")):
        return _conflict(op, "新建的节点后来被使用过，不能自动撤销"), None
    trace = _create_traces(state, nodes)
    if trace:
        return _conflict(
            op,
            f"新建的「{state.get('name')}」现在有{trace}，撤销会把节点连同它们一起删掉，已停止",
        ), None
    return None, {"op_id": op.get("id"), "kind": KIND_CREATE, "node_id": node_id}


def _leftover_kids(state: dict, created, batch) -> list:
    """同批自己建出来或搬进来的子项不算「后来被使用过」；其余子项一律挡撤销。"""
    skip = set(created or ()) | set(batch or ())
    return [cid for cid in (state.get("child_ids") or []) if cid not in skip]


def _create_traces(state: dict, nodes: dict) -> str:
    """用户后来加在新建节点上的标签 / 星标 / 引用；同批自己加的不算。

    撤销预检只有一张执行后快照，同批 add_tag 还没被逆序撤掉；快照里的
    batch_tags / batch_refs 是本批留下的痕迹，据此排除。星标没有同批来源，一律算。
    """
    parts = []
    tags = _user_tags(state)
    if tags:
        parts.append("标签「" + "」「".join(tags) + "」")
    if state.get("is_starred"):
        parts.append("星标")
    refs = _foreign_refs(state, nodes)
    if refs:
        parts.append(f"{len(refs)} 条其它节点的引用")
    return "、".join(parts)


def _user_tags(state: dict) -> list:
    added = set(state.get("batch_tags") or [])
    return [tag for tag in (state.get("tags") or []) if tag not in added]


def _foreign_refs(state: dict, nodes: dict) -> list:
    """排除本批 add_node_ref 的来源，以及同批自己新建的节点。"""
    skip = set(state.get("batch_refs") or []) | set(nodes.get("_created") or [])
    return [src for src in (state.get("refs") or []) if src not in skip]


def _undo_replace(op: dict, nodes: dict) -> tuple[dict | None, dict | None]:
    undo = op.get("undo") or {}
    state = nodes.get(op.get("node_id"))
    if state is None:
        return _conflict(op, "这篇节点已不存在，撤不回去"), None
    if state.get("content_hash") != undo.get("result_hash"):
        return _conflict(op, "正文后来又被改过，不覆盖你的改动"), None
    return None, {"op_id": op.get("id"), "kind": KIND_REPLACE,
                  "node_id": op.get("node_id"), "text": undo.get("before_text", "")}


def _conflict(op: dict, message: str) -> dict:
    return {"op_id": op.get("id"), "kind": op.get("kind"), "message": message}
