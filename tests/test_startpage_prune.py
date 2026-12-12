"""起始页旧壁纸淘汰（P0-1）的行为测试。

钉住几条容易「看起来更对」但会把功能改坏的口径：

1. 清理发生在 `save_upload` 里，而前端是先上传、再另调 `startpage_set`
   写引用——这一刻 startpage.json 还指向**上一张**。新落盘的文件因此是
   「未引用」里 mtime 最新的，必须靠排序自然入选，不能额外占一个保护名额，
   否则稳态会变成「当前 + 1 + N」而非验收要求的「当前 + N」。
2. 当前引用哪怕 mtime 最旧也绝不删。
3. 只认壁纸后缀白名单里的真实文件：`.upload-*` 临时文件、用户自己放的
   txt、子目录都不该被清理顺手带走。
4. 清理失败（单个文件占用 / 整轮异常）只记日志，上传必须照常成功。
5. `keep_days=0` 是默认档（纯按数量即时淘汰）；>0 时才加年龄门槛。

用真实临时目录 + 真实 StartPageStore 写盘，不 mock 存储层。
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.config import CONFIG
from app.data.startpage_store import StartPageStore
from app.errors import AppError
from app.services.startpage_service import StartPageService

SVC_LOGGER = "app.services.startpage_service"
OLD_NS = 1_600_000_000_000_000_000        # 2020 年，稳定早于任何真实「现在」


def _touch(path: Path, mtime_ns: int) -> None:
    path.write_bytes(b"wp" * 8)
    os.utime(path, ns=(mtime_ns, mtime_ns))


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wall = self.root / "wallpapers"
        self.wall.mkdir()
        self.svc = StartPageService(StartPageStore(self.root / "startpage.json"),
                                    self.wall)
        self._seq = 0

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ---------------- helpers ----------------
    def _upload(self, suffix: str = ".png") -> str:
        """造一份真实上传：`temp_path` → 写字节 → `save_upload`。"""
        temp = self.svc.temp_path(suffix)
        temp.write_bytes(b"x" * 16)
        now = time.time_ns() + self._seq       # 严格递增，避免同秒并列导致排序不稳
        self._seq += 1
        os.utime(temp, ns=(now, now))
        return self.svc.save_upload(temp, "wallpaper" + suffix)["file"]

    def _reference(self, name: str) -> None:
        """模拟单背景模式的引用替换，保持旧清理验收的数量口径。"""
        wall = {"file": name, "kind": "image", "name": name}
        self.svc.update({"wallpaper": wall, "backgrounds": [wall]})

    def _wallpapers(self) -> list[str]:
        return sorted(p.name for p in self.wall.iterdir()
                      if p.is_file() and not p.name.startswith(".")
                      and p.suffix.lower() in CONFIG["startpage_wallpaper_suffixes"])


class TestAcceptance(_Case):
    """交办单 P0-1 的验收项。"""

    def test_连传6次只剩当前加3份旧文件(self) -> None:
        seed = "wp_seed.png"
        _touch(self.wall / seed, OLD_NS)
        self._reference(seed)
        with self.assertLogs(SVC_LOGGER, level="INFO") as logs:
            for _ in range(6):
                fresh = self._upload()
                self.assertIn(fresh, self._wallpapers(), "刚上传的不能自己清掉")
                self._reference(fresh)
                self.assertEqual(self.svc.read()["wallpaper"]["file"], fresh)
                self.assertIn(fresh, self._wallpapers(), "当前引用必须始终在")
        left = self._wallpapers()
        self.assertEqual(len(left), 4, left)          # 当前 1 + 旧 3
        self.assertIn(self.svc.read()["wallpaper"]["file"], left)
        self.assertTrue(any("壁纸清理" in line for line in logs.output),
                        "验收要求日志里有清理记录")

    def test_默认口径是keep3且天数门槛关闭(self) -> None:
        self.assertEqual(CONFIG["startpage_wallpaper_keep"], 3)
        self.assertEqual(CONFIG["startpage_wallpaper_keep_days"], 0)


class TestProtect(_Case):
    """保护名额与时序。"""

    def test_当前引用即便mtime最旧也不删(self) -> None:
        names = [f"wp_{i:02d}.png" for i in range(7)]
        for i, name in enumerate(names):
            _touch(self.wall / name, OLD_NS + i * 1_000_000_000)
        self._reference(names[0])                  # 最旧的那张是当前引用
        fresh = self._upload()
        left = set(self._wallpapers())
        self.assertEqual(len(left), 4, left)
        self.assertEqual(left & set(names),
                         {names[0], names[5], names[6]}, "删的必须是最旧的那几张")
        self.assertIn(fresh, left)

    def test_keep为0时新上传文件不会被自己清掉(self) -> None:
        for i in range(3):
            _touch(self.wall / f"wp_old_{i}.png", OLD_NS + i)
        with mock.patch.dict(CONFIG, {"startpage_wallpaper_keep": 0}):
            fresh = self._upload()
        self.assertEqual(self._wallpapers(), [fresh])

    def test_删的是mtime最旧的而不是名字最小的(self) -> None:
        # 名字顺序与 mtime 顺序故意相反
        for i, name in enumerate(["wp_z.png", "wp_a.png", "wp_m.png",
                                  "wp_b.png", "wp_y.png"]):
            _touch(self.wall / name, OLD_NS + (5 - i) * 1_000_000_000)
        fresh = self._upload()
        left = set(self._wallpapers())
        # 没设当前引用时稳态就是「最近 keep 份」= 3；「引用 + keep」= 4 见 TestAcceptance
        self.assertEqual(len(left), 3, left)
        self.assertIn("wp_z.png", left)             # mtime 最大，必须留
        self.assertNotIn("wp_y.png", left)          # mtime 最小，必须删
        self.assertIn(fresh, left)


class TestKeepDays(_Case):
    """年龄门槛：默认关闭，>0 时只删门槛之前的。"""

    def test_默认关闭时30天内的超量旧文件也照删(self) -> None:
        now = time.time_ns()
        for i in range(5):
            _touch(self.wall / f"wp_recent_{i}.png",
                   now - (10 - i) * 1_000_000_000)
        fresh = self._upload()
        self.assertEqual(len(self._wallpapers()), 3, self._wallpapers())
        self.assertIn(fresh, self._wallpapers())

    def test_开启门槛后30天内的超量文件不删(self) -> None:
        now = time.time_ns()
        recent = [f"wp_r{i}.png" for i in range(3)]
        for i, name in enumerate(recent):
            _touch(self.wall / name, now - (i + 1) * 1_000_000_000)
        with mock.patch.dict(CONFIG, {"startpage_wallpaper_keep": 0,
                                      "startpage_wallpaper_keep_days": 30}):
            fresh = self._upload()
        left = self._wallpapers()
        for name in recent:
            self.assertIn(name, left)
        self.assertIn(fresh, left)

    def test_开启门槛后只删30天前且超量的(self) -> None:
        now = time.time_ns()
        ancient = [f"wp_a{i}.png" for i in range(4)]
        for i, name in enumerate(ancient):
            _touch(self.wall / name, now - 31 * 86400 * 1_000_000_000 - i)
        recent = "wp_recent.png"
        _touch(self.wall / recent, now - 3600 * 1_000_000_000)
        with mock.patch.dict(CONFIG, {"startpage_wallpaper_keep": 0,
                                      "startpage_wallpaper_keep_days": 30}):
            fresh = self._upload()
        left = self._wallpapers()
        self.assertEqual([n for n in left if n in ancient], [], left)
        self.assertIn(recent, left)
        self.assertIn(fresh, left)


class TestFailureIsolation(_Case):
    """清理失败不阻断上传。"""

    def test_单个文件删除失败不影响上传结果(self) -> None:
        for i in range(6):
            _touch(self.wall / f"wp_old_{i}.png", OLD_NS + i)
        with mock.patch.object(Path, "unlink", side_effect=OSError("文件被占用")):
            with self.assertLogs(SVC_LOGGER, level="WARNING") as logs:
                fresh = self._upload()
        self.assertTrue((self.wall / fresh).is_file())
        self.assertEqual(len(self._wallpapers()), 7)
        self.assertTrue(any("壁纸清理失败" in line for line in logs.output))

    def test_清理整轮异常不影响上传结果(self) -> None:
        with mock.patch.object(StartPageStore, "read",
                               side_effect=RuntimeError("配置读取炸了")):
            with self.assertLogs(SVC_LOGGER, level="WARNING") as logs:
                fresh = self._upload()
        self.assertTrue((self.wall / fresh).is_file())
        self.assertTrue(any("壁纸清理异常" in line for line in logs.output))


class TestScope(_Case):
    """清理范围与原有校验的回归。"""

    def test_临时文件与非壁纸文件子目录都不误删(self) -> None:
        for i in range(6):
            _touch(self.wall / f"wp_old_{i}.png", OLD_NS + i)
        partial = self.wall / ".upload-deadbeef.png"
        partial.write_bytes(b"half")
        note = self.wall / "notes.txt"
        note.write_text("keep me", encoding="utf-8")
        sub = self.wall / "subdir"
        sub.mkdir()
        (sub / "inner.png").write_bytes(b"inner")
        fresh = self._upload()
        self.assertTrue(partial.is_file())
        self.assertTrue(note.is_file())
        self.assertTrue(sub.is_dir())
        self.assertTrue((sub / "inner.png").is_file())
        self.assertIn(fresh, self._wallpapers())
        self.assertEqual(len(self._wallpapers()), 3)

    def test_上传返回形状与类型不变(self) -> None:
        for suffix, kind in ((".png", "image"), (".mp4", "video")):
            with self.subTest(suffix=suffix):
                temp = self.svc.temp_path(suffix)
                temp.write_bytes(b"x")
                data = self.svc.save_upload(temp, "wallpaper" + suffix)
                self.assertEqual(set(data), {"file", "kind"})
                self.assertEqual(data["kind"], kind)

    def test_原有后缀与体积校验仍然生效(self) -> None:
        bad = self.svc.temp_path(".exe")
        bad.write_bytes(b"x")
        with self.assertRaises(AppError):
            self.svc.save_upload(bad, "wallpaper.exe")
        with mock.patch.dict(CONFIG, {"startpage_wallpaper_max_mb": 0}):
            big = self.svc.temp_path(".png")
            big.write_bytes(b"x")
            with self.assertRaises(AppError):
                self.svc.save_upload(big, "wallpaper.png")


if __name__ == "__main__":
    unittest.main()
