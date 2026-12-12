"""自动快照（.bak-*）的只读盘点与恢复前校验。

写盘侧在 json_store.atomic_write，覆盖侧在 BackupService；这里一个字节都不写，
只做三件事：把散落的 .bak 聚成「可恢复时点」、按 <= T 取每个文件最近一份、
解出 JSON 并做与核心备份同级的校验（外加加密标记一致性）。

.bak 是「写盘前」的副本，所以恢复到时点 T 得到的是 T 那次写盘之前的库状态。
附件 / AI 计划 / 界面设置不在恢复范围：回退它们只会让索引与磁盘文件错开。
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path

from app.data.backup_archive import (
    CORE_NAMES,
    OPTIONAL_NAMES,
    optional_problem,
    validate_core_docs,
)
from app.data.json_store import BAK_MARK
from app.errors import NOT_FOUND, STORE_FAILED, AppError

logger = logging.getLogger(__name__)

RESTORE_NAMES = CORE_NAMES + OPTIONAL_NAMES
STAMP_RE = re.compile(r"^\d{8}_\d{6}(?:_\d{3})?(?:-\d+)?$")
STAMP_FMT = "%Y%m%d_%H%M%S"
DISPLAY_FMT = "%Y-%m-%d %H:%M:%S"
STAMP_LEN = 15


class SnapshotStore:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)

    def points(self) -> dict:
        """按时点倒序盘点；只读文件名与体积，不解析正文。

        只列核心两份都有副本的时点：可选文件（起始页 / 漫游配置）各自独立写盘、
        各自留 .bak，单独那一刻的副本凑不出一次整库恢复，列出来就是「缺核心」的死行。
        """
        scan = self._scan()
        stamps = _core_stamps(scan)
        items = [self._point(scan, sec) for sec in sorted(stamps, reverse=True)]
        return {"items": items, "count": len(items), "restore_names": list(RESTORE_NAMES)}

    def resolve(self, stamp: str) -> dict:
        """把时点解析成 {文件名: Path}；stamp 必须来自 points()，天然挡住伪造路径。"""
        scan = self._scan()
        if stamp not in _core_stamps(scan):
            raise AppError(NOT_FOUND, "这个时点没有可用快照，可能已被轮转清理")
        chosen = self._choose(scan, stamp)
        missing = [name for name in CORE_NAMES if name not in chosen]
        if missing:
            raise AppError(STORE_FAILED, f"该时点缺少 {'、'.join(missing)}，无法整库恢复")
        return chosen

    def read_docs(self, stamp: str) -> dict:
        """整包校验通过才返回文档；任何一份坏都不返回半套。"""
        docs = {name: _read_json(path) for name, path in self.resolve(stamp).items()}
        validate_core_docs({"garden.json": docs["garden.json"],
                            "node_contents.json": docs["node_contents.json"]})
        _check_optional(docs)
        _check_encryption(docs["garden.json"], docs["node_contents.json"])
        return docs

    def summary(self, stamp: str) -> dict:
        """选中时点时的预览读数；恢复前会再跑一次 read_docs，避免两次点击之间文件变了。"""
        chosen = self.resolve(stamp)
        docs = self.read_docs(stamp)
        garden = docs["garden.json"]
        contents = docs["node_contents.json"]
        return {
            "stamp": stamp,
            "at": _display(stamp),
            "files": [{"name": name, "bytes": _size(chosen[name])}
                      for name in RESTORE_NAMES if name in chosen],
            "nodes": len(garden.get("nodes", [])),
            "contents": len(contents),
            "chars": sum(len(str(v.get("c", ""))) for v in contents.values()
                         if isinstance(v, dict) and not v.get("e")),
            "encrypted": sum(1 for v in contents.values() if isinstance(v, dict) and v.get("e")),
            "restorable": True,
        }

    def _scan(self) -> dict:
        """只认格式合法的 .bak 名；轮转留下的怪名字一律不进候选时点。"""
        out = {}
        for name in RESTORE_NAMES:
            rows = [(path.name.rsplit(BAK_MARK, 1)[-1], path)
                    for path in self.data_dir.glob(f"{name}{BAK_MARK}*")]
            usable = sorted((tail, path) for tail, path in rows if STAMP_RE.match(tail))
            if usable:
                out[name] = usable
        return out

    def _choose(self, scan: dict, stamp: str) -> dict:
        """每个文件取 <= T 的最近一份；同秒多份按 tail 取最大（毫秒 / 序号）。"""
        chosen = {}
        for name, rows in scan.items():
            usable = [(tail, path) for tail, path in rows if tail[:STAMP_LEN] <= stamp]
            if usable:
                chosen[name] = max(usable, key=lambda row: row[0])[1]
        return chosen

    def _point(self, scan: dict, sec: str) -> dict:
        chosen = self._choose(scan, sec)
        in_sec = sum(1 for rows in scan.values()
                     for tail, _ in rows if tail[:STAMP_LEN] == sec)
        return {
            "stamp": sec,
            "at": _display(sec),
            "files": len(chosen),
            "in_sec": in_sec,
            "bytes": sum(_size(path) for path in chosen.values()),
            "core": all(name in chosen for name in CORE_NAMES),
        }


def _core_stamps(scan: dict) -> set:
    """核心两份同一秒都有副本的时刻——整库恢复的最小可行单位。"""
    stamps = None
    for name in CORE_NAMES:
        rows = {tail[:STAMP_LEN] for tail, _ in scan.get(name, [])}
        stamps = rows if stamps is None else stamps & rows
    return stamps or set()


def _read_json(path: Path):
    try:
        return json.loads(path.read_text("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(STORE_FAILED, f"快照 {path.name} 不是合法 JSON：{exc}") from exc


def _display(stamp: str) -> str:
    try:
        return datetime.strptime(stamp, STAMP_FMT).strftime(DISPLAY_FMT)
    except ValueError:
        return stamp


def _check_optional(docs: dict) -> None:
    """与核心备份同一把尺：起始页 / 漫游配置的形状不对就整包拒绝。

    这里以前只判「是不是对象」，于是 `{"apps": {}}` 这种装回去会开成空白页的
    快照照样能恢复。形状规则只写一份，写包侧、导包侧、快照侧共用。
    """
    for name in OPTIONAL_NAMES:
        if name in docs:
            problem = optional_problem(name, docs[name])
            if problem:
                raise AppError(STORE_FAILED, f"快照 {problem}")


def _size(path: Path) -> int:
    """盘点期间轮转可能已经把这份 .bak 删了：读不到按 0 字节算，不让整张列表报错。"""
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _check_encryption(garden: dict, contents: dict) -> None:
    """garden 的加密标记与正文密文标记必须逐节点一致。

    只恢复其中一份（或两份来自不同时点）会让解锁后读到明文 / 密文错配，
    这类损坏比丢一次编辑更麻烦，所以宁可整包拒绝。
    """
    ids = {int(n["id"]) for n in garden.get("nodes", [])
           if n.get("is_encrypted") and str(n.get("id", "")).isdigit()}
    for key, value in contents.items():
        if not isinstance(value, dict):
            continue
        try:
            node_id = int(key)
        except (TypeError, ValueError):
            continue
        if bool(value.get("e")) != (node_id in ids):
            raise AppError(STORE_FAILED, "快照里的加密标记与节点不一致，拒绝恢复")
