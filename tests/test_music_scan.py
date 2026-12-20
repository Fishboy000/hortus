"""增量扫描与事务写入：两条改动都靠「第二次跑」才看得出差别，单独成文件。

- 增量：第二遍不该再开文件读标签；改过一个文件只重读那一个。
- 事务：并发写同一份 music.json 不丢更新（此前数据层没有自己的锁）。
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from app.data.music_scan import scan_dirs
from app.data.music_store import MusicStore
from app.services.music_service import MusicService


def _touch(path: Path, size: int = 64) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00" * size)


class IncrementalScanCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="garden_scan_"))
        for name in ("a.mp3", "b.mp3", "sub/c.mp3"):
            _touch(self.root / name)

    def test_first_scan_indexes_everything(self):
        rows, skipped = scan_dirs([str(self.root)])
        self.assertEqual(len(rows), 3)
        self.assertEqual(skipped, 0)
        self.assertTrue(all(r["mtime"] > 0 for r in rows))
        self.assertTrue(all(r["playable"] for r in rows))

    def test_second_scan_reuses_and_reads_no_tags(self):
        first, _ = scan_dirs([str(self.root)])
        from app.data import music_scan
        original = music_scan._meta

        def boom(path):                       # 第二遍只要碰标签就失败
            raise AssertionError("未变的文件不该再读标签：" + str(path))

        music_scan._meta = boom
        try:
            stats = {}
            rows, _ = scan_dirs([str(self.root)], previous=first, stats=stats)
        finally:
            music_scan._meta = original
        self.assertEqual(len(rows), 3)
        self.assertEqual(stats["reused"], 3)
        self.assertEqual(stats["added"], 0)

    def test_changed_file_is_reindexed(self):
        first, _ = scan_dirs([str(self.root)])
        target = self.root / "b.mp3"
        _touch(target, size=128)              # 大小 + mtime 都变了
        os.utime(target, (time.time() + 5, time.time() + 5))
        stats = {}
        rows, _ = scan_dirs([str(self.root)], previous=first, stats=stats)
        self.assertEqual(stats["reused"], 2)
        self.assertEqual(stats["added"], 1)
        self.assertEqual(len(rows), 3)

    def test_progress_and_removed(self):
        first, _ = scan_dirs([str(self.root)])
        (self.root / "a.mp3").unlink()
        seen = []
        stats = {}
        scan_dirs([str(self.root)], previous=first,
                  progress=lambda done, total: seen.append((done, total)), stats=stats)
        self.assertTrue(seen)
        self.assertEqual(seen[-1][0], seen[-1][1])
        self.assertEqual(stats["removed"], 1)


class TransactionCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="garden_tx_"))
        self.store = MusicStore(self.root / "music.json")
        self.svc = MusicService(self.store, lambda: {})
        self.svc.add_dir({"path": str(self.root)})
        self.svc.playlist_create({"name": "并发"})
        self.plid = next(p["id"] for p in self.store.read()["playlists"]
                         if p["id"] != "favorites")
        from app.core.music_rules import stable_id
        ids = [stable_id(f"x/{i}.mp3") for i in range(120)]
        with self.store.transaction() as data:
            data["tracks"] = [{"id": i, "dir": str(self.root), "rel": f"x/{i}.mp3"}
                              for i in ids]
        self.ids = ids

    def test_concurrent_adds_are_not_lost(self):
        errors = []

        def worker(chunk):
            for ident in chunk:
                try:
                    self.svc.playlist_add({"id": self.plid, "track_id": ident})
                except Exception as exc:      # noqa: BLE001
                    errors.append(exc)

        threads = [threading.Thread(target=worker, args=(self.ids[i::8],))
                   for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        got = next(p["tracks"] for p in self.store.read()["playlists"]
                   if p["id"] == self.plid)
        self.assertEqual(len(got), len(self.ids))

    def test_add_to_missing_playlist_raises(self):
        from app.errors import AppError
        with self.assertRaises(AppError):
            self.svc.playlist_add({"id": "nope", "track_id": self.ids[0]})

    def test_failed_write_does_not_poison_cache(self):
        """事务里抛错不能把改了一半的对象留在缓存里。"""
        before = [p["name"] for p in self.store.read()["playlists"]]
        with self.assertRaises(RuntimeError):
            with self.store.transaction() as data:
                data["playlists"][0]["name"] = "被改坏的"
                raise RuntimeError("boom")
        after = [p["name"] for p in self.store.read()["playlists"]]
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()