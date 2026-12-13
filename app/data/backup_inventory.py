"""备份目录盘点与自动快照入口。

从 `backup_service.py` 拆出：那一侧管「怎么打包、怎么原子写回」，这里管
「目录里有什么、能不能恢复、自动快照怎么整库换血」。两者共享同一把
`BackupService` 的锁与 `_health` 缓存，所以做成 mixin，不另建服务。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from app.data import content_files
from app.data.backup_archive import OPTIONAL_NAMES
from app.data.backup_chain import chain_index
from app.data.backup_health import (
    DISPLAY_FMT, KIND_LABELS, STAMP_FMT, STAMP_LEN, parse_backup_name, seq_suffix,
)
from app.data.json_store import BAK_MARK, atomic_write
from app.errors import AppError, BUSY, STORE_FAILED

RESTORE_ORDER = ("node_contents.json",) + OPTIONAL_NAMES + ("garden.json",)
DATA_NAMES = ("garden.json", "node_contents.json", "ui_state.json")


class BackupInventoryMixin:
    """`BackupService` 的盘点 / 快照方法；实例属性由宿主类提供。"""

    def stats(self) -> dict:
        files = [info for info in (self._file_info(p) for p in self._data_files()) if info]
        index = self._file_info(content_files.index_path(self.data_dir))
        if index:
            # 分片模式正文保存只动索引，不写 garden；不把它算进 last_write 会显示成很久没写。
            files.append({**index, "name": "contents/index.json"})
        items = self._backups()
        stamps = self._snapshot_stamps()
        return {
            "data_dir": str(self.data_dir),
            "backups_dir": str(self.backups_dir),
            "attachments_dir": str(self.attachments_dir) if self.attachments_dir else "",
            "files": files,
            "last_write": max((f["at"] for f in files), default=""),
            "backup_count": len(items),
            "backup_bytes": sum(item["bytes"] for item in items),
            "snapshot_count": len(stamps),
            "snapshot_latest": stamps[-1] if stamps else "",
            "job": self._folder.snapshot(),
        }

    def records(self) -> dict:
        """备份列表 + 每份现在能不能恢复 + 它在链上的位置。"""
        items = self._backups()
        self._health.sync()
        index = chain_index(self.backups_dir)
        for item in items:
            item.update(self._health.inspect(item["name"]))
            # 文件名不可识别但清单可信的包：按清单类型展示，按钮文案与导回入口才对得上
            real = item.get("manifest_kind")
            if real:
                item["kind"] = real
                item["label"] = KIND_LABELS[real]
            item["restorable"] = not item["problem"] and not item["unsourced"]
            meta = index.get(item["name"], {})
            item["base"] = meta.get("base", "")
            item["dependents"] = meta.get("dependents", 0)
            # 只有链尾（没人再引用它）、链上至少两份、且自己完整可还原时才提合并
            item["foldable"] = bool(item["base"] and not item["dependents"]
                                    and item["restorable"]
                                    and item["kind"] in ("full", "incr"))
        return {"items": items}

    def snapshots(self) -> dict:
        return self._snapshots.points()

    def inspect_snapshot(self, stamp: str) -> dict:
        return self._snapshots.summary(stamp)

    def restore_snapshot(self, stamp: str) -> dict:
        """自动快照整库恢复：整包校验 → 安全备份 → 原子覆盖 → 重读内存。"""
        docs = self._snapshots.read_docs(stamp)
        if not self._lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            return self._apply_snapshot(stamp, docs)
        finally:
            self._lock.release()

    def _apply_snapshot(self, stamp: str, docs: dict) -> dict:
        safety = self._create_core(prune=False)["name"] if self._has_core_files() else ""
        for name in RESTORE_ORDER:
            if name not in docs:
                continue
            try:
                atomic_write(self.data_dir / name, docs[name], self._snapshot_keep())
            except AppError as exc:
                raise AppError(STORE_FAILED, f"恢复 {name} 失败：{exc.message}") from exc
        # 旧包恢复完必须转回分片，否则分片索引还在、恢复写回的 JSON 会被忽略。
        if "node_contents.json" in docs:
            self._rebuild_content_files()
        if self.store:                         # on_reload 会一并作废加密会话状态
            self.store.load()
        return {
            "stamp": stamp,
            "at": datetime.strptime(stamp, STAMP_FMT).strftime(DISPLAY_FMT),
            "files": list(docs),
            "safety_backup": safety,
            "restored_at": self._now().strftime(DISPLAY_FMT),
            "needs_reload": True,
            "backup_count": len(self._backups()),
        }

    def _backups(self) -> list[dict]:
        if not self.backups_dir.is_dir():
            return []
        rows = []
        for path in self.backups_dir.glob("*.zip"):
            info = self._file_info(path)
            if not info:
                continue
            kind, at = parse_backup_name(path.stem)
            at = at or info["at"]
            rows.append(((at, seq_suffix(path.stem), path.name), {
                "name": path.name,
                "kind": kind,
                "label": KIND_LABELS.get(kind, "备份"),
                "at": at,
                "bytes": info["bytes"],
            }))
        # 同秒多份只能靠序号分先后；按名字排会把 _10 排到 _2 前面，最新反而当成最旧
        rows.sort(key=lambda row: row[0], reverse=True)
        return [item for _, item in rows]

    def _snapshot_stamps(self) -> list[str]:
        stamps = set()
        for name in DATA_NAMES:
            for path in self.data_dir.glob(f"{name}{BAK_MARK}*"):
                stamp = _snapshot_stamp(path.name)
                if stamp:
                    stamps.add(stamp)
        return sorted(stamps)


def _snapshot_stamp(name: str) -> str:
    """从 <文件>.bak-<YYYYMMDD_HHMMSS>[_毫秒][-序号] 里取秒级时间戳。"""
    _, mark, rest = name.partition(BAK_MARK)
    if not mark or len(rest) < STAMP_LEN:
        return ""
    try:
        return datetime.strptime(rest[:STAMP_LEN], STAMP_FMT).strftime(DISPLAY_FMT)
    except ValueError:
        return ""
