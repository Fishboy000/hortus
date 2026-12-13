"""音乐扫描：遍历用户给定目录，用 tinytag 只读音频元数据建索引。

只读，不写文件、不改标签。扫描目录是用户自定的本机路径，越界风险不在本层——
本层只按传入目录扫；播放时的路径校验在 service 层做（文件必须仍落在登记的目录内）。
tinytag 缺失或单个文件读坏都跳过，不让一首坏歌拖垮整次扫描。
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.core.music_rules import MAX_TRACKS, stable_id, suffix_ok

logger = logging.getLogger(__name__)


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


def _row(path: Path, root: Path) -> dict | None:
    try:
        rel = path.relative_to(root).as_posix()
        size = path.stat().st_size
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
        "size": size,
    }


def _scan_root(root: Path, tracks: list[dict], seen: set[str]) -> tuple[int, bool]:
    """扫一个已确认存在的根目录 → (跳过的目录数, 是否到达曲目上限)。

    拆出来只为让 `scan_dirs` 的循环读起来是「目录 → 文件」两层；上限短路仍
    按原语义在最内层立刻返回，不再看后面的文件或目录。
    """
    try:
        paths = sorted(root.rglob("*"))
    except (OSError, ValueError) as exc:
        logger.warning("音乐目录读取失败 %s：%s", root, exc)
        return 1, False
    for path in paths:
        if len(tracks) >= MAX_TRACKS:
            return 0, True
        try:
            readable_file = path.is_file()
        except (OSError, ValueError):
            readable_file = False
        if not readable_file or not suffix_ok(path.name):
            continue
        row = _row(path, root)
        if row is None or row["id"] in seen:
            continue
        seen.add(row["id"])
        tracks.append(row)
    return 0, False


def scan_dirs(dirs: list[str]) -> tuple[list[dict], int]:
    """扫所有登记目录 → (曲条目列表, 跳过的目录数)。同名 id 以先扫到的为准。"""
    tracks: list[dict] = []
    seen: set[str] = set()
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
        extra, full = _scan_root(root, tracks, seen)
        skipped += extra
        if full:
            return tracks, skipped
    return tracks, skipped
