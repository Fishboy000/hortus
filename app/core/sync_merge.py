"""手机 ↔ 电脑互联同步的纯合并逻辑：无 IO、无网络、可单测。

输入三份快照（本机 / 对端 / 上次同步基点），输出合并后的快照与统计：
  - 单边改动直接采纳；两边都改同一节点时按 updated_at 新者胜；时间戳相同按
    device_id 字典序兜底（两端互换入参得到同一结果，避免并发同步分叉）。
  - 一边删除、另一边没动 → 跟着删除；另一边改过 → 保留改动（宁可复活不丢字）。
  - 两边在基点之外各自新建了同一个 id，或删除后复用旧 id 新建了不同节点 →
    按 device_id 固定保留一侧的 id，另一侧节点换新 id，同时改写
    parent_id / referenced_node_ids，避免静默覆盖。
  - 合并后若出现悬空 parent_id 或环，把该节点挂回根层（不丢节点）。
只同步节点树与正文（含加密标记），不同步密码 / 回收站 / 设置 / 附件。
"""

from __future__ import annotations

from copy import deepcopy


def _index_nodes(nodes) -> dict[int, dict]:
    out = {}
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        try:
            out[int(node.get("id"))] = node
        except (TypeError, ValueError):
            continue
    return out


def _index_contents(contents) -> dict[int, dict]:
    out = {}
    for key, rec in (contents or {}).items():
        if not isinstance(rec, dict):
            continue
        try:
            out[int(key)] = rec
        except (TypeError, ValueError):
            continue
    return out


def _payload(rec):
    """正文比较只看内容与加密标记，忽略 'u' 时间戳。"""
    if rec is None:
        return None
    return (str(rec.get("c") or ""), 1 if rec.get("e") else 0)


def _stamp(node, rec) -> str:
    if rec and rec.get("u"):
        return str(rec.get("u"))
    return str((node or {}).get("updated_at") or (node or {}).get("created_at") or "")


def _created(node) -> str:
    return str((node or {}).get("created_at") or "")


def _prefer_local(local: dict, remote: dict) -> bool:
    """并发新建撞 id 时保留哪一侧的原 id；没有 device_id 时保持原行为保留本机。"""
    lid, rid = str(local.get("device_id") or ""), str(remote.get("device_id") or "")
    if lid and rid and lid != rid:
        return lid < rid
    return True


def _pair_differs(a, b, ca, cb) -> bool:
    return a != b or _payload(ca) != _payload(cb)


def _is_reborn(node, base_node) -> bool:
    """旧 id 在删除后被复用来新建了另一个节点（created_at 与基点不同）。"""
    if node is None or base_node is None:
        return False
    old, new = _created(base_node), _created(node)
    return bool(old) and bool(new) and old != new


def _untouched(node, created: str) -> bool:
    return str(node.get("updated_at") or "") == created


def _created_clash(a: str, b: str) -> bool:
    return bool(a and b and a != b)


def _first_sync_collision(a, b, ca, cb) -> bool:
    """没有基点时是否像「两台设备各新建了同 id 节点」。"""
    ca_time, cb_time = _created(a), _created(b)
    if _created_clash(ca_time, cb_time):
        return True
    if not ca_time or ca_time != cb_time:
        return False
    if not _untouched(a, ca_time) or not _untouched(b, cb_time):
        return False
    return a.get("name") == b.get("name") and _payload(ca) != _payload(cb)


def _empty_base_kind(a, b, ca, cb) -> str:
    if not _pair_differs(a, b, ca, cb):
        return ""
    return "both" if _first_sync_collision(a, b, ca, cb) else ""


def _rebirth_kind(a, b, ca, cb, old) -> str:
    l_new, r_new = _is_reborn(a, old), _is_reborn(b, old)
    if l_new and r_new:
        return "both" if (_pair_differs(a, b, ca, cb) or _created(a) != _created(b)) else ""
    if l_new:
        return "l"
    if r_new:
        return "r"
    return ""


def _collision_kind(nid, nodes, contents) -> str:
    """判断 id 撞车类型：'' 无冲突 / 'both' 两边都是新节点 / 'l' 本机复用旧 id / 'r' 对端复用旧 id。"""
    ln, rn, bn = nodes
    lc, rc = contents
    a, b = ln[nid], rn[nid]
    ca, cb = lc.get(nid), rc.get(nid)
    if not bn:
        return _empty_base_kind(a, b, ca, cb)
    old = bn.get(nid)
    if old is None:
        return "both" if _pair_differs(a, b, ca, cb) else ""
    return _rebirth_kind(a, b, ca, cb, old)


def _plan_remaps(local, remote, nodes, contents):
    """返回 (本机 remap, 对端 remap, 时间戳并列时是否偏向本机)。"""
    ln, rn, bn = nodes
    remap_l: dict[int, int] = {}
    remap_r: dict[int, int] = {}
    next_id = max(set(ln) | set(rn) | set(bn), default=0)
    keep_local = _prefer_local(local, remote)
    for nid in sorted(set(ln) & set(rn)):
        kind = _collision_kind(nid, nodes, contents)
        if not kind:
            continue
        next_id += 1
        if kind == "l" or (kind == "both" and not keep_local):
            remap_l[nid] = next_id
        else:
            remap_r[nid] = next_id
    return remap_l, remap_r, keep_local


def _patch_links(node: dict, remap: dict) -> None:
    pid = node.get("parent_id")
    if pid in remap:
        node["parent_id"] = remap[pid]
    refs = node.get("referenced_node_ids")
    if isinstance(refs, list):
        node["referenced_node_ids"] = [remap.get(r, r) for r in refs]


def _apply_remap(rn, rc, remap):
    if not remap:
        return rn, rc
    rn2: dict[int, dict] = {}
    rc2 = dict(rc)
    for nid, node in rn.items():
        target = remap.get(nid)
        if target is None:
            rn2[nid] = deepcopy(node)
            continue
        patch = deepcopy(node)
        patch["id"] = target
        _patch_links(patch, remap)
        rn2[target] = patch
        if nid in rc2:
            rc2[target] = rc2.pop(nid)
    for node in rn2.values():
        _patch_links(node, remap)
    return rn2, rc2


def _pick_node(pair, stamps, prefer_local_tie):
    """两节点都在时选一个；返回 (node, conflict?)。"""
    nl, nr, nb = pair
    sl, sr = stamps
    if nl == nr:
        return nl, False
    if nb is not None:
        lchg, rchg = nl != nb, nr != nb
        if lchg != rchg:
            return (nl if lchg else nr), False
    if sr > sl:
        return nr, True
    if sr == sl and not prefer_local_tie:
        return nr, True
    return nl, True


def _content_side(cl, cr, cb) -> str:
    """单边改动时返回 "l"/"r"；两边都改或缺失时返回空串。"""
    if cb is None:
        return ""
    lchg, rchg = _payload(cl) != _payload(cb), _payload(cr) != _payload(cb)
    if lchg == rchg:
        return ""
    return "l" if lchg else "r"


def _pick_content(pair, stamps, prefer_local_tie):
    """正文单独合：内容未变的一边让位给变过的一边；都变按时间戳新者胜。"""
    cl, cr, cb = pair
    sl, sr = stamps
    if _payload(cl) == _payload(cr):
        return cl, False
    side = _content_side(cl, cr, cb)
    if side:
        return (cl if side == "l" else cr), False
    if cl is None or cr is None:
        return (cl or cr), False
    use_r = sr > sl or (sr == sl and not prefer_local_tie)
    return (cr if use_r else cl), True


def _drop_if_deleted(state) -> bool:
    """一边消失、另一边相对基点没动 → 跟着删除。"""
    nl, nr, nb, cl, cr, cb = state
    kept, rec = (nl, cl) if nl is not None else (nr, cr)
    return nb is not None and kept == nb and _payload(rec) == _payload(cb)


def _choose(nid, nodes, contents, prefer_local_tie):
    ln, rn, bn = nodes
    lc, rc, bc = contents
    nl, nr, nb = ln.get(nid), rn.get(nid), bn.get(nid)
    cl, cr, cb = lc.get(nid), rc.get(nid), bc.get(nid)
    sl, sr = _stamp(nl, cl), _stamp(nr, cr)
    if nl is not None and nr is not None:
        node, c1 = _pick_node((nl, nr, nb), (sl, sr), prefer_local_tie)
        rec, c2 = _pick_content((cl, cr, cb), (sl, sr), prefer_local_tie)
        return node, rec, c1 or c2
    if nl is None and nr is None:
        return None, None, False
    if _drop_if_deleted((nl, nr, nb, cl, cr, cb)):
        return None, None, False
    if nl is not None:
        return nl, cl, nb is not None and nl != nb
    return nr, cr, nb is not None and nr != nb


def _parent_id(node):
    pid = node.get("parent_id")
    if pid is None:
        return None
    try:
        return int(pid)
    except (TypeError, ValueError):
        return -1


def _has_cycle(nid, start, nodes) -> bool:
    seen = {nid}
    cur = start
    while cur is not None and cur in nodes:
        if cur in seen:
            return True
        seen.add(cur)
        cur = _parent_id(nodes[cur])
    return False


def _parent_valid(nid, pid, nodes) -> bool:
    return pid is not None and pid > 0 and pid != nid and pid in nodes and not _has_cycle(nid, pid, nodes)


def _repair_tree(nodes: dict[int, dict]) -> None:
    """合并后修树：悬空 parent / 自指 / 环都挂回根层，节点本身一个不丢。"""
    for nid, node in nodes.items():
        if node.get("parent_id") is None:
            continue
        if not _parent_valid(nid, _parent_id(node), nodes):
            node["parent_id"] = None


def _stats(ln, lc, merged_nodes, merged_contents, remapped) -> dict:
    old_ids, new_ids = set(ln), set(merged_nodes)
    updated = sum(
        1 for nid in new_ids & old_ids
        if merged_nodes[nid] != ln[nid]
        or _payload(merged_contents.get(nid)) != _payload(lc.get(nid))
    )
    return {"added": len(new_ids - old_ids), "updated": updated,
            "deleted": len(old_ids - new_ids), "conflicts": 0, "remapped": remapped}


def merge(local: dict, remote: dict, base: dict | None = None) -> tuple[dict, dict]:
    """合并本地与对端快照，返回 (merged_snapshot, stats)。"""
    base = base or {}
    ln0 = _index_nodes(local.get("nodes"))
    rn0 = _index_nodes(remote.get("nodes"))
    bn = _index_nodes(base.get("nodes"))
    lc0 = _index_contents(local.get("contents"))
    rc0 = _index_contents(remote.get("contents"))
    bc = _index_contents(base.get("contents"))
    remap_l, remap_r, prefer_local_tie = _plan_remaps(
        local, remote, (ln0, rn0, bn), (lc0, rc0))
    ln, lc = _apply_remap(ln0, lc0, remap_l)
    rn, rc = _apply_remap(rn0, rc0, remap_r)
    nodes, contents = (ln, rn, bn), (lc, rc, bc)
    merged_nodes: dict[int, dict] = {}
    merged_recs: dict[int, dict] = {}
    conflicts = 0
    for nid in sorted(set(ln) | set(rn) | set(bn)):
        node, rec, conflict = _choose(nid, nodes, contents, prefer_local_tie)
        if node is None:
            continue
        merged_nodes[nid] = deepcopy(node)
        if rec is not None:
            merged_recs[nid] = deepcopy(rec)
        conflicts += 1 if conflict else 0
    _repair_tree(merged_nodes)
    stats = _stats(ln0, lc0, merged_nodes, merged_recs, len(remap_l) + len(remap_r))
    stats["conflicts"] = conflicts
    snapshot = {
        "nodes": [merged_nodes[k] for k in sorted(merged_nodes)],
        "contents": {str(k): merged_recs[k] for k in sorted(merged_nodes) if k in merged_recs},
    }
    return snapshot, stats