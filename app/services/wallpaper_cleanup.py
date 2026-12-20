"""未引用壁纸归档：把 startpage.json 不再引用的旧壁纸移到备份目录，不直接删除。

只移不删：目标在 `backups/wallpapers_archive_<时间>/`（重名自动加序号），
原文件名保留；`startpage.json` 当前壁纸和背景列表引用的文件、点开头的临时文件、
不在壁纸后缀白名单里的文件一律不碰。归档失败只记入结果，不影响其余文件。
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from pathlib import Path

from app.config import CONFIG

logger = logging.getLogger(__name__)
_LOCK = threading.Lock()


def _add_ref(names: set[str], value) -> None:
    text = str(value or "").strip()
    if text:
        names.add(text)


def _add_bg_refs(names: set[str], items) -> None:
    if not isinstance(items, (list, tuple)):
        return
    for item in items:
        if isinstance(item, dict):
            _add_ref(names, item.get("file"))


def _referenced(data: dict) -> set[str]:
    names: set[str] = set()
    wall = data.get("wallpaper")
    if isinstance(wall, dict):
        _add_ref(names, wall.get("file"))
    _add_bg_refs(names, data.get("backgrounds"))
    return names


def _eligible(path: Path, referenced: set[str], suffixes: set[str]) -> bool:
    if path.name.startswith(".") or path.name in referenced:
        return False
    if path.suffix.lower() not in suffixes:
        return False
    try:
        return path.is_file()
    except OSError:
        return False


def _unreferenced(folder: Path, referenced: set[str], suffixes: set[str]) -> list[Path]:
    if not folder.is_dir():
        return []
    picked = [p for p in folder.iterdir() if _eligible(p, referenced, suffixes)]
    picked.sort(key=lambda p: p.name)
    return picked


def _unique_dir(root: Path, base: str) -> Path:
    target = root / base
    seq = 2
    while target.exists():
        target = root / f"{base}_{seq}"
        seq += 1
    return target


def _unique_file(folder: Path, name: str) -> Path:
    target = folder / name
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    seq = 2
    while True:
        candidate = folder / f"{stem}_{seq}{suffix}"
        if not candidate.exists():
            return candidate
        seq += 1


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _dry_result(paths: list[Path], out: dict) -> dict:
    for path in paths:
        size = _file_size(path)
        out["before_bytes"] += size
        out["moved"].append({"name": path.name, "bytes": size})
    return out


def _move_all(paths: list[Path], target: Path, out: dict) -> None:
    for path in paths:
        size = _file_size(path)
        out["before_bytes"] += size
        dest = _unique_file(target, path.name)
        try:
            shutil.move(str(path), str(dest))
        except OSError as exc:
            out["failed"].append({"name": path.name, "reason": str(exc)})
            continue
        out["moved"].append({"name": path.name, "bytes": size, "to": dest.name})
        out["moved_bytes"] += size


def _make_target(root: Path, stamp: str, paths: list[Path], out: dict) -> Path | None:
    target = _unique_dir(root, f"wallpapers_archive_{stamp}")
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        for path in paths:
            out["failed"].append({"name": path.name, "reason": str(exc)})
        return None
    out["archive_dir"] = str(target)
    return target


def _options(options) -> tuple[bool, str, set[str]]:
    opts = options if isinstance(options, dict) else {}
    stamp = str(opts.get("stamp") or time.strftime("%Y%m%d_%H%M%S"))
    suffixes = opts.get("suffixes")
    if suffixes is None:
        suffixes = CONFIG["startpage_wallpaper_suffixes"]
    return opts.get("dry_run") is True, stamp, {
        str(s).lower() for s in suffixes}


def archive_unreferenced(store, folder: Path | str, backups_dir: Path | str,
                         options: dict | None = None) -> dict:
    """归档未被 startpage.json 引用的壁纸；options: dry_run / stamp / suffixes。"""
    dry_run, stamp, suffixes = _options(options)
    with _LOCK:
        referenced = _referenced(store.read())
        paths = _unreferenced(Path(folder), referenced, suffixes)
        out = {"dry_run": dry_run, "scanned": len(paths), "referenced": len(referenced),
               "archive_dir": "", "moved": [], "failed": [],
               "before_bytes": 0, "moved_bytes": 0}
        if dry_run:
            return _dry_result(paths, out)
        if not paths:
            return out
        target = _make_target(Path(backups_dir), stamp, paths, out)
        if target is None:
            return out
        _move_all(paths, target, out)
        if out["moved"]:
            logger.info("未引用壁纸归档 %d 份 / %d 字节 → %s",
                        len(out["moved"]), out["moved_bytes"], target)
        return out