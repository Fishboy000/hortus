"""未引用壁纸归档测试：只移不删、引用保护、碰撞与失败边界。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data.startpage_store import StartPageStore
from app.services import wallpaper_cleanup as cleanup


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wall = self.root / "wallpapers"
        self.wall.mkdir()
        self.backups = self.root / "backups"
        self.store = StartPageStore(self.root / "startpage.json")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _seed(self, refs, files) -> None:
        for name, payload in files.items():
            path = self.wall / name
            if isinstance(payload, dict):
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.write_bytes(payload)
        bgs = [{"id": f"bg_{i}", "file": f, "kind": "video", "name": f}
               for i, f in enumerate(refs)]
        self.store.write({
            "version": 1,
            "wallpaper": {"file": refs[0] if refs else "", "kind": "video"},
            "backgrounds": bgs,
            "rotation": {"enabled": False, "mode": "sequence", "cursor": 0},
            "apps": [], "bookmarks": [],
        })

    def _run(self, **kw):
        opts = {"dry_run": kw.pop("dry_run", False), "stamp": "20261217_101500",
                "suffixes": kw.pop("suffixes", None)}
        opts.update(kw)
        return cleanup.archive_unreferenced(self.store, self.wall,
                                            self.backups, opts)


class TestArchive(_Case):
    def test_干跑只列清单不建目录不移动(self) -> None:
        self._seed(["used.mp4"], {"used.mp4": b"u", "old.mp4": b"old" * 10})
        result = self._run(dry_run=True)
        self.assertEqual([x["name"] for x in result["moved"]], ["old.mp4"])
        self.assertEqual(result["moved_bytes"], 0)
        self.assertFalse(self.backups.exists())
        self.assertTrue((self.wall / "old.mp4").exists())

    def test_归档未引用_保留引用与临时文件(self) -> None:
        files = {
            "used.mp4": b"u", "bg.png": b"b", "old.mp4": b"o" * 100,
            "old.jpg": b"j" * 50, ".upload-tmp.mp4": b"t", "note.txt": b"n",
        }
        self._seed(["used.mp4", "bg.png"], files)
        result = self._run()
        self.assertEqual(result["scanned"], 2)
        self.assertEqual(result["moved_bytes"], 150)
        self.assertEqual(sorted(x["name"] for x in result["moved"]),
                         ["old.jpg", "old.mp4"])
        out = Path(result["archive_dir"])
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["old.jpg", "old.mp4"])
        self.assertFalse((self.wall / "old.mp4").exists())
        self.assertTrue((self.wall / "used.mp4").exists())
        self.assertTrue((self.wall / "bg.png").exists())
        self.assertTrue((self.wall / ".upload-tmp.mp4").exists())
        self.assertTrue((self.wall / "note.txt").exists())

    def test_同一文件同时被壁纸与背景引用也受保护(self) -> None:
        self._seed(["same.mp4"], {"same.mp4": b"s"})
        data = self.store.read()
        data["wallpaper"]["file"] = "same.mp4"
        self.store.write(data)
        result = self._run()
        self.assertEqual(result["scanned"], 0)
        self.assertTrue((self.wall / "same.mp4").exists())
        self.assertFalse(self.backups.exists())

    def test_没有可归档文件时不创建空目录(self) -> None:
        self._seed(["used.mp4"], {"used.mp4": b"u"})
        result = self._run()
        self.assertEqual(result["moved"], [])
        self.assertEqual(result["archive_dir"], "")
        self.assertFalse(self.backups.exists())

    def test_归档目录与文件重名时自动加序号(self) -> None:
        self.archive = self.backups / "wallpapers_archive_20261217_101500"
        self.archive.mkdir(parents=True)
        (self.archive / "old.mp4").write_bytes(b"existing")
        self._seed(["used.mp4"], {"used.mp4": b"u", "old.mp4": b"new"})
        result = self._run()
        out = Path(result["archive_dir"])
        self.assertEqual(out.name, "wallpapers_archive_20261217_101500_2")
        self.assertEqual((out / "old.mp4").read_bytes(), b"new")
        self.assertEqual((self.archive / "old.mp4").read_bytes(), b"existing")

    def test_同目录已有同名文件时另起_2(self) -> None:
        self.archive = self.backups / "wallpapers_archive_20261217_101500"
        self.archive.mkdir(parents=True)
        (self.archive / "old.mp4").write_bytes(b"keep")
        self._seed(["used.mp4"], {"used.mp4": b"u", "old.mp4": b"new"})
        # 让 _unique_dir 认为目录不冲突，单独验 _unique_file 的退让
        self.assertEqual(cleanup._unique_file(self.archive, "old.mp4").name,
                         "old_2.mp4")

    def test_单个文件移动失败不影响其余文件(self) -> None:
        self._seed(["used.mp4"], {"used.mp4": b"u", "a.mp4": b"a", "b.mp4": b"b"})
        real_move = cleanup.shutil.move

        def flaky(src, dst):
            if Path(src).name == "a.mp4":
                raise OSError("占用")
            return real_move(src, dst)

        with mock.patch.object(cleanup.shutil, "move", side_effect=flaky):
            result = self._run()
        self.assertEqual([x["name"] for x in result["failed"]], ["a.mp4"])
        self.assertEqual([x["name"] for x in result["moved"]], ["b.mp4"])
        self.assertTrue((self.wall / "a.mp4").exists())
        self.assertFalse((self.wall / "b.mp4").exists())

    def test_创建归档目录失败时原文件不动(self) -> None:
        self._seed(["used.mp4"], {"used.mp4": b"u", "old.mp4": b"o"})
        with mock.patch.object(Path, "mkdir", side_effect=OSError("只读")):
            result = self._run()
        self.assertEqual(result["moved"], [])
        self.assertEqual(result["failed"][0]["name"], "old.mp4")
        self.assertTrue((self.wall / "old.mp4").exists())

    def test_子目录与非白名单后缀不碰(self) -> None:
        self._seed(["used.mp4"], {"used.mp4": b"u", "sub.mp4": {}, "x.txt": b"x"})
        result = self._run()
        self.assertEqual(result["moved"], [])
        self.assertTrue((self.wall / "sub.mp4").is_dir())

    def test_损坏的引用块类型安全兜底(self) -> None:
        self.assertEqual(cleanup._referenced({"wallpaper": "bad",
                                              "backgrounds": None}), set())
        self.assertEqual(cleanup._referenced({"wallpaper": {"file": " a.mp4 "},
                                              "backgrounds": [{"file": "b.mp4"},
                                                              "x", {}]}),
                         {"a.mp4", "b.mp4"})


if __name__ == "__main__":
    unittest.main()