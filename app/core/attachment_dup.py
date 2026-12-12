"""附件重复候选检测（只读）。

默认零成本：按「同名 + 同字节数」分组，不读内容；
deep=true 才在候选组内算 sha256，并受单文件大小与单次总字节预算约束。
任何情况下都不删除、不移动文件，只回报候选与可回收体积。
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from app.core import attachment

MAX_FILE_BYTES = 20 * 1024 * 1024        # deep 单文件上限：再大就不读
MAX_TOTAL_BYTES = 200 * 1024 * 1024      # deep 单次总读取预算
MAX_GROUPS = 50
GROUPS_SHOWN = 20
ITEMS_SHOWN = 8


def size_of(path) -> int:
    """真实文件字节数；文件不在 / 读不到时记 0，列表不因为一个坏文件整个失败。"""
    try:
        return Path(path).stat().st_size if path is not None else 0
    except OSError:
        return 0


def candidate_groups(rows: list[dict]) -> tuple[list[list[dict]], int]:
    """按 (name, size) 分组；同名不同大小不算候选，缺失文件不参与。"""
    bucket: dict = defaultdict(list)
    for row in rows:
        size = int(row.get("size") or 0)
        if row.get("exists") and size > 0:
            bucket[(row.get("name") or "", size)].append(row)
    groups = [items for items in bucket.values() if len(items) > 1]
    groups.sort(key=lambda items: -(int(items[0]["size"]) * (len(items) - 1)))
    return groups[:MAX_GROUPS], max(0, len(groups) - MAX_GROUPS)


def render(groups: list[list[dict]], stats: dict) -> dict:
    return {
        **stats,
        "duplicate_groups": len(groups),
        "duplicate_files": sum(len(items) - 1 for items in groups),
        "reclaimable_bytes": sum(_size(items) * (len(items) - 1) for items in groups),
        "groups": [_group(items) for items in groups[:GROUPS_SHOWN]],
        "groups_truncated": len(groups) > GROUPS_SHOWN,
        "note": "只读检测，不会删除任何文件；deep 会读取内容算 sha256。",
    }


def _group(items: list[dict]) -> dict:
    size = _size(items)
    return {
        "name": items[0].get("name"), "size": size, "count": len(items),
        "wasted": size * (len(items) - 1),
        "items": [{"id": row.get("id"), "node_id": row.get("node_id"),
                   "node_name": row.get("node_name"), "rel": row.get("rel")}
                  for row in items[:ITEMS_SHOWN]],
        "items_truncated": len(items) > ITEMS_SHOWN,
    }


def _size(items: list[dict]) -> int:
    return int(items[0].get("size") or 0)


class AttachmentDuplicates:
    """把「列附件 + 定位真实文件」与纯分组逻辑拼起来；不依赖具体仓储实现。"""

    def __init__(self, service):
        self.service = service

    def find(self, deep: bool = False, scope=None, refs=None) -> dict:
        groups, omitted = candidate_groups(self._rows(scope, refs))
        stats = {"deep": deep, "scanned_groups": len(groups), "groups_omitted": omitted,
                 "scanned_files": sum(len(items) for items in groups),
                 "skipped_large": 0, "unreadable": 0, "hashed_bytes": 0,
                 "truncated": omitted > 0}
        if deep:
            groups, stats = self._deep(groups, stats)
        return render(groups, stats)

    def _rows(self, scope=None, refs=None) -> list[dict]:
        rows: list[dict] = []
        for entry in self.service.entries():
            if not attachment.in_scope(entry, scope, refs):
                continue
            path, _ = self.service._resolve_recorded(entry)
            rows.append({**self.service._brief(entry),
                         "path": str(path) if path is not None else ""})
        return rows

    def _deep(self, groups: list, stats: dict) -> tuple[list, dict]:
        out: list = []
        budget = MAX_TOTAL_BYTES
        for items in groups:
            size = int(items[0].get("size") or 0)
            if size > MAX_FILE_BYTES:
                stats["skipped_large"] += len(items)
                continue
            if size * len(items) > budget:
                stats["truncated"] = True
                stats["groups_omitted"] += 1
                continue
            buckets, budget = _digest_buckets(items, size, stats, budget)
            out.extend(found for found in buckets.values() if len(found) > 1)
        return out, stats


def _digest_buckets(items: list[dict], size: int, stats: dict,
                    budget: int) -> tuple[dict, int]:
    """组内按 sha256 分桶；读不到的文件计入 unreadable，预算按实际读取量扣减。"""
    buckets: dict = {}
    for row in items:
        digest = _digest(row.get("path") or "")
        if digest is None:
            stats["unreadable"] += 1
            continue
        budget -= size
        stats["hashed_bytes"] += size
        buckets.setdefault(digest, []).append(row)
    return buckets, budget


def _hash_file(path: str) -> str:
    """按 1MB 分块读完整文件算 sha256；读失败由调用方兜成 None。"""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _digest(path: str) -> str | None:
    if not path:
        return None
    try:
        return _hash_file(path)
    except OSError:
        return None
