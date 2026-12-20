"""在线音源单测：id 白名单 / 文件名 / 音频头 / 搜索清洗 / 入库 / 接口信封。

全部用假 fetch：不访问外网、不碰真实 data/。真实上游的行为差异（版权受限、
证书降级）由手工冒烟覆盖——单测只锁住「我们自己的口径」。
"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.api.handlers.music import MusicApi
from app.core.music_online import (clean_pinned_playlist, clean_search_songs,
                                   looks_like_audio, online_id, parse_online_id,
                                   pinned_id_of, safe_stem)
from app.data.music_fetch import FetchError
from app.data.music_store import MusicStore
from app.errors import ONLINE_UNAVAILABLE
from app.services.music_online_service import MusicOnlineService
from app.services.music_service import MusicService

ID3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 64


class FakeFetch:
    """假上游：固定一首可搜到的歌；audio=False 时模拟版权受限。"""

    def __init__(self, audio: bool = True):
        self.audio = audio
        self.downloads: list[str] = []
        self.limits: list[int] = []

    def search_netease(self, keyword, limit=20):
        self.limits.append(limit)
        return [{"id": 123, "name": "测试歌", "duration": 180000, "fee": 0,
                 "artists": [{"name": "测试歌手"}], "album": {"name": "测试专辑"}}]

    def search_netease_playlists(self, keyword, limit=12):
        self.limits.append(limit)
        return [{"id": 456, "name": "测试歌单", "coverImgUrl": "http://img/x.jpg",
                 "trackCount": 2, "playCount": 88, "creator": {"nickname": "阿甲"}},
                {"id": "bad", "name": "脏数据"}]

    def netease_playlist(self, pid):
        return {"id": pid, "name": "测试歌单", "cover": "http://img/x.jpg",
                "track_count": 2, "creator": "阿甲", "play_count": 88,
                "tracks": [{"id": 1, "name": "第一首", "fee": 0,
                            "ar": [{"name": "甲"}], "al": {"name": "专辑"}, "dt": 61000},
                           {"id": 2, "name": "第二首", "fee": 0,
                            "ar": [{"name": "乙"}], "al": {"name": "专辑"}, "dt": 62000}]}

    def stream_audio(self, songid, target, timeout=30):
        if not self.audio:
            raise FetchError("上游返回的不是音频（多半是版权受限）")
        target.write_bytes(ID3)
        self.downloads.append(str(target))
        return len(ID3)


class IdCase(unittest.TestCase):
    def test_roundtrip(self):
        self.assertEqual(parse_online_id(online_id("wy", 456)), ("wy", "456"))

    def test_reject_bad(self):
        for bad in ["online_wy_", "online_wy_12a", "online_qq_123",
                    "online_wy_../etc", "online_wy_1/2", "wy_123", ""]:
            self.assertIsNone(parse_online_id(bad), bad)

    def test_platform_name(self):
        from app.core.music_online import platform_name
        self.assertEqual(platform_name("wy"), "网易云")


class TextCase(unittest.TestCase):
    def test_stem(self):
        self.assertEqual(safe_stem("周杰伦", "晴天"), "周杰伦 - 晴天")
        self.assertEqual(safe_stem("", "  "), "未命名")
        self.assertNotIn(":", safe_stem("A", "b:c/?"))
        self.assertLessEqual(len(safe_stem("x" * 200, "y" * 200)), 120)

    def test_audio_head(self):
        self.assertTrue(looks_like_audio(b"ID3\x04"))
        self.assertTrue(looks_like_audio(b"\xff\xfb\x90\x00"))
        self.assertTrue(looks_like_audio(b"fLaC\x00"))
        self.assertTrue(looks_like_audio(b"\x00\x00\x00\x20ftypM4A"))
        self.assertFalse(looks_like_audio(b"<!DOCTYPE html>"))
        self.assertFalse(looks_like_audio(b""))

    def test_stem_order(self):
        self.assertEqual(safe_stem("周杰伦", "晴天", "title-artist"), "晴天 - 周杰伦")
        self.assertEqual(safe_stem("", "晴天", "title-artist"), "晴天")
        self.assertEqual(safe_stem("周杰伦", "晴天"), "周杰伦 - 晴天")

    def test_search_clean(self):
        rows = [{"id": 7, "name": " 歌  ", "duration": 61000, "fee": 1,
                 "artists": [{"name": "甲"}, {"name": "乙"}], "album": {"name": "专辑"}},
                {"name": "没有 id"}, "脏数据", None]
        out = clean_search_songs(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["online_id"], "online_wy_7")
        self.assertEqual(out[0]["artist"], "甲/乙")
        self.assertEqual(out[0]["duration"], 61.0)
        self.assertEqual(clean_search_songs([]), [])

    def test_search_clean_v3_fields(self):
        """v3 歌单 / song/detail 是 ar / al / dt：少认一套就把整张歌单的歌手丢空。"""
        out = clean_search_songs([{"id": 9, "name": "新口径", "fee": 0, "dt": 92000,
                                   "ar": [{"name": "甲"}, {"name": "乙"}],
                                   "al": {"name": "专辑", "picUrl": "http://p/x.jpg"}}])
        self.assertEqual(out[0]["artist"], "甲/乙")
        self.assertEqual(out[0]["album"], "专辑")
        self.assertEqual(out[0]["duration"], 92.0)
        self.assertEqual(out[0]["cover"], "http://p/x.jpg")

    def test_playlist_clean(self):
        from app.core.music_online import clean_playlists
        rows = [{"id": 456, "name": " 我的歌单 ", "coverImgUrl": "http://i/x.jpg",
                 "trackCount": 12, "playCount": 9, "creator": {"nickname": "阿甲"}},
                {"id": "abc", "name": "非数字 id"}, {"name": "没有 id"}, None]
        out = clean_playlists(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["playlist_id"], "456")
        self.assertEqual(out[0]["name"], "我的歌单")
        self.assertEqual(out[0]["track_count"], 12)
        self.assertEqual(out[0]["creator"], "阿甲")
        self.assertEqual(clean_playlists([]), [])

    def test_playlist_id(self):
        from app.core.music_online import is_playlist_id
        self.assertTrue(is_playlist_id("123"))
        self.assertTrue(is_playlist_id(123))
        for bad in ("", None, "12a", "../1", "1/2", "online_wy_1"):
            self.assertFalse(is_playlist_id(bad), bad)


class CopyBodyCase(unittest.TestCase):
    """下载的两道闸门：字节上限与总时长上限（上游卡着吐字节时不能无限等）。"""

    class Resp:
        def __init__(self, chunks):
            self.chunks = list(chunks)

        def read(self, n):
            return self.chunks.pop(0) if self.chunks else b""

    def test_counts_bytes(self):
        from app.data.music_fetch import _copy_body
        tmp = Path(tempfile.mkdtemp(prefix="garden_copy_")) / "a.part"
        n = _copy_body(self.Resp([b"abc", b"de"]), tmp, b"xy", time.monotonic() + 5)
        self.assertEqual(n, 7)          # 首包 2 字节也要算进总量
        self.assertEqual(tmp.read_bytes(), b"xyabcde")

    def test_deadline_stops(self):
        from app.data.music_fetch import _copy_body
        tmp = Path(tempfile.mkdtemp(prefix="garden_copy_")) / "b.part"
        with self.assertRaises(FetchError):
            _copy_body(self.Resp([b"a" * 100]), tmp, b"", time.monotonic() - 1)


class RetryCase(unittest.TestCase):
    """上游偶发掐连接：首字节之前的失败自动再来一次，正文阶段的失败不重来。"""

    def test_retry_once_recovers(self):
        from app.data.music_fetch import _retry_once
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise TimeoutError("timed out")
            return "ok"

        self.assertEqual(_retry_once(flaky), "ok")
        self.assertEqual(len(calls), 2)

    def test_retry_once_gives_up(self):
        from app.data.music_fetch import _retry_once

        def dead():
            raise OSError("connection reset")

        with self.assertRaises(OSError):
            _retry_once(dead)

    def test_open_head_retries_first_read(self):
        """连上了但一个字节都没吐出来，关掉重开一次（此时文件还是空的，安全）。"""
        from unittest import mock

        from app.data import music_fetch

        class Bad:
            closed = False

            def read(self, n):
                raise TimeoutError("timed out")

            def close(self):
                self.closed = True

        class Good:
            def read(self, n):
                return b"ID3\x04payload"

        bad, good = Bad(), Good()
        seq = [bad, good]
        with mock.patch.object(music_fetch, "_open",
                               side_effect=lambda url, timeout=0: seq.pop(0)):
            resp, head = music_fetch._open_head("http://x/y", 1)
        self.assertIs(resp, good)
        self.assertTrue(head.startswith(b"ID3"))
        self.assertTrue(bad.closed, "失败的那个响应必须关掉，否则泄漏连接")

    def test_html_page_is_not_retried(self):
        """版权 HTML 页是「拿到了但不是音频」，属于业务失败，不该白试第二次。"""
        from unittest import mock

        from app.data import music_fetch

        class Page:
            def read(self, n):
                return b"<html>blocked</html>"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        hits = []

        def fake_open(url, timeout=0):
            hits.append(1)
            return Page()

        with mock.patch.object(music_fetch, "_open", side_effect=fake_open):
            with self.assertRaises(FetchError):
                music_fetch.stream_audio("123", Path(tempfile.mkdtemp()) / "x.mp3", 1)
        self.assertEqual(len(hits), 1)


class ServiceCase(unittest.TestCase):
    def build(self, audio: bool = True):
        root = Path(tempfile.mkdtemp(prefix="garden_online_test_"))
        store = MusicStore(root / "music.json")
        music = MusicService(store, lambda: {})
        music.add_dir({"path": str(root)})
        fetch = FakeFetch(audio)
        return root, store, MusicOnlineService(store, music.rescan, fetch), fetch

    def test_search(self):
        _, _, svc, _ = self.build()
        data = svc.search({"q": "测试", "limit": 5})
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["provider"], "wy")
        self.assertEqual(data["tracks"][0]["title"], "测试歌")

    def test_search_requires_query(self):
        _, _, svc, _ = self.build()
        with self.assertRaises(Exception):
            svc.search({"q": "  "})

    def test_import(self):
        root, _, svc, fetch = self.build()
        res = svc.import_track({"online_id": "online_wy_123",
                                "title": "测试歌", "artist": "测试歌手"})
        target = Path(res["path"])
        self.assertTrue(target.is_file())
        self.assertEqual(target.name, "测试歌手 - 测试歌.mp3")
        # 假音频没有 ID3：tinytag 只拿得到文件名，标题/歌手靠传入值回填
        self.assertEqual(res["track"]["title"], "测试歌")
        self.assertEqual(res["track"]["artist"], "测试歌手")
        self.assertEqual(len(fetch.downloads), 1)

    def test_import_duplicate_target_skips_download(self):
        """下载去重：目标文件夹已有同名曲目就不再下载，不生成 (2).mp3，标 duplicate。"""
        root, _, svc, fetch = self.build()
        first = svc.import_track({"online_id": "online_wy_123", "title": "测试歌",
                                  "artist": "测试歌手"})
        self.assertFalse(first.get("duplicate"))
        second = svc.import_track({"online_id": "online_wy_123", "title": "测试歌",
                                   "artist": "测试歌手"})
        self.assertEqual(second["path"], first["path"])
        self.assertEqual(second["track"]["id"], first["track"]["id"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(len(fetch.downloads), 1, "第二次不再下载")
        self.assertEqual([p.name for p in root.iterdir() if p.suffix == ".mp3"],
                         ["测试歌手 - 测试歌.mp3"])
        self.assertEqual(second["size"], (root / "测试歌手 - 测试歌.mp3").stat().st_size)

    def test_import_blocked(self):
        root, _, svc, _ = self.build(audio=False)
        with self.assertRaises(Exception) as ctx:
            svc.import_track({"online_id": "online_wy_123", "title": "x", "artist": "y"})
        self.assertEqual(getattr(ctx.exception, "code", ""), ONLINE_UNAVAILABLE)
        self.assertEqual([p for p in root.iterdir() if p.suffix == ".mp3"], [])

    def test_import_needs_dir(self):
        root = Path(tempfile.mkdtemp(prefix="garden_online_test_"))
        store = MusicStore(root / "music.json")
        svc = MusicOnlineService(store, lambda *a: {}, FakeFetch())
        with self.assertRaises(Exception):
            svc.import_track({"online_id": "online_wy_1"})

    def test_import_bad_id(self):
        _, _, svc, _ = self.build()
        with self.assertRaises(Exception):
            svc.import_track({"online_id": "online_xx_1"})

    def test_search_playlists(self):
        _, _, svc, _ = self.build()
        data = svc.search_playlists({"q": "测试", "limit": 5})
        self.assertEqual(data["total"], 1)      # 脏数据（id=bad）被丢掉
        self.assertEqual(data["playlists"][0]["name"], "测试歌单")

    def test_search_playlists_requires_query(self):
        _, _, svc, _ = self.build()
        with self.assertRaises(Exception):
            svc.search_playlists({"q": "  "})

    def test_playlist_detail(self):
        _, _, svc, _ = self.build()
        data = svc.playlist_detail({"playlist_id": "456"})
        self.assertEqual(data["playlist"]["name"], "测试歌单")
        self.assertEqual(data["playlist"]["track_count"], 2)
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["tracks"][0]["title"], "第一首")
        self.assertEqual(data["tracks"][0]["artist"], "甲")

    def test_playlist_detail_bad_id(self):
        _, _, svc, _ = self.build()
        for bad in ("", "abc", "../1", "online_wy_1"):
            with self.assertRaises(Exception):
                svc.playlist_detail({"playlist_id": bad})

    # ---- 固定在线歌单（星标 + 本地快照） ----
    def test_pin_snapshot_and_empty(self):
        _, store, svc, _ = self.build()
        self.assertEqual(pinned_id_of("online:456"), "456")
        for bad in ("", "online:", "online:abc", "pl1", "online:12:3"):
            self.assertIsNone(pinned_id_of(bad))
        self.assertIsNone(clean_pinned_playlist({"playlist_id": "bad"}))
        self.assertIsNone(clean_pinned_playlist({"id": "online:1", "playlist_id": "2"}))
        fixed = clean_pinned_playlist({"playlist_id": "9", "tracks": [
            {"online_id": "online_wy_1", "title": "甲"},
            {"id": "online_wy_1", "title": "重复"},
            {"id": "online_bad_2", "title": "坏 id"},
            {"online_id": "online_wy_3", "title": "丙"},
        ]})
        self.assertEqual(fixed["id"], "online:9")
        self.assertEqual([t["online_id"] for t in fixed["tracks"]],
                         ["online_wy_1", "online_wy_3"])

    def test_pin_creates_snapshot_and_default_source(self):
        _, store, svc, _ = self.build()
        out = svc.pin_playlist({"playlist_id": "456"})
        self.assertTrue(out["added"])
        self.assertEqual(out["playlist"]["id"], "online:456")
        self.assertEqual(out["playlist"]["name"], "测试歌单")
        self.assertEqual(out["playlist"]["track_count"], 2)
        self.assertEqual(len(out["online_playlists"]), 1)
        saved = store.read()["online_playlists"][0]
        self.assertEqual(saved["origin_name"], "测试歌单")
        self.assertFalse(saved["renamed"])
        self.assertEqual([t["online_id"] for t in saved["tracks"]],
                         ["online_wy_1", "online_wy_2"])
        # 快照落盘：换一个 store 实例还能读到
        fresh = MusicStore(store.path).read()["online_playlists"]
        self.assertEqual(fresh[0]["id"], "online:456")
        self.assertEqual(len(fresh[0]["tracks"]), 2)
        # 固定歌单作为默认来源：music_playlist_detail 走本地快照，不访问上游
        music = MusicService(store, lambda: {})
        listed = music.playlists()
        self.assertEqual(listed["online_playlists"][0]["track_count"], 2)
        detail = music.playlist_detail({"id": "online:456"})
        self.assertEqual(detail["playlist"]["name"], "测试歌单")
        self.assertTrue(detail["playlist"]["online"])
        self.assertEqual(detail["tracks"][0]["id"], "online_wy_1")
        self.assertEqual(detail["tracks"][0]["online_id"], "online_wy_1")
        self.assertTrue(detail["tracks"][0]["online"])
        self.assertEqual(detail["tracks"][1]["title"], "第二首")
        # 在线详情接口回 pinned 标记，切换临时标签时按默认来源处理
        self.assertTrue(svc.playlist_detail({"playlist_id": "456"})["pinned"])
        self.assertEqual(svc.playlist_detail({"playlist_id": "999"})["pinned"], False)

    def test_pin_idempotent_and_unpin(self):
        _, store, svc, _ = self.build()
        svc.pin_playlist({"playlist_id": "456"})
        again = svc.pin_playlist({"playlist_id": "456"})
        self.assertFalse(again["added"])
        self.assertEqual(len(again["online_playlists"]), 1)
        self.assertEqual(len(store.read()["online_playlists"]), 1)
        out = svc.unpin_playlist({"id": "online:456"})
        self.assertEqual(out["online_playlists"], [])
        music = MusicService(store, lambda: {})
        self.assertEqual(music.playlists()["online_playlists"], [])
        with self.assertRaises(Exception) as ctx:
            music.playlist_detail({"id": "online:456"})
        self.assertIn("歌单不存在", str(ctx.exception))
        with self.assertRaises(Exception):
            svc.unpin_playlist({"id": "online:456"})

    def test_pin_rename_refresh_keeps_custom_name_and_snapshot_on_failure(self):
        _, store, svc, fetch = self.build()
        svc.pin_playlist({"playlist_id": "456"})
        renamed = svc.rename_playlist({"id": "online:456", "name": "我的深夜歌单"})
        self.assertEqual(renamed["playlist"]["name"], "我的深夜歌单")
        self.assertTrue(renamed["playlist"]["renamed"])
        # 上游改名 + 多了一首：刷新后自定义名保留、origin_name 与曲目更新
        fetch.netease_playlist = lambda pid: {
            "id": pid, "name": "上游新名字", "cover": "http://img/new.jpg",
            "track_count": 3, "creator": "阿乙",
            "tracks": [
                {"id": 1, "name": "第一首", "ar": [{"name": "甲"}], "dt": 61000},
                {"id": 2, "name": "第二首", "ar": [{"name": "乙"}], "dt": 62000},
                {"id": 3, "name": "第三首", "ar": [{"name": "丙"}], "dt": 63000},
            ]}
        out = svc.refresh_playlist({"id": "online:456"})
        self.assertEqual(out["playlist"]["name"], "我的深夜歌单")
        self.assertEqual(out["playlist"]["origin_name"], "上游新名字")
        self.assertEqual(out["playlist"]["track_count"], 3)
        self.assertEqual([t["online_id"] for t in out["tracks"]],
                         ["online_wy_1", "online_wy_2", "online_wy_3"])
        self.assertEqual(out["tracks"][2]["title"], "第三首")
        self.assertEqual(store.read()["online_playlists"][0]["cover"], "http://img/new.jpg")
        # 上游挂掉：刷新报错，旧快照原样保留
        def boom(pid):
            raise FetchError("网络断了")
        fetch.netease_playlist = boom
        with self.assertRaises(Exception):
            svc.refresh_playlist({"id": "online:456"})
        kept = store.read()["online_playlists"][0]
        self.assertEqual(len(kept["tracks"]), 3)
        self.assertEqual(kept["name"], "我的深夜歌单")

    def test_pin_refresh_without_rename_follows_upstream_name(self):
        _, _, svc, fetch = self.build()
        svc.pin_playlist({"playlist_id": "456"})
        base = fetch.netease_playlist
        def renamed(pid):
            raw = base(pid)
            raw["name"] = "上游改名了"
            return raw
        fetch.netease_playlist = renamed
        out = svc.refresh_playlist({"id": "online:456"})
        self.assertEqual(out["playlist"]["name"], "上游改名了")
        self.assertEqual(out["playlist"]["origin_name"], "上游改名了")
        self.assertFalse(out["playlist"]["renamed"])

    def test_pin_validation_and_errors(self):
        _, _, svc, _ = self.build()
        for bad in ("", "abc", "../1"):
            with self.assertRaises(Exception):
                svc.pin_playlist({"playlist_id": bad})
        for call in (svc.unpin_playlist, svc.rename_playlist, svc.refresh_playlist):
            with self.assertRaises(Exception):
                call({"id": "online:456", "name": "x"})
        svc.pin_playlist({"playlist_id": "456"})
        for bad_name in ("", "   "):
            with self.assertRaises(Exception):
                svc.rename_playlist({"id": "online:456", "name": bad_name})
        with self.assertRaises(Exception):
            svc.rename_playlist({"id": "online:123", "name": "不存在"})
        with self.assertRaises(Exception):
            svc.rename_playlist({"id": "bad", "name": "x"})


class SettingsUseCase(unittest.TestCase):
    """在线源要真的用上设置：下载落点 / 每页条数 / 入库命名。"""

    def build(self):
        root = Path(tempfile.mkdtemp(prefix="garden_online_set_"))
        lib, dl = root / "lib", root / "dl"
        lib.mkdir()
        dl.mkdir()
        store = MusicStore(root / "music.json")
        music = MusicService(store, lambda: {})
        music.add_dir({"path": str(lib)})
        fetch = FakeFetch()
        return lib, dl, music, MusicOnlineService(store, music.rescan, fetch), fetch

    def test_download_dir_wins_over_library(self):
        lib, dl, music, online, fetch = self.build()
        out_settings = music.save_settings({"download_dir": str(dl)})
        self.assertEqual(out_settings["added_dir"], str(dl))   # 后端把它补进音乐目录
        out = online.import_track({"online_id": "online_wy_123", "title": "测试歌",
                                   "artist": "测试歌手"})
        self.assertEqual(Path(out["path"]).parent, dl)
        self.assertFalse((lib / "测试歌手 - 测试歌.mp3").exists())
        self.assertIsNotNone(out["track"])       # 补进目录后 rescan 能收录，不算白下

    def test_download_dir_falls_back_when_gone(self):
        lib, dl, music, online, fetch = self.build()
        music.save_settings({"download_dir": str(dl)})
        dl.rmdir()                       # 盘拔了 / 目录删了：静默回退，不该连入库都点不动
        out = online.import_track({"online_id": "online_wy_123", "title": "测试歌",
                                   "artist": "测试歌手"})
        self.assertEqual(Path(out["path"]).parent, lib)

    def test_name_format_title_first(self):
        lib, dl, music, online, fetch = self.build()
        music.save_settings({"download_dir": str(dl), "name_format": "title-artist"})
        out = online.import_track({"online_id": "online_wy_123", "title": "测试歌",
                                   "artist": "测试歌手"})
        self.assertEqual(Path(out["path"]).name, "测试歌 - 测试歌手.mp3")

    def test_search_uses_saved_limit(self):
        lib, dl, music, online, fetch = self.build()
        music.save_settings({"search_limit": 30})
        online.search({"q": "测试"})
        self.assertEqual(fetch.limits, [30])


class ApiCase(unittest.TestCase):
    def test_disabled(self):
        api = MusicApi(object(), None)
        res = api.online_search({"q": "x"})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], "NOT_IMPLEMENTED")

    def test_envelope_success(self):
        _, _, svc, _ = ServiceCase().build()
        api = MusicApi(object(), svc)
        res = api.online_search({"q": "测试", "limit": 3})
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["total"], 1)

    def test_playlist_endpoints(self):
        _, _, svc, _ = ServiceCase().build()
        api = MusicApi(object(), svc)
        found = api.online_playlist_search({"q": "测试"})
        self.assertTrue(found["ok"])
        self.assertEqual(found["data"]["total"], 1)
        detail = api.online_playlist_detail(
            {"playlist_id": found["data"]["playlists"][0]["playlist_id"]})
        self.assertTrue(detail["ok"])
        self.assertEqual(detail["data"]["total"], 2)

    def test_pin_endpoints(self):
        _, _, svc, _ = ServiceCase().build()
        api = MusicApi(object(), svc)
        pinned = api.online_playlist_pin({"playlist_id": "456"})
        self.assertTrue(pinned["ok"])
        self.assertTrue(pinned["data"]["added"])
        self.assertEqual(pinned["data"]["online_playlists"][0]["id"], "online:456")
        renamed = api.online_playlist_rename({"id": "online:456", "name": "新名字"})
        self.assertTrue(renamed["ok"])
        self.assertEqual(renamed["data"]["playlist"]["name"], "新名字")
        refreshed = api.online_playlist_refresh({"id": "online:456"})
        self.assertTrue(refreshed["ok"])
        self.assertEqual(refreshed["data"]["playlist"]["name"], "新名字")
        gone = api.online_playlist_unpin({"id": "online:456"})
        self.assertTrue(gone["ok"])
        self.assertEqual(gone["data"]["online_playlists"], [])
        bad = api.online_playlist_unpin({"id": "online:456"})
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error"]["code"], "NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
