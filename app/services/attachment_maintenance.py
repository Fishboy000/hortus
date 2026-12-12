"""附件投影维护：重建派生索引 + 应用对账提案。

只改记录、只写索引，**不动任何文件**——动盘一律在 attachment_ops。
索引 `attachments.index.json` 是可删可重建的投影：att_id → 本次扫盘看到的
指纹 / rel / node_id，下一次对账靠它认出「同一个文件挪到哪了」。
"""

from __future__ import annotations

import logging
import secrets

from app.core.attachment import (
    STATE_AMBIGUOUS,
    STATE_NEW,
    STATE_RELOCATED,
    base_name,
    build_folder_map,
    classify,
    disk_lookup,
    normalize_rel,
    resolve_dir_node,
)
from app.data.attachment_files import rewrite_canvas_cards, save_index, scan_disk
from app.data.repository import now_str
from app.errors import DENIED, AppError, invalid_arg
from app.events import emit

logger = logging.getLogger(__name__)


class AttachmentMaintenance:
    def __init__(self, service):
        self.service = service
        self.store = service.store

    def rebuild(self) -> dict:
        """全量重扫磁盘并按记录重写索引；扫盘只 stat 不读内容。"""
        disk, total = scan_disk(self.service.root, self.service.exclude_dirs)
        lookups = disk_lookup(disk)
        prev = self.service.index_data().get("entries") or {}
        entries: dict[str, dict] = {}
        for entry in self.service.entries():
            prev_item = prev.get(entry.get("id")) or {}
            item = classify(entry, lookups, prev_item.get("fingerprint"))
            if item.get("state") == STATE_AMBIGUOUS:
                # 候选没定下来：沿用上一轮的指纹（这条记录自己的身份证据），
                # 但绝不采用猜出来的那个文件的指纹——写进去下一轮就以「ino 相符」转正。
                if prev_item:
                    entries[entry["id"]] = prev_item
                continue
            meta = disk.get(item.get("actual") or "")
            if not meta:
                continue
            entries[entry["id"]] = {
                "fingerprint": meta["fingerprint"], "rel": item["actual"],
                "name": meta["name"], "node_id": entry.get("node_id"),
            }
        data = {"root": str(self.service.root), "built_at": now_str(), "entries": entries}
        if self.service.index_path:
            save_index(self.service.index_path, data)
        self.service.refresh()
        logger.info("附件索引重建：%d 条可用 / 磁盘 %d 个文件", len(entries), total)
        return {"root": data["root"], "built_at": data["built_at"],
                "disk_files": total, "indexed": len(entries)}

    def summary(self) -> dict:
        """写操作回执用：五类状态计数（不带明细，够前端刷新角标）。"""
        report = self.service.audit()
        return {"total": report.get("total", 0), "disk_files": report.get("disk_files", 0),
                "states": report.get("states", {}),
                "root_exists": report.get("root_exists", False)}

    def apply(self, proposals: list[dict]) -> dict:
        """应用勾选的提案：relocated/ambiguous 改写路径，new 补建记录。

        提案里的前端只负责「挑哪个」，路径是否真存在由这里复核：磁盘是真相，
        指不到真实文件的提案一律跳过，不写进记录；目标文件已被别的记录占用的
        提案计入 `conflicts`（不让两条记录绑到同一个物理文件上）。
        """
        items = [p for p in proposals or [] if isinstance(p, dict) and not p.get("ignore")]
        if not items:
            raise invalid_arg("没有可应用的提案")
        disk, index, folder_map = self._inputs()
        before = {eid: normalize_rel(entry.get("relative_path"))
                  for eid, entry in index.items()}
        counts = _apply_items(self.store, index, folder_map, disk, items)
        counts.update(self._relink_cards(index, before))
        if counts["updated"] or counts["created"]:
            self.store.persist_nodes()
            emit("attachments:changed", {**counts, "action": "apply"})
        self.rebuild()
        return {**counts, "audit_delta": self.summary()}

    def _relink_cards(self, index: dict, before: dict[str, str]) -> dict:
        """认领「软件外改名」后，白板 `file` 卡也要跟着换（与 rename 同口径）。

        在文件系统里改名的，路径变化只有对账才看得见：这里按应用前的旧路径
        与此刻的新路径算一张对照表，一次交给 `rewrite_canvas_cards`。
        """
        moved = {}
        for eid, entry in index.items():
            old = before.get(eid)
            new = normalize_rel(entry.get("relative_path"))
            if old and new and old != new:
                moved[old] = new
        if not moved:
            return {}
        cards = rewrite_canvas_cards(self.service.root, index.values(), moved)
        # 事件里带上对照表：**开着**的白板要把内存卡一起换，否则下次存盘写回旧路径。
        return {"cards": cards,
                "relinks": [{"old": old, "rel": new} for old, new in moved.items()]}

    def _inputs(self) -> tuple[dict, dict, dict]:
        """提案复核要的三样现查资料：磁盘实况、旧索引、目录→节点映射。"""
        if not self.service.root.is_dir():
            raise AppError(DENIED, f"附件根目录不存在，已取消应用：{self.service.root}")
        disk, _total = scan_disk(self.service.root, self.service.exclude_dirs)
        return disk, self.service.index_by_id(), build_folder_map(self.store.nodes)


def _apply_items(store, index: dict, folder_map, disk: dict, items: list[dict]) -> dict:
    counts = {"updated": 0, "created": 0, "skipped": 0, "conflicts": 0}
    for item in items:
        key, moved = _apply_one(store, index, folder_map, disk, item)
        counts[key] += moved or 1
    return counts


def _apply_one(store, index: dict, folder_map, disk: dict, item: dict) -> tuple[str, int]:
    """按状态分流一条提案，返回（计数字段, 实际改动条数）；改动 0 条时归到 skipped。"""
    state = item.get("state")
    if state in (STATE_RELOCATED, STATE_AMBIGUOUS):
        if _taken_by_other(store, item):
            return "conflicts", 0
        moved = _relocate(index.get(item.get("id")), item, folder_map, disk)
        return ("updated", moved) if moved else ("skipped", 0)
    if state == STATE_NEW:
        created = _create(store, item, folder_map, disk, index)
        return ("created", created) if created else ("skipped", 0)
    return "skipped", 0


def _taken_by_other(store, item: dict) -> bool:
    """提案要指向的文件是不是已经有主人。

    两条记录绑到同一个物理文件是不可逆的：删任何一条都会把另一条一起带走
    （delete 按「指向同一 rel 的全部记录」清理）。同一批里前一条刚改写的也算，
    所以这里读实时记录而不是上一轮的索引。
    """
    actual = normalize_rel(item.get("actual"))
    mine = (item.get("id") or "").strip()
    if not actual:
        return False
    others = [r for r in (store.raw.get("attachments") or [])
              if isinstance(r, dict) and (r.get("id") or "").strip() != mine]
    return any(normalize_rel(r.get("relative_path")) == actual for r in others)


def _relocate(entry, item: dict, folder_map, disk: dict) -> int:
    """把记录改指向磁盘上的实际路径，归属按目录反解重新认领（磁盘为准）。"""
    if not isinstance(entry, dict):
        return 0
    actual = normalize_rel(item.get("actual"))
    if not actual or actual not in disk:
        return 0
    entry["relative_path"] = actual
    entry["original_name"] = base_name(actual)
    owner, _cands = resolve_dir_node(actual.split("/")[:-1], folder_map)
    if owner is not None:
        entry["node_id"] = owner
    return 1


def _create(store, item: dict, folder_map, disk: dict, index: dict) -> int:
    """磁盘多出、库里没有的文件：按提案补一条记录（不自动建节点）。"""
    rel = normalize_rel(item.get("rel") or item.get("actual"))
    if not rel or rel not in disk:
        return 0
    records = [e for e in (store.raw.get("attachments") or []) if isinstance(e, dict)]
    if any(normalize_rel(e.get("relative_path")) == rel for e in records):
        return 0                                    # 已有记录指向同一路径：防连点建重复
    if (item.get("id") or "") in index:
        return 0                                    # 前端把已有记录当新文件发来
    store.raw.setdefault("attachments", []).append(_new_record(rel, item, folder_map))
    return 1


def _new_record(rel: str, item: dict, folder_map) -> dict:
    node_id = item.get("node_id")
    if node_id is None:
        node_id, _cands = resolve_dir_node(rel.split("/")[:-1], folder_map)
    return {
        "id": "att_" + secrets.token_hex(6),
        "original_name": base_name(rel),
        "node_id": node_id,
        "source_node_id": None,
        "relative_path": rel,
        "backups": [],
        "created_at": now_str(),
    }
