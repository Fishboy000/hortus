"""批量节点用例：一次事务、一次落盘、一次通知。

为什么单开一个模块，而不是塞进 node_service：
  · `node_service.py` 已顶在 300 行红线上，加不进第三组用例；
  · services 之间禁止互相 import，所以这里不复用 NodeService 的任何方法，
    只注入同样的仓库，自己走一遍「取 → 算 → 存 → 通知」。

为什么不让前端循环调单条：`Repository.update` / `move` 每次末尾都 `persist_nodes()`，
五个节点就是五次整库原子写 + 五次备份轮转；更要紧的是第三个失败时前两个已经生效，
回滚得调用方自己写。批量端点把这两件事都收进一次调用里。
"""

from __future__ import annotations

import logging

from app.core import canvas_ref
from app.core.trash import snapshot_subtree
from app.core.tree import build_index, insert_ordered, is_ancestor
from app.data.repository import now_str
from app.errors import CYCLE_DETECTED, NODE_NOT_FOUND, AppError, invalid_arg
from app.events import emit

logger = logging.getLogger(__name__)
MAX_BATCH = 200          # 一次最多处理多少：再多是误操作，也让单次写盘时间可预期


class NodeBatchService:
    def __init__(self, node_repo, content_repo, dir_sync=None):
        self.nodes = node_repo
        self.contents = content_repo
        self.dir_sync = dir_sync

    # ---------------- 移动 ----------------
    def move_nodes(self, ids, new_parent, index=None) -> dict:
        """把一组节点搬到同一个父级下，保持它们原本的显示先后。

        星标夹取由 `insert_ordered` 逐个完成，所以混选（有星有非星）拖进星标区会被
        拆成上下两段——这是「不改排序规则」付的代价，方案阶段已确认接受。
        """
        clean = self._antichain(ids)
        index_map = build_index(self.nodes.all())
        self._check_target(clean, new_parent, index_map)
        old_parts = {nid: self._dir_parts(nid) for nid in clean}
        moved = self.nodes.move_many(clean, new_parent, index)
        for node in moved:
            self._sync_dir(old_parts.get(node.id, ()), node.id)
        emit("tree:reloaded", {})
        logger.info("批量移动 %d 个节点到父级 %s", len(moved), new_parent)
        return {"moved": [n.id for n in moved], "parent_id": new_parent}

    def apply_placements(self, placements, move_files: bool = True) -> dict:
        """按「每个节点回到某父级的第几位」一次落盘，供撤销 / 重做使用。

        与 `move_nodes` 的差别：目标不是同一个父级，而是逐节点各自的最终位置。
        先把所有节点的 parent_id 改好，再按父级分组重排；同一层内按记录顺序
        逐个 `insert_ordered`，所以批量搬走再搬回时相对先后不会丢。
        """
        clean = self._clean_placements(placements)
        index_map = build_index(self.nodes.all())
        for item in clean:
            parent = item["parent_id"]
            if item["id"] not in index_map:
                raise AppError(NODE_NOT_FOUND, f"节点不存在：{item['id']}")
            if parent is not None and parent not in index_map:
                raise AppError(NODE_NOT_FOUND, f"目标父节点不存在：{parent}")
            if parent == item["id"]:
                raise invalid_arg("目标不能是被移动的节点自己")
            if parent is not None and is_ancestor(index_map, item["id"], parent):
                raise AppError(CYCLE_DETECTED, "不能把节点移动到它自己的子节点下")
        by_id = {n.id: n for n in self.nodes.all()}
        old_parts = ({item["id"]: self._dir_parts(item["id"]) for item in clean}
                     if move_files else {})
        touched: set = set()
        for item in clean:
            node = by_id[item["id"]]
            touched.update((node.parent_id, item["parent_id"]))
            node.parent_id = item["parent_id"]
            node.updated_at = now_str()
        groups: dict = {}
        for item in clean:
            groups.setdefault(item["parent_id"], []).append(item)
        moving = {item["id"] for item in clean}
        for parent, group in groups.items():
            rest = [n for n in self.nodes.children_of(parent) if n.id not in moving]
            for item in sorted(group, key=lambda row: row["index"]):
                rest, _pos = insert_ordered(rest, by_id[item["id"]], item["index"])
            for pos, node in enumerate(rest):
                node.order = pos
        for parent in touched - set(groups):
            for pos, node in enumerate(self.nodes.children_of(parent)):
                node.order = pos
        self.nodes.drop_from_disk()
        if move_files:
            for item in clean:
                self._sync_dir(old_parts.get(item["id"], ()), item["id"])
        emit("tree:reloaded", {})
        logger.info("按位置恢复 %d 个节点", len(clean))
        return {"moved": [item["id"] for item in clean], "count": len(clean)}

    def _clean_placements(self, placements) -> list[dict]:
        """校验撤销描述：id 去重、父级允许 None、index 缺省按 0 处理。"""
        if not isinstance(placements, (list, tuple)):
            raise invalid_arg("placements 必须是数组")
        clean: list[dict] = []
        seen: set[int] = set()
        for raw in placements:
            if not isinstance(raw, dict):
                raise invalid_arg("placements 的每一项必须是对象")
            try:
                nid = int(raw.get("id"))
                parent = raw.get("parent_id")
                parent = None if parent is None else int(parent)
                index = int(raw.get("index") or 0)
            except (TypeError, ValueError):
                raise invalid_arg("placements 的 id / parent_id / index 必须是整数") from None
            if nid in seen:
                continue
            seen.add(nid)
            clean.append({"id": nid, "parent_id": parent, "index": max(index, 0)})
        if not clean:
            raise invalid_arg("没有要恢复的节点")
        if len(clean) > MAX_BATCH:
            raise invalid_arg(f"一次最多恢复 {MAX_BATCH} 个节点")
        return clean

    def _check_target(self, clean: list[int], new_parent, index_map) -> None:
        """目标合法性：存在、不是被搬的成员自己、不是任一成员的子孙。"""
        if new_parent is None:
            return
        if new_parent not in index_map:
            raise AppError(NODE_NOT_FOUND, f"目标父节点不存在：{new_parent}")
        if new_parent in clean:
            raise invalid_arg("目标不能是被移动的节点自己")
        for nid in clean:
            if is_ancestor(index_map, nid, new_parent):
                raise AppError(CYCLE_DETECTED, "不能把节点移动到它自己的子节点下")

    # ---------------- 删除 ----------------
    def delete_nodes(self, ids) -> dict:
        """批量软删：每个根存一份快照进 trash，节点与 trash 只落一次盘。

        快照必须在 `remove` 之前取——移除后再取就只剩孤儿子树，正文全丢。
        剪成反链（`_antichain`）之后各子树互不相交，所以快照不会互相包含。
        """
        clean = self._antichain(ids)
        trash = self._trash_bucket()
        gone: list[int] = []
        for nid in clean:
            node = self.nodes.get(nid)
            old_parts = self._dir_parts(nid)
            trash.append(snapshot_subtree(self.nodes.all(), self.contents, node, now_str()))
            removed = self.nodes.remove(nid)
            gone.extend(removed)
            self.contents.remove(removed)
            if self.dir_sync is not None and old_parts:
                self.dir_sync.archive(old_parts, nid)
        self.nodes.drop_from_disk()
        removed_all = sorted(set(gone))
        self._prune_references(removed_all)
        emit("node:deleted", {"id": clean[0], "removed": removed_all})
        emit("tree:reloaded", {})
        logger.info("批量删除 %d 个根节点，连带 %d 个后代", len(clean), len(removed_all))
        return {"removed": removed_all, "roots": clean}

    def _prune_references(self, removed_ids: list[int]) -> None:
        """删除后清理其它节点对已删节点的引用（referenced_node_ids），避免悬空引用。

        与单删同口径：节点上那一栏之外，白板附件记录里的 `referenced_node_ids`
        也要摘（画布里的引用笔记卡反解来的 id 只存在那里）。
        """
        removed = set(removed_ids)
        changed = False
        for other in self.nodes.all():
            refs = other.referenced_node_ids or []
            kept = [r for r in refs if r not in removed]
            if len(kept) != len(refs):
                other.referenced_node_ids = kept
                changed = True
        attachments = self.nodes.store.raw.get("attachments")
        if isinstance(attachments, list) and canvas_ref.prune(attachments, removed):
            changed = True
        if changed:
            self.nodes.store.persist_nodes()

    def _trash_bucket(self) -> list:
        raw = self.nodes.store.raw
        bucket = raw.setdefault("trash", [])
        if not isinstance(bucket, list):
            bucket = raw["trash"] = []
        return bucket

    # ---------------- 星标 ----------------
    def star_nodes(self, ids, starred: bool) -> dict:
        """批量加/取消星标。父子同加是合法意图，所以这里只去重、不剪父子。"""
        clean = self._clean_ids(ids)
        changed = self.nodes.set_starred_many(clean, starred)
        if changed:
            emit("node:updated", {"id": changed[0].id})
            emit("tree:reloaded", {})
        logger.info("批量星标 %d 个节点 → %s（实际变化 %d 个）",
                    len(clean), bool(starred), len(changed))
        return {"ids": clean, "changed": [n.id for n in changed]}

    # ---------------- 入参整备 ----------------
    def _clean_ids(self, ids) -> list[int]:
        """去重 + 校验存在 + 数量上限。空数组是调用方的错，不是「无事可做」。"""
        if not isinstance(ids, (list, tuple)):
            raise invalid_arg("ids 必须是数组")
        clean: list[int] = []
        seen: set[int] = set()
        for raw in ids:
            try:
                nid = int(raw)
            except (TypeError, ValueError):
                raise invalid_arg(f"节点 id 不是整数：{raw}") from None
            if nid in seen:
                continue
            seen.add(nid)
            clean.append(nid)
        if not clean:
            raise invalid_arg("没有要处理的节点")
        if len(clean) > MAX_BATCH:
            raise invalid_arg(f"一次最多处理 {MAX_BATCH} 个节点")
        index_map = build_index(self.nodes.all())
        for nid in clean:
            if nid not in index_map:
                raise AppError(NODE_NOT_FOUND, f"节点不存在：{nid}")
        return clean

    def _antichain(self, ids) -> list[int]:
        """剪掉「祖先也在名单里」的项，保证剩下的是反链。

        不剪会各自出事：删除会给父子各存一份快照，恢复父级已带回子级、再单独恢复
        子级就有两份；移动会把子级挪到「相对父级旧位置」算出来的位置上，甚至把父级
        搬进自己的子孙里成环。
        """
        clean = self._clean_ids(ids)
        index_map = build_index(self.nodes.all())
        return [nid for nid in clean
                if not any(other != nid and is_ancestor(index_map, other, nid)
                           for other in clean)]

    # ---------------- 附件目录钩子 ----------------
    # 与 node_service 的同名钩子逐字一致：services 之间禁止互相 import，共用只能走 core，
    # 而 core 不该认识 dir_sync 这种注入对象，所以只能各留一份（分层要求的代价，不是抄漏）。
    def _dir_parts(self, node_id: int) -> tuple[str, ...]:
        if self.dir_sync is None:
            return ()
        try:
            return self.dir_sync.parts_of(node_id)
        except Exception:                            # noqa: BLE001 - 不能挡住节点操作
            logger.warning("计算附件目录失败：节点 %s", node_id, exc_info=True)
            return ()

    def _sync_dir(self, old_parts, node_id: int) -> None:
        if self.dir_sync is None or not old_parts:
            return
        try:
            self.dir_sync.sync(old_parts, self.dir_sync.parts_of(node_id))
        except Exception as exc:                     # noqa: BLE001 - 目录同步失败不阻塞写
            logger.warning("附件目录同步失败（节点 %s）：%s", node_id, exc)
