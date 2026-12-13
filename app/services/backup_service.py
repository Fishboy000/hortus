"""备份与快照：手动备份写 backups/，自动快照写 .bak；盘点只读，写入先落临时文件再换名。
核心恢复原子覆盖两个 JSON 并重读内存；全量 / 增量可链式还原到 restore/<备份名>/，
也可导回当前库（只补缺失附件），不覆盖现用数据与已有附件。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import threading
import zipfile
from datetime import datetime
from pathlib import Path

from app.data.backup_archive import (
    MANIFEST_NAME,
    MANIFEST_VERSION,
    OPTIONAL_NAMES,
    read_core_backup,
)
from app.data.backup_folder import FolderBackup
from app.data.backup_fold_task import BackupFold
from app.data.backup_health import (
    DISPLAY_FMT,
    KIND_LABELS,
    STAMP_FMT,
    HealthCache,
    parse_backup_name,
    seq_suffix,
)
from app.data.backup_import import FolderImport
from app.data.backup_inventory import BackupInventoryMixin
from app.data.backup_restore import FolderRestore
from app.data.backup_chain import descendants
from app.data.backup_snapshot import optional_core_files, read_manifest
from app.data import content_files
from app.data.json_store import atomic_write
from app.data.snapshot_store import SnapshotStore
from app.errors import BUSY, NOT_FOUND, STORE_FAILED, AppError, invalid_arg

logger = logging.getLogger(__name__)

DATA_NAMES = ("garden.json", "node_contents.json", "ui_state.json")
# 恢复写盘顺序：正文先、garden 最后（garden 是索引，坏在半路时旧索引不会指向新正文），
# 可选文件夹在中间。用 OPTIONAL_NAMES 拼而不是手写一遍——否则每加一个可选文件，
# 这里两处漏写都会变成「备份装得进包、恢复时装不回盘」的静默半残。
RESTORE_ORDER = ("node_contents.json",) + OPTIONAL_NAMES + ("garden.json",)


class BackupService(BackupInventoryMixin):
    def __init__(self, data_dir, backups_dir, attachments_dir=None, keep_manual=20):
        self.data_dir = Path(data_dir)
        self.backups_dir = Path(backups_dir)
        self.attachments_dir = Path(attachments_dir) if attachments_dir else None
        self.keep_manual = max(1, int(keep_manual))
        self.store = None                      # 恢复后要让它重读内存；只读盘点用不到
        self._lock = threading.Lock()
        self._folder = FolderBackup(self.data_dir, self.backups_dir, self.attachments_dir, self._lock)
        self._fold = BackupFold(self.backups_dir, self._folder)
        self._restore = FolderRestore(self.backups_dir, self._lock, self._folder)
        self._import = FolderImport((self.data_dir, self.backups_dir, self.attachments_dir), self._folder,
                                    self._safety_core, lambda: self.store)
        self._snapshots = SnapshotStore(self.data_dir)
        self._health = HealthCache(self.backups_dir)     # 列表体检：缓存 + 目录签名失效

    def create(self, kind: str = "core") -> dict:
        if kind != "core":
            return self._folder.start(kind)
        if not self._lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            return self._create_core()
        finally:
            self._lock.release()

    def delete(self, name: str, cascade: bool = False) -> dict:
        """删一份备份。与备份 / 还原共用锁：删挂着的基点会给增量制造孤儿。

        轮转早就会护着基点，手动删除以前是直接 `unlink()`：删完那几份增量还在列表里，
        一点还原就报 `STORE_FAILED`，且再也救不回来（2026-11-28 体检 P1-9）。
        现在按依赖关系处理：`cascade=False` 时只报清楚「还有几份增量在等它」；
        `cascade=True` 时从最新往回把依赖它的增量一并删掉——增量离了基线本来也
        还原不了，留着只是让列表里多几份死包。
        """
        target = self._resolve(name)
        if not self._lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            kids = descendants(self.backups_dir, target.name)
            if kids and not cascade:
                raise invalid_arg(
                    f"{target.name} 还是 {len(kids)} 份增量备份的基点（最新的是 {kids[0]}）；"
                    "确认要连它们一起删，就再点一次「连同增量一起删」")
            removed = self._drop_descendants(kids)
            try:
                target.unlink()
            except OSError as exc:
                raise AppError(STORE_FAILED, f"删除备份失败：{exc}") from exc
        finally:
            self._lock.release()
        return {"name": target.name, "removed": removed + [target.name],
                "backup_count": len(self._backups())}

    def _drop_descendants(self, kids: list[str]) -> list[str]:
        """从最新往回删；中途删不掉就停手并报错，剩下的链仍是完整的。"""
        removed = []
        for child in kids:
            try:
                (self.backups_dir / child).unlink()
            except OSError as exc:
                raise AppError(
                    STORE_FAILED,
                    f"删除 {child} 失败：{exc}；它的基点还没删，链仍然完整，可稍后重试") from exc
            removed.append(child)
        return removed

    def fold(self, name: str) -> dict:
        """把一条「全量 + 增量」链合并成一份新的自包含全量；旧链在新包校验通过后才删。"""
        return self._fold.start(name)

    def _safety_core(self) -> dict | None:
        """导回前的核心安全备份；核心文件不齐（空库 / 首次恢复）就没有可备份的。"""
        return self._create_core(prune=False) if self._has_core_files() else None

    def restore(self, name: str) -> dict:
        """核心备份写回 data_dir 并重读；全量 / 增量交给 FolderRestore 后台还原到独立目录。

        分流先看文件名，名字不合规（被手工改名 / 外部工具产生）时按**包里的清单**
        兜底：`unique_xxx.zip` 这种照样是能用的恢复点，文件名只承担排序与增量链的
        身份。以前一律按名字分流，改过名的核心包会被扔给「全量还原」，报一句
        「只有全量 / 增量备份可以还原」。

        核心顺序：整包校验通过后才动现有数据 → 先存一份安全备份 → 原子覆盖两个 JSON。
        校验失败时现有数据一个字节都不碰；覆盖途中失败则至少还有安全备份和 .bak 快照。
        """
        target = self._resolve(name)
        kind = parse_backup_name(Path(name).stem)[0]
        if kind == "other":                    # 名字不合规：退回包里的清单决定去向
            kind = self._manifest_kind(target)
        if kind in ("full", "incr"):
            return self._restore.start(target.name)
        if not self._lock.acquire(blocking=False):
            raise AppError(BUSY, "已有备份、恢复或导回正在进行，请稍后再试")
        try:
            return self._restore_core(target)
        finally:
            self._lock.release()

    @staticmethod
    def _manifest_kind(path: Path) -> str:
        """读一份包清单里的类型；读不出来就说明它不是本程序的备份包。"""
        try:
            manifest = read_manifest(path)
        except AppError as exc:
            raise invalid_arg(f"这份 zip 不是本程序的备份包：{exc.message}") from exc
        kind = manifest.get("kind")
        if kind not in KIND_LABELS:
            raise invalid_arg(f"备份清单里的类型不认识：{kind!r}")
        return kind

    def import_live(self, name: str) -> dict:
        return self._import.start(name)

    def open_dir(self) -> dict:
        if not self.backups_dir.is_dir():
            raise AppError(STORE_FAILED, "备份目录还不存在，第一次备份后才会创建")
        _open_path(self.backups_dir)
        return {"path": str(self.backups_dir)}

    def _data_files(self) -> list[Path]:
        return [self.data_dir / name for name in DATA_NAMES]

    def _create_core(self, prune: bool = True) -> dict:
        rows = self._core_rows()
        try:
            self.backups_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise AppError(STORE_FAILED, f"创建备份目录失败：{exc}") from exc

        target = self._next_target()
        tmp = target.with_name(f".{target.name}.tmp")
        try:
            self._write_zip(tmp, rows)
            os.replace(tmp, target)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise AppError(STORE_FAILED, f"写备份失败：{exc}") from exc

        removed = self._prune("core") if prune else 0
        info = self._file_info(target) or {"name": target.name, "bytes": 0, "at": ""}
        return {**info, "kind": "core", "label": KIND_LABELS["core"], "removed": removed}

    def _core_rows(self) -> list[tuple[str, bytes]]:
        """备份包仍按旧格式装一份 node_contents.json：旧恢复链、旧工具都能读。

        分片模式下这份 JSON 是导出出来的，不是磁盘真身；导出与打包用同一份字节，
        manifest 和 zip 不会指向两个版本。
        """
        rows = []
        garden = self.data_dir / "garden.json"
        if not garden.is_file():
            raise AppError(STORE_FAILED, "数据文件缺失：garden.json")
        rows.append(("garden.json", garden.read_bytes()))
        if content_files.is_ready(self.data_dir):
            rows.append(("node_contents.json", json.dumps(
                content_files.export_doc_from_dir(self.data_dir),
                ensure_ascii=False, separators=(",", ":")).encode("utf-8")))
        else:
            legacy = self.data_dir / "node_contents.json"
            if not legacy.is_file():
                raise AppError(STORE_FAILED, "数据文件缺失：node_contents.json")
            rows.append(("node_contents.json", legacy.read_bytes()))
        for src in optional_core_files(self.data_dir):
            rows.append((src.name, src.read_bytes()))
        return rows

    def _restore_core(self, target: Path) -> dict:
        docs = read_core_backup(target)
        # 安全备份不轮转：否则恢复最旧的一份时，新备份可能把它挤出保留份数
        safety = self._create_core(prune=False)["name"] if self._has_core_files() else ""

        # node_contents 先写、garden 最后落；旧备份没有漫游配置 / 起始页就保持现状，不清空。
        for name in RESTORE_ORDER:
            if name not in docs:
                continue
            try:
                atomic_write(self.data_dir / name, docs[name], self._snapshot_keep())
            except AppError as exc:
                raise AppError(STORE_FAILED, f"恢复 {name} 失败：{exc.message}") from exc
        # 旧包恢复完必须转回分片，否则分片索引还在、恢复写回的 JSON 会被忽略。
        # 旧 contents/ 先整体改名留档，转换失败还能手动回退；成功才重读内存。
        if "node_contents.json" in docs:
            self._rebuild_content_files()

        if self.store:                         # 内存副本必须跟着换，否则后续读写的还是旧库
            self.store.load()
        return {
            "name": target.name,
            "kind": "core",
            "label": KIND_LABELS["core"],
            "restored_at": self._now().strftime(DISPLAY_FMT),
            "files": list(docs),
            "safety_backup": safety,
            "backup_count": len(self._backups()),
        }

    def _rebuild_content_files(self) -> None:
        try:
            content_files.replace_with_legacy(self.data_dir)
        except Exception as exc:               # noqa: BLE001 - 统一报成 STORE_FAILED
            raise AppError(STORE_FAILED, f"恢复后重建正文分片失败：{exc}") from exc

    def _has_core_files(self) -> bool:
        if not (self.data_dir / "garden.json").is_file():
            return False
        return (content_files.is_ready(self.data_dir)
                or (self.data_dir / "node_contents.json").is_file())

    def _snapshot_keep(self) -> int:
        return self.store.backup_keep if self.store else 10

    def _write_zip(self, tmp: Path, rows: list[tuple[str, bytes]]) -> None:
        entries = []
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, raw in rows:
                # 内容与 manifest 出自同一份字节：分两次读的话，保存正好落在中间就会
                # 让 manifest 指向新文件、zip 里装的还是旧文件，这份备份以后恢复必被拒。
                zf.writestr(name, raw)
                entries.append({"name": name, "bytes": len(raw),
                                "sha256": hashlib.sha256(raw).hexdigest()})
            manifest = {
                "version": MANIFEST_VERSION,
                "kind": "core",
                "created_at": self._now().strftime(DISPLAY_FMT),
                "files": entries,
            }
            zf.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))

    def _next_target(self) -> Path:
        """同秒连点一直加序号，不补空位：补空位会让新备份排到更旧的位置，轮转先删它。"""
        stamp = self._now().strftime(STAMP_FMT)
        base = f"core_{stamp}"
        top = 0
        for path in self.backups_dir.glob(f"{base}*.zip"):
            top = max(top, seq_suffix(path.stem))
        if not top:
            return self.backups_dir / f"{base}.zip"
        return self.backups_dir / f"{base}_{top + 1}.zip"

    def _prune(self, kind: str) -> int:
        paths = [p for p in self.backups_dir.glob("*.zip")
                 if parse_backup_name(p.stem)[0] == kind]
        paths.sort(key=lambda p: (parse_backup_name(p.stem)[1], seq_suffix(p.stem)))
        removed = 0
        for old in paths[:-self.keep_manual]:
            try:
                old.unlink()
                removed += 1
            except OSError as exc:
                logger.warning("清理旧备份失败：%s", exc)
        return removed

    def _resolve(self, name: str) -> Path:
        """只接受 backups_dir 里的文件名，挡住 ../ 之类的越界路径。"""
        name = (name or "").strip()
        if not name or Path(name).name != name or not name.lower().endswith(".zip"):
            raise invalid_arg(f"备份文件名不合法：{name!r}")
        target = self.backups_dir / name
        if not target.is_file():
            raise AppError(NOT_FOUND, "备份不存在，可能已被删除")
        return target

    @staticmethod
    def _now() -> datetime:
        return datetime.now()

    @staticmethod
    def _file_info(path: Path) -> dict | None:
        """只认普通文件：备份目录里同名的文件夹不该被当成一份 0 字节备份。"""
        try:
            if not path.is_file():
                return None
            stat = path.stat()
        except OSError:
            return None
        return {"name": path.name, "bytes": stat.st_size,
                "at": datetime.fromtimestamp(stat.st_mtime).strftime(DISPLAY_FMT)}


def _open_path(path: Path) -> None:
    """在系统文件管理器里打开目录。Windows 走 startfile，其他平台走系统 opener。"""
    if os.name == "nt":
        os.startfile(str(path))                       # noqa: S606 - 需求就是打开目录
        return
    opener = "open" if os.uname().sysname == "Darwin" else "xdg-open"
    subprocess.Popen([opener, str(path)])
