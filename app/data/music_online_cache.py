"""在线歌单详情的本地旁路缓存：内存 + data/music_online_cache.json。

只缓存已经清洗过的歌单信息和曲目行，损坏或类型不对的条目直接丢弃；
写盘是可重建缓存，失败只记日志不影响主流程。条目按最近访问排序并封顶，
过期判断与后台刷新在 services/music_online_loader.py。
"""

from __future__ import annotations

import copy
import logging
import math
import threading
import time
from pathlib import Path

from app.core.music_online import (MAX_SNAPSHOT_TRACKS, clean_playlist_meta,
                                   clean_search_songs, is_playlist_id)
from app.data.json_store import atomic_write, load_json

logger = logging.getLogger(__name__)

CACHE_VERSION = 1
CACHE_MAX_ENTRIES = 30
# 单张对齐固定快照上限，避免打开过长歌单后再固定 / 走缓存少曲；
# 总曲目数另有预算，防止 30 张 2000 首把缓存文件撑到几十 MB。
MAX_CACHE_TRACKS = MAX_SNAPSHOT_TRACKS
CACHE_MAX_TRACKS_TOTAL = 8000


def _text(value) -> str:
    return value[:500] if isinstance(value, str) else ""


def _duration(value) -> float:
    try:
        num = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return round(max(num, 0.0), 1) if math.isfinite(num) else 0.0


def _clean_stored_row(raw) -> dict | None:
    """磁盘上已经是清洗后的播放行，按同样的字段再校验一遍，坏行直接丢。"""
    if not isinstance(raw, dict):
        return None
    oid = raw.get("online_id")
    if not isinstance(oid, str) or not oid or len(oid) > 80:
        return None
    fee = raw.get("fee")
    if not isinstance(fee, (int, float)) or isinstance(fee, bool):
        fee = None
    return {"online_id": oid, "platform": _text(raw.get("platform")) or "wy",
            "songid": _text(raw.get("songid")), "title": _text(raw.get("title")),
            "artist": _text(raw.get("artist")), "album": _text(raw.get("album")),
            "cover": _text(raw.get("cover")), "duration": _duration(raw.get("duration")),
            "fee": fee}


def _is_stamp(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _clean_stored_rows(tracks) -> list[dict]:
    if not isinstance(tracks, list):
        return []
    clean = (_clean_stored_row(t) for t in tracks)
    return [row for row in clean if row][:MAX_CACHE_TRACKS]


def _clean_entry(pid: str, raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    meta = clean_playlist_meta(raw.get("playlist") if isinstance(raw.get("playlist"), dict) else {})
    meta["playlist_id"] = pid
    rows = _clean_stored_rows(raw.get("tracks"))
    at = raw.get("at")
    if not rows or not _is_stamp(at):
        return None
    entry = {"playlist": meta, "tracks": rows, "at": at}
    if _is_stamp(raw.get("touched")):
        entry["touched"] = raw["touched"]
    return entry


def _clean_put_rows(tracks) -> list[dict]:
    if not isinstance(tracks, list):
        return []
    rows = []
    for track in tracks[:MAX_CACHE_TRACKS]:
        if isinstance(track, dict) and track.get("online_id"):
            row = _clean_stored_row(track)
        else:
            row = (clean_search_songs([track]) or [None])[0]
        if row:
            rows.append(row)
    return rows


def _stamp_of(key: str, items: dict[str, dict]) -> int:
    entry = items[key]
    return entry.get("touched") or entry["at"]


def _prune_lru(items: dict[str, dict]) -> None:
    """按最近访问先砍条目数，再按总曲目预算从最旧开始淘汰；最新一条始终保留。"""
    if len(items) > CACHE_MAX_ENTRIES:
        oldest = sorted(items, key=lambda k: _stamp_of(k, items))
        for key in oldest[:len(items) - CACHE_MAX_ENTRIES]:
            items.pop(key, None)
    total = sum(len(entry.get("tracks") or []) for entry in items.values())
    while len(items) > 1 and total > CACHE_MAX_TRACKS_TOTAL:
        key = min(items, key=lambda k: _stamp_of(k, items))
        total -= len(items[key].get("tracks") or [])
        items.pop(key, None)


class PlaylistCache:
    """线程安全的内存缓存；第一次访问时才读盘，写入后整份原子落盘。"""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._items: dict[str, dict] | None = None

    def _load(self) -> dict[str, dict]:
        if self._items is not None:
            return self._items
        items: dict[str, dict] = {}
        try:
            raw = load_json(self.path, None)
        except Exception as exc:                       # noqa: BLE001 - 坏缓存当没有
            logger.warning("在线歌单缓存读取失败，忽略重建：%s", exc)
            raw = None
        if isinstance(raw, dict) and isinstance(raw.get("items"), dict):
            for pid, value in raw["items"].items():
                if not is_playlist_id(pid):
                    continue
                entry = _clean_entry(pid, value)
                if entry is not None:
                    items[pid] = entry
        self._items = items
        return items

    def get(self, pid: str) -> dict | None:
        with self._lock:
            entry = self._load().get(pid)
            return copy.deepcopy(entry) if entry is not None else None

    def _save(self, items: dict[str, dict]) -> None:
        payload = {"version": CACHE_VERSION, "items": items}
        try:
            atomic_write(self.path, payload, backup_keep=0, durable=False)
        except Exception as exc:                       # noqa: BLE001 - 缓存写失败不影响主流程
            logger.warning("在线歌单缓存写入失败：%s", exc)

    def put(self, pid: str, meta: dict, tracks: list[dict], now: int | None = None) -> None:
        rows = _clean_put_rows(tracks)
        if not is_playlist_id(pid) or not rows:
            return
        at = int(now if now is not None else time.time() * 1000)
        clean_meta = clean_playlist_meta(meta)
        clean_meta["playlist_id"] = pid
        entry = {"playlist": clean_meta, "tracks": rows, "at": at, "touched": at}
        with self._lock:
            items = self._load()
            items[pid] = entry
            _prune_lru(items)
            snapshot = copy.deepcopy(items)
        self._save(snapshot)

    def touch(self, pid: str, now: int | None = None) -> None:
        """命中时更新最近使用时间，供 LRU 淘汰参考，不每次命中都写盘。"""
        at = int(now if now is not None else time.time() * 1000)
        with self._lock:
            entry = self._load().get(pid)
            if entry is not None:
                entry["touched"] = at