"""在线歌单加载加速的边界测试：本地缓存、SWR 后台刷新、并发单飞、分批并发。"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.data import music_fetch, music_online_cache
from app.data.music_fetch import FetchError
from app.data.music_online_cache import (CACHE_MAX_ENTRIES, CACHE_VERSION,
                                         PlaylistCache)
from app.data.music_store import MusicStore
from app.errors import AppError, ONLINE_FAILED
from app.data.music_online_loader import PlaylistLoader
from app.services.music_online_service import MusicOnlineService


def _raw_tracks(ids):
    return [{"id": i, "name": f"歌{i}", "fee": 0,
             "ar": [{"name": "甲"}], "al": {"name": "专辑"}, "dt": 61000 + i}
            for i in ids]


class CountingFetch:
    def __init__(self):
        self.calls = 0
        self.ids = [1, 2]
        self.name = "测试歌单"
        self.fail = False

    def netease_playlist(self, pid):
        self.calls += 1
        if self.fail:
            raise FetchError("上游挂了")
        return {"id": pid, "name": self.name, "cover": "", "creator": "甲",
                "track_count": len(self.ids), "play_count": 8,
                "tracks": _raw_tracks(self.ids)}


def _build(root: Path, name: str = "测试歌单"):
    store = MusicStore(root / "music.json")
    fetch = CountingFetch()
    fetch.name = name
    return store, fetch, MusicOnlineService(store, lambda: {}, fetch)


class PlaylistCacheCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="garden_online_cache_"))

    def test_second_read_hits_local_cache_without_upstream(self):
        _store, fetch, svc = _build(self.root)
        first = svc.playlist_detail({"playlist_id": "456"})
        self.assertEqual(fetch.calls, 1)
        self.assertEqual((first["cached"], first["stale"]), (False, False))
        second = svc.playlist_detail({"playlist_id": "456"})
        self.assertEqual(fetch.calls, 1, "第二次打开不再请求上游")
        self.assertEqual((second["cached"], second["stale"]), (True, False))
        self.assertEqual(second["total"], 2)
        self.assertEqual(second["tracks"][0]["online_id"], "online_wy_1")
        self.assertTrue((self.root / "music_online_cache.json").exists())

    def test_long_playlist_keeps_all_tracks_in_cache_and_pin(self):
        _store, fetch, svc = _build(self.root)
        fetch.ids = list(range(1, 521))
        first = svc.playlist_detail({"playlist_id": "456"})
        self.assertEqual(first["total"], 520)
        second = svc.playlist_detail({"playlist_id": "456"})
        self.assertEqual(second["total"], 520, "缓存命中后不再被旧 500 首上限截断")
        pinned = svc.pin_playlist({"playlist_id": "456"})
        detail = svc._pinned_entry(svc.store.read(), pinned["playlist"]["id"])
        self.assertEqual(len(detail["tracks"]), 520, "缓存命中后固定仍保留完整曲目")
        self.assertEqual(fetch.calls, 1, "固定直接复用刚写好的本地缓存，不重复拉上游")

    def test_cache_prunes_by_total_track_budget_and_keeps_newest(self):
        cache = PlaylistCache(self.root / "cache.json")
        raw_tracks = _raw_tracks([1, 2, 3, 4])
        with patch.object(music_online_cache, "CACHE_MAX_TRACKS_TOTAL", 8):
            for i in range(1, 4):
                cache.put(str(i), {"name": f"歌单{i}"}, raw_tracks, now=1000 + i)
            self.assertIsNone(cache.get("1"), "超过总曲目预算时最旧条目被淘汰")
            self.assertEqual(len(cache.get("2")["tracks"]), 4)
            self.assertEqual(len(cache.get("3")["tracks"]), 4)
            big = _raw_tracks(list(range(1, 21)))
            cache.put("9", {"name": "超长歌单"}, big, now=2000)
            self.assertEqual(len(cache.get("9")["tracks"]), 20, "最新一条即使自身超预算也保留")

    def test_cache_survives_service_restart(self):
        _store, _fetch, svc = _build(self.root, "老名字")
        svc.playlist_detail({"playlist_id": "456"})
        _store2, fetch2, svc2 = _build(self.root, "新名字")
        data = svc2.playlist_detail({"playlist_id": "456"})
        self.assertEqual(fetch2.calls, 0, "重启后读盘缓存仍可直接返回")
        self.assertEqual(data["playlist"]["name"], "老名字")
        self.assertEqual(data["total"], 2)
        self.assertTrue(data["cached"])

    def test_force_refresh_updates_cache_and_falls_back_on_failure(self):
        _store, fetch, svc = _build(self.root)
        svc.playlist_detail({"playlist_id": "456"})
        fetch.name = "上游新名字"
        fetch.ids = [1, 2, 3]
        fresh = svc.playlist_detail({"playlist_id": "456", "refresh": True})
        self.assertEqual(fetch.calls, 2)
        self.assertEqual((fresh["cached"], fresh["stale"]), (False, False))
        self.assertEqual(fresh["playlist"]["name"], "上游新名字")
        self.assertEqual(fresh["total"], 3)

        fetch.fail = True
        stale = svc.playlist_detail({"playlist_id": "456", "refresh": True})
        self.assertEqual(fetch.calls, 3)
        self.assertEqual((stale["cached"], stale["stale"]), (True, True))
        self.assertEqual(stale["total"], 3, "刷新失败仍返回上一份完整缓存")

    def test_uncached_failure_still_raises_online_failed(self):
        _store, fetch, svc = _build(self.root)
        fetch.fail = True
        with self.assertRaises(AppError) as ctx:
            svc.playlist_detail({"playlist_id": "456"})
        self.assertEqual(ctx.exception.code, ONLINE_FAILED)

    def test_concurrent_requests_single_flight(self):
        _store, fetch, svc = _build(self.root)
        gate = threading.Event()
        orig = fetch.netease_playlist

        def slow(pid):
            gate.wait(2)
            return orig(pid)

        fetch.netease_playlist = slow
        results, errors = [], []

        def worker():
            try:
                results.append(svc.playlist_detail({"playlist_id": "456"}))
            except Exception as exc:                   # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        time.sleep(0.15)
        gate.set()
        for t in threads:
            t.join(3)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 4)
        self.assertEqual(fetch.calls, 1, "并发同歌单只打一次上游")
        self.assertTrue(all(r["total"] == 2 for r in results))

    def test_corrupt_cache_file_is_ignored(self):
        (self.root / "music_online_cache.json").write_text("{坏 json", encoding="utf-8")
        _store, fetch, svc = _build(self.root)
        data = svc.playlist_detail({"playlist_id": "456"})
        self.assertEqual(fetch.calls, 1)
        self.assertEqual(data["total"], 2)

    def test_cache_lru_caps_entries_and_cleans_bad_rows(self):
        cache = PlaylistCache(self.root / "cache.json")
        raw_track = [{"id": 1, "name": "一", "ar": [{"name": "甲"}], "dt": 1000}]
        for i in range(1, CACHE_MAX_ENTRIES + 3):
            cache.put(str(i), {"name": f"歌单{i}"}, raw_track, now=1000 + i)
        saved = json.loads((self.root / "cache.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["version"], CACHE_VERSION)
        self.assertEqual(len(saved["items"]), CACHE_MAX_ENTRIES)
        self.assertIsNone(cache.get("1"), "最久未用的条目被淘汰")
        self.assertIsNotNone(cache.get(str(CACHE_MAX_ENTRIES + 2)))
        bad = json.loads((self.root / "cache.json").read_text(encoding="utf-8"))
        bad["items"]["999"] = {"playlist": "坏", "tracks": "坏", "at": "坏"}
        (self.root / "cache.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        fresh = PlaylistCache(self.root / "cache.json")
        self.assertIsNone(fresh.get("999"))
        self.assertIsNotNone(fresh.get(str(CACHE_MAX_ENTRIES + 2)))

    def test_loader_returns_stale_cache_and_refreshes_in_background(self):
        cache = PlaylistCache(self.root / "cache.json")
        done = threading.Event()
        calls = []

        def load(pid):
            calls.append(pid)
            if len(calls) >= 2:
                done.set()
            return ({"name": f"第{len(calls)}版"},
                    _raw_tracks([len(calls)]))

        loader = PlaylistLoader(cache, load, ttl_ms=0)
        first = loader.get("456")
        self.assertEqual((first[2], first[3]), (False, False))
        time.sleep(0.01)
        second = loader.get("456")
        self.assertEqual((second[2], second[3]), (True, True), "过期先返回旧缓存")
        self.assertTrue(done.wait(2), "后台刷新已启动")
        time.sleep(0.05)
        third = loader.get("456")
        self.assertEqual(third[0]["name"], "第2版")
        self.assertEqual(third[1][0]["online_id"], "online_wy_2")


class ParallelFetchCase(unittest.TestCase):
    def test_all_songs_runs_batches_concurrently_and_keeps_order(self):
        batch = music_fetch.TRACK_BATCH
        ids = [str(i) for i in range(1, batch * 2 + 1)]
        barrier = threading.Barrier(2, timeout=2)
        seen = []
        orig = music_fetch._songs_by_ids

        def fake(chunk):
            barrier.wait()                              # 串行实现会在这里超时
            seen.append(chunk[0])
            return [{"id": int(x)} for x in chunk]

        music_fetch._songs_by_ids = fake
        try:
            out = music_fetch._all_songs(ids)
        finally:
            music_fetch._songs_by_ids = orig
        self.assertEqual(len(seen), 2)
        self.assertEqual([x["id"] for x in out], list(range(1, batch * 2 + 1)))

    def test_all_songs_empty_and_single_batch(self):
        self.assertEqual(music_fetch._all_songs([]), [])
        orig = music_fetch._songs_by_ids
        music_fetch._songs_by_ids = lambda chunk: [{"id": c} for c in chunk]
        try:
            self.assertEqual(music_fetch._all_songs(["1", "2"]), [{"id": "1"}, {"id": "2"}])
        finally:
            music_fetch._songs_by_ids = orig


if __name__ == "__main__":
    unittest.main()