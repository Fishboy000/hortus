"""收藏的树形写操作：增删改、移动、文件夹增删改排序、重排。

服务层一次读、一次写，真正改哪几条由这里算；`batch` 的返回形状与旧口径一致：
`{"bookmarks", "groups", "changed", "error"}`，`error` 非空由 service 翻成 AppError。
所有函数先深拷贝再改，入参树不会被就地改掉。

文件夹的兼容口径：工具栏还按名字写（`group`），界面按 id 写（`folder`）。
`_target_list` 同时认两种：id 必须存在；名字不存在时按旧习惯新建。
"""

from __future__ import annotations

import copy

from app.core import bookmark_tree as T
from app.core.bookmark_rules import text, url_key


# ---------------- 单条写 ----------------

def add(tree, item: dict, params: dict):
    """把一条收藏放进 folder（id）或 group（名字，缺了就建），返回 (tree, error)。"""
    tree = copy.deepcopy(tree or [])
    target, _fid, error = _target_list(tree, params, True)
    if error:
        return tree, error
    (target if target is not None else tree).append(item)
    return tree, ""


def update(tree, key: str, params: dict, create_folder: bool = True):
    """改名字 / 换文件夹；找不到回 changed=False 而不报错（另一窗口可能刚删）。"""
    tree = copy.deepcopy(tree or [])
    hit = T.locate(tree, lambda node: T.is_icon(node, key))
    if hit is None:
        return tree, False, None, ""
    node, parent, siblings = hit
    old_name = node.get("name")
    old_parent = parent.get("id") if parent else ""
    if "name" in params:
        node["name"] = text(params.get("name"), T.NAME_MAX) or old_name
    target, target_id, error = _target_list(tree, params, create_folder)
    if error:
        return tree, False, None, error
    moved = target is not None and target_id != old_parent
    if moved:
        siblings.remove(node)
        target.append(node)
    changed = moved or node.get("name") != old_name
    return tree, changed, node, ""


def remove(tree, keys) -> tuple[list, int]:
    tree = copy.deepcopy(tree or [])
    removed = 0
    for key in keys:
        hit = T.locate(tree, lambda node: T.is_icon(node, key))
        if hit is None:
            continue
        hit[2].remove(hit[0])
        removed += 1
    return tree, removed


# ---------------- 批量动作 ----------------

def batch(tree, params: dict, limits: dict) -> dict:
    op = text(params.get("op"), 20) if isinstance(params, dict) else ""
    handler = _OPS.get(op)
    if handler is None:
        return _fail("不认识的收藏操作")
    tree = copy.deepcopy(tree or [])
    changed, error, extra = handler(tree, params, limits)
    if error:
        return _fail(error)
    return {"bookmarks": tree, "groups": T.tops(tree),
            "changed": changed, "error": "", **extra}


def _op_move(tree, params, limits):
    keys = _keys(params, limits)
    if not keys:
        return 0, "要移动哪些收藏？缺 urls", {}
    target, _fid, error = _target_list(tree, params, True)
    if error:
        return 0, error, {}
    if target is None:
        return 0, "要移到哪个文件夹？缺 folder", {}
    moved = 0
    for key in keys:
        hit = T.locate(tree, lambda node: T.is_icon(node, key))
        if hit is None or hit[2] is target:
            continue
        hit[2].remove(hit[0])
        target.append(hit[0])
        moved += 1
    return moved, "", {}


def _op_remove(tree, params, limits):
    keys = _keys(params, limits)
    if not keys:
        return 0, "要删除哪些收藏？缺 urls", {}
    _tree, removed = remove(tree, keys)
    tree[:] = _tree
    return removed, "", {}


def _op_folder_add(tree, params, limits):
    name = _folder_name(params)
    if not name:
        return 0, "文件夹名不能为空", {}
    hit = T.root_folder(tree, name)
    if hit is not None:
        return 0, "", {"folder": hit["id"]}
    node = T.new_folder(name)
    tree.append(node)
    return 1, "", {"folder": node["id"]}


def _op_folder_rename(tree, params, limits):
    hit = _folder_hit(tree, params)
    to = text(params.get("to"), T.FOLDER_MAX)
    if hit is None or not to:
        return 0, "改文件夹需要原名与新名", {}
    node, _parent, siblings = hit
    if node["name"] == to:
        return 0, "", {}
    twin = _sibling_folder(siblings, to, node)
    if twin is not None:
        twin["children"].extend(node["children"])
        siblings.remove(node)
        return 1, "", {}
    node["name"] = to
    return 1, "", {}


def _op_folder_remove(tree, params, limits):
    """删文件夹连同整棵子树（子文件夹与其中的收藏一起没）。

    旧口径是把 children splice 回父层（「只拆壳、留内容」），用户 2026-11-17
    明确判为 bug：母文件夹里的子文件夹会「独立出来」留在上一层，看起来像没删干净。
    现在直接摘掉节点本身，子树随引用断开一起消失，无需逐层递归。
    """
    hit = _folder_hit(tree, params)
    if hit is None:
        return 0, "文件夹不存在", {}
    node, _parent, siblings = hit
    siblings.remove(node)
    return 1, "", {}


def _op_folder_move(tree, params, limits):
    """把一个文件夹（连同子树）移到另一个文件夹内或根层。

    `folder` 是源（id / 名字 / 路径），`to` 是目标；`to` 缺省或空串 = 根层。
    """
    src = T.find_folder(tree, params.get("folder"))
    hit = T.locate(tree, lambda one: one is src) if src is not None else None
    if hit is None:
        return 0, "要移动的文件夹不存在", {}
    node, _parent, siblings = hit

    ref = params.get("to")
    ref = "" if ref is None else text(ref, 200)
    target, dest_depth, error = _move_dest(tree, src, ref)
    if error:
        return 0, error, {}
    blocked = _move_blocked(node, src, target, dest_depth)
    if blocked == _SAME_LAYER:
        return 0, "", {}                      # 已在目标层，不算改动
    if blocked:
        return 0, blocked, {}

    siblings.remove(node)
    target.append(node)
    return 1, "", {}


def _move_dest(tree, src, ref):
    """目标列表 / 目标深度 / 错误。根层用空 ref，深度按 0 算。"""
    if not ref:
        return tree, 0, ""
    dest = T.find_folder(tree, ref)
    if dest is None:
        return None, 0, "目标文件夹不存在"
    if T.contains_folder(src, dest):
        return None, 0, "不能把文件夹移进自己或它的子文件夹"
    return dest.get("children"), T.folder_depth(tree, dest), ""


def _move_blocked(node, src, target, dest_depth):
    """返回拒绝原因（空串 = 可移动）：同层无改动、同名、超深。"""
    if any(one is node for one in target):
        return _SAME_LAYER
    if any(one.get("type") == T.FOLDER and one.get("name") == node.get("name")
           for one in target):
        return "目标位置已有同名文件夹"
    if dest_depth + T.subtree_height(src) > T.DEPTH_MAX:
        return "移动后文件夹层级太深"
    return ""


_SAME_LAYER = "__same_layer__"


def _op_folder_order(tree, params, limits):
    refs = [text(raw, 200) for raw in T.rows(params.get("names"))]
    if not refs:
        return 0, "文件夹顺序不能为空", {}
    slots = [i for i, node in enumerate(tree) if node.get("type") == T.FOLDER]
    ordered = _ordered_folders(tree, refs)
    before = [tree[i]["id"] for i in slots]
    for slot, node in zip(slots, ordered):
        tree[slot] = node
    changed = 1 if [tree[i]["id"] for i in slots] != before else 0
    return changed, "", {}


def _op_reorder(tree, params, limits):
    keys = _keys(params, limits)
    if not keys:
        return 0, "要重排哪些收藏？缺 urls", {}
    return (1 if _reorder_nodes(tree, keys) else 0), "", {}


_OPS = {
    "move": _op_move,
    "remove": _op_remove,
    "folder_add": _op_folder_add,
    "group_add": _op_folder_add,
    "folder_rename": _op_folder_rename,
    "group_rename": _op_folder_rename,
    "folder_remove": _op_folder_remove,
    "group_remove": _op_folder_remove,
    "folder_move": _op_folder_move,
    "group_move": _op_folder_move,
    "folder_order": _op_folder_order,
    "group_order": _op_folder_order,
    "reorder": _op_reorder,
}


# ---------------- 小工具 ----------------

def _target_list(tree, params: dict, create: bool):
    """返回 (条目列表, 文件夹 id, 错误)；没带 folder / group 时列表为 None。"""
    if "folder" in params:
        fid = text(params.get("folder"), 64)
        if not fid:
            return tree, "", ""
        node = T.find_folder(tree, fid)
        if node is None:
            return None, "", "文件夹不存在"
        return node.get("children"), node["id"], ""
    if "group" in params:
        name = text(params.get("group"), T.FOLDER_MAX)
        if not name:
            return tree, "", ""
        node = T.find_folder(tree, name)
        if node is None:
            if not create:
                return None, "", "文件夹不存在"
            node = T.new_folder(name)
            tree.append(node)
        return node.get("children"), node["id"], ""
    return None, "", None


def _folder_name(params: dict) -> str:
    value = params.get("name")
    return text(value if value is not None else params.get("group"), T.FOLDER_MAX)


def _folder_hit(tree, params: dict):
    ref = params.get("folder")
    ref = ref if ref is not None else params.get("group")
    node = T.find_folder(tree, text(ref, 200))
    if node is None:
        return None
    return T.locate(tree, lambda one: one is node)


def _sibling_folder(siblings, name: str, skip):
    return next((node for node in siblings
                 if node is not skip and node.get("type") == T.FOLDER
                 and node.get("name") == name), None)


def _ordered_folders(tree, refs):
    ordered, seen = [], set()
    for ref in refs:
        node = T.find_folder(tree, ref)
        if node is not None and node["id"] not in seen:
            seen.add(node["id"])
            ordered.append(node)
    for node in tree:
        if node.get("type") == T.FOLDER and node["id"] not in seen:
            seen.add(node["id"])
            ordered.append(node)
    return ordered


def _reorder_nodes(nodes, keys) -> bool:
    rank = {key: i for i, key in enumerate(keys)}
    changed = _reorder_level(nodes, rank)
    for node in nodes:
        if node.get("type") == T.FOLDER:
            changed = _reorder_nodes(node.get("children") or [], keys) or changed
    return changed


def _reorder_level(nodes, rank: dict) -> bool:
    slots = [i for i, node in enumerate(nodes) if node.get("type") == T.ICON]
    icons = [nodes[i] for i in slots]
    picked = sorted([n for n in icons if url_key(n["url"]) in rank],
                    key=lambda n: rank[url_key(n["url"])])
    rest = [n for n in icons if url_key(n["url"]) not in rank]
    ordered = picked + rest
    changed = [n["id"] for n in ordered] != [n["id"] for n in icons]
    for slot, node in zip(slots, ordered):
        nodes[slot] = node
    return changed


def _keys(params: dict, limits: dict) -> list[str]:
    raw = T.rows(params.get("urls"))
    out: list[str] = []
    for one in raw[: max(1, int(limits.get("max_items", 1000)))]:
        key = url_key(text(one, T.URL_MAX))
        if key and key not in out:
            out.append(key)
    return out


def _fail(message: str) -> dict:
    return {"bookmarks": [], "groups": [], "changed": 0, "error": message}
