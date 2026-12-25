"""附件移动端点：单条 / 批量 / 引用改挂，连带记录会话级撤销。

批量语义：按给定顺序串行搬，只记一条撤销。单条业务失败（同名撞车、
目标没了…）记进 failed 接着搬后面的，不拖累整批；意外异常仍保留已搬
前缀的撤销记录后抛出，不会出现「文件动了、栈里没有」。
"""

from __future__ import annotations

from app.api.dto import as_int, as_list, as_str
from app.errors import AppError, invalid_arg


def parse_items(raw) -> list[dict]:
    rows = as_list({"items": raw}, "items")
    if not rows:
        raise invalid_arg("items 不能为空")
    return [_parse_item(row) for row in rows]


def _parse_item(row) -> dict:
    if not isinstance(row, dict):
        raise invalid_arg("items 的每一项必须是对象")
    return {
        "id": as_str(row, "id"),
        "node_id": as_int(row, "node_id"),
        "mode": as_str(row, "mode", "relocate"),
        "from_node_id": as_int(row, "from_node_id", required=False),
    }


def move_one(api, params: dict) -> dict:
    att_id = as_str(params, "id")
    node_id = as_int(params, "node_id")
    from_node = as_int(params, "from_node_id", required=False)
    undo = api.undo
    before = undo.snapshot_attachment(att_id, [node_id, from_node]) if undo else None
    result = api._need(api.ops, "移动附件").move(
        att_id, node_id, as_str(params, "mode", "relocate"), from_node)
    if undo:
        name = (before or {}).get("name") or att_id
        undo.record_attachment(before, att_id, [node_id, from_node], f"移动附件「{name}」")
    return result


def rehang_one(api, params: dict) -> dict:
    att_id = as_str(params, "id")
    from_node = as_int(params, "from_node_id")
    to_node = as_int(params, "node_id")
    undo = api.undo
    before = undo.refs.snapshot_refs([from_node, to_node]) if undo else {}
    result = api._need(api.refs, "移动附件引用").rehang(att_id, from_node, to_node)
    if undo:
        after = undo.refs.snapshot_refs([from_node, to_node])
        undo.record_refs(before, after, "移动附件引用")
    return result


def _snap(api, items: list[dict]) -> list:
    if not api.undo:
        return []
    return [api.undo.snapshot_attachment(it["id"], [it["node_id"], it["from_node_id"]])
            for it in items]


def _record(api, before: list, done: list[dict]) -> None:
    if api.undo and done:
        api.undo.record_attachment_batch(before, done, f"移动 {len(done)} 个附件")


def move_many(api, params: dict) -> dict:
    items = parse_items(params.get("items"))
    before = _snap(api, items)
    done, done_before, failed = [], [], []
    try:
        for pos, item in enumerate(items):
            try:
                api.ops.move(item["id"], item["node_id"], item["mode"], item["from_node_id"])
            except AppError as exc:
                failed.append({"id": item["id"], "code": exc.code, "message": exc.message})
                continue
            done.append({"att_id": item["id"],
                         "targets": [item["node_id"], item["from_node_id"]]})
            done_before.append(before[pos])
    except Exception:
        _record(api, done_before, done)
        raise
    _record(api, done_before, done)
    return {"moved": [row["att_id"] for row in done], "failed": failed}
