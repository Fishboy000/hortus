"""音乐扫描：遍历用户给定目录，用 tinytag 只读音频元数据建索引。

只读，不写文件、不改标签。扫描目录是用户自定的本机路径，越界风险不在本层——
本层只按传入目录扫；播放时的路径校验在 service 层做（文件必须仍落在登记的目录内）。
tinytag 缺失或单个文件读坏都跳过，不让一首坏歌拖垮整次扫描。

2026-12-14：改成增量扫描。
- 遍历用 os.scandir 递归，不 follow 符号链接目录（防环），不再 rglob + sorted 全量
  路径进内存再排一遍。
- 每条索引记 size + mtime；上一轮同 size 同 mtime 的行直接复用，不再开文件读标签。
  实测 780 首冷扫 3.0s，热扫（全部命中复用）只花遍历目录的时间。
- progress(done, total) 在收集完文件后按已处理数回调，供接口报进度。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from app.core.music_rules import (MAX_TRACKS, playable, stable_id,
                                  suffix_ok)

logger = logging.getLogger(__name__)

MTIME_EPS = 0.001           # 文件系统时间戳精度不一，留 1ms 容差


def _meta(path: Path) -> dict:
    """读一首歌的元数据。失败返回空串，调用方照样建索引（回退显示文件名）。"""
    try:
        from tinytag import TinyTag
        tag = TinyTag.get(str(path))
        return {
            "title": (tag.title or "").strip(),
            "artist": (tag.artist or "").strip(),
            "album": (tag.album or "").strip(),
            "duration": tag.duration or 0.0,
        }
    except Exception as exc:                       # noqa: BLE001 - 坏标签/冷门格式跳过元数据
        logger.debug("音乐元数据读取失败 %s：%s", path.name, exc)
        return {"title": "", "artist": "", "album": "", "duration": 0.0}


def _stem(path: Path) -> str:
    """无标签时的显示名：文件名去后缀。"""
    return path.stem


def _is_dir(root: Path) -> bool:
    """路径失效 / 换账号无权限都按「不在」处理，别把异常冒泡成 500。"""
    try:
        return root.is_dir()
    except (OSError, ValueError):
        return False


def _row(path: Path, root: Path, rel: str, stat: os.stat_result | None = None) -> dict | None:
    """一条索引。stat 由遍历时给出，省一次系统调用。"""
    try:
        if stat is None:
            stat = path.stat()
        rel = rel or path.relative_to(root).as_posix()
    except (ValueError, OSError):
        return None
    info = _meta(path)
    return {
        "id": stable_id(rel),
        "dir": str(root),
        "rel": rel,
        "title": info["title"] or _stem(path),
        "artist": info["artist"],
        "album": info["album"],
        "duration": round(float(info["duration"] or 0), 1),
        "size": int(stat.st_size),
        "mtime": round(float(stat.st_mtime), 3),
        "playable": playable(rel),
    }


def _reusable(prev: dict | None, stat: os.stat_result) -> dict | None:
    """上一轮的行能不能直接复用：路径没变（id 相同）、大小与 mtime 都没变即可。

    mtime 为 0 的是老版本索引（那时没记时间），当作不可复用，重读一次补上。
    """
    if not prev:
        return None
    try:
        same_size = int(prev.get("size") or -1) == int(stat.st_size)
        prev_mtime = float(prev.get("mtime") or 0)
    except (TypeError, ValueError):
        return None
    if not same_size or prev_mtime <= 0:
        return None
    if abs(prev_mtime - float(stat.st_mtime)) > MTIME_EPS:
        return None
    return dict(prev)


def _classify(entry) -> tuple[str, os.stat_result | None]:
    """目录项分类：普通目录 / 音频文件 / 其它。两段 try 是为了不把异常当控制流。"""
    try:
        if entry.is_dir(follow_symlinks=False):
            return "dir", None
    except OSError:
        return "", None
    try:
        if entry.is_file() and suffix_ok(entry.name):
            return "file", entry.stat()
    except OSError:
        return "", None
    return "", None


def _scan_dir(current: Path, out: list[tuple[Path, os.stat_result]]) -> list[Path] | None:
    """读一层目录：音频文件进 out，子目录返回给调用方继续压栈。打不开返回 None。"""
    try:
        entries = list(os.scandir(current))
    except (OSError, ValueError) as exc:
        logger.warning("音乐目录读取失败 %s：%s", current, exc)
        return None
    children: list[Path] = []
    for entry in entries:
        kind, stat = _classify(entry)
        if kind == "dir":
            children.append(Path(entry.path))
        elif kind == "file":
            out.append((Path(entry.path), stat))
    return children


def _walk(root: Path, out: list[tuple[Path, os.stat_result]]) -> int:
    """遍历一个根目录，把音频文件收进 out；返回打不开的目录数。"""
    skipped = 0
    stack = [root]
    while stack:
        children = _scan_dir(stack.pop(), out)
        if children is None:
            skipped += 1
            continue
        stack.extend(children)
    return skipped


def _collect(dirs: list[str]) -> tuple[list[tuple[Path, Path, os.stat_result]], int]:
    """所有登记目录 → [(文件, 根目录, stat)]，按 (根, 相对路径) 排序保证索引顺序稳定。"""
    found: list[tuple[Path, Path, os.stat_result]] = []
    skipped = 0
    for raw in dirs:
        try:
            root = Path(raw)
        except (OSError, ValueError):
            skipped += 1
            continue
        if not _is_dir(root):
            skipped += 1
            continue
        files: list[tuple[Path, os.stat_result]] = []
        skipped += _walk(root, files)
        for path, stat in files:
            found.append((path, root, stat))
    found.sort(key=lambda item: (str(item[1]), item[0].relative_to(item[1]).as_posix().lower()))
    return found, skipped


def row_for(path: Path, root: Path) -> dict | None:
    """单文件建一条索引（在线入库用：下完直接收这一首，不必重扫整库）。"""
    try:
        rel = path.relative_to(root).as_posix()
    except ValueError:
        return None
    return _row(path, root, rel)


def _index_entry(old: dict, path: Path, root: Path, stat) -> tuple[dict | None, bool]:
    """单个文件的索引行 → (row, 是否复用旧行)。路径拼不出或读元数据失败给 None。"""
    try:
        rel = path.relative_to(root).as_posix()
    except ValueError:
        return None, False
    prev = old.get(stable_id(rel))
    row = _reusable(prev, stat)
    if row is not None:
        return row, True
    return _row(path, root, rel, stat), False


def _previous_map(previous: list[dict] | None) -> dict:
    return {row.get("id"): row for row in (previous or [])
            if isinstance(row, dict) and row.get("id")}


def _index_all(files: list, old: dict, progress, total: int):
    """逐文件建索引 → (tracks, seen, reused, added)。触顶即停。"""
    tracks: list[dict] = []
    seen: set[str] = set()
    reused = 0
    added = 0
    for path, root, stat in files:
        if len(tracks) >= MAX_TRACKS:
            break
        row, reused_this = _index_entry(old, path, root, stat)
        if row is None or row["id"] in seen:
            continue
        seen.add(row["id"])
        tracks.append(row)
        reused += 1 if reused_this else 0
        added += 0 if reused_this else 1
        if progress and len(tracks) % 50 == 0:
            progress(len(tracks), total)
    return tracks, seen, reused, added


def scan_dirs(dirs: list[str], previous: list[dict] | None = None,
              progress=None, stats: dict | None = None) -> tuple[list[dict], int]:
    """扫所有登记目录 → (曲条目列表, 跳过的目录数)。

    previous 是上一轮的曲库：同 id 且 size/mtime 未变的行直接复用，不再读标签。
    统计写进 stats（若是 dict）：total / reused / added / removed。
    """
    old = _previous_map(previous)
    files, skipped = _collect(dirs)
    total = min(len(files), MAX_TRACKS)
    if progress:
        progress(0, total)
    tracks, seen, reused, added = _index_all(files, old, progress, total)
    if progress:
        progress(len(tracks), total)
    if stats is not None:
        # 触顶时这一轮根本没看完，removed 无从判断：报 0 而不是「总数 - 收录数」，
        # 否则 2 万上限一撞上就虚报几万首被删。
        capped = len(files) > MAX_TRACKS
        stats.update({
            "total": len(tracks), "reused": reused, "added": added,
            "removed": 0 if capped else len({k for k in old if k not in seen}),
        })
    return tracks, skipped