"""在线歌单读取的本地优先层：缓存命中直接返回，过期后台刷新，未命中单飞拉取。

参考 GitHub 的 stale-while-revalidate：先给可用数据，刷新失败保留旧缓存，
同一歌单的并发请求只打一次上游。属于数据访问编排层，放在 data 下避免
services 互相 import。
"""

from __future__ import annotations

import logging
import threading
import time

from app.data.music_online_cache import PlaylistCache

logger = logging.getLogger(__name__)

CACHE_TTL_MS = 10 * 60 * 1000


class PlaylistLoader:
    def __init__(self, cache: PlaylistCache, load, ttl_ms: int = CACHE_TTL_MS):
        self._cache = cache
        self._load = load
        self._ttl_ms = ttl_ms
        self._lock = threading.Lock()
        self._inflight: dict[str, dict] = {}
        self._refreshing: set[str] = set()

    @staticmethod
    def _now() -> int:
        return int(time.time() * 1000)

    def get(self, pid: str, force: bool = False) -> tuple[dict, list[dict], bool, bool]:
        """返回 (歌单信息, 曲目, 是否来自缓存, 是否过期)。"""
        cached = self._cache.get(pid)
        if cached is not None and not force:
            self._cache.touch(pid, self._now())
            stale = self._now() - cached["at"] >= self._ttl_ms
            if stale:
                self._refresh_async(pid)
            return cached["playlist"], cached["tracks"], True, stale
        try:
            meta, tracks = self.fetch(pid)
            return meta, tracks, False, False
        except Exception:                              # noqa: BLE001 - 有旧缓存就降级返回
            if cached is None:
                raise
            logger.info("在线歌单刷新失败，继续用本地缓存：%s", pid)
            return cached["playlist"], cached["tracks"], True, True

    def fetch(self, pid: str) -> tuple[dict, list[dict]]:
        """强制拉上游并写缓存；并发同 pid 只让一个线程真正请求。"""
        with self._lock:
            slot = self._inflight.get(pid)
            leader = slot is None
            if leader:
                slot = {"event": threading.Event()}
                self._inflight[pid] = slot
        if not leader:
            slot["event"].wait()
            if slot.get("error") is not None:
                raise slot["error"]
            return slot["value"]
        try:
            meta, tracks = self._load(pid)
            self._cache.put(pid, meta, tracks, now=self._now())
            slot["value"] = (meta, tracks)
            return meta, tracks
        except BaseException as exc:                   # noqa: BLE001 - 同一错误传给等待者
            slot["error"] = exc
            raise
        finally:
            slot["event"].set()
            with self._lock:
                if self._inflight.get(pid) is slot:
                    self._inflight.pop(pid, None)

    def _refresh_async(self, pid: str) -> None:
        with self._lock:
            if pid in self._refreshing or pid in self._inflight:
                return
            self._refreshing.add(pid)

        def run() -> None:
            try:
                self.fetch(pid)
            except Exception as exc:                   # noqa: BLE001 - 后台刷新失败保留旧缓存
                logger.info("在线歌单后台刷新失败 %s：%s", pid, exc)
            finally:
                with self._lock:
                    self._refreshing.discard(pid)

        threading.Thread(target=run, name="online-playlist-refresh", daemon=True).start()