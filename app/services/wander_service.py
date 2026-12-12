"""随机漫游：在用户圈定的范围里，随机打开一篇「有正文、未加密」的笔记。

对旧软件 `digital_garden/data_manager.py::WanderManager` 的重做。旧实现能跑，但七处
判定是错的或退化的，逐条修在这里（写清为什么，免得下次又被"优化"回去）：

1. **正文判定**：旧版读 `node["content"]`——那是 `DataManager.load` 注入内存节点的字段，
   磁盘上并不存在（实测 701 节点 0 个带它）。v2 正文在 `node_contents.json`，必须走
   `ContentRepo`，否则候选恒为空。
2. **加密字段名**：旧版写 `node.get("encrypted")`，实际字段是 `is_encrypted`，于是加密
   笔记**从未被排除**，漫游会撞进去弹密码框。
3. **回收站**：旧版判 `node.get("status") == "trash"`，但回收站条目在 `garden.json` 顶层、
   不在 `nodes` 里，该判断永不成立。v2 不判——`nodes` 里本就没有回收站条目。
4. **重复候选**：父子同时选中时旧版把同一子树 `traverse` 两遍，这些节点概率翻倍；这里用
   子树 id 集合取并集，重复天然消掉。
5. **递归与环**：旧版两层递归且无 visited，`parent_id` 成环就 RecursionError；这里复用
   `core/tree.iter_descendant_ids`（迭代 + seen）。
6. **历史排除**：旧版在候选数 ≤ 历史长度时整体放弃排除，候选刚好 10 篇时刚看过的立刻
   重来；这里按"池内真实存在的历史项"收窄，始终至少留 1 篇。
7. **范围里存的是 id 快照，而 id 会变**：删掉一篇后新笔记会拿到同一个 id，从回收站恢复
   撞号会被整批重编号。旧实现只在写入那一刻过滤"不存在"的 id，写进去之后就没人管，于是
   出现幽灵（起点被删）、错指（那个 id 已属于另一篇，界面看不出来）、缩水（起点没了、
   它挪走的后代还活着，从此漫游不到）。现在两条防线：删除事件即时摘除
   （`on_nodes_deleted`）+ 每次读取按 `created_at` 指纹校验并自愈（`_load`）。

另：旧版在 `get_random_node` 内部就写历史（跳转失败也照写）。v2 选定即记，不额外兜圈子。

纯逻辑（候选收集、随机挑选、指纹校验）在 `app/core/wander.py`，本类只管 IO 与编排。
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass

from app.core.wander import (
    NO_CANDIDATE,
    Entry,
    collect_candidates,
    empty_message,
    entry_of,
    pick_candidate,
    row,
    verify_entries,
)
from app.core.tree import build_index
from app.data.repository import ContentRepo, NodeRepo
from app.data.wander_store import WanderStore, as_ids
from app.errors import AppError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WanderLimits:
    """两个上限合并成一个参数：构造函数参数已达红线（5 个），不再单开一个。

    - `history`：保留最近几篇（排除"刚看过"用，也决定设置页「最近漫游」的长度）
    - `scope_rows`：设置页最多渲染几个范围起点（配置里 `wander_scope_rows`，
      以前只写在 CONFIG 里没人用，范围被塞成几千个幽灵 id 时会直接撑爆 DOM）
    """

    history: int = 10
    scope_rows: int = 50


class WanderService:
    def __init__(self, node_repo: NodeRepo, content_repo: ContentRepo,
                 store: WanderStore, limits: WanderLimits | None = None):
        self.nodes = node_repo
        self.contents = content_repo
        self._store = store
        limits = limits or WanderLimits()
        self._limit = max(1, int(limits.history))
        self._rows = max(1, int(limits.scope_rows))
        self._rng = random.Random()

    # ---------------- 范围 ----------------
    def scope(self) -> dict:
        """当前范围 + 候选统计 + 最近漫游。设置页和漫游按钮共用这一份口径。

        `dropped` 是本次读取顺手清掉的失效起点（只在第一次非空，之后已落盘干净），
        前端拿它提示一句"有起点失效了"，免得用户发现范围莫名其妙少了几项。
        `stale` 表示起点全部失效、现场被保留（见 `_load`），此时统计一律归零，
        不能拿那些已经指向别人的 id 去展开子树——那正是要防的"错指"。
        """
        load = self._load()
        result = self._collect(load)
        return {
            "scope": result["mode"],                        # all | custom
            "selected_ids": [e.id for e in load["scope"]],  # 全量，供前端算"保存后的 ids"
            "selected": [row(e, load["index"]) for e in load["scope"][:self._rows]],
            "selected_total": len(load["scope"]),
            "history": [row(e, load["index"]) for e in load["history"][:self._limit]],
            "dropped": load["dropped"],
            "stale": load["stale"],
            "total": result["total"],
            "in_scope": result["in_scope"],
            "candidates": len(result["items"]),
            "skipped_encrypted": result["skipped_encrypted"],
            "skipped_empty": result["skipped_empty"],
        }

    def set_scope(self, ids) -> dict:
        """保存范围。按当前节点重写指纹——用户主动保存即可视为认可当前指向。"""
        index = build_index(self.nodes.all())
        kept: list[Entry] = []
        seen: set[int] = set()
        for nid in as_ids(ids):
            node = index.get(nid)
            if node is None:
                logger.info("漫游范围忽略已不存在的节点 %s", nid)
            elif nid not in seen:
                seen.add(nid)
                kept.append(entry_of(node))
        self._store.write(scope=kept)
        return self.scope()

    # ---------------- 漫游 ----------------
    def next(self) -> dict:
        """挑一篇并记入历史。没有候选时抛 NO_CANDIDATE（前端 toast 提示）。"""
        load = self._load()
        if load["stale"]:
            # 起点全失效时那些 id 已经指向别的笔记了，照旧展开就是"错指"
            raise AppError(NO_CANDIDATE,
                           "漫游范围里的起点都已失效（笔记被删或已不是原来那篇），"
                           "请在 设置 → 漫游 里重新选择")
        result = self._collect(load)
        candidates = result["items"]
        if not candidates:
            raise AppError(NO_CANDIDATE, empty_message(result))

        node, excluded = pick_candidate(candidates, [e.id for e in load["history"]], self._rng)
        # MRU：重复项先摘掉再插队首；范围与历史合成一次写盘，不给漫游加额外 IO
        kept = [e for e in load["history"] if e.id != node.id]
        kept.insert(0, entry_of(node))
        self._store.write(scope=load["scope"], history=kept[:self._limit])
        return {
            "id": node.id,
            "name": node.name,
            "type": node.type,
            "parent_id": node.parent_id,
            "scope": result["mode"],
            "candidates": len(candidates),
            "excluded_recent": excluded,
        }

    # ---------------- 事件 ----------------
    def on_nodes_deleted(self, payload: dict) -> None:
        """`node:deleted` 钩子：被删的节点（含整棵子树）立刻从范围与历史里摘掉。

        只靠读取时校验也能修，但那要等用户下次打开设置页或点漫游；删完立刻看一眼
        「起点还是 3 个」，会以为没生效。所以删除当场就清。
        """
        dead = set(as_ids(payload.get("removed") or []))
        if not dead:
            return
        data = self._store.read()
        scope = [e for e in data["scope"] if e.id not in dead]
        history = [e for e in data["history"] if e.id not in dead]
        if len(scope) == len(data["scope"]) and len(history) == len(data["history"]):
            return
        self._store.write(scope=scope, history=history)
        logger.info("删除节点后清理漫游配置：范围 -%d、历史 -%d",
                    len(data["scope"]) - len(scope), len(data["history"]) - len(history))

    # ---------------- 内部 ----------------
    def _load(self) -> dict:
        """读配置并按当前节点校验指纹，顺手把失效项清掉（自愈，只在真有变化时写盘）。

        这一步同时兜住三种只剩读时才暴露的情况：离线删除、备份覆盖整库、手工改配置——
        它们都没有事件可订阅。

        **唯一例外：起点全部失效时不清。** 清掉会让模式从 `custom` 掉回 `all`，于是
        漫游静默变成整库随机——用户以为还在自己的范围里，其实已经漫游到范围外了，
        又是一个"看不出来"的坑。保留现场时设置页会把失效行显示出来（标「已删除」），
        由用户决定删掉重选还是从回收站恢复；`next()` 则一直报"起点已失效"。
        """
        data = self._store.read()
        index = build_index(self.nodes.all())
        scope, drop_scope = verify_entries(data["scope"], index)
        history, drop_hist = verify_entries(data["history"], index)
        wiped = bool(data["scope"]) and not scope
        if wiped:
            scope = data["scope"]
            # 这几项是"认出来了但没删"，前端文案要跟"已移除"分开说
            drop_scope = [dict(d, kept=True) for d in drop_scope]
        if data["upgraded"] or scope != data["scope"] or history != data["history"]:
            self._store.write(scope=scope, history=history)
        dropped = drop_scope + drop_hist
        if dropped:
            logger.info("漫游配置移除 %d 个失效项（%s）%s", len(dropped),
                        ", ".join(f"{d['id']}:{d['reason']}" for d in dropped[:5]),
                        "；起点全失效，保留现场不清空" if wiped else "")
        return {"scope": scope, "history": history, "index": index,
                "dropped": dropped, "stale": wiped}

    def _collect(self, load: dict) -> dict:
        """候选统计。起点全失效时一律归零——那些 id 已经指向别的笔记，展开子树就是错指。"""
        if load["stale"]:
            return {"items": [], "mode": "custom", "total": len(load["index"]),
                    "in_scope": 0, "skipped_encrypted": 0, "skipped_empty": 0}
        return collect_candidates(self.nodes.all(), self.contents.all_texts(),
                                  [e.id for e in load["scope"]])
