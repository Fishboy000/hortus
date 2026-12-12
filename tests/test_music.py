"""音乐模块单测：纯口径 / 存储 / 服务 / API 信封。全部临时目录，不碰真实 data/。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.music_rules import (FAVORITE_ID, FAVORITE_NAME, clean_playlist,
                                  clean_track, dedup_ids, ensure_favorite,
                                  favorite_playlist, folder_options,
                                  folder_track_ids, remap_refs, rename_rel,
                                  sort_tracks, stable_id, suffix_ok)
from app.data.music_scan import scan_dirs
from app.data.music_store import MusicStore
from app.api.handlers.music import MusicApi
from app.errors import AppError
from app.services.music_service import MusicService


class RulesCase(unittest.TestCase):
    def test_suffix(self):
        self.assertTrue(suffix_ok("a.MP3"))
        self.assertTrue(suffix_ok("b.flac"))
        self.assertFalse(suffix_ok("c.txt"))

    def test_stable_id(self):
        self.assertEqual(stable_id("a/b.mp3"), stable_id("a\\b.mp3"))
        self.assertNotEqual(stable_id("a.mp3"), stable_id("b.mp3"))

    def test_clean_track_bad(self):
        self.assertIsNone(clean_track({}))
        self.assertIsNone(clean_track({"id": "x", "rel": "a"}))  # 缺 dir
        row = clean_track({"id": "x", "dir": "/d", "rel": "a.mp3",
                           "duration": "bad", "size": -5})
        self.assertEqual(row["duration"], 0.0)
        self.assertEqual(row["size"], 0)

    def test_clean_track_title_limit(self):
        row = clean_track({"id": "x", "dir": "/d", "rel": "a", "title": "字" * 200})
        self.assertEqual(len(row["title"]), 80)

    def test_dedup_and_playlist(self):
        self.assertEqual(dedup_ids(["a", "b", "a", "", "c"]), ["a", "b", "c"])
        pl = clean_playlist({"id": "p", "name": "  歌单  ", "tracks": ["a", "a", "b"]})
        self.assertEqual(pl["name"], "歌单")
        self.assertEqual(pl["tracks"], ["a", "b"])
        self.assertIsNone(clean_playlist({"id": "", "name": "x"}))

    def test_favorite_playlist_shape(self):
        pl = favorite_playlist(["b", "b", "a"])
        self.assertEqual(pl["id"], FAVORITE_ID)
        self.assertEqual(pl["name"], FAVORITE_NAME)
        self.assertEqual(pl["tracks"], ["b", "a"])

    def test_ensure_favorite_prepends_and_normalizes(self):
        out = ensure_favorite([
            {"id": "p", "name": "P", "tracks": ["x"]},
            {"id": FAVORITE_ID, "name": "旧名", "tracks": ["a", "a"]},
        ])
        self.assertEqual([p["id"] for p in out], [FAVORITE_ID, "p"])
        self.assertEqual(out[0]["name"], FAVORITE_NAME)
        self.assertEqual(out[0]["tracks"], ["a"])
        self.assertEqual(out[1]["tracks"], ["x"])
        # 旧库没有收藏歌单：补一条空的，且仍在最前
        only = ensure_favorite([{"id": "p", "name": "P", "tracks": []}])
        self.assertEqual(only[0]["id"], FAVORITE_ID)
        self.assertEqual(only[0]["tracks"], [])

    def test_sort(self):
        rows = [{"artist": "B", "title": "b"}, {"artist": "A", "title": "z"},
                {"artist": "", "title": "no"}]
        got = sort_tracks(rows)
        self.assertEqual([t["title"] for t in got], ["z", "b", "no"])

    def test_folder_options(self):
        tracks = [
            {"dir": "dm", "rel": "root.mp3"},
            {"dir": "dm", "rel": "CMJ/a.mp3"},
            {"dir": "dm", "rel": "CMJ/sub/b.mp3"},
        ]
        opts = {(f["dir"], f["prefix"]): f["count"] for f in folder_options(tracks)}
        self.assertEqual(opts[("dm", "")], 3)
        self.assertEqual(opts[("dm", "CMJ")], 2)
        self.assertEqual(opts[("dm", "CMJ/sub")], 1)

    def test_rename_rel(self):
        self.assertEqual(rename_rel("a/b.mp3", "新名"), "a/新名.mp3")
        self.assertEqual(rename_rel("a.mp3", "x"), "x.mp3")
        for bad in ("", "..", "../x", "a\\b", "x/y", "a:b", "a?b", "  "):
            self.assertIsNone(rename_rel("a/b.mp3", bad), bad)

    def test_remap_refs(self):
        pls = [{"id": "p", "name": "P", "tracks": ["old", "x", "old"]},
               {"id": "q", "name": "Q", "tracks": ["y"]}]
        got = remap_refs(pls, "old", "new")
        self.assertEqual(got[0]["tracks"], ["new", "x"])
        self.assertEqual(got[1]["tracks"], ["y"])

    def test_folder_track_ids_recursive(self):
        tracks = [
            {"id": "1", "dir": "dm", "rel": "root.mp3"},
            {"id": "2", "dir": "dm", "rel": "CMJ/a.mp3"},
            {"id": "3", "dir": "dm", "rel": "CMJ/sub/b.mp3"},
            {"id": "4", "dir": "dm", "rel": "CMJX/x.mp3"},
            {"id": "5", "dir": "em", "rel": "CMJ/y.mp3"},
        ]
        self.assertEqual(folder_track_ids(tracks, "dm", "CMJ"), ["2", "3"])
        self.assertEqual(folder_track_ids(tracks, "dm", ""),
                         ["1", "2", "3", "4"])
        self.assertEqual(folder_track_ids(tracks, "em", "CMJ"), ["5"])


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "music.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file(self):
        data = MusicStore(self.path).read()
        self.assertEqual(data["dirs"], [])
        self.assertEqual([p["id"] for p in data["playlists"]], [FAVORITE_ID])

    def test_roundtrip(self):
        store = MusicStore(self.path)
        store.write({"dirs": ["/d"], "tracks": [
            {"id": "x", "dir": "/d", "rel": "a.mp3", "title": "A"}],
            "playlists": [{"id": "p", "name": "P", "tracks": ["x"]}]})
        data = store.read()
        self.assertEqual(data["dirs"], ["/d"])
        self.assertEqual(data["tracks"][0]["title"], "A")
        self.assertEqual(data["playlists"][0]["id"], FAVORITE_ID)
        self.assertEqual(self._pl(data["playlists"], "p")["tracks"], ["x"])

    @staticmethod
    def _pl(playlists, ident):
        return next(p for p in playlists if p["id"] == ident)

    def test_dirty_shape(self):
        self.path.write_text("{bad json", encoding="utf-8")
        self.assertEqual(MusicStore(self.path).read()["tracks"], [])


class SettingsCase(unittest.TestCase):
    """音乐设置：默认值 / 形状清洗 / 下载位置校验 / 选目录对话框的起点。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.music_dir = self.root / "music"
        self.music_dir.mkdir()
        self.store = MusicStore(self.root / "music.json")
        self.service = MusicService(self.store, lambda: {})
        self.service.add_dir({"path": str(self.music_dir)})

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults(self):
        self.assertEqual(self.service.settings()["settings"],
                         {"download_dir": "", "search_limit": 20,
                          "name_format": "artist-title"})

    def test_save_clamps_and_drops_unknown(self):
        out = self.service.save_settings({"search_limit": 999, "name_format": "xxx",
                                          "download_dir": str(self.music_dir)})
        self.assertEqual(out["settings"]["search_limit"], 50)
        self.assertEqual(out["settings"]["name_format"], "artist-title")
        self.assertEqual(out["settings"]["download_dir"], str(self.music_dir))
        self.assertEqual(out["added_dir"], "")       # 已在曲库目录里，不该重复加
        self.service.save_settings({"evil": 1})          # 白名单外不落盘
        self.assertNotIn("evil", self.service.settings()["settings"])

    def test_download_dir_outside_library_gets_added(self):
        other = self.root / "downloads"
        other.mkdir()
        out = self.service.save_settings({"download_dir": str(other)})
        self.assertEqual(out["added_dir"], str(other))
        self.assertIn(str(other), [d["path"] for d in self.service.dirs()["dirs"]])

    def test_subdir_of_library_is_already_covered(self):
        inner = self.music_dir / "sub"
        inner.mkdir()
        out = self.service.save_settings({"download_dir": str(inner)})
        self.assertEqual(out["added_dir"], "")

    def test_reject_missing_dir(self):
        with self.assertRaises(AppError):
            self.service.save_settings({"download_dir": str(self.root / "nope")})
        self.assertEqual(self.service.settings()["settings"]["download_dir"], "")

    def test_pick_initial_order(self):
        self.assertEqual(self.service.pick_initial(), str(self.music_dir))
        other = self.root / "elsewhere"
        other.mkdir()
        self.service.save_settings({"download_dir": str(other)})
        self.assertEqual(self.service.pick_initial(), str(other))
        self.assertEqual(self.service.pick_initial(str(self.music_dir)), str(self.music_dir))
        self.assertEqual(self.service.pick_initial(str(self.root / "gone")), str(other))


class HistoryCase(unittest.TestCase):
    """在线搜索记录：跟曲库一起落盘。

    原来存 localStorage，而应用端口每次启动都由系统分配、origin 跟着变，
    记录看起来就是「一重启全没了」——这几条钉住「换实例还在」。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = MusicStore(self.root / "music.json")
        self.service = MusicService(self.store, lambda: {})

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_empty(self):
        self.assertEqual(self.service.history()["history"], [])

    def test_save_dedups_but_keeps_position(self):
        out = self.service.save_history({"history": ["雨爱", "孤勇者", "雨爱"]})
        self.assertEqual(out["history"], ["雨爱", "孤勇者"])

    def test_blank_and_limit(self):
        words = ["", "   ", None] + ["词%d" % i for i in range(12)]
        self.assertEqual(len(self.service.save_history({"history": words})["history"]), 8)
        self.assertNotIn("", self.service.history()["history"])

    def test_bad_shape_falls_back(self):
        self.assertEqual(self.service.save_history({"history": "不是数组"})["history"], [])

    def test_survives_new_store_instance(self):
        self.service.save_history({"history": ["起风了", "漠河舞厅"]})
        again = MusicService(MusicStore(self.root / "music.json"), lambda: {})
        self.assertEqual(again.history()["history"], ["起风了", "漠河舞厅"])

    def test_corrupt_history_does_not_break_library(self):
        self.store.write({"tracks": [], "playlists": [], "history": {"x": 1}})
        self.assertEqual(self.store.read()["history"], [])


class ScanBoundaryCase(unittest.TestCase):
    def test_unreadable_dir_is_skipped_not_exception(self):
        class BadPath:
            def __init__(self, raw):
                self.raw = raw

            def is_dir(self):
                raise OSError('换账号后无权访问')

        with patch('app.data.music_scan.Path', BadPath):
            rows, skipped = scan_dirs(["missing-music-dir"])
        self.assertEqual(rows, [])
        self.assertEqual(skipped, 1)


class ApiCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = MusicStore(Path(self.tmp.name) / "music.json")
        self.service = MusicService(self.store, lambda: {})
        self.api = MusicApi(self.service)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _pl(playlists, ident):
        return next(p for p in playlists if p["id"] == ident)

    def test_add_dir_invalid(self):
        out = self.api.add_dir({"path": ""})
        self.assertFalse(out["ok"])

    def test_unreadable_dir_shown_invalid_not_internal_error(self):
        self.store.write({"dirs": ["not-a-real-music-dir"], "tracks": [], "playlists": []})

        class BadPath:
            def __init__(self, raw):
                self.raw = raw

            def is_dir(self):
                raise OSError('换账号后无权访问')

        with patch('app.services.music_service.Path', BadPath):
            out = self.api.dirs()
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["dirs"],
                         [{"path": "not-a-real-music-dir", "exists": False}])

    def test_unresolvable_add_dir_is_bad_arg(self):
        class BadPath:
            def __init__(self, raw):
                self.raw = raw

            def expanduser(self):
                raise RuntimeError('无法解析用户目录')

        with patch('app.services.music_service.Path', BadPath):
            out = self.api.add_dir({"path": "~ghost"})
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"]["code"], "INVALID_ARG")

    def test_playlist_flow(self):
        self.api.add_dir({"path": "/tmp"})
        created = self.api.playlist_create({"name": "列表"})
        self.assertTrue(created["ok"])
        ident = created["data"]["playlist"]["id"]
        self.api.playlist_rename({"id": ident, "name": "新名"})
        self.api.playlist_delete({"id": ident})
        out = self.api.playlists()
        self.assertEqual([p["id"] for p in out["data"]["playlists"]],
                         [FAVORITE_ID])
        self.assertTrue(out["data"]["playlists"][0]["fav"])

    def test_playlist_add_missing_track(self):
        created = self.api.playlist_create({"name": "L"})
        ident = created["data"]["playlist"]["id"]
        out = self.api.playlist_add({"id": ident, "track_id": "ghost"})
        self.assertFalse(out["ok"])

    def test_detail_missing(self):
        out = self.api.playlist_detail({"id": "ghost"})
        self.assertFalse(out["ok"])

    def test_import_folder(self):
        # 造曲库：根目录 1 首 + CMJ 子目录 2 首（含更深一层）+ 同名前缀干扰项
        self.store.write({"dirs": [], "playlists": [], "tracks": [
            {"id": "1", "dir": "dm", "rel": "root.mp3", "title": "R"},
            {"id": "2", "dir": "dm", "rel": "CMJ/a.mp3", "title": "A"},
            {"id": "3", "dir": "dm", "rel": "CMJ/sub/b.mp3", "title": "B"},
            {"id": "4", "dir": "dm", "rel": "CMJX/x.mp3", "title": "X"},
        ]})
        folders = self.api.folders()
        self.assertTrue(folders["ok"])
        pl = self.api.playlist_create({"name": "导入测试"})
        ident = pl["data"]["playlist"]["id"]
        got = self.api.playlist_import_folder(
            {"id": ident, "dir": "dm", "prefix": "CMJ"})
        self.assertTrue(got["ok"])
        self.assertEqual(got["data"]["added"], 2)
        self.assertEqual(got["data"]["playlist"]["tracks"], ["2", "3"])
        # 再导一次应全部跳过，不重复
        again = self.api.playlist_import_folder(
            {"id": ident, "dir": "dm", "prefix": "CMJ"})
        self.assertEqual(again["data"]["added"], 0)
        self.assertEqual(again["data"]["playlist"]["tracks"], ["2", "3"])

    def test_track_rename_syncs_file_and_refs(self):
        root = Path(self.tmp.name)
        old = root / "old.mp3"
        old.write_bytes(b"audio")
        tid = stable_id("old.mp3")
        self.store.write({"dirs": [str(root)], "tracks": [
            {"id": tid, "dir": str(root), "rel": "old.mp3", "title": "Old",
             "artist": "A", "album": "", "duration": 1.0, "size": 5}],
            "playlists": [{"id": "p", "name": "P", "tracks": [tid, "x"]}]})
        out = self.api.track_rename({"id": tid, "name": "新名"})
        self.assertTrue(out["ok"])
        self.assertFalse(old.exists())
        new = root / "新名.mp3"
        self.assertTrue(new.exists())
        self.assertEqual(new.read_bytes(), b"audio")
        new_id = stable_id("新名.mp3")
        self.assertEqual(out["data"]["id"], new_id)
        self.assertEqual(self._pl(out["data"]["playlists"], "p")["tracks"],
                         [new_id, "x"])
        saved = self.store.read()
        self.assertEqual(saved["tracks"][0]["rel"], "新名.mp3")
        self.assertEqual(saved["tracks"][0]["title"], "新名")
        self.assertEqual(self._pl(saved["playlists"], "p")["tracks"],
                         [new_id, "x"])

    def test_track_rename_refuses_bad_and_duplicate(self):
        root = Path(self.tmp.name)
        old = root / "old.mp3"
        old.write_bytes(b"audio")
        (root / "taken.mp3").write_bytes(b"other")
        tid = stable_id("old.mp3")
        self.store.write({"dirs": [str(root)], "tracks": [
            {"id": tid, "dir": str(root), "rel": "old.mp3", "title": "Old"}],
            "playlists": []})
        for bad in ("../escape", "sub/x"):
            self.assertFalse(self.api.track_rename({"id": tid, "name": bad})["ok"])
        self.assertFalse(self.api.track_rename({"id": tid, "name": "taken"})["ok"])
        self.assertTrue(old.exists())

    def test_import_folder_empty(self):
        pl = self.api.playlist_create({"name": "空导入"})
        ident = pl["data"]["playlist"]["id"]
        out = self.api.playlist_import_folder(
            {"id": ident, "dir": "none-root", "prefix": ""})
        self.assertFalse(out["ok"])

    def test_track_delete_removes_file_and_refs(self):
        root = Path(self.tmp.name)
        gone = root / "gone.mp3"
        gone.write_bytes(b"audio")
        tid = stable_id("gone.mp3")
        self.store.write({"dirs": [str(root)], "tracks": [
            {"id": tid, "dir": str(root), "rel": "gone.mp3", "title": "Gone",
             "artist": "", "album": "", "duration": 1.0, "size": 5}],
            "playlists": [{"id": "p", "name": "P", "tracks": [tid, "x"]}]})
        out = self.api.track_delete({"id": tid})
        self.assertTrue(out["ok"])
        self.assertTrue(out["data"]["file_removed"])
        self.assertFalse(gone.exists())
        self.assertEqual(self._pl(out["data"]["playlists"], "p")["tracks"], ["x"])
        saved = self.store.read()
        self.assertEqual(saved["tracks"], [])
        self.assertEqual(self._pl(saved["playlists"], "p")["tracks"], ["x"])

    def test_track_delete_missing_file_still_cleans_index(self):
        root = Path(self.tmp.name)
        tid = stable_id("nofile.mp3")
        self.store.write({"dirs": [str(root)], "tracks": [
            {"id": tid, "dir": str(root), "rel": "nofile.mp3", "title": "N"}],
            "playlists": [{"id": "p", "name": "P", "tracks": [tid]}]})
        out = self.api.track_delete({"id": tid})
        self.assertTrue(out["ok"])
        self.assertFalse(out["data"]["file_removed"])
        saved = self.store.read()
        self.assertEqual(saved["tracks"], [])
        self.assertEqual(self._pl(saved["playlists"], "p")["tracks"], [])

    def test_track_delete_unknown(self):
        self.assertFalse(self.api.track_delete({"id": "ghost"})["ok"])

    def test_track_delete_out_of_scope_keeps_file(self):
        # 曲目 dir 不在登记目录内：磁盘文件一律不碰，只清索引
        root = Path(self.tmp.name)
        keep = root / "keep.mp3"
        keep.write_bytes(b"audio")
        tid = stable_id("keep.mp3")
        self.store.write({"dirs": [], "tracks": [
            {"id": tid, "dir": str(root), "rel": "keep.mp3", "title": "Keep"}],
            "playlists": []})
        out = self.api.track_delete({"id": tid})
        self.assertTrue(out["ok"])
        self.assertFalse(out["data"]["file_removed"])
        self.assertTrue(keep.exists())
        self.assertEqual(self.store.read()["tracks"], [])

    def test_track_reveal_selects_file(self):
        root = Path(self.tmp.name)
        song = root / "here.mp3"
        song.write_bytes(b"audio")
        tid = stable_id("here.mp3")
        self.store.write({"dirs": [str(root)], "tracks": [
            {"id": tid, "dir": str(root), "rel": "here.mp3", "title": "Here"}],
            "playlists": []})
        hits = []
        self.service.reveal = lambda p: hits.append(p) or True
        out = self.api.track_reveal({"id": tid})
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["name"], "here.mp3")
        self.assertEqual(hits, [song.resolve()])

    def test_track_reveal_rejects_missing_unknown_and_scope(self):
        root = Path(self.tmp.name)
        tid = stable_id("nofile.mp3")
        self.store.write({"dirs": [str(root)], "tracks": [
            {"id": tid, "dir": str(root), "rel": "nofile.mp3", "title": "N"}],
            "playlists": []})
        called = []
        self.service.reveal = lambda p: called.append(p) or True
        self.assertFalse(self.api.track_reveal({"id": tid})["ok"])      # 文件已不在
        self.assertFalse(self.api.track_reveal({"id": "ghost"})["ok"])  # 曲目不存在
        # 目录未登记（越界）：一律不交给文件管理器
        self.store.write({"dirs": [], "tracks": [
            {"id": tid, "dir": str(root), "rel": "nofile.mp3", "title": "N"}],
            "playlists": []})
        self.assertFalse(self.api.track_reveal({"id": tid})["ok"])
        self.assertEqual(called, [])

    def test_track_reveal_without_platform_hook(self):
        root = Path(self.tmp.name)
        song = root / "here.mp3"
        song.write_bytes(b"audio")
        tid = stable_id("here.mp3")
        self.store.write({"dirs": [str(root)], "tracks": [
            {"id": tid, "dir": str(root), "rel": "here.mp3", "title": "Here"}],
            "playlists": []})
        self.assertFalse(self.api.track_reveal({"id": tid})["ok"])      # reveal 未注入

    def test_favorite_toggle_and_flags(self):
        root = Path(self.tmp.name)
        song = root / "fav.mp3"
        song.write_bytes(b"audio")
        tid = stable_id("fav.mp3")
        self.store.write({"dirs": [str(root)], "tracks": [
            {"id": tid, "dir": str(root), "rel": "fav.mp3", "title": "Fav"}],
            "playlists": []})
        on = self.api.favorite_set({"id": tid, "liked": True})
        self.assertTrue(on["ok"])
        self.assertTrue(on["data"]["liked"])
        self.assertEqual(self.api.favorites()["data"]["ids"], [tid])
        lists = self.api.playlists()["data"]["playlists"]
        self.assertEqual(lists[0]["id"], FAVORITE_ID)
        self.assertEqual(lists[0]["tracks"], [tid])
        self.assertTrue(lists[0]["fav"])
        self.assertTrue(self.api.tracks()["data"]["tracks"][0]["favorite"])
        detail = self.api.playlist_detail({"id": FAVORITE_ID})["data"]
        self.assertTrue(detail["playlist"]["fav"])
        self.assertEqual([t["id"] for t in detail["tracks"]], [tid])
        self.assertTrue(detail["tracks"][0]["favorite"])
        off = self.api.favorite_set({"id": tid, "liked": False})
        self.assertFalse(off["data"]["liked"])
        self.assertEqual(self.api.favorites()["data"]["ids"], [])
        self.assertEqual(self.store.read()["playlists"][0]["tracks"], [])
        self.assertFalse(self.api.tracks()["data"]["tracks"][0]["favorite"])

    def test_favorite_playlist_protected(self):
        self.assertFalse(self.api.playlist_rename(
            {"id": FAVORITE_ID, "name": "改个名"})["ok"])
        self.assertFalse(self.api.playlist_delete({"id": FAVORITE_ID})["ok"])
        self.assertEqual(self.api.playlists()["data"]["playlists"][0]["name"],
                         FAVORITE_NAME)

    def test_favorite_unknown_track(self):
        self.assertFalse(self.api.favorite_set({"id": "ghost", "liked": True})["ok"])

    def test_track_delete_clears_favorite(self):
        root = Path(self.tmp.name)
        song = root / "d.mp3"
        song.write_bytes(b"audio")
        tid = stable_id("d.mp3")
        self.store.write({"dirs": [str(root)], "tracks": [
            {"id": tid, "dir": str(root), "rel": "d.mp3", "title": "D"}],
            "playlists": []})
        self.api.favorite_set({"id": tid, "liked": True})
        self.api.track_delete({"id": tid})
        self.assertEqual(self.store.read()["playlists"][0]["tracks"], [])
        self.assertEqual(self.api.favorites()["data"]["ids"], [])


if __name__ == "__main__":
    unittest.main()
