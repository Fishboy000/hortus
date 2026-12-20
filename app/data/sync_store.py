"""互联同步的快照读写与落盘：备份、差异统计、写回与失败回滚。

SyncService 只负责编排/状态/网络；这里聚焦“把合并好的快照安全写进本机”：
  - 写前在 data/sync_backups/<时间>/ 留核心库副本（按份数轮转，保留最近 15 份）；
  - 写回途中任一步失败就尽量用同步前的内存快照回滚并重写；
  - 正文只写变化项、节点只 persist 一次；保持顶层 password/settings/trash 等键不动。
"""

from __future__ import annotations

import logging
import os
import shutil
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from app.core.clock import now_str
from app.core.sync_safety import validate_snapshot
from app.data import content_files
from app.errors import AppError
from app.events import emit

logger = logging.getLogger(__name__)

KEEP_BACKUPS = 15
STAMP_FMT = "%Y%m%d_%H%M%S"


def _stamp() -> str:
    return datetime.now().strftime(STAMP_FMT)


def _int_id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _payload(rec):
    if not isinstance(rec, dict):
        return None
    return (str(rec.get("c") or ""), 1 if rec.get("e") else 0)


class SyncSnapshotStore:
    def __init__(self, store, content_repo, data_dir):
        self.store = store
        self.content_repo = content_repo
        self.data_dir = Path(data_dir)
        self.backups_dir = self.data_dir / "sync_backups"

    # ---------------- 快照 ----------------
    def _content_stamp(self, nid: int, contents: dict) -> str:
        rec = contents.get(str(nid))
        stamp = str(rec.get("u") or "") if isinstance(rec, dict) else ""
        if stamp or not self.store.file_mode:
            return stamp
        meta = (self.store.content_index or {}).get(str(nid))
        return str(meta.get("u") or "") if isinstance(meta, dict) else ""

    def _stamp_one(self, node, contents: dict) -> None:
        if not isinstance(node, dict):
            return
        nid = _int_id(node.get("id"))
        if nid is None:
            return
        stamp = self._content_stamp(nid, contents)
        if stamp:
            node["updated_at"] = stamp

    def _stamp_nodes(self, nodes: list, contents: dict) -> None:
        """分片模式下正文保存只刷索引 u、不重写 garden.json：快照/比较前按索引把
        节点 updated_at 对齐成最新正文时间，避免两个节点对象仅因时间戳陈旧不同
        而被当成「远端有改动」，导致每轮同步都重复备份和触发刷新。"""
        for node in nodes:
            self._stamp_one(node, contents)

    def local_snapshot(self, device_id: str, name: str) -> dict:
        with self.store.lock:
            nodes = deepcopy(self.store.raw.get("nodes") or [])
            node_ids = {
                _int_id(n.get("id")) for n in nodes if isinstance(n, dict) and _int_id(n.get("id")) is not None
            }
            times = {
                str(_int_id(n.get("id"))): str(n.get("updated_at") or "")
                for n in nodes if isinstance(n, dict) and _int_id(n.get("id")) is not None
            }
            contents = {}
            for key in list(self.store.contents.keys()):
                nid = _int_id(key)
                if nid is None or nid not in node_ids:
                    continue
                contents[str(nid)] = self._content_rec(nid, times.get(str(nid), ""))
            self._stamp_nodes(nodes, contents)
            return {"device_id": device_id, "name": name, "generated_at": now_str(),
                    "nodes": nodes, "contents": contents}

    def all_contents(self) -> dict:
        """含可能孤儿记录的完整正文快照，用于失败回滚。"""
        with self.store.lock:
            out = {}
            for key in list(self.store.contents.keys()):
                nid = _int_id(key)
                if nid is not None:
                    out[str(nid)] = self._content_rec(nid, "")
            return out

    def _content_rec(self, nid: int, node_time: str) -> dict:
        text, enc = self.content_repo.get_record(nid)
        meta = self.store.content_index.get(str(nid)) if self.store.file_mode else None
        return {"c": text, "e": 1 if enc else 0, "u": str((meta or {}).get("u") or node_time or "")}

    # ---------------- 备份 ----------------
    def safety_backup(self) -> str:
        root = self.backups_dir / _stamp()
        suffix = 1
        while root.exists():
            root = self.backups_dir / f"{_stamp()}_{suffix}"
            suffix += 1
        root.mkdir(parents=True, exist_ok=True)
        garden = Path(self.store.garden_path)
        if garden.is_file():
            shutil.copyfile(garden, root / "garden.json")  # 不用 copy2：安卓共享存储会 EPERM
        src = content_files.root_of(self.data_dir)
        if src.is_dir():
            self._copy_plain(src, root / "contents")
        (root / "meta.json").write_text(
            '{"at": "' + now_str() + '", "reason": "sync"}', encoding="utf-8")
        self._prune_backups()
        return root.name

    @staticmethod
    def _copy_plain(src: Path, dest: Path) -> None:
        "逐文件 copyfile 的目录备份：不复制权限/时间，避开安卓外置存储的 copystat EPERM。"
        for dirpath, _dirnames, filenames in os.walk(src):
            rel = Path(dirpath).relative_to(src)
            (dest / rel).mkdir(parents=True, exist_ok=True)
            for name in filenames:
                shutil.copyfile(Path(dirpath) / name, dest / rel / name)

    def _prune_backups(self) -> None:
        if not self.backups_dir.is_dir():
            return
        dirs = sorted(p for p in self.backups_dir.iterdir() if p.is_dir())
        for old in dirs[:-KEEP_BACKUPS]:
            shutil.rmtree(old, ignore_errors=True)

    # ---------------- 差异与写回 ----------------
    @staticmethod
    def _node_map(nodes) -> dict[int, dict]:
        out = {}
        for n in nodes or []:
            nid = _int_id(n.get("id")) if isinstance(n, dict) else None
            if nid is not None:
                out[nid] = n
        return out

    def diff_stats(self, old_nodes, new_nodes, old_c: dict, new_c: dict) -> dict:
        old_map, new_map = self._node_map(old_nodes), self._node_map(new_nodes)
        updated = sum(
            1 for nid in set(old_map) & set(new_map)
            if old_map[nid] != new_map[nid]
            or _payload(old_c.get(str(nid))) != _payload(new_c.get(str(nid)))
        )
        return {"added": len(set(new_map) - set(old_map)), "updated": updated,
                "deleted": len(set(old_map) - set(new_map))}

    def apply(self, snapshot: dict, source: str = "remote") -> dict:
        """把快照写回本机；返回本次变化统计与安全备份名。失败回滚后抛 AppError。"""
        validate_snapshot(snapshot)
        with self.store.lock:
            old_nodes = deepcopy(self.store.raw.get("nodes") or [])
            old_c = self.all_contents()
            new_nodes = deepcopy(snapshot.get("nodes") or [])
            new_c = deepcopy(snapshot.get("contents") or {})
            # 两边都按最新正文时间对齐后再比较/落盘；否则主动编辑的一方源节点
            # 时间戳还没写进 garden.json，对方每次推回都会被误判成「有改动」。
            self._stamp_nodes(old_nodes, old_c)
            self._stamp_nodes(new_nodes, new_c)
            stats = self.diff_stats(old_nodes, new_nodes, old_c, new_c)
            if not any(stats.values()) and old_nodes == new_nodes:
                return {"stats": stats, "safety_backup": "", "changed": False}
            backup = self.safety_backup()
            try:
                self.store.raw["nodes"] = new_nodes
                self.store.invalidate()
                self.store.persist_nodes()
                self._write_contents(new_c)
                self.store.load()
            except Exception as exc:  # noqa: BLE001 - 任何写盘失败都要尝试回滚
                self._rollback(old_nodes, old_c, backup, exc)
                raise AppError(
                    "SYNC_WRITE_FAILED",
                    f"同步写回失败，已回滚并保留安全备份 {backup}：{getattr(exc, 'message', str(exc))}",
                ) from exc
            emit("tree:reloaded", {"source": "sync"})
            emit("sync:applied", {"source": source, "stats": stats, "safety_backup": backup})
            return {"stats": stats, "safety_backup": backup, "changed": True}

    def _rollback(self, old_nodes: list, old_c: dict, backup: str, exc: Exception) -> None:
        logger.error("同步写回失败，尝试回滚到同步前状态（备份 %s）：%s", backup, exc, exc_info=True)
        try:
            self.store.raw["nodes"] = old_nodes
            self.store.invalidate()
            self.store.persist_nodes()
            self._write_contents(old_c)
            self.store.load()
            logger.warning("同步写回已回滚完成（备份 %s）", backup)
        except Exception:  # noqa: BLE001 - 回滚失败只能留下备份路径
            logger.critical("同步回滚失败，请用 data/sync_backups/%s 手动恢复", backup, exc_info=True)

    def _current_ids(self) -> list[int]:
        return [nid for nid in (_int_id(k) for k in self.store.contents) if nid is not None]

    def _write_contents(self, target: dict) -> None:
        items = {_int_id(k): rec for k, rec in target.items()
                 if _int_id(k) is not None and isinstance(rec, dict)}
        current_ids = set(self._current_ids())
        removed = sorted(current_ids - set(items))
        if removed:
            self.content_repo.remove(removed)
        changed, encrypted = self._changed_contents(items, current_ids)
        if changed:
            self.content_repo.save_many(changed, encrypted)
        self._apply_stamps(target)

    def _changed_contents(self, items: dict, current_ids: set) -> tuple[dict, set]:
        changed, encrypted = {}, set()
        for nid, rec in items.items():
            text, enc = str(rec.get("c") or ""), bool(rec.get("e"))
            cur_text, cur_enc = self.content_repo.get_record(nid)
            if nid not in current_ids or cur_text != text or cur_enc != enc:
                changed[nid] = text
                if enc:
                    encrypted.add(nid)
        return changed, encrypted

    def _apply_stamps(self, target: dict) -> None:
        if not self.store.file_mode:
            return
        root = content_files.root_of(self.data_dir)
        idx = self.store.content_index
        for key, rec in target.items():
            nid = str(_int_id(key)) if _int_id(key) is not None else None
            if nid and nid in idx and isinstance(rec, dict) and rec.get("u"):
                idx[nid]["u"] = str(rec["u"])
        content_files.write_index(root, idx)