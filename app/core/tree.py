"""树遍历、路径、层级计算——全部纯函数，无 IO。

所有函数接收已构造好的 Node 列表或索引，不触碰文件系统。
"""

from __future__ import annotations

from app.core.models import Node


def sort_key(node: Node) -> tuple:
    """排序口径：**星标优先（置顶）**，再按 order（缺省 0），最后按名称。

    星标优先是照抄旧软件的显示键
    `(not is_starred, order, name.lower())`（旧 drag_drop_handler 里那行），
    v2 重写时漏掉了这一档，导致「收藏」只是收藏、不置顶（2026-10-28 补回）。
    """
    return (not node.is_starred, node.order or 0, node.name or "")


def insert_ordered(siblings: list[Node], node: Node,
                   index: int) -> tuple[list[Node], int]:
    """把 node 插到 siblings 的第 index 位，返回 (新序列, 实际落点)。

    星标置顶是 `sort_key` 的第一档，所以插入点必须夹在 node 自己那个星标组的
    区间内——否则「算出来的位置」和「画面上看到的顺序」不是一回事，拖拽的插入线
    就会撒谎。siblings 里若已含 node 自己（拖拽时它通常就在同一层），先摘掉再算。
    """
    rest = [n for n in siblings if n.id != node.id]
    lo, hi = _star_bounds(rest, node.is_starred)
    pos = min(max(int(index), lo), hi)
    return rest[:pos] + [node] + rest[pos:], pos


def _star_bounds(rest: list[Node], starred: bool) -> tuple[int, int]:
    """该星标状态的节点在 rest 里可以插到哪一段，闭区间 [lo, hi]。

    星标组永远在前（`sort_key` 首档），所以星标节点只能插在 [0, 星标数]，
    普通节点只能插在 [星标数, 总数]；两组之间没有可插入的缝。
    """
    stars = sum(1 for n in rest if n.is_starred)
    return (0, stars) if starred else (stars, len(rest))


def build_index(nodes: list[Node]) -> dict[int, Node]:
    return {n.id: n for n in nodes}


def build_children_map(nodes: list[Node]) -> dict[int | None, list[Node]]:
    """按 parent_id 分组并排序。父节点不存在的孤儿节点归到 None 组，不丢弃。"""
    index = build_index(nodes)
    groups: dict[int | None, list[Node]] = {}
    for n in nodes:
        pid = n.parent_id if (n.parent_id is not None and n.parent_id in index) else None
        groups.setdefault(pid, []).append(n)
    for kids in groups.values():
        kids.sort(key=sort_key)
    return groups


def build_tree(nodes: list[Node]) -> list[dict]:
    """构造前端用的嵌套树（只带渲染必需字段，正文另取）。"""
    groups = build_children_map(nodes)

    def walk(parent_id: int | None, seen: frozenset[int]) -> list[dict]:
        out: list[dict] = []
        for n in groups.get(parent_id, ()):
            if n.id in seen:                     # 防环：脏数据里可能存在自引用
                continue
            kids = walk(n.id, seen | {n.id})
            entry = {
                "id": n.id,
                "name": n.name,
                "type": n.type,
                "tags": list(n.tags),
                "is_starred": n.is_starred,
                "is_encrypted": n.is_encrypted,
                "children": kids,
            }
            # 右键「添加到其他列表（引用）」写进来的清单，左树要按层渲染成「🔗 引用」组。
            # 空清单不占键，避免给整棵树多背一份空数组；正文 [[双链]] 不在这里。
            if n.referenced_node_ids:
                entry["referenced_node_ids"] = list(n.referenced_node_ids)
            out.append(entry)
        return out

    return walk(None, frozenset())


def build_path(index: dict[int, Node], node_id: int) -> list[dict]:
    """从根到该节点的链（面包屑）。防环 + 防缺失父节点。"""
    chain: list[dict] = []
    seen: set[int] = set()
    cur = index.get(node_id)
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        chain.append({"id": cur.id, "name": cur.name, "type": cur.type})
        cur = index.get(cur.parent_id) if cur.parent_id is not None else None
    chain.reverse()
    return chain


def path_text(index: dict[int, Node], node_id: int) -> str:
    """「A / B / C」的路径文本：AI 工具与计划条目共用，口径只在这里定义一次。"""
    return " / ".join(p["name"] for p in build_path(index, node_id))


def focus_text(index: dict[int, Node], node_id) -> str:
    """「A / B / C（id 42）」：告诉模型用户眼下开着哪一页。

    只给位置，不带任何要求——范围可能是全库（深聊固定全库、或用户手动选全库），
    这时模型不知道他人在哪、正看着什么，容易答成泛泛的全库摘要。
    不存在的 id 返回空串，宁可不说，也不给一个假位置。
    """
    try:
        key = int(node_id)
    except (TypeError, ValueError):
        return ""
    if key not in index:
        return ""
    return f"{path_text(index, key)}（id {key}）"


def iter_descendant_ids(groups: dict[int | None, list[Node]], node_id: int) -> list[int]:
    """含自身的所有后代 id（搜索 / 标签筛选的范围展开）。"""
    out: list[int] = []
    stack = [node_id]
    seen: set[int] = set()
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        out.append(cur)
        stack.extend(n.id for n in groups.get(cur, ()))
    return out


def depth_of(index: dict[int, Node], node_id: int) -> int:
    """根为 0。"""
    depth = 0
    seen: set[int] = set()
    cur = index.get(node_id)
    while cur is not None and cur.parent_id is not None and cur.id not in seen:
        seen.add(cur.id)
        cur = index.get(cur.parent_id)
        if cur is None:
            break
        depth += 1
    return depth


def is_ancestor(index: dict[int, Node], maybe_ancestor: int, node_id: int) -> bool:
    """判断 maybe_ancestor 是否为 node_id 的祖先（移动节点时防成环）。"""
    seen: set[int] = set()
    cur = index.get(node_id)
    while cur is not None and cur.parent_id is not None and cur.id not in seen:
        if cur.parent_id == maybe_ancestor:
            return True
        seen.add(cur.id)
        cur = index.get(cur.parent_id)
    return False


def subtree_ids(nodes: list[Node], node_id: int) -> set[int]:
    """便捷封装：给节点列表，返回该子树全部 id。"""
    return set(iter_descendant_ids(build_children_map(nodes), node_id))


def scope_ids(nodes: list[Node], node_id: int | None, recursive: bool) -> set[int] | None:
    """附件 / 搜索的范围：None = 全库；recursive 连全部子孙一起算。

    附件页按层级打开时用的就是这一条：子层 = 该层及其子孙，根层 = 全库。
    """
    if node_id is None:
        return None
    return subtree_ids(nodes, node_id) if recursive else {node_id}
