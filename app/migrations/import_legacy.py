"""旧数据一次性导入：把 digital_garden/data 的副本拷进当前库的 data。

刻意**只拷不迁**：原数据保持不动，新项目用副本验证。
确认新架构跑通后再决定是否切换数据源（改 config 的 data_dir 一处即可）。

开源 / 干净安装下没有 legacy 目录：此时不报错，直接初始化一份空库骨架，
让应用从空数据开始跑（GardenStore.load 对缺文件也回落空字典）。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)
FILES = ("garden.json", "node_contents.json")
EMPTY = {"garden.json": {"nodes": []}, "node_contents.json": {}}


def _write_empty(path: Path, payload: dict[str, Any]) -> None:
    """只写首次初始化的空骨架；不 import data 层（migrations 不许反向依赖 data）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.stem + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:                                     # noqa: BLE001 - 清理临时文件后抛出
        tmp.unlink(missing_ok=True)
        raise


def _has_content_shards(target_dir: Path) -> bool:
    """已经迁到 storage v2 时，不要再造一个空的旧正文文件。

    只看 `contents/index.json` 不够：索引可重建，正文分片还在就不能当空库。
    """
    root = Path(target_dir) / "contents"
    if not root.is_dir():
        return False
    if (root / "index.json").is_file():
        return True
    return any(root.rglob("*.md")) or any(root.rglob("*.enc"))


def _copy_content_shards(legacy: Path | None, target: Path) -> bool:
    """把 storage v2 的正文分片整目录复制过去。

    只在源有分片、目标还没有分片时动手。以前只拷 garden.json，随后给
    node_contents.json 写空骨架；用户看到的是「节点都在，正文全空」。
    """
    if legacy is None or not _has_content_shards(legacy) or _has_content_shards(target):
        return False
    src = legacy / "contents"
    if not src.is_dir():
        return False
    shutil.copytree(src, target / "contents", dirs_exist_ok=True)
    logger.info("已导入 contents/（正文分片）")
    return True


def import_if_missing(legacy_dir: Path | None, target_dir: Path) -> bool:
    """目标缺失时从旧目录导入；旧目录不存在则初始化空库。返回是否发生了导入。"""
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    legacy = Path(legacy_dir) if legacy_dir else None
    copied = 1 if _copy_content_shards(legacy, target_dir) else 0
    for name in FILES:
        dst = target_dir / name
        if dst.exists():
            continue
        if name == "node_contents.json" and _has_content_shards(target_dir):
            continue
        src = legacy / name if legacy is not None else None
        if src is not None and src.exists():
            shutil.copy2(src, dst)
            copied += 1
            logger.info("已导入 %s（%d KB）", name, dst.stat().st_size // 1024)
        else:
            # 空库骨架原子落盘，避免后续写流程碰到「文件不存在」的分支；
            # 首次初始化不产生 .bak。
            _write_empty(dst, EMPTY[name])
            logger.info("旧数据缺失，已初始化空库 %s", dst)
    return copied > 0


def import_from(legacy_dir: Path, target_dir: Path, overwrite: bool = False) -> int:
    """显式导入（overwrite=True 时覆盖）。返回拷贝数。"""
    target_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    if _has_content_shards(legacy_dir) and (
            overwrite or not _has_content_shards(target_dir)):
        shutil.copytree(legacy_dir / "contents", target_dir / "contents",
                        dirs_exist_ok=True)
        count += 1
        logger.info("已导入 contents/（正文分片）")
    for name in FILES:
        if name == "node_contents.json" and _has_content_shards(target_dir):
            continue
        src, dst = Path(legacy_dir) / name, Path(target_dir) / name
        if not src.exists() or (dst.exists() and not overwrite):
            continue
        shutil.copy2(src, dst)
        count += 1
        logger.info("已导入 %s", name)
    return count
