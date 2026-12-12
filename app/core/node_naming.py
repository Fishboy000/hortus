"""新建节点的命名校验（纯函数，不碰存储）。

口径与改名判重保持一致：输入名字先 strip；库里已有的名字按原样精确比较
（大小写敏感，不再额外 strip）。只有「同一父节点 + 同一类型」才算重名，
同名不同类型的 folder / note 允许共存。
"""

from __future__ import annotations

from app.core.models import TYPE_FOLDER, TYPE_NOTE
from app.errors import NODE_NAME_EXISTS, NODE_NOT_FOUND, AppError, invalid_arg

VALID_TYPES = frozenset({TYPE_FOLDER, TYPE_NOTE})


def clean_new_name(name) -> str:
    clean = (name or "").strip()
    if not clean:
        raise invalid_arg("节点名称不能为空")
    return clean


def ensure_type(node_type: str) -> None:
    if node_type not in VALID_TYPES:
        raise invalid_arg(f"未知节点类型：{node_type}")


def confirm_new_node(name, parent_id, node_type, all_nodes,
                     allow_duplicate: bool = False) -> str:
    """校验并返回可用名字；占位名自动编号，allow_duplicate 显式允许重名。"""
    clean = clean_new_name(name)
    ensure_type(node_type)
    if parent_id is not None and _find_node(all_nodes, parent_id) is None:
        raise AppError(NODE_NOT_FOUND, f"节点不存在：{parent_id}")
    if clean == "未命名" and not allow_duplicate:
        clean = available_untitled_name(clean, parent_id, node_type, all_nodes)
    conflict = None if allow_duplicate else find_conflict(
        clean, parent_id, node_type, all_nodes)
    if conflict:
        raise AppError(NODE_NAME_EXISTS, conflict_message(*conflict))
    return clean


def available_untitled_name(name, parent_id, node_type, all_nodes) -> str:
    """占位名撞车时取同父同类型中第一个空闲的序号。"""
    used = {node.name for node in all_nodes
            if node.parent_id == parent_id and node.type == node_type}
    candidate = f"{name} 1"
    suffix = 1
    while candidate in used:
        candidate = f"{name} {suffix}"
        suffix += 1
    return candidate


def find_conflict(name, parent_id, node_type, all_nodes) -> tuple[str, str] | None:
    """同父同名同类型；返回 (名字, 父节点名)，根目录的父名显示「根目录」。"""
    clean = (name or "").strip()
    for node in all_nodes:
        if (node.parent_id == parent_id and node.type == node_type
                and node.name == clean):
            return clean, _parent_name(all_nodes, parent_id)
    return None


def conflict_message(name: str, parent_name: str) -> str:
    return f"「{parent_name}」下已有同名同类型的「{name}」，换一个名字或换个位置"


def _find_node(all_nodes, node_id):
    return next((node for node in all_nodes if node.id == node_id), None)


def _parent_name(all_nodes, parent_id) -> str:
    if parent_id is None:
        return "根目录"
    parent = _find_node(all_nodes, parent_id)
    return parent.name if parent is not None else "根目录"
