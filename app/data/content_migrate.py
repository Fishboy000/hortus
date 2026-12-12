"""旧 JSON → 分片正文的迁移实现（从 content_files 拆出，控主文件体量）。

对外入口仍是 `content_files.migrate()`；这里只负责「读旧库、建新目录、校验、
换名」四步，路径与索引格式的定义留在 content_files。
"""

from __future__ import annotations

import json
import hashlib
import logging
import os
from datetime import datetime
from pathlib import Path

from app.data import content_files
from app.data.content_files import STAMP_FMT, VERSION

logger = logging.getLogger(__name__)


def migrate(data_dir: Path | str, apply: bool = True,
            legacy_name: str = "node_contents.json") -> dict:
    """旧 JSON → 分片。默认真迁移；apply=False 只盘点不写盘。

    先在新目录里写完、逐篇 sha256 比对，全部通过后才换名；旧 JSON 改名留档，
    任何一步失败都不动现有文件。
    """
    data_dir = Path(data_dir)
    legacy_path = data_dir / legacy_name
    if not legacy_path.is_file():
        raise FileNotFoundError(f"找不到旧正文文件：{legacy_path}")
    legacy, version, rows, stamps = _load_legacy(data_dir, legacy_path)
    plan = _plan(rows, version)
    if not apply:
        return {**plan, "applied": False}

    stamp = datetime.now().strftime(STAMP_FMT)
    root = content_files.root_of(data_dir)
    build = content_files._unique_path(data_dir / f".contents-build-{stamp}")
    content_files._remove_dir(build)
    try:
        items = _build_tree(build, rows, stamps)
        content_files.write_index(build, items, version)
        bad = _verify(build, items, rows)
        if bad:
            raise ValueError(f"迁移校验失败 {bad} 篇，已中止")
        _install(data_dir, root, build, legacy_path, stamp)
    except Exception:
        content_files._remove_dir(build)
        raise
    logger.info("正文已迁移到分片存储：%d 篇 / %d 字符", len(rows), plan["chars"])
    return {**plan, "applied": True, "stamp": stamp}


def _load_legacy(data_dir: Path, legacy_path: Path):
    legacy = json.loads(legacy_path.read_text(encoding="utf-8-sig"))
    version = int(legacy.get("_version", VERSION) or VERSION)
    rows = {str(int(k)): v for k, v in legacy.items() if str(k).isdigit()}
    return legacy, version, rows, _garden_stamps(data_dir)


def _garden_stamps(data_dir: Path) -> dict:
    garden_path = data_dir / "garden.json"
    if not garden_path.is_file():
        return {}
    try:
        garden = json.loads(garden_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return {str(n.get("id")): str(n.get("updated_at") or "")
            for n in garden.get("nodes", []) if isinstance(n, dict)}


def _plan(rows: dict, version: int) -> dict:
    total = sum(len(_legacy_parts(v)[0]) for v in rows.values())
    return {"files": len(rows), "chars": total,
            "encrypted": sum(1 for v in rows.values() if _legacy_parts(v)[1]),
            "version": version}


def _build_tree(build: Path, rows: dict, stamps: dict) -> dict:
    items = {}
    for key, rec in rows.items():
        text, enc = _legacy_parts(rec)
        meta = content_files.write_one(build, items, int(key), text, enc)
        stamp = stamps.get(key) or (str(rec.get("u") or "")
                                    if isinstance(rec, dict) else "")
        if stamp:
            meta["u"] = stamp
    return items


def _install(data_dir: Path, root: Path, build: Path,
             legacy_path: Path, stamp: str) -> None:
    if root.exists():
        root.rename(content_files._unique_path(data_dir / f"contents.old-{stamp}"))
    os.replace(build, root)
    legacy_path.rename(
        content_files._unique_path(data_dir / f"node_contents.legacy-{stamp}.json"))


def _verify(root: Path, items: dict, rows: dict) -> int:
    """逐篇比对原文与 hash；返回不合格篇数。"""
    bad = 0
    for key, meta in items.items():
        path = content_files.record_path(root, int(key), bool(meta.get("e")))
        try:
            text = content_files.read_text(path)
        except OSError:
            bad += 1
            continue
        if (text != _legacy_parts(rows[key])[0]
                or hashlib.sha256(
                    text.encode("utf-8")).hexdigest() != meta.get("h")):
            bad += 1
    return bad


def _legacy_parts(rec) -> tuple[str, bool]:
    """旧库记录 → (正文, 是否密文)；兼容 `{"c","e"}` 与极老的纯字符串。"""
    if isinstance(rec, dict):
        return str(rec.get("c") or ""), bool(rec.get("e"))
    return str(rec or ""), False
