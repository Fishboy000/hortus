"""存量壁纸视频批量迁移 1080p 的行为测试：保留原片、只换引用、可重入。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core import wallpaper_video as wv
from app.data.startpage_store import StartPageStore
from app.services import wallpaper_migration as mig

GOOD = {"codec": "h264", "width": 1920, "height": 1080, "kbps": 2500}
UHD = {"codec": "h264", "width": 2560, "height": 1440, "kbps": 9000}


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wall = self.root / "wallpapers"
        self.wall.mkdir()
        self.store = StartPageStore(self.root / "startpage.json")
        self.probes = {}
        self.encoded = []

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _seed(self, files, wallpaper=None, name=None) -> None:
        bgs = []
        for i, file_name in enumerate(files):
            bgs.append({"id": f"bg_{i}", "file": file_name, "kind": "video",
                        "name": file_name, "dim": 0.3, "blur": 0, "ink": "auto"})
        data = {"version": 1,
                "wallpaper": {"file": wallpaper if wallpaper is not None else (files[0] if files else ""),
                              "kind": "video" if files else "none", "dim": 0.3, "blur": 0, "ink": "auto"},
                "backgrounds": bgs, "rotation": {"enabled": False, "mode": "sequence", "cursor": 0},
                "apps": [], "bookmarks": []}
        self.store.write(data)
        if name:
            for p in self.wall.iterdir():
                p.rename(self.wall / p.name)

    def _video(self, name: str, payload: bytes = b"x" * 1000, probe=None) -> Path:
        path = self.wall / name
        path.write_bytes(payload)
        self.probes[name] = probe if probe is not None else UHD
        return path

    def _probe(self, path: Path):
        return self.probes.get(path.name, GOOD)

    def _shrink(self, src: Path, dst: Path):
        self.encoded.append(Path(src).name)
        dst.write_bytes(b"tiny")
        return True, "转好了"

    def _run(self, **kw):
        opts = {"probe": self._probe, "shrink": kw.pop("shrink", self._shrink)}
        opts.update(kw)
        return mig.migrate_wallpapers(self.store, self.wall, opts)


class TestMigrate(_Case):
    def test_转换并更新引用_原片保留(self) -> None:
        a = self._video("a.mp4", b"original-a" * 200)
        self._video("b.mp4", b"small", GOOD)
        self._seed(["a.mp4", "b.mp4"])
        result = self._run()
        self.assertEqual([x["from"] for x in result["converted"]], ["a.mp4"])
        self.assertEqual(result["converted"][0]["to"], "a_1080.mp4")
        self.assertEqual(result["saved_bytes"], a.stat().st_size - 4)
        self.assertEqual(a.read_bytes(), b"original-a" * 200)       # 原片不删
        self.assertEqual((self.wall / "a_1080.mp4").read_bytes(), b"tiny")
        data = self.store.read()
        self.assertEqual(data["wallpaper"]["file"], "a_1080.mp4")
        self.assertEqual([x["file"] for x in data["backgrounds"]], ["a_1080.mp4", "b.mp4"])
        self.assertEqual(data["backgrounds"][0]["id"], "bg_0")      # id / name 不变
        self.assertEqual(data["backgrounds"][0]["name"], "a.mp4")

    def test_已是1080p不调用转码(self) -> None:
        self._video("ok.mp4", b"ok", GOOD)
        self._seed(["ok.mp4"])
        result = self._run()
        self.assertEqual(result["converted"], [])
        self.assertEqual(len(result["skipped"]), 1)
        self.assertEqual(self.encoded, [])

    def test_转码失败保留旧引用_清理临时文件(self) -> None:
        self._video("a.mp4")
        self._seed(["a.mp4"])
        result = self._run(shrink=lambda s, d: (False, "编码器炸了"))
        self.assertEqual(result["failed"][0]["reason"], "编码器炸了")
        self.assertEqual(self.store.read()["wallpaper"]["file"], "a.mp4")
        self.assertEqual(list(self.wall.glob(".migrate-*")), [])

    def test_转码异常不中断且保留原片(self) -> None:
        self._video("a.mp4")
        self._seed(["a.mp4"])
        def boom(s, d):
            raise RuntimeError("boom")
        result = self._run(shrink=boom)
        self.assertEqual(result["converted"], [])
        self.assertEqual(result["failed"][0]["reason"], "boom")
        self.assertTrue((self.wall / "a.mp4").exists())

    def test_产物更大按失败保留原片(self) -> None:
        self._video("a.mp4", b"x" * 100)
        self._seed(["a.mp4"])
        def bigger(s, d):
            d.write_bytes(b"x" * 500)
            return True, "ok"
        result = self._run(shrink=bigger)
        self.assertEqual(result["failed"][0]["reason"], "转码产物没有更小，保留原片")
        self.assertEqual(self.store.read()["wallpaper"]["file"], "a.mp4")
        self.assertEqual(list(self.wall.glob(".migrate-*")), [])

    def test_复用已有有效1080p产物(self) -> None:
        self._video("a.mp4", b"x" * 1000)
        self._video("a_1080.mp4", b"tiny", GOOD)
        self._seed(["a.mp4"])
        result = self._run()
        self.assertEqual(self.encoded, [])
        self.assertEqual(result["reused"][0]["to"], "a_1080.mp4")
        self.assertEqual(self.store.read()["wallpaper"]["file"], "a_1080.mp4")

    def test_已有同名目标但无效时另起安全名(self) -> None:
        self._video("a.mp4", b"x" * 1000)
        self._video("a_1080.mp4", b"bad", UHD)
        self._seed(["a.mp4"])
        result = self._run()
        self.assertEqual(result["converted"][0]["to"], "a_1080_2.mp4")
        self.assertEqual(self.store.read()["wallpaper"]["file"], "a_1080_2.mp4")

    def test_已是1080后缀但需压缩时用_opt后缀(self) -> None:
        self._video("a_1080.mp4", b"x" * 1000, {"codec": "h264", "width": 1920,
                                                "height": 1080, "kbps": 9000})
        self._seed(["a_1080.mp4"])
        result = self._run()
        self.assertEqual(result["converted"][0]["to"], "a_1080_opt_1080.mp4")

    def test_干跑不转码不写盘(self) -> None:
        self._video("a.mp4")
        self._seed(["a.mp4"])
        before = (self.root / "startpage.json").read_bytes()
        result = self._run(dry_run=True)
        self.assertEqual(result["converted"][0]["to"], "a_1080.mp4")
        self.assertEqual(self.encoded, [])
        self.assertEqual((self.root / "startpage.json").read_bytes(), before)

    def test_缺文件与图片安全跳过(self) -> None:
        self._video("ok.mp4", b"ok", GOOD)
        (self.wall / "pic.png").write_bytes(b"png")
        self._seed(["missing.mp4", "ok.mp4", "pic.png"])
        result = self._run()
        self.assertEqual(result["scanned"], 2)        # 只扫 mp4/webm 引用
        self.assertEqual(result["skipped"][0]["reason"], "文件不存在，跳过")

    def test_再次运行幂等(self) -> None:
        self._video("a.mp4", b"x" * 1000)
        self._seed(["a.mp4"])
        self._run()
        self.probes["a_1080.mp4"] = GOOD
        result = self._run()
        self.assertEqual(result["converted"], [])
        self.assertEqual(result["skipped"][0]["file"], "a_1080.mp4")
        self.assertEqual(len(self.encoded), 1)

    def test_转码期间配置被改不丢改动(self) -> None:
        self._video("a.mp4")
        self._seed(["a.mp4"])
        def shrink_and_edit(src, dst):
            data = self.store.read()
            data["backgrounds"][0]["name"] = "用户刚改的名"
            data["apps"] = [{"id": "n1", "name": "新站点", "url": "https://example.com",
                             "icon": "", "x": 0, "y": 0}]
            self.store.write(data)
            dst.write_bytes(b"tiny")
            return True, "ok"
        self._run(shrink=shrink_and_edit)
        data = self.store.read()
        self.assertEqual(data["backgrounds"][0]["file"], "a_1080.mp4")
        self.assertEqual(data["backgrounds"][0]["name"], "用户刚改的名")
        self.assertEqual(data["apps"][0]["name"], "新站点")

    def test_webm按mp4产物迁移(self) -> None:
        self._video("old.webm", b"x" * 1000)
        self._seed(["old.webm"])
        result = self._run()
        self.assertEqual(result["converted"][0]["to"], "old_1080.mp4")
        self.assertEqual(self.store.read()["backgrounds"][0]["file"], "old_1080.mp4")


if __name__ == "__main__":
    unittest.main()