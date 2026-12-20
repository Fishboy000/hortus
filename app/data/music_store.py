"""读写 data/music.json：曲库索引 / 扫描目录 / 歌单。

独立成文件而非并进 garden.json：曲库和歌单会频繁写（重扫、加歌、拖动排序），
并进整库会每次触发 700KB 主库原子写 + .bak 快照轮转，把有价值的节点历史冲掉。
形状安全在这一层（类型不对回落默认），业务规则在 services/music_service.py。

2026-12-14：加进程内 RLock 与解析缓存。
- 锁：此前「读 → 改 → 写」的原子性靠 Api.invoke 持有的整库锁顺带保证，数据层自己
  没有约束；任何绕过 invoke 的调用方（后台任务 / 新传输层）都会丢更新。现在写路径
  统一走 transaction()，保证落盘的是「基于最新数据改完」的结果。
- 缓存：原来每个请求（含每次 /music/<id> 流请求）都重解析整份 JSON 并清洗，
  2 万首实测 97ms/次。缓存按 (mtime_ns, size) 失效，外部改文件也能感知。
"""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from pathlib import Path

from app.core.music_online import (MAX_ONLINE_TRACKS, MAX_PINNED_PLAYLISTS,
                                   clean_online_meta, clean_pinned_playlist)
from app.core.music_rules import (MAX_PLAYLISTS, MAX_TRACKS, VERSION,
                                  clean_history, clean_playlist,
                                  clean_settings, clean_track,
                                  default_data, ensure_favorite)
from app.data.json_store import atomic_write, load_json, quarantine_corrupt

logger = logging.getLogger(__name__)


def _clean_dirs(raw: dict) -> list[str]:
    return [str(d) for d in raw.get("dirs") or [] if isinstance(d, str) and d][:MAX_TRACKS]


def _clean_list(raw: dict, key: str, limit: int, fn) -> list[dict]:
    value = raw.get(key)
    items = value[:limit] if isinstance(value, list) else []
    return [out for out in (fn(x) for x in items) if out is not None]


def _clean_pinned_list(raw: dict) -> list[dict]:
    """固定在线歌单：坏条目跳过、同一歌单 id 只留第一条、总量夹到上限。"""
    value = raw.get("online_playlists")
    if not isinstance(value, list):
        return []
    out, seen = [], set()
    for item in (clean_pinned_playlist(x) for x in value):
        if item is None or item["id"] in seen:
            continue
        seen.add(item["id"])
        out.append(item)
        if len(out) >= MAX_PINNED_PLAYLISTS:
            break
    return out


def _clean_online_tracks(raw) -> dict:
    """在线收藏元数据：键与记录里的 id 必须一致且是合法在线 id；坏条目跳过，夹到上限。"""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key, val in raw.items():
        cand = dict(val) if isinstance(val, dict) else {}
        cand.setdefault("id", str(key))
        item = clean_online_meta(cand)
        if item is None or item["id"] != str(key):
            continue
        out[item["id"]] = item
        if len(out) >= MAX_ONLINE_TRACKS:
            break
    return out


class MusicStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._sig: tuple[int, int] | None = None
        self._cache: dict | None = None

    # ---------------- 读 ----------------
    def _signature(self) -> tuple[int, int] | None:
        try:
            stat = self.path.stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def read(self) -> dict:
        with self._lock:
            sig = self._signature()
            if self._cache is not None and sig is not None and sig == self._sig:
                return self._cache
            data = self._load()
            self._cache = data
            self._sig = sig
            return data

    def _load(self) -> dict:
        try:
            raw = load_json(self.path, None)
        except Exception as exc:                       # noqa: BLE001 - 坏 JSON 回落默认，不让音乐模块崩
            logger.warning("music.json 读取失败，按空曲库处理：%s", exc)
            quarantine_corrupt(self.path)              # 留证：否则下次 write 用空库覆盖原始损坏文件
            return default_data()
        if not isinstance(raw, dict):
            return default_data()
        return {
            "version": VERSION,
            "dirs": _clean_dirs(raw),
            "tracks": _clean_list(raw, "tracks", MAX_TRACKS, clean_track),
            "playlists": ensure_favorite(
                _clean_list(raw, "playlists", MAX_PLAYLISTS, clean_playlist)),
            "online_playlists": _clean_pinned_list(raw),
            "online_tracks": _clean_online_tracks(raw.get("online_tracks")),
            "settings": clean_settings(raw.get("settings")),
            "history": clean_history(raw.get("history")),
        }

    # ---------------- 写 ----------------
    def write(self, data: dict) -> None:
        with self._lock:
            try:
                atomic_write(self.path, data)
            except Exception:
                self._cache = None                      # 没写成：别让内存里那份改了半截的当真相
                self._sig = None
                raise
            # 传进来的可能是未清洗的形状（测试与迁移会这么用）：作废缓存，
            # 下一次 read 从磁盘重新读一遍再清洗，保证「读出来的一定是干净形状」。
            self._cache = None
            self._sig = None

    @contextmanager
    def transaction(self):
        """读 → 改 → 写 的原子段。退出时统一落盘，异常则不写并作废缓存。

        用法：
            with store.transaction() as data:
                data["playlists"].append(item)

        锁是可重入的：段内再调 read()/write() 不会死锁，但正常路径别在段里 write，
        那会多写一次盘（也让「异常不落盘」失效）。
        """
        with self._lock:
            data = self.read()
            try:
                yield data
            except BaseException:
                self._cache = None                      # 段里可能已经改了一半，别缓存脏数据
                self._sig = None
                raise
            self.write(data)

    def invalidate(self) -> None:
        """外部直接改了 music.json 时调用；平时靠 mtime/size 自动失效。"""
        with self._lock:
            self._cache = None
            self._sig = None