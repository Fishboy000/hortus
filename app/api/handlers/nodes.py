"""节点域接口。只做校验 + 转发，不含业务规则（R4）。"""

from __future__ import annotations

from app.api.dto import as_bool, as_int, as_list, as_str, envelope
from app.errors import invalid_arg
from app.services.node_service import NodeService

# patch 只放行已知字段并校验类型。以前整个 patch 直接交给仓储 setattr，
# 传 `{name: {...}}` 能把节点名写成对象，之后全库搜索在 `node.name.lower()`
# 上直接抛错——一条坏记录瘫痪搜索（2026-11-28 体检 P1-11）。
_PATCH_TYPES = {
    "name": str,
    "type": str,
    "is_starred": bool,
    "order": int,
    "tags": list,
}
_PATCH_LABELS = {
    "name": "字符串", "type": "字符串", "is_starred": "布尔值",
    "order": "整数", "tags": "数组",
}


def _clean_patch(raw: object) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise invalid_arg(f"patch 必须是对象，收到 {type(raw).__name__}")
    # null = 不动这个字段（当成「写成 None」会让 node.name 变 None，搜索同样会炸）
    return {key: _patch_value(key, raw[key])
            for key in _PATCH_TYPES if key in raw and raw[key] is not None}


def _patch_value(key: str, val: object):
    """单字段取值：只判「类型对不对」，不做任何猜测性转换。"""
    want = _PATCH_TYPES[key]
    if want is bool and isinstance(val, (int, float)) and val in (0, 1):
        return bool(val)                      # 兼容老调用方传的 0 / 1
    if isinstance(val, bool) and want is int:
        raise invalid_arg(f"字段 {key} 必须是{_PATCH_LABELS[key]}，收到 {val!r}")
    if not isinstance(val, want):
        raise invalid_arg(f"字段 {key} 必须是{_PATCH_LABELS[key]}，收到 {val!r}")
    return val


class NodesApi:
    def __init__(self, service: NodeService, batch=None, undo=None):
        self.service = service
        self.batch = batch          # 批量用例在 node_batch_service：一次落盘、一次通知
        self.undo = undo            # 移动类撤销栈；纯读装配 / 单测可不传
        # 外部 agent 入口（只走 /agent/*）：由 bridge._nodes_api 挂载，
        # 与 node_service.history 同一种「挂载而非加构造参数」的理由（参数红线）。

    @envelope
    def get_tree(self, params: dict) -> list[dict]:
        return self.service.get_tree()

    @envelope
    def get(self, params: dict) -> dict:
        return self.service.get_detail(as_int(params, "id"))

    @envelope
    def get_stats(self, params: dict) -> dict:
        return self.service.get_stats()

    @envelope
    def recent(self, params: dict) -> list[dict]:
        limit = as_int(params, "limit", required=False)
        return self.service.get_recent(10 if limit is None else limit)

    @envelope
    def touch_recent(self, params: dict) -> dict:
        return self.service.touch_recent(as_int(params, "id"))

    @envelope
    def create(self, params: dict) -> dict:
        return self.service.create_node(
            name=as_str(params, "name"),
            parent_id=as_int(params, "parent_id", required=False),
            node_type=as_str(params, "type", "note"),
        )

    @envelope
    def update(self, params: dict) -> dict:
        node_id = as_int(params, "id")
        return self.service.update_node(node_id, _clean_patch(params.get("patch")))

    @envelope
    def save_content(self, params: dict) -> dict:
        node_id = as_int(params, "id")
        # content 必须显式给出：以前缺失 / null 都被 `as_str` 转成空串，
        # 一次不完整的调用就把原正文清空了（2026-11-28 体检 P1-12）。
        if "content" not in params or params["content"] is None:
            raise invalid_arg("缺少参数 content；要清空正文请显式传空字符串")
        text = params["content"]
        if not isinstance(text, str):
            raise invalid_arg(f"参数 content 必须是字符串，收到 {type(text).__name__}")
        return self.service.save_content(node_id=node_id, text=text)

    @envelope
    def move(self, params: dict) -> dict:
        node_id = as_int(params, "id")
        move_files = as_bool(params, "move_files", True)
        before = self.undo.snapshot_nodes([node_id]) if self.undo else []
        result = self.service.move_node(
            node_id=node_id,
            new_parent=as_int(params, "parent_id", required=False),
            index=as_int(params, "index", required=False),
            move_files=move_files,
        )
        if self.undo:
            self.undo.record_node(before, [node_id], f"移动「{result.get('name', '')}」",
                                  move_files)
        return result

    @envelope
    def delete(self, params: dict) -> dict:
        return self.service.delete_node(as_int(params, "id"))

    @envelope
    def star(self, params: dict) -> dict:
        node_id = as_int(params, "id")
        starred = as_bool(params, "starred")
        return self.service.update_node(node_id, {"is_starred": starred})

    @envelope
    def set_tags(self, params: dict) -> dict:
        return self.service.update_node(
            as_int(params, "id"), {"tags": as_list(params, "tags")})

    # ---------------- 批量（多选态） ----------------
    @envelope
    def move_many(self, params: dict) -> dict:
        ids = as_list(params, "ids")
        before = self.undo.snapshot_nodes(ids) if self.undo else []
        result = self.batch.move_nodes(
            ids=ids,
            new_parent=as_int(params, "parent_id", required=False),
            index=as_int(params, "index", required=False),
        )
        moved = result.get("moved") or ids
        if self.undo:
            self.undo.record_node(before, moved, f"移动 {len(moved)} 个节点")
        return result

    @envelope
    def delete_many(self, params: dict) -> dict:
        return self.batch.delete_nodes(as_list(params, "ids"))

    @envelope
    def star_many(self, params: dict) -> dict:
        return self.batch.star_nodes(
            ids=as_list(params, "ids"),
            starred=as_bool(params, "starred"),
        )
