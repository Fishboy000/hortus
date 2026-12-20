"""外部 agent 的可见树：把「引用」当子节点，并给可见位置链。全部纯函数，无 IO。

右键「添加到其他列表（引用）」（节点上的 `referenced_node_ids`）与真实子节点的
区别只在存储位置：语义上，被引用的节点就是引用方这一层的一个子节点——认路、
读正文、写入、删除都按子节点对待。本模块把「真实子节点 + 引用」合成一棵可见树：

- `closure_ids`：范围展开用的闭包（真实子节点 + 引用，可多层，防环）；
- `display_paths`：每个可读节点在外部入口眼里的位置链——只经引用可见的节点挂在
  引用方名下的映射位置，不暴露范围外的真实祖先；
- `build_view` / `resolve_path`：给外部 agent 认路的按层视图与路径定位（引用节点
  与真实子节点并列，引用来的条目带 `via="ref"`，各层计数与 `total` 一并算上）。
"""

from __future__ import annotations

from collections import deque

from app.core.models import TYPE_FOLDER, Node
from app.core.tree import (build_children_map, build_index, build_path,
                           iter_descendant_ids, path_text, sort_key)

VIEW_MAX_DEPTH = 4
VIEW_MAX_ITEMS = 500


def chain_text(chain: list[dict]) -> str:
    """位置链（`build_path` 形状）→ 「A / B / C」。"""
    return " / ".join(part["name"] for part in chain)


def child_pairs(node: Node, groups: dict, index: dict) -> list[tuple[Node, str | None]]:
    """节点的可见子项：真实子节点在前，引用目标在后（via="ref"）。

    悬空引用（目标已删）、自引用、已经作为真实子节点出现的引用都跳过；
    引用之间按 `sort_key` 排，和左树的「引用」组同序。
    """
    kids: list[tuple[Node, str | None]] = [(k, None) for k in groups.get(node.id, ())]
    if not node.referenced_node_ids:
        return kids
    taken = {k.id for k, _ in kids} | {node.id}
    refs: list[Node] = []
    for ref_id in node.referenced_node_ids:
        target = index.get(ref_id)
        if target is not None and target.id not in taken:
            taken.add(target.id)
            refs.append(target)
    refs.sort(key=sort_key)
    return kids + [(t, "ref") for t in refs]


def closure_ids(groups: dict, index: dict, root_id: int) -> list[int]:
    """根 + 真实后代 + 引用闭包：引用目标自己的子树与它的引用继续展开。带 seen 防环。"""
    out: list[int] = []
    seen: set[int] = set()
    stack = [root_id]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        if cur != root_id and cur not in index:
            continue                     # 悬空引用不进范围
        seen.add(cur)
        out.append(cur)
        stack.extend(k.id for k in groups.get(cur, ()))
        node = index.get(cur)
        if node is not None:
            stack.extend(r for r in node.referenced_node_ids or ()
                         if r != cur and r in index)
    return out


def display_paths(nodes: list[Node], read_roots: list[int],
                  read_ids: set[int]) -> dict[int, list[dict]]:
    """可读节点在外部入口眼里的位置链（元素同 `build_path`：id / name / type）。

    真实子树里的节点用真实路径（旧口径不变）；只经引用可见的节点挂在引用方
    名下的映射位置，不暴露范围外的真实祖先。每个可读节点都有一条链。
    """
    index = build_index(nodes)
    groups = build_children_map(nodes)
    chains: dict[int, list[dict]] = {}
    for root_id in read_roots:
        for nid in iter_descendant_ids(groups, root_id):
            if nid in read_ids and nid in index:
                chains[nid] = build_path(index, nid)
    queue = deque(sorted(chains, key=lambda nid: (len(chains[nid]), nid)))
    while queue:
        cur = queue.popleft()
        node = index.get(cur)
        if node is None:
            continue
        for child, _via in child_pairs(node, groups, index):
            if child.id in chains or child.id not in read_ids:
                continue
            chains[child.id] = chains[cur] + [
                {"id": child.id, "name": child.name, "type": child.type}]
            queue.append(child.id)
    return chains


# ---------------- 结构视图（外部 agent 读树用） ----------------
def resolve_path(nodes: list[Node], text: str) -> dict:
    """按「A / B / C」定位节点，每一层把引用节点也当子项匹配。

    空路径就是根目录（ok=True、node=None）。断链或重名都算没定到：
    candidates 给出那一层的同名节点，让调用方带上 id 再来，而不是猜一个。
    """
    groups = build_children_map(nodes)
    index = build_index(nodes)
    current: Node | None = None
    for seg in _segments(text):
        hits = _match(_level_items(groups, index, current), seg)
        if len(hits) != 1:
            return {"ok": False, "node": None, "candidates": hits}
        current = hits[0]
    return {"ok": True, "node": current, "candidates": []}


def _segments(text: str) -> list[str]:
    """「草稿箱 / 项目」→ ["草稿箱", "项目"]；全角斜杠与反斜杠一样认。"""
    raw = str(text or "").replace("／", "/").replace("\\", "/")
    return [seg.strip() for seg in raw.split("/") if seg.strip()]


def _level_items(groups: dict, index: dict, current: Node | None) -> list[Node]:
    if current is None:
        return list(groups.get(None, ()))
    return [n for n, _ in child_pairs(current, groups, index)]


def _match(kids: list[Node], seg: str) -> list[Node]:
    """同一层里按名字找（不区分大小写）；整段是数字时 id 也算命中。

    名字首尾空白（真实库里真有带尾随换行的名字）按去掉后比：路径文本每段
    会被 `_segments` 去空白，拿原样名字比会对不上自己显示的路径。
    名字优先，纯数字这一段两义：可能是 id，也可能真有个目录就叫「11」
    （实测库里就有）。两边都收，撞上多个就让调用方拿候选自己选。
    """
    key = seg.casefold()
    hits = [n for n in kids if (n.name or "").strip().casefold() == key]
    if seg.isdigit():
        seen = {n.id for n in hits}
        hits += [n for n in kids if n.id == int(seg) and n.id not in seen]
    return hits


def build_view(nodes: list[Node], parent_id: int | None = None,
               depth: int = 2, folders_only: bool = True,
               chains: dict[int, list[dict]] | None = None) -> dict:
    """结构视图：`parent_id` 往下 `depth` 层，带 id / 名称 / 路径 / 子节点数。

    引用节点与真实子节点并列出现（引用来的条目带 `via="ref"`），该节点的
    children_count / notes_count / children / total 都把引用算进去。
    `chains` 给了（`display_paths` 的产物）就按可见位置写 path，否则按所在层拼。
    """
    state = {"groups": build_children_map(nodes), "index": build_index(nodes),
             "chains": chains, "folders_only": bool(folders_only),
             "left": VIEW_MAX_ITEMS, "cut": False}
    depth = max(1, min(int(depth or 2), VIEW_MAX_DEPTH))
    trail = frozenset({parent_id}) if parent_id is not None else frozenset()
    ctx = {"trail": trail, "base": None}
    items = _view_level(state, parent_id, depth, ctx)
    return {"parent": _parent_entry(state, parent_id),
            "items": items,
            "total": _descendants(state, parent_id),
            "shown": _count(items),
            "depth": depth,
            "folders_only": state["folders_only"],
            "cut": state["cut"]}


def _pairs_of(state: dict, parent_id: int | None) -> list[tuple[Node, str | None]]:
    if parent_id is None:
        return [(n, None) for n in state["groups"].get(None, ())]
    node = state["index"].get(parent_id)
    if node is None:
        return [(n, None) for n in state["groups"].get(parent_id, ())]
    return child_pairs(node, state["groups"], state["index"])


def _path_base(state: dict, node_id: int | None) -> str:
    if node_id is None:
        return ""
    chains = state["chains"]
    if chains and node_id in chains:
        return chain_text(chains[node_id])
    return path_text(state["index"], node_id)


def _entry_path(state: dict, node: Node, base: str) -> str:
    """条目显示路径：在可见位置链上且接在所在层下面就用链，否则按所在层拼。

    一个节点被两个可见引用方挂着时，链只属于它第一次出现的那个引用方；
    从另一个引用方下面看过来时按「当前引用方 / 名字」拼，保持和所在层一致。
    """
    chains = state["chains"]
    if chains and node.id in chains:
        text = chain_text(chains[node.id])
        if not base or text.startswith(base + " / "):
            return text
    return f"{base} / {node.name}" if base else node.name


def path_reaches(nodes: list[Node], chains: dict[int, list[dict]],
                 node_id: int, text: str) -> bool:
    """text 是否是这个可读节点在可见树里的合法来路（不暴露范围外的真实路径）。

    合法来路 = 它自己那条可见位置链，或沿任一可见引用方挂过来的一串链
    （引用方的来路再递归，接到它自己）。真实位置在范围外、拼真实祖先
    凑出来的路径不在这些来路里。

    按路径段从叶子往上对（`_route_ok`），不在前置枚举所有来路：菱形引用
    图里来路可以指数级多，但给定路径的分叉很有限。
    """
    index = build_index(nodes)
    segs = _segments(text)
    if not segs or node_id not in chains or node_id not in index:
        return False
    state = {"index": index, "chains": chains,
             "holders": _ref_holders(nodes, chains)}
    return _route_ok(state, node_id, segs, frozenset())


def _ref_holders(nodes: list[Node], chains: dict) -> dict[int, list[int]]:
    """可读节点里，谁引用了谁（只收引用方在可读范围内的边）。"""
    holders: dict[int, list[int]] = {}
    for n in nodes:
        if n.id not in chains:
            continue
        for rid in n.referenced_node_ids or ():
            if rid != n.id:
                holders.setdefault(rid, []).append(n.id)
    return holders


def _route_ok(state: dict, node_id: int, segs: list[str], trail: frozenset) -> bool:
    """segs 是否是这个节点的某条合法可见来路（自己那条链，或父/引用方来路 + 自己）。"""
    node = state["index"].get(node_id)
    if node is None or node_id not in state["chains"]:
        return False
    chain = state["chains"][node_id]
    if len(chain) == len(segs) and _segs_match(segs, chain):
        return True
    if not _seg_ok(segs[-1], {"id": node.id, "name": node.name}):
        return False
    return any(_route_ok(state, pid, segs[:-1], trail | {node_id})
               for pid in _parents_of(node, state) if pid not in trail)


def _parents_of(node: Node, state: dict) -> list[int]:
    """可见父级：真实父在可读范围里就算，加上引用它的可读节点。"""
    real = [node.parent_id] if node.parent_id in state["chains"] else []
    refs = [h for h in state["holders"].get(node.id, ()) if h != node.id]
    return real + refs


def _seg_ok(seg: str, part: dict) -> bool:
    if seg.casefold() == (part.get("name") or "").strip().casefold():
        return True
    return seg.isdigit() and int(seg) == part.get("id")


def _segs_match(segs: list[str], chain: list[dict]) -> bool:
    if len(segs) != len(chain):
        return False
    return all(_seg_ok(seg, part) for seg, part in zip(segs, chain))


def _parent_entry(state: dict, parent_id: int | None) -> dict | None:
    node = state["index"].get(parent_id) if parent_id is not None else None
    if node is None:
        return None                              # 根目录没有节点对象，返回 null
    return {"id": node.id, "name": node.name, "type": node.type,
            "path": _path_base(state, node.id)}


def _view_level(state: dict, parent_id: int | None, depth: int, ctx: dict) -> list[dict]:
    """ctx = {"trail": 祖先 id 集（防引用成环）, "base": 上一层的显示路径}。"""
    out: list[dict] = []
    trail: frozenset = ctx["trail"]
    base = ctx["base"] if ctx["base"] is not None else _path_base(state, parent_id)
    for node, via in _pairs_of(state, parent_id):
        if node.id in trail:                     # 引用成环：这一支不再展开
            continue
        if state["left"] <= 0:
            state["cut"] = True
            break
        if state["folders_only"] and node.type != TYPE_FOLDER:
            continue
        state["left"] -= 1
        out.append(_view_entry(state, node, (via, depth, base, trail | {node.id})))
    return out


def _view_entry(state: dict, node: Node, where: tuple) -> dict:
    """where = (via, depth, base, trail)：这一条在可见树里的来路。"""
    via, depth, base, trail = where
    kids = [(k, v) for k, v in
            child_pairs(node, state["groups"], state["index"]) if k.id not in trail]
    path = _entry_path(state, node, base)
    entry = {"id": node.id, "name": node.name, "type": node.type,
             "path": path,
             "children_count": len(kids),
             "notes_count": sum(1 for k, _ in kids if k.type != TYPE_FOLDER)}
    if via:
        entry["via"] = via
    if depth > 1 and kids:
        child_ctx = {"trail": trail, "base": path}
        entry["children"] = _view_level(state, node.id, depth - 1, child_ctx)
    elif kids:
        entry["has_more"] = True                 # 层数用完了，下面还有东西
        state["cut"] = True
    return entry


def _descendants(state: dict, parent_id: int | None) -> int:
    seen: set[int] = {parent_id} if parent_id is not None else set()
    stack = [n for n, _ in _pairs_of(state, parent_id)]
    total = 0
    while stack:
        node = stack.pop()
        if node.id in seen:
            continue
        seen.add(node.id)
        total += 1
        stack.extend(k for k, _ in child_pairs(node, state["groups"], state["index"]))
    return total


def _count(items: list[dict]) -> int:
    return sum(1 + _count(item.get("children") or []) for item in items)