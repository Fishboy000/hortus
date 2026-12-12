"""站点图标缓存上限（P0-2）的行为测试。

钉住的口径：

1. 按 mtime 删**最旧的**，不是按名字、不是随机；删了不影响显示（下次会重抓）。
2. 抽检照 `http_files._maybe_prune` 的 1/64 写法：每 `favicon_prune_every`
   次成功写入才扫一次目录，**命中缓存的请求完全不进抽检**。
3. 抽检目标留一批余量（cap - every），保证两次抽检之间目录不涨过 cap；
   所以「写 520 个」的稳态是 ≤500，而不是恰好 500。
4. 只认图标后缀的真实文件；删除失败只记日志、不抛。

用真实临时目录 + 真实文件，网络抓取用替身（不起外网）。
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.config import CONFIG
from app.services import favicon_service as fs

SVC_LOGGER = "app.services.favicon_service"
OLD_NS = 1_600_000_000_000_000_000


def _key(origin: str) -> str:
    return hashlib.sha1(origin.encode("utf-8")).hexdigest()[:20]


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.svc = fs.FaviconService(self.dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make(self, count: int) -> list[str]:
        """造 count 个真实图标文件，mtime 严格递增；返回名字（旧 → 新）。"""
        names = []
        for i in range(count):
            name = f"{i:04d}.png"
            path = self.dir / name
            path.write_bytes(b"icon")
            stamp = OLD_NS + i * 1_000_000_000
            os.utime(path, ns=(stamp, stamp))
            names.append(name)
        return names


class TestPrune(_Case):
    """淘汰纯函数。"""

    def test_写520个后回落到500且删的是最旧的(self) -> None:
        names = self._make(520)
        with self.assertLogs(SVC_LOGGER, level="INFO") as logs:
            removed = fs.prune_icons(self.dir, 500)
        self.assertEqual(removed, 20)
        left = {p.name for p in self.dir.iterdir()}
        self.assertEqual(len(left), 500)
        self.assertEqual(set(names[:20]) & left, set(), "被删的必须是 mtime 最旧的 20 个")
        self.assertEqual(set(names[20:]), left)
        self.assertTrue(any("图标缓存淘汰" in line for line in logs.output))

    def test_默认口径是上限500抽检64(self) -> None:
        self.assertEqual(CONFIG["favicon_cache_max_files"], 500)
        self.assertEqual(CONFIG["favicon_prune_every"], 64)

    def test_未超上限时一张不删(self) -> None:
        self._make(499)
        with mock.patch.object(Path, "unlink") as unlink:
            self.assertEqual(fs.prune_icons(self.dir, 500), 0)
        self.assertEqual(unlink.call_count, 0)
        self.assertEqual(len(list(self.dir.iterdir())), 499)

    def test_目录不存在时返回0(self) -> None:
        gone = self.dir / "not-created"
        self.assertEqual(fs.prune_icons(gone, 500), 0)

    def test_非图标后缀与子目录不误删(self) -> None:
        names = self._make(505)
        note = self.dir / "notes.txt"
        note.write_text("keep", encoding="utf-8")
        sub = self.dir / "subdir"
        sub.mkdir()
        (sub / "inner.png").write_bytes(b"inner")
        fs.prune_icons(self.dir, 500)
        self.assertTrue(note.is_file())
        self.assertTrue(sub.is_dir())
        self.assertTrue((sub / "inner.png").is_file())
        self.assertEqual(len([p for p in self.dir.iterdir() if p.is_file()
                              and p.suffix == ".png"]), 500)
        self.assertNotIn(names[0], {p.name for p in self.dir.iterdir()})

    def test_删除失败只记日志不抛(self) -> None:
        self._make(505)
        with mock.patch.object(Path, "unlink", side_effect=OSError("占用中")):
            self.assertEqual(fs.prune_icons(self.dir, 500), 0)
        self.assertEqual(len(list(self.dir.iterdir())), 505)


class TestSampling(_Case):
    """抽检时机与命中缓存。"""

    def test_每64次写入才扫一次目录(self) -> None:
        with mock.patch.object(fs, "prune_icons") as prune:
            for _ in range(63):
                self.svc._maybe_prune()
            self.assertEqual(prune.call_count, 0)
            self.svc._maybe_prune()                     # 第 64 次
            self.assertEqual(prune.call_count, 1)
            for _ in range(63):
                self.svc._maybe_prune()
            self.assertEqual(prune.call_count, 1)
            self.svc._maybe_prune()                     # 第 128 次
            self.assertEqual(prune.call_count, 2)
        self.assertEqual(prune.call_args.args[1], 500 - 64,
                         "抽检目标要留出 64 份余量")

    def test_命中缓存不触发清理也不回源(self) -> None:
        origin = "https://cached.example.com"
        cached = self.dir / (_key(origin) + ".png")
        cached.write_bytes(b"icon")
        with mock.patch.object(fs, "prune_icons") as prune, \
             mock.patch.object(fs, "_grab",
                               side_effect=AssertionError("命中缓存不该回源")):
            self.assertEqual(self.svc.fetch(origin), cached)
        self.assertEqual(prune.call_count, 0)

    def test_连续抓520个站点目录不超上限且最新的还在(self) -> None:
        # `_download` 构造候选列表时就会调 `_declared`（读首页），必须一并替身，
        # 否则 520 次 fetch 会变成 520 次真实外网等待。
        with mock.patch.object(fs, "_grab", return_value=(b"icon", ".png")), \
             mock.patch.object(fs, "_declared", return_value=[]):
            for i in range(520):
                self.svc.fetch(f"https://site{i}.example.com/")
        left = [p for p in self.dir.iterdir() if p.is_file()]
        self.assertLessEqual(len(left), 500, left)
        newest = self.dir / (_key("https://site519.example.com") + ".png")
        self.assertTrue(newest.is_file(), "刚写入的不能被自己清掉")

    def test_抽检周期脏值不炸(self) -> None:
        with mock.patch.dict(CONFIG, {"favicon_prune_every": 0}), \
             mock.patch.object(fs, "prune_icons") as prune:
            self.svc._maybe_prune()
        self.assertEqual(prune.call_count, 1)


class TestRegression(_Case):
    """原有抓取行为不受清理影响。"""

    def test_抓不到仍返回None(self) -> None:
        with mock.patch.object(fs, "_grab", return_value=None), \
             mock.patch.object(fs, "_declared", return_value=[]):
            self.assertIsNone(self.svc.fetch("https://empty.example.com"))
        self.assertEqual(self.svc.fetch(""), None)
        self.assertEqual(self.svc.fetch("file:///etc/passwd"), None)

    def test_写盘失败仍返回None且不抽检(self) -> None:
        with mock.patch.object(fs, "_grab", return_value=(b"icon", ".png")), \
             mock.patch.object(fs, "_declared", return_value=[]), \
             mock.patch.object(Path, "write_bytes", side_effect=OSError("只读")), \
             mock.patch.object(fs, "prune_icons") as prune:
            self.assertIsNone(self.svc.fetch("https://broken.example.com"))
        self.assertEqual(prune.call_count, 0)


if __name__ == "__main__":
    unittest.main()
