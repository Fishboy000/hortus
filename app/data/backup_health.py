"""备份列表的体检：每份包「现在还能不能恢复」。

只读，一个字节都不写。结果按「自己的名字 + 大小 + mtime」缓存，再用整个备份目录的
签名兜底失效——一份增量能不能恢复还取决于**别的包**在不在：删掉或改名基点后缓存不
失效，列表会继续显示「可恢复」，点下去才报错。这类谎报比慢一点糟糕得多。

拆分自 services/backup_service：那是编排层，体检是纯读逻辑，放在 data 层更合身，
也让 service 回到红线以内。
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from app.data.backup_chain import plan_snapshot
from app.data.backup_snapshot import read_manifest
from app.errors import AppError

logger = logging.getLogger(__name__)

KIND_LABELS = {"core": "核心", "full": "全量", "incr": "增量"}
STAMP_FMT = "%Y%m%d_%H%M%S"
DISPLAY_FMT = "%Y-%m-%d %H:%M:%S"
STAMP_LEN = len("20261030_120000")
BLANK = {"problem": "", "unsourced": 0, "mismatched": 0, "note": ""}


def parse_backup_name(stem: str) -> tuple[str, str]:
    """core_20261030_120000 → ("core", "2026-10-30 12:00:00")；认不出就退到文件 mtime。"""
    kind, _, stamp = stem.partition("_")
    if kind not in KIND_LABELS:
        return "other", ""
    try:
        at = datetime.strptime(stamp[:STAMP_LEN], STAMP_FMT).strftime(DISPLAY_FMT)
    except ValueError:
        return kind, ""
    return kind, at


def seq_suffix(stem: str) -> int:
    """时间戳后的同秒序号：core_20261030_120000 → 1，core_20261030_120000_7 → 7。"""
    tail = stem.partition("_")[2][STAMP_LEN:]
    return int(tail[1:]) if tail.startswith("_") and tail[1:].isdigit() else 1


class HealthCache:
    """体检结果缓存 + 目录签名失效；`inspect` 返回 problem / unsourced / mismatched / note。"""

    def __init__(self, backups_dir):
        self.backups_dir = Path(backups_dir)
        self._cache: dict[tuple, dict] = {}
        self._sig: tuple = ()

    def sync(self) -> None:
        """备份目录变过（删 / 改名 / 新增 / 被外部动过）就清空缓存。"""
        sig = []
        paths = list(self.backups_dir.glob("*.zip")) if self.backups_dir.is_dir() else []
        for path in paths:
            try:
                info = path.stat()
            except OSError:
                continue
            sig.append((path.name, info.st_size, info.st_mtime_ns))
        sig = tuple(sorted(sig))
        if sig != self._sig:
            self._sig = sig
            self._cache = {}

    def inspect(self, name: str) -> dict:
        """体检一份备份：核心包自包含；全量 / 增量沿链验；别的 zip 只验清单。

        `unsourced` 是链上找不到原件的附件数，`mismatched` 是其中「找到了但字节数与
        索引不符」的份额——两种都还原不出完整文件夹，但导回当前库可能还行。
        `note` 不拦操作，只提醒（文件名不合规的包）。
        """
        path = self.backups_dir / name
        try:
            info = path.stat() if path.is_file() else None
        except OSError:
            info = None
        if not info:
            return {**BLANK, "problem": "备份文件不在了"}
        kind = parse_backup_name(Path(name).stem)[0]
        if kind == "other":
            return self._stray(path)
        key = (name, info.st_size, info.st_mtime_ns)
        if key not in self._cache:
            self._cache[key] = self._probe(name) if kind in ("full", "incr") else dict(BLANK)
        return self._cache[key]

    def _probe(self, name: str) -> dict:
        """沿链规划一次，把「缺件 / 字节不符」摊成可读数字。"""
        try:
            plan = plan_snapshot(self.backups_dir, name)
        except AppError as exc:
            return {**BLANK, "problem": exc.message}
        except Exception as exc:                    # noqa: BLE001 - 体检不能把列表本身打挂
            return {**BLANK, "problem": f"读取失败：{exc}"}
        return {**BLANK, "unsourced": len(plan["unsourced"]),
                "mismatched": len(plan["mismatched"])}

    @staticmethod
    def _stray(path: Path) -> dict:
        """文件名不合规的 zip：能读出清单就当「单独可用、但不进增量链」。

        被手工改名过的包仍可能是唯一的救命存档（上一轮的 `unique_xxx.zip` 就是），
        所以只提醒、不禁用；真正决定能不能恢复的是 BackupService._manifest_kind。
        """
        try:
            manifest = read_manifest(path)
        except AppError as exc:
            return {**BLANK, "problem": f"不是本程序的备份包：{exc.message}"}
        kind = manifest.get("kind")
        if kind not in KIND_LABELS:
            return {**BLANK, "problem": f"备份清单里的类型不认识：{kind!r}"}
        return {**BLANK, "manifest_kind": kind,
                "note": "文件名不是本程序生成的备份名：可以单独恢复，但不会参与"
                        "增量链（增量只认 core_ / full_ / incr_ + 时间戳）"}
