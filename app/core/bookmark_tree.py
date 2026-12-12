"""收藏的树形口径（读侧）：清洗、旧数据迁移、扁平投影、查找。

唯一真相是树：文件夹项带 children，站点项带 url。起始页收藏面板直接管理这棵树；
工具栏收藏小窗仍按「扁平行」工作，读的是 `flatten()` 投影（group = 文件夹路径、
folderId = 直接父文件夹 id）。

三条规则：
1. 界面只在根层新建文件夹；导入的嵌套文件夹保留，但最多 DEPTH_MAX 层，
   更深的条目**压平到第 DEPTH_MAX 层**，不整段丢掉。
2. **旧数据迁移**：老 `bookmarks[].group` 建同名文件夹并塞进去；顶层 `groups`
   名单里的空分组也保留成空文件夹。
3. 同层文件夹不许重名（迁移时合并）；网址是条目的身份，全树按 `url_key` 去重。

写操作（增删改、移动、文件夹增删改排序）在 `app/core/bookmark_ops.py`。
这一层是纯函数：不碰磁盘、不读配置，输入输出都是普通 dict / list。
"""

from __future__ import annotations

import hashlib

from app.core.bookmark_rules import ALLOWED_SCHEMES, stamp, text, url_key

FOLDER = "folder"
ICON = "icon"
NAME_MAX = 80
FOLDER_MAX = 24
URL_MAX = 2000
DEPTH_MAX = 3


# ---------------- 清洗与迁移 ----------------

def normalize(raw_rows, raw_groups=()) -> list[dict]:
    """把任意旧形状收成树：先建声明的空文件夹，再按 group 归位或直接放根层。"""
    tree: list[dict] = []
    lookup: dict[str, dict] = {}
    for raw in rows(raw_groups):
        name = text(raw, FOLDER_MAX)
        if name and name not in lookup:
            lookup[name] = new_folder(name)
            tree.append(lookup[name])
    for raw in rows(raw_rows):
        _absorb(tree, lookup, raw)
    _unique_urls(tree)
    _unique_ids(tree)
    return tree


def _absorb(tree: list, lookup: dict, raw) -> None:
    if _is_folder(raw):
        node = _folder(raw, 0)
        if node is not None:
            twin = root_folder(tree, node["name"])
            if twin is None:
                tree.append(node)
            else:
                twin["children"].extend(node["children"])
        return
    item = _icon(raw)
    if item is None:
        return
    group = text(raw.get("group"), FOLDER_MAX) if isinstance(raw, dict) else ""
    if not group:
        tree.append(item)
        return
    folder = lookup.get(group)
    if folder is None:
        folder = new_folder(group)
        lookup[group] = folder
        tree.append(folder)
    folder["children"].append(item)


def _folder(raw, depth: int) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = _title(raw, FOLDER_MAX) or "未命名文件夹"
    children: list[dict] = []
    for child in rows(raw.get("children")):
        _take_child(children, child, depth)
    return {"id": _id(raw, "f", "folder:" + name), "type": FOLDER,
            "name": name, "children": children}


def _take_child(children: list, child, depth: int) -> None:
    if not _is_folder(child):
        node = _icon(child)
        if node is not None:
            children.append(node)
    elif depth + 1 < DEPTH_MAX:
        node = _folder(child, depth + 1)
        if node is not None:
            _push_folder(children, node)
    else:
        _flatten_icons(children, child)


def _push_folder(children: list, node: dict) -> None:
    """同层同名文件夹合并——工具栏按名字写、旧 group 也是名字，重名会让落点含糊。"""
    twin = next((one for one in children
                 if one.get("type") == FOLDER and one["name"] == node["name"]), None)
    if twin is None:
        children.append(node)
    else:
        twin["children"].extend(node["children"])


def _flatten_icons(out: list, folder_raw) -> None:
    """超过层数上限时把更深的站点压到当前层，宁可位置变浅也不丢收藏。"""
    for child in rows(folder_raw.get("children")):
        if _is_folder(child):
            _flatten_icons(out, child)
            continue
        node = _icon(child)
        if node is not None:
            out.append(node)


def _icon(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = _title(raw, NAME_MAX)
    url = text(raw.get("url"), URL_MAX)
    if not name or not url.startswith(ALLOWED_SCHEMES):
        return None
    return {"id": _id(raw, "b", url), "type": ICON, "name": name,
            "url": url, "at": stamp(raw.get("at"))}


def new_folder(name: str, folder_id: str = "") -> dict:
    return {"id": folder_id or _id({"id": ""}, "f", "folder:" + name),
            "type": FOLDER, "name": name, "children": []}


def _is_folder(raw) -> bool:
    return isinstance(raw, dict) and (
        raw.get("type") == FOLDER or isinstance(raw.get("children"), (list, tuple)))


def _title(raw: dict, limit: int) -> str:
    value = raw.get("name")
    return text(value if value is not None else raw.get("title"), limit)


def _id(raw, prefix: str, seed: str) -> str:
    given = text(raw.get("id"), 64) if isinstance(raw, dict) else ""
    return given or prefix + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:10]


def _unique_urls(tree: list) -> None:
    """全树按地址去重：条目身份是 url_key，留下第一条，否则按地址写只会打到第一条。"""
    seen: set[str] = set()

    def walk(nodes):
        out = []
        for node in nodes:
            if node.get("type") == FOLDER:
                node["children"] = walk(node.get("children") or [])
                out.append(node)
                continue
            key = url_key(node.get("url", ""))
            if key in seen:
                continue
            seen.add(key)
            out.append(node)
        return out

    tree[:] = walk(tree)


def _unique_ids(tree: list) -> None:
    _renumber(tree, set())


def _renumber(nodes: list, seen: set) -> None:
    for node in nodes:
        base = node.get("id") or "x"
        nid, i = base, 1
        while nid in seen:
            i += 1
            nid = f"{base}-{i}"
        node["id"] = nid
        seen.add(nid)
        if node.get("type") == FOLDER:
            _renumber(node.get("children") or [], seen)


# ---------------- 读形状 ----------------

def flatten(tree) -> list[dict]:
    """给工具栏用的扁平投影：每条收藏带 group（文件夹路径）与 folderId。"""
    out: list[dict] = []
    _walk_flat(tree or [], [], "", out)
    return out


def _walk_flat(nodes, path: list[str], folder_id: str, out: list) -> None:
    for node in nodes:
        if node.get("type") == FOLDER:
            _walk_flat(node.get("children") or [], path + [node["name"]],
                       node["id"], out)
            continue
        row = dict(node)
        row["folderId"] = folder_id
        row["group"] = " / ".join(path)
        row["path"] = " / ".join(path + [node["name"]])
        out.append(row)


def tops(tree) -> list[str]:
    return [node["name"] for node in tree or [] if node.get("type") == FOLDER]


def count(tree) -> int:
    return len(flatten(tree))


def count_folders(tree) -> int:
    return _folders_in(tree or [])


def _folders_in(nodes) -> int:
    total = 0
    for node in nodes:
        if node.get("type") == FOLDER:
            total += 1 + _folders_in(node.get("children") or [])
    return total


def ensure_folders(tree, names) -> list[dict]:
    """把名单里缺的根层文件夹补上；已有的不动（空文件夹因此能活下来）。"""
    for raw in rows(names):
        name = text(raw, FOLDER_MAX)
        if name and root_folder(tree, name) is None:
            tree.append(new_folder(name))
    return tree


def fill_stamps(tree, stamps: dict) -> None:
    for node in tree or []:
        if node.get("type") == FOLDER:
            fill_stamps(node.get("children") or [], stamps)
        elif not node.get("at"):
            node["at"] = stamps.get(url_key(node.get("url", "")), 0)


# ---------------- 查找 ----------------

def find_folder(tree, ref):
    """按 id、同层名字或完整路径（`工作 / 前端`）找文件夹。"""
    return _find_folder(tree or [], text(ref, 200))


def _find_folder(nodes, ref: str, trail=()):
    if not ref:
        return None
    for node in nodes:
        if node.get("type") != FOLDER:
            continue
        path = trail + (node["name"],)
        if ref in (node["id"], node["name"]) or " / ".join(path) == ref:
            return node
        hit = _find_folder(node.get("children") or [], ref, path)
        if hit is not None:
            return hit
    return None


def root_folder(tree, name: str):
    return next((node for node in tree or []
                 if node.get("type") == FOLDER and node.get("name") == name), None)


def find_icon(tree, key: str) -> dict | None:
    hit = locate(tree or [], lambda node: is_icon(node, key))
    return hit[0] if hit else None


def is_icon(node, key: str) -> bool:
    return node.get("type") == ICON and url_key(node.get("url", "")) == key


def locate(nodes, pred, parent=None):
    for node in nodes:
        if pred(node):
            return node, parent, nodes
        if node.get("type") == FOLDER:
            hit = locate(node.get("children") or [], pred, node)
            if hit is not None:
                return hit
    return None


def rows(raw) -> list:
    return list(raw) if isinstance(raw, (list, tuple)) else []


# ---------------- 文件夹移动的形状判断 ----------------

def folder_depth(tree, node) -> int:
    """文件夹所在层级：根层 = 1，找不到 = 0。用来算移动后是否超过 DEPTH_MAX。"""
    return _depth_in(tree or [], node, 1)


def _depth_in(nodes, node, depth: int) -> int:
    for one in nodes:
        if one is node:
            return depth
        if one.get("type") == FOLDER:
            hit = _depth_in(one.get("children") or [], node, depth + 1)
            if hit:
                return hit
    return 0


def subtree_height(node) -> int:
    """从该文件夹往下（含自己）的最大文件夹层数；没有子文件夹时为 1。"""
    kids = [one for one in (node.get("children") or [])
            if one.get("type") == FOLDER]
    return 1 + max((subtree_height(one) for one in kids), default=0)


def contains_folder(ancestor, node) -> bool:
    """node 是否为 ancestor 自己或其后代——移动文件夹时据此成环拒绝。"""
    if ancestor is node:
        return True
    return any(contains_folder(one, node)
               for one in (ancestor.get("children") or [])
               if one.get("type") == FOLDER)
