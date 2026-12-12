"""漫游的纯逻辑：候选收集、随机挑选、配置条目校验。无 IO、可 100% 单测。

与 `tree.py` / `trashplan.py` 同层：`Node` 和 `Entry` 都是纯数据，规则可以脱离磁盘跑。
编排（读配置、写配置、发事件）在 `app/services/wander_service.py`。

**为什么 `Entry` 要带 `created_at`**：`NodeRepo.next_id()` 是 `max(id)+1`，删掉一篇笔记后
新建的会拿到同一个 id；从回收站恢复撞号时 `core/trashplan.assign_ids` 会整批重编号。
所以 id 不是身份——配置里那个数字可能已经指向另一篇笔记，界面上还看不出来。带上
`created_at` 当指纹：改名不动它，id 换主人时必变。
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from app.core.models import Node
from app.core.tree import build_children_map, build_index, iter_descendant_ids, sort_key
from app.errors import AppError

NO_CANDIDATE = "NO_CANDIDATE"

# 起点失效的两种原因：笔记没了 / 这个 id 已经换了一篇笔记
DROP_MISSING = "missing"
DROP_REUSED = "reused"


@dataclass(frozen=True)
class Entry:
    """范围里的一个起点 / 历史里的一条记录。`created_at` 为空 = 还没取到指纹。"""

    id: int
    name: str = ""
    created_at: str = ""

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "created_at": self.created_at}


def verify_entries(entries: list[Entry], index: dict[int, Node]):
    """逐条校验起点/历史是否还指向原来那篇笔记。返回 (留下, 丢掉)。

    判定口径（宁可留着也不误杀）：
    - 节点不存在 → 丢（`missing`）。
    - 两边都有 `created_at` 且不同 → 丢（`reused`）：这个 id 已经换主人了。
    - 两边都有但相同 → 留，并把显示名同步成当前名字（**改名不该让起点消失**）。
    - 任一方没有 `created_at` → 只要求 id 还在，留并补写能取到的指纹。
    """
    kept: list[Entry] = []
    dropped: list[dict] = []
    for entry in entries:
        node = index.get(entry.id)
        reason = _dead_reason(entry, node)
        if reason:
            dropped.append(drop_row(entry, reason))
        else:
            kept.append(Entry(entry.id, node.name, node.created_at or entry.created_at))
    return kept, dropped


def _dead_reason(entry: Entry, node: Node | None) -> str:
    """这条记录为什么不能用了；能用返回空串。"""
    if node is None:
        return DROP_MISSING
    if entry.created_at and node.created_at and entry.created_at != node.created_at:
        return DROP_REUSED
    return ""


def collect_candidates(nodes: list[Node], texts: dict[int, str],
                       selected_ids: list[int]) -> dict:
    """收集范围内的候选节点。范围为空 = 全库（与旧软件一致：没设范围就整库漫游）。"""
    index = build_index(nodes)
    groups = build_children_map(nodes)
    scoped, mode = _scope_of(index, groups, selected_ids)
    items, encrypted, empty = _walk(scoped, index, texts)
    items.sort(key=sort_key)          # 固定顺序：随机发生在下游，这里必须可复现
    return {
        "items": items,
        "mode": mode,
        "total": len(index),
        "in_scope": len(scoped),
        "skipped_encrypted": encrypted,
        "skipped_empty": empty,
    }


def _scope_of(index: dict[int, Node], groups, selected_ids: list[int]):
    """算出「范围内的 id 集合」与模式。

    全库模式刻意用 `set(index)` 而不是"从根节点往下走"——那会漏掉 `parent_id`
    指向已删节点的孤儿节点，而这些节点在前端树里是能看到的，漫游却永远轮不到。
    """
    if not selected_ids:
        return set(index), "all"
    scoped: set[int] = set()
    for rid in selected_ids:
        if rid in index:
            # 自带 seen 去重与迭代遍历：父子同选时并集自然消掉重复，环数据也不会爆栈
            scoped.update(iter_descendant_ids(groups, rid))
    return scoped, "custom"


def _state_of(node, text) -> str:
    """候选筛的三态：missing（节点没了）/ encrypted / empty / ok。"""
    if node is None:
        return "missing"
    if node.is_encrypted:
        return "encrypted"
    return "ok" if (text or "").strip() else "empty"


def _walk(scoped: set[int], index: dict[int, Node], texts: dict[int, str]):
    """逐个过筛：加密的、正文空的都不进候选。返回 (候选, 跳过加密数, 跳过空正文数)。"""
    items: list[Node] = []
    skipped = {"encrypted": 0, "empty": 0}
    for nid in scoped:
        node = index.get(nid)
        state = _state_of(node, texts.get(nid))
        if state == "missing":
            continue
        if state == "ok":
            items.append(node)
        else:
            skipped[state] += 1
    return items, skipped["encrypted"], skipped["empty"]


def pick_candidate(candidates: list[Node], history: list[int], rng=None):
    """随机挑一个，尽量避开最近漫游过的；返回 (节点, 本次实际排除了几条)。

    排除量的口径：只统计"确实在当前候选池里"的历史项，且最多排到只剩 1 条。
    这样候选池只有 3 篇时不会因为历史有 10 条就把候选全排掉。
    """
    if not candidates:
        raise AppError(NO_CANDIDATE, "没有可漫游的笔记")
    rng = rng or random
    pool_ids = {n.id for n in candidates}
    recent = [nid for nid in history if nid in pool_ids]
    exclude_n = min(len(recent), max(0, len(candidates) - 1))
    if exclude_n <= 0:
        return rng.choice(candidates), 0
    excluded = set(recent[:exclude_n])
    rest = [n for n in candidates if n.id not in excluded]
    return rng.choice(rest), exclude_n


def entry_of(node: Node) -> Entry:
    return Entry(node.id, node.name, node.created_at or "")


def drop_row(entry: Entry, reason: str) -> dict:
    return {"id": entry.id, "name": entry.name or f"#{entry.id}", "reason": reason}


def row(entry: Entry, index: dict[int, Node]) -> dict:
    """范围/历史的一行。自愈之后正常不会再有 missing，留着是给竞态兜底。"""
    node = index.get(entry.id)
    if node is None:
        return {"id": entry.id, "name": entry.name or f"#{entry.id}",
                "type": "", "missing": True}
    return {"id": entry.id, "name": node.name, "type": node.type, "missing": False}


def empty_message(result: dict) -> str:
    if result["mode"] == "custom" and result["in_scope"] == 0:
        return "漫游范围里的节点已不存在，请在 设置 → 漫游 里重新选择"
    if result["mode"] == "custom":
        return "漫游范围里没有可漫游的笔记（需有正文且未加密）"
    return "没有可漫游的笔记（需有正文且未加密）"
