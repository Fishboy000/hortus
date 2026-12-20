"""收藏歌单里的在线曲目（12-16）：收藏不下载，存 online_tracks 元数据快照。

- 在线 id（online_wy_<数字>）可直接收藏 / 取消收藏，收藏歌单详情把它画成在线行（online=True）；
- 本地曲目与在线曲目可以混排，取消在线收藏时元数据一并清掉；
- 非法在线 id / 未知 id 仍报曲目不存在；music.json 里的脏 online_tracks 读盘时过滤。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.music_online import clean_online_meta
from app.data.music_store import MusicStore
from app.services.music_online_service import MusicOnlineService
from app.services.music_service import MusicService
from tests.test_music_online import FakeFetch


class OnlineFavoriteCase(unittest.TestCase):
    def build(self):
        root = Path(tempfile.mkdtemp(prefix="garden_online_fav_"))
        store = MusicStore(root / "music.json")
        music = MusicService(store, lambda: {})
        music.add_dir({"path": str(root)})
        fetch = FakeFetch(True)
        return store, music, MusicOnlineService(store, music.rescan, fetch), fetch

    def test_online_favorite_roundtrip_without_download(self):
        store, music, _, fetch = self.build()
        out = music.favorite_set({"id": "online_wy_123", "liked": True,
                                  "track": {"title": "在线歌", "artist": "甲", "album": "专辑",
                                            "duration": 95, "fee": 8}})
        self.assertEqual(out, {"id": "online_wy_123", "liked": True})
        self.assertEqual(music.favorites()["ids"], ["online_wy_123"])
        self.assertEqual(fetch.downloads, [], "收藏不触发下载")
        detail = music.playlist_detail({"id": "favorites"})
        row = detail["tracks"][0]
        self.assertEqual((row["id"], row["title"], row["artist"], row["album"],
                          row["duration"], row["fee"]), ("online_wy_123", "在线歌", "甲", "专辑", 95, 8))
        self.assertTrue(row["online"])
        self.assertTrue(row["favorite"])
        fresh = MusicService(MusicStore(store.path), lambda: {})
        self.assertEqual(fresh.favorites()["ids"], ["online_wy_123"])
        self.assertEqual(fresh.playlist_detail({"id": "favorites"})["tracks"][0]["title"], "在线歌")

    def test_unfavorite_online_removes_meta_and_rejects_bad_ids(self):
        store, music, _, _ = self.build()
        music.favorite_set({"id": "online_wy_123", "liked": True,
                            "track": {"title": "在线歌", "artist": "甲"}})
        music.favorite_set({"id": "online_wy_123", "liked": False})
        self.assertEqual(music.favorites()["ids"], [])
        self.assertEqual(music.playlist_detail({"id": "favorites"})["tracks"], [])
        self.assertEqual(MusicStore(store.path).read()["online_tracks"], {})
        for bad in ("online_wy_abc", "online_qq_123", "ghost"):
            with self.assertRaises(Exception):
                music.favorite_set({"id": bad, "liked": True})

    def test_favorite_local_and_online_mixed_order(self):
        _, music, svc, _ = self.build()
        res = svc.import_track({"online_id": "online_wy_123", "title": "测试歌",
                                "artist": "测试歌手"})
        tid = res["track"]["id"]
        music.favorite_set({"id": tid, "liked": True})
        music.favorite_set({"id": "online_wy_999", "liked": True,
                            "track": {"title": "在线备选", "artist": "乙"}})
        self.assertEqual(music.favorites()["ids"], [tid, "online_wy_999"])
        rows = music.playlist_detail({"id": "favorites"})["tracks"]
        self.assertEqual([r["id"] for r in rows], [tid, "online_wy_999"])
        self.assertFalse(rows[0].get("online", False))
        self.assertTrue(rows[1]["online"])
        self.assertNotIn("rel", rows[1], "在线行不冒充本地文件")

    def test_re_favorite_without_meta_keeps_existing_snapshot(self):
        _, music, _, _ = self.build()
        music.favorite_set({"id": "online_wy_5", "liked": True,
                            "track": {"title": "有标题", "artist": "甲"}})
        music.favorite_set({"id": "online_wy_5", "liked": True})
        row = music.playlist_detail({"id": "favorites"})["tracks"][0]
        self.assertEqual((row["title"], row["artist"]), ("有标题", "甲"))

    def test_clean_online_meta_and_store_cleaning(self):
        self.assertIsNone(clean_online_meta(None))
        self.assertIsNone(clean_online_meta({"id": "online_wy_abc"}))
        self.assertIsNone(clean_online_meta({"id": "online_qq_1"}))
        meta = clean_online_meta({"id": "online_wy_1", "title": "字" * 200, "duration": "bad",
                                  "fee": "x", "artist": "甲"})
        self.assertEqual(len(meta["title"]), 80)
        self.assertEqual((meta["duration"], meta["fee"], meta["artist"]), (0.0, 0, "甲"))
        root = Path(tempfile.mkdtemp(prefix="garden_online_meta_"))
        path = root / "music.json"
        path.write_text(json.dumps({"online_tracks": {
            "online_wy_1": {"id": "online_wy_1", "title": "一", "duration": "bad"},
            "online_wy_2": {"title": "二"},
            "bad": {"id": "bad"},
            "online_wy_3": {"id": "online_wy_999"},
            "online_qq_4": {"id": "online_qq_4"},
        }}), encoding="utf-8")
        got = MusicStore(path).read()["online_tracks"]
        self.assertEqual(sorted(got), ["online_wy_1", "online_wy_2"])
        self.assertEqual(got["online_wy_1"]["duration"], 0.0)
        self.assertEqual(got["online_wy_2"]["title"], "二")