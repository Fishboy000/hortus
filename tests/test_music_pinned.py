"""固定在线歌单 + 本地快照的后端边界测试（隔离临时目录，不访问外网，不碰真实 data/）。

覆盖：脏数据清洗 / 非有限数 / 非法 id / 存储去重与上限 / 事务回滚 /
固定幂等与并发上限 / 改名与截断 / 刷新失败与空结果保护 / 快照详情 /
接口信封与在线源未启用。
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.api.handlers.music import MusicApi
from app.core.music_online import (MAX_PINNED_PLAYLISTS, MAX_PLAYLIST_NAME,
                                   MAX_SNAPSHOT_TRACKS, clean_pinned_playlist,
                                   clean_snapshot_track, clean_snapshot_tracks,
                                   is_playlist_id, parse_online_id,
                                   pinned_id_of, pinned_ident, pinned_summary)
from app.core.music_rules import MAX_NAME
from app.data.music_fetch import FetchError
from app.data.music_store import MusicStore
from app.errors import INVALID_ARG, NOT_FOUND, NOT_IMPLEMENTED, ONLINE_FAILED
from app.services.music_online_service import MusicOnlineService
from app.services.music_service import MusicService


def snap(sid: int, title: str = "歌") -> dict:
    return {"online_id": f"online_wy_{sid}", "title": title, "artist": "甲",
            "album": "专辑", "duration": 61.0, "fee": 0}


class FakeFetch:
    def __init__(self):
        self.calls: list[str] = []
        self.search_netease = self._unused
        self.search_netease_playlists = self._unused
        self.stream_audio = self._unused

    @staticmethod
    def _unused(*args, **kwargs):
        raise AssertionError("unexpected fetch call")

    def netease_playlist(self, pid):
        self.calls.append(str(pid))
        return {"id": pid, "name": f"歌单{pid}", "cover": "http://img/x.jpg",
                "track_count": 2, "creator": "阿甲",
                "tracks": [{"id": 1, "name": "第一首", "fee": 0, "ar": [{"name": "甲"}],
                            "al": {"name": "专辑"}, "dt": 61000},
                           {"id": 2, "name": "第二首", "fee": 1, "ar": [{"name": "乙"}],
                            "al": {"name": "专辑"}, "dt": 62000}]}


class PureCase(unittest.TestCase):
    def test_id_rules_strict_ascii(self):
        self.assertEqual(pinned_ident(" 456 "), "online:456")
        self.assertEqual(pinned_ident(456), "online:456")
        self.assertEqual(pinned_ident(""), "online:")
        for bad in ("online:", "online:abc", " online:1", "online:1 ", "online:1\n",
                    "online:١٢٣", "online:１２３", "online:123456789012345678901",
                    "online:12:3", "online:-1", "online:+1"):
            self.assertIsNone(pinned_id_of(bad), repr(bad))
        for bad in ("١٢٣", "１２３", "1\n", "123456789012345678901", "1 2"):
            self.assertFalse(is_playlist_id(bad), repr(bad))
        self.assertTrue(is_playlist_id("12345678901234567890"))
        for bad in ("online_wy_1\n", "online_wy_١٢٣", "online_wy_１２３", "online_wy_"):
            self.assertIsNone(parse_online_id(bad), repr(bad))
        self.assertEqual(parse_online_id("online_wy_123"), ("wy", "123"))

    def test_snapshot_track_nonfinite_and_types(self):
        row = clean_snapshot_track({"online_id": "online_wy_1", "title": "  歌  ",
                                    "duration": float("nan"), "fee": float("inf")})
        self.assertEqual((row["duration"], row["fee"], row["title"]), (0.0, 0, "歌"))
        row = clean_snapshot_track({"online_id": "online_wy_1", "duration": -5,
                                    "fee": -3, "artist": None, "album": 123})
        self.assertEqual((row["duration"], row["fee"], row["artist"], row["album"]),
                         (0.0, 0, "", "123"))
        row = clean_snapshot_track({"online_id": "online_wy_1", "duration": "999999",
                                    "fee": "1"})
        self.assertEqual((row["duration"], row["fee"]), (999999.0, 1))
        json.dumps(row, allow_nan=False)
        for bad in (None, "x", [], {}, {"online_id": "online_wy_1\n"},
                    {"online_id": "online_bad_1"}, {"title": "没有 id"}):
            self.assertIsNone(clean_snapshot_track(bad), repr(bad))

    def test_snapshot_tracks_container_and_cap(self):
        for bad in (None, 123, {"online_id": "online_wy_1"}, "online_wy_1"):
            self.assertEqual(clean_snapshot_tracks(bad), [], repr(bad))
        rows = [snap(1, "甲"), snap(1, "重复"), snap(2, "乙"), None]
        self.assertEqual([x["online_id"] for x in clean_snapshot_tracks(rows)],
                         ["online_wy_1", "online_wy_2"])
        big = [snap(i) for i in range(1, MAX_SNAPSHOT_TRACKS + 20)]
        self.assertEqual(len(clean_snapshot_tracks(big)), MAX_SNAPSHOT_TRACKS)

    def test_pinned_clean_dirty(self):
        for bad in (None, "x", 5, {}, {"playlist_id": "abc"},
                    {"id": "online:1", "playlist_id": "2"},
                    {"id": "online:1 2"}, {"playlist_id": "١٢٣"},
                    {"playlist_id": "123456789012345678901"}):
            self.assertIsNone(clean_pinned_playlist(bad), repr(bad))
        self.assertEqual(clean_pinned_playlist({"id": " online:1\n"})["id"], "online:1")
        # 非列表 tracks / 非字符串 cover / 非布尔 renamed 都不应崩溃或误判
        raw = {"playlist_id": 9, "tracks": 123, "cover": ["x"], "renamed": "false",
               "creator": " 阿甲 ", "track_count": float("inf"), "fetched_at": -8}
        item = clean_pinned_playlist(raw)
        self.assertEqual(item["id"], "online:9")
        self.assertEqual(item["tracks"], [])
        self.assertEqual(item["cover"], "")
        self.assertFalse(item["renamed"])
        self.assertEqual(item["creator"], "阿甲")
        self.assertEqual(item["track_count"], 0)
        self.assertEqual(item["fetched_at"], 0)
        # 空白名 / 缺名回退
        self.assertEqual(clean_pinned_playlist({"playlist_id": "1"})["name"], "在线歌单")
        item = clean_pinned_playlist({"playlist_id": "1", "name": "  新   名  ",
                                      "origin_name": " 原 名 "})
        self.assertEqual((item["name"], item["origin_name"]), ("新 名", "原 名"))
        item = clean_pinned_playlist({"playlist_id": "1", "name": "x" * 100,
                                      "origin_name": "y" * 100, "cover": "c" * 900})
        self.assertEqual((len(item["name"]), len(item["origin_name"]), len(item["cover"])),
                         (MAX_PLAYLIST_NAME, MAX_PLAYLIST_NAME, 500))
        self.assertEqual(len(clean_pinned_playlist({"playlist_id": "1", "tracks": [
            snap(i) for i in range(MAX_SNAPSHOT_TRACKS + 5)]})["tracks"]),
            MAX_SNAPSHOT_TRACKS)

    def test_summary_shapes(self):
        self.assertEqual(pinned_summary(None)["name"], "在线歌单")
        s = pinned_summary({"id": "online:1", "playlist_id": "1", "name": "自定义",
                            "origin_name": "原名", "tracks": 123, "cover": [],
                            "fetched_at": float("nan"), "renamed": 1})
        self.assertEqual((s["track_count"], s["cover"], s["fetched_at"], s["renamed"]),
                         (0, "", 0, False))
        raw = {"id": "online:1", "playlist_id": "1", "name": "名", "origin_name": "原",
               "tracks": [snap(1), snap(2)], "fetched_at": 123, "renamed": True}
        s = pinned_summary(raw)
        self.assertEqual((s["track_count"], s["fetched_at"], s["renamed"]), (2, 123, True))
        self.assertNotIn("tracks", s)
        self.assertEqual(len(raw["tracks"]), 2)


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="garden_pinned_store_")
        self.path = Path(self.tmp.name) / "music.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_dirty_online_playlists_never_crash(self):
        for raw_value in (123, "abc", {"x": 1}, None):
            self.path.write_text(json.dumps({"online_playlists": raw_value}),
                                 encoding="utf-8")
            self.assertEqual(MusicStore(self.path).read()["online_playlists"], [])
        self.path.write_text('{"online_playlists":[{"playlist_id":"1","tracks":123}]}',
                             encoding="utf-8")
        rows = MusicStore(self.path).read()["online_playlists"]
        self.assertEqual((rows[0]["id"], rows[0]["tracks"]), ("online:1", []))
        self.path.write_text('{"online_playlists":', encoding="utf-8")
        self.assertEqual(MusicStore(self.path).read()["online_playlists"], [])

    def test_dedupe_invalid_and_cap(self):
        rows = [{"playlist_id": "1", "name": "第一"},
                {"playlist_id": "1", "name": "重复"},
                {"playlist_id": "bad"},
                "脏"] + [{"playlist_id": str(i), "name": f"p{i}"}
                         for i in range(2, MAX_PINNED_PLAYLISTS + 20)]
        self.path.write_text(json.dumps({"online_playlists": rows}), encoding="utf-8")
        got = MusicStore(self.path).read()["online_playlists"]
        self.assertEqual(len(got), MAX_PINNED_PLAYLISTS)
        self.assertEqual((got[0]["id"], got[0]["name"]), ("online:1", "第一"))
        self.assertEqual(len({x["id"] for x in got}), MAX_PINNED_PLAYLISTS)

    def test_missing_key_defaults_to_empty(self):
        self.path.write_text("{}", encoding="utf-8")
        self.assertEqual(MusicStore(self.path).read()["online_playlists"], [])

    def test_transaction_rollback_keeps_snapshot(self):
        store = MusicStore(self.path)
        clean_pinned_playlist({"playlist_id": "1", "tracks": [snap(1)]})
        with store.transaction() as data:
            data["online_playlists"] = [clean_pinned_playlist(
                {"playlist_id": "1", "tracks": [snap(1)]})]
        with self.assertRaises(RuntimeError):
            with store.transaction() as data:
                data["online_playlists"].append(clean_pinned_playlist({"playlist_id": "2"}))
                raise RuntimeError("boom")
        self.assertEqual([x["id"] for x in store.read()["online_playlists"]], ["online:1"])
        self.assertEqual([x["id"] for x in MusicStore(self.path).read()["online_playlists"]],
                         ["online:1"])


class ServiceCase(unittest.TestCase):
    def build(self, seed=None):
        tmp = tempfile.TemporaryDirectory(prefix="garden_pinned_svc_")
        self.addCleanup(tmp.cleanup)
        store = MusicStore(Path(tmp.name) / "music.json")
        if seed is not None:
            store.write(seed)
        fetch = FakeFetch()
        online = MusicOnlineService(store, lambda *a: {}, fetch)
        music = MusicService(store, lambda: {})
        api = MusicApi(music, online)
        return store, fetch, online, music, api

    def test_pin_default_name_and_empty_playlist(self):
        store, fetch, online, music, _ = self.build()
        def blank(pid):
            fetch.calls.append(str(pid))
            return {"id": pid, "name": "   ", "tracks": []}
        fetch.netease_playlist = blank
        out = online.pin_playlist({"playlist_id": " 456 "})
        self.assertTrue(out["added"])
        self.assertEqual(out["playlist"]["name"], "未命名歌单")
        self.assertEqual(out["playlist"]["track_count"], 0)
        detail = music.playlist_detail({"id": "online:456"})
        self.assertEqual((detail["playlist"]["online"], detail["tracks"]), (True, []))
        self.assertEqual(fetch.calls, ["456"])

    def test_pin_idempotent_no_second_fetch_and_keeps_custom_name(self):
        store, fetch, online, music, _ = self.build()
        online.pin_playlist({"playlist_id": "456"})
        online.rename_playlist({"id": "online:456", "name": "我的名字"})
        fetch.netease_playlist = lambda pid: (_ for _ in ()).throw(AssertionError("no fetch"))
        again = online.pin_playlist({"playlist_id": "456"})
        self.assertFalse(again["added"])
        self.assertEqual(again["playlist"]["name"], "我的名字")
        self.assertEqual(len(store.read()["online_playlists"]), 1)

    def test_pin_filters_bad_tracks_and_caps(self):
        store, fetch, online, music, _ = self.build()
        tracks = [{"id": 1, "name": "好", "ar": [{"name": "甲"}]},
                  {"id": "bad", "name": "坏"}, None, {"id": 1, "name": "重复"}]
        fetch.netease_playlist = lambda pid: {"id": pid, "name": "混合",
                                               "track_count": 99, "tracks": tracks}
        online.pin_playlist({"playlist_id": "456"})
        detail = music.playlist_detail({"id": "online:456"})
        self.assertEqual([t["id"] for t in detail["tracks"]], ["online_wy_1"])
        self.assertEqual(detail["playlist"]["track_count"], 1)
        self.assertEqual([t["online_id"] for t in store.read()["online_playlists"][0]["tracks"]],
                         ["online_wy_1"])

    def test_pin_failure_writes_nothing(self):
        store, fetch, online, _, _ = self.build()
        def boom(pid):
            raise FetchError("上游挂了")
        fetch.netease_playlist = boom
        with self.assertRaises(Exception) as ctx:
            online.pin_playlist({"playlist_id": "456"})
        self.assertEqual(getattr(ctx.exception, "code", ""), ONLINE_FAILED)
        self.assertEqual(store.read()["online_playlists"], [])

    def test_pin_limit_exact_and_concurrent_race(self):
        seed = {"online_playlists": [{"playlist_id": str(i), "name": f"p{i}", "tracks": []}
                                     for i in range(1, MAX_PINNED_PLAYLISTS + 1)]}
        store, fetch, online, _, _ = self.build(seed)
        with self.assertRaises(Exception) as ctx:
            online.pin_playlist({"playlist_id": "999"})
        self.assertEqual(getattr(ctx.exception, "code", ""), INVALID_ARG)
        self.assertEqual(len(store.read()["online_playlists"]), MAX_PINNED_PLAYLISTS)

        # 剩下 1 个空位，两个并发固定同时越过锁外预检：锁内必须再判一次上限
        seed = {"online_playlists": [{"playlist_id": str(i), "name": f"p{i}", "tracks": []}
                                     for i in range(1, MAX_PINNED_PLAYLISTS)]}
        store, fetch, online, _, _ = self.build(seed)
        barrier = threading.Barrier(2)
        def slow(pid):
            barrier.wait(timeout=5)
            return {"id": pid, "name": f"并发{pid}", "track_count": 1,
                    "tracks": [{"id": 1, "name": "一", "ar": [{"name": "甲"}]}]}
        fetch.netease_playlist = slow
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(online.pin_playlist, {"playlist_id": pid})
                       for pid in ("1001", "1002")]
            outcomes = []
            for f in futures:
                try:
                    outcomes.append(("ok", f.result()))
                except Exception as exc:             # noqa: BLE001
                    outcomes.append(("err", getattr(exc, "code", "")))
        self.assertEqual(sorted(x[0] for x in outcomes), ["err", "ok"])
        self.assertIn(("err", INVALID_ARG), [x for x in outcomes if x[0] == "err"])
        rows = store.read()["online_playlists"]
        self.assertEqual(len(rows), MAX_PINNED_PLAYLISTS)
        self.assertEqual(len({x["id"] for x in rows}), MAX_PINNED_PLAYLISTS)

    def test_unpin_forms_and_isolation(self):
        store, fetch, online, music, _ = self.build()
        for pid in ("1", "2", "3"):
            online.pin_playlist({"playlist_id": pid})
        out = online.unpin_playlist({"playlist_id": "2"})
        self.assertEqual([x["playlist_id"] for x in out["online_playlists"]], ["1", "3"])
        out = online.unpin_playlist({"id": " online:1 "})
        self.assertEqual([x["playlist_id"] for x in out["online_playlists"]], ["3"])
        for bad in ({}, {"id": "online:2"}, {"id": "bad"}, {"id": "online:1\n"}):
            with self.assertRaises(Exception):
                online.unpin_playlist(bad)
        with self.assertRaises(Exception) as ctx:
            online.unpin_playlist({"id": "online:2"})
        self.assertEqual(getattr(ctx.exception, "code", ""), NOT_FOUND)
        self.assertEqual([x["playlist_id"] for x in store.read()["online_playlists"]], ["3"])
        self.assertEqual(music.playlists()["online_playlists"][0]["name"], "歌单3")

    def test_rename_trim_truncate_and_errors(self):
        store, fetch, online, music, _ = self.build()
        online.pin_playlist({"playlist_id": "456"})
        before = store.read()["online_playlists"][0]
        out = online.rename_playlist({"id": "online:456", "name": "  新   名  "})
        saved = store.read()["online_playlists"][0]
        self.assertEqual(saved["name"], "新 名")
        self.assertTrue(saved["renamed"])
        self.assertEqual(saved["origin_name"], before["origin_name"])
        self.assertEqual(saved["tracks"], before["tracks"])
        self.assertEqual(out["playlist"]["name"], "新 名")
        # 新名字超过本地歌单上限时截到同一口径；origin_name 仍保留原名
        out = online.rename_playlist({"id": "online:456", "name": "长" * (MAX_NAME + 20)})
        self.assertEqual(len(out["playlist"]["name"]), MAX_PLAYLIST_NAME)
        self.assertLessEqual(len(out["playlist"]["name"]), MAX_NAME)
        self.assertEqual(store.read()["online_playlists"][0]["origin_name"], before["origin_name"])
        for bad in ("", "   ", None):
            with self.assertRaises(Exception) as ctx:
                online.rename_playlist({"id": "online:456", "name": bad})
            self.assertEqual(getattr(ctx.exception, "code", ""), INVALID_ARG)
        with self.assertRaises(Exception) as ctx:
            online.rename_playlist({"id": "online:999", "name": "x"})
        self.assertEqual(getattr(ctx.exception, "code", ""), NOT_FOUND)
        self.assertEqual(len(store.read()["online_playlists"]), 1)

    def test_refresh_empty_upstream_protects_old_snapshot(self):
        store, fetch, online, music, _ = self.build()
        online.pin_playlist({"playlist_id": "456"})
        before = store.read()["online_playlists"][0]
        for raw in ({"id": "456", "name": "空壳", "track_count": 5, "tracks": []},
                    {"id": "456", "name": "空壳", "track_count": 0, "tracks": []},
                    {}):
            fetch.netease_playlist = lambda pid, r=raw: r
            with self.assertRaises(Exception) as ctx:
                online.refresh_playlist({"id": "online:456"})
            self.assertEqual(getattr(ctx.exception, "code", ""), ONLINE_FAILED)
            kept = store.read()["online_playlists"][0]
            self.assertEqual(kept, before)
        # 本地快照本来为空时刷新到空结果不报错；上游恢复后能写入新曲目
        store2, fetch2, online2, music2, _ = self.build()
        fetch2.netease_playlist = lambda pid: {"id": pid, "name": "空的", "tracks": []}
        online2.pin_playlist({"playlist_id": "456"})
        fetch2.netease_playlist = lambda pid: {"id": pid, "name": "还是空", "tracks": []}
        self.assertEqual(online2.refresh_playlist({"id": "online:456"})["tracks"], [])
        fetch2.netease_playlist = lambda pid: FakeFetch().netease_playlist(pid)
        out = online2.refresh_playlist({"id": "online:456"})
        self.assertEqual(len(out["tracks"]), 2)
        self.assertEqual(len(music2.playlist_detail({"id": "online:456"})["tracks"]), 2)

    def test_refresh_custom_and_unrenamed_meta(self):
        store, fetch, online, _, _ = self.build()
        online.pin_playlist({"playlist_id": "456"})
        fetch.netease_playlist = lambda pid: {"id": pid, "name": "上游新名",
                                               "cover": "", "creator": "",
                                               "track_count": 1,
                                               "tracks": [{"id": 8, "name": "八",
                                                           "ar": [{"name": "丙"}]}]}
        # 未改名：跟随上游新名；上游封面 / 作者为空时保留旧值
        out = online.refresh_playlist({"id": "online:456"})
        saved = store.read()["online_playlists"][0]
        self.assertEqual((out["playlist"]["name"], out["playlist"]["origin_name"]),
                         ("上游新名", "上游新名"))
        self.assertEqual((saved["cover"], saved["creator"]), ("http://img/x.jpg", "阿甲"))
        self.assertGreater(saved["fetched_at"], 0)
        # 改名后：自定义名保留，origin_name 继续跟随上游
        online.rename_playlist({"id": "online:456", "name": "我的名"})
        fetch.netease_playlist = lambda pid: {"id": pid, "name": "再改上游",
                                               "track_count": 1,
                                               "tracks": [{"id": 9, "name": "九",
                                                           "ar": [{"name": "丁"}]}]}
        online.refresh_playlist({"id": "online:456"})
        saved = store.read()["online_playlists"][0]
        self.assertEqual((saved["name"], saved["origin_name"], saved["renamed"]),
                         ("我的名", "再改上游", True))
        self.assertEqual(saved["tracks"][0]["online_id"], "online_wy_9")

    def test_refresh_failure_and_unpin_during_fetch(self):
        store, fetch, online, music, _ = self.build()
        online.pin_playlist({"playlist_id": "456"})
        before = store.read()["online_playlists"][0]
        fetch.netease_playlist = lambda pid: (_ for _ in ()).throw(FetchError("断了"))
        with self.assertRaises(Exception) as ctx:
            online.refresh_playlist({"id": "online:456"})
        self.assertEqual(getattr(ctx.exception, "code", ""), ONLINE_FAILED)
        self.assertEqual(store.read()["online_playlists"][0], before)
        # 刷新途中被取消固定：写回时不能再把歌单复活
        def unpin_mid(pid):
            online.unpin_playlist({"id": "online:456"})
            return {"id": pid, "name": "复活?", "track_count": 1,
                    "tracks": [{"id": 1, "name": "一", "ar": [{"name": "甲"}]}]}
        fetch.netease_playlist = unpin_mid
        with self.assertRaises(Exception) as ctx:
            online.refresh_playlist({"id": "online:456"})
        self.assertEqual(getattr(ctx.exception, "code", ""), NOT_FOUND)
        self.assertEqual(store.read()["online_playlists"], [])
        with self.assertRaises(Exception) as ctx:
            online.refresh_playlist({"id": "online:456"})
        self.assertEqual(getattr(ctx.exception, "code", ""), NOT_FOUND)
        with self.assertRaises(Exception):
            online.refresh_playlist({"id": "bad"})
        self.assertEqual(music.playlists()["online_playlists"], [])

    def test_music_detail_and_online_detail_contract(self):
        store, fetch, online, music, _ = self.build()
        online.pin_playlist({"playlist_id": "456"})
        music.playlist_create({"name": "本地歌单"})
        listed = music.playlists()
        self.assertEqual(len([p for p in listed["playlists"] if p["name"] == "本地歌单"]), 1)
        self.assertEqual(len(listed["online_playlists"]), 1)
        self.assertEqual(listed["online_playlists"][0]["name"], "歌单456")
        detail = music.playlist_detail({"id": "online:456"})
        self.assertEqual(detail["playlist"]["id"], "online:456")
        self.assertTrue(detail["playlist"]["online"])
        self.assertEqual([t["id"] for t in detail["tracks"]], ["online_wy_1", "online_wy_2"])
        t = detail["tracks"][0]
        self.assertEqual((t["title"], t["artist"], t["album"], t["duration"], t["fee"],
                          t["online_id"], t["online"]),
                         ("第一首", "甲", "专辑", 61.0, 0, "online_wy_1", True))
        for bad in ("online:", "online:abc", "online:456\n", "online:999"):
            with self.assertRaises(Exception):
                music.playlist_detail({"id": bad})
        online.rename_playlist({"id": "online:456", "name": "自定义名"})
        d1 = online.playlist_detail({"playlist_id": "456"})
        self.assertEqual((d1["pinned"], d1["pinned_name"]), (True, "自定义名"))
        d2 = online.playlist_detail({"playlist_id": "888"})
        self.assertEqual((d2["pinned"], d2["pinned_name"]), (False, ""))

    def test_api_envelopes_and_online_disabled(self):
        store, fetch, online, music, api = self.build()
        res = api.online_playlist_pin({"playlist_id": "456"})
        self.assertTrue(res["ok"])
        self.assertTrue(res["data"]["added"])
        res = api.online_playlist_rename({"id": "online:456", "name": "改名"})
        self.assertEqual(res["data"]["playlist"]["name"], "改名")
        res = api.online_playlist_refresh({"id": "online:456"})
        self.assertTrue(res["ok"])
        res = api.online_playlist_unpin({"id": "online:456"})
        self.assertEqual(res["data"]["online_playlists"], [])
        for method in (api.online_playlist_pin, api.online_playlist_unpin,
                       api.online_playlist_rename, api.online_playlist_refresh):
            res = method({"playlist_id": "bad", "id": "bad", "name": "x"})
            self.assertFalse(res["ok"], method.__name__)
        self.assertEqual(api.online_playlist_unpin({"id": "online:456"})["error"]["code"],
                         NOT_FOUND)
        off = MusicApi(music)
        for method in (off.online_playlist_pin, off.online_playlist_unpin,
                       off.online_playlist_rename, off.online_playlist_refresh):
            res = method({})
            self.assertEqual((res["ok"], res["error"]["code"]), (False, NOT_IMPLEMENTED))

    def test_pin_fetch_failure_envelope_and_snapshot_survives_store_reload(self):
        store, fetch, online, music, api = self.build()
        fetch.netease_playlist = lambda pid: (_ for _ in ()).throw(FetchError("timeout"))
        res = api.online_playlist_pin({"playlist_id": "456"})
        self.assertEqual((res["ok"], res["error"]["code"]), (False, ONLINE_FAILED))
        fetch.netease_playlist = FakeFetch().netease_playlist
        self.assertTrue(api.online_playlist_pin({"playlist_id": "456"})["ok"])
        fresh_store = MusicStore(store.path)
        fresh_music = MusicService(fresh_store, lambda: {})
        detail = fresh_music.playlist_detail({"id": "online:456"})
        self.assertEqual(len(detail["tracks"]), 2)
        self.assertEqual(detail["playlist"]["name"], "歌单456")


if __name__ == "__main__":
    unittest.main()