"""备份列表与快照的边界回归：体检缓存、删除互斥、快照形状校验与文件消失。

背景：上一轮给「备份列表」加了体检（每份包现在还能不能恢复）。体检结果按
「名字 + 大小 + mtime」缓存，但一份增量能不能恢复还取决于**别的包在不在**——
删掉 / 改名基点之后，缓存没失效，列表继续显示「可恢复」，点下去必然失败。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data.snapshot_store import SnapshotStore
from app.errors import BUSY, AppError
from app.services.backup_service import BackupService

STAMP = "20260101_120000"


class TestRecordsHealth(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.backups = root / "backups"
        self.attachments = root / "attachments"
        self.data.mkdir()
        self.attachments.mkdir()
        (self.data / "garden.json").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / "node_contents.json").write_text('{"1": {"c": "x"}}', encoding="utf-8")
        self.svc = BackupService(self.data, self.backups, self.attachments)
        self.svc.store = mock.Mock(backup_keep=3)
        (self.attachments / "a.txt").write_text("A", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, kind: str) -> dict:
        return self.svc._folder.run(kind)

    def item(self, name: str) -> dict:
        return {row["name"]: row for row in self.svc.records()["items"]}[name]

    def test_health_is_rechecked_after_base_is_deleted(self):
        full = self.make("full")
        incr = self.make("incr")
        self.assertEqual(self.item(incr["name"])["problem"], "")     # 首轮：健康，进缓存

        # 从文件系统删，而不是走 svc.delete：API 现在会拒删「还被增量引用的基点」
        # （体检 P1-9），但用户在资源管理器里删掉是拦不住的，体检缓存照样要重算。
        (self.backups / full["name"]).unlink()

        row = self.item(incr["name"])
        self.assertIn("基点", row["problem"])
        self.assertFalse(row["restorable"])

    def test_health_is_rechecked_after_base_is_renamed_outside(self):
        full = self.make("full")
        incr = self.make("incr")
        self.assertEqual(self.item(incr["name"])["problem"], "")

        (self.backups / full["name"]).rename(self.backups / ("unique_" + full["name"][5:]))

        self.assertIn("基点", self.item(incr["name"])["problem"])

    def test_truncated_package_is_flagged(self):
        self.backups.mkdir(parents=True, exist_ok=True)
        (self.backups / "full_20260101_000000.zip").write_bytes(b"not a zip at all")

        row = self.item("full_20260101_000000.zip")

        self.assertTrue(row["problem"])
        self.assertFalse(row["restorable"])

    def test_delete_is_busy_while_a_job_holds_the_lock(self):
        full = self.make("full")

        with self.svc._lock:
            with self.assertRaises(AppError) as ctx:
                self.svc.delete(full["name"])
        self.assertEqual(ctx.exception.code, BUSY)
        self.assertTrue((self.backups / full["name"]).is_file())


class TestSnapshotEdges(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self.svc = BackupService(self.data, Path(self.tmp.name) / "backups", None)
        self.svc.store = mock.Mock(backup_keep=3)
        (self.data / "garden.json").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / "node_contents.json").write_text('{"1": {"c": "x"}}', encoding="utf-8")
        (self.data / "startpage.json").write_text('{"apps": []}', encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def seed_bak(self, startpage: str | None = None) -> None:
        for name in ("garden.json", "node_contents.json"):
            (self.data / f"{name}.bak-{STAMP}").write_text(
                (self.data / name).read_text(encoding="utf-8"), encoding="utf-8")
        page = startpage if startpage is not None else '{"apps": []}'
        (self.data / f"startpage.json.bak-{STAMP}").write_text(page, encoding="utf-8")

    def test_snapshot_with_broken_startpage_shape_is_rejected(self):
        """快照里的起始页形状不对，整包拒绝——装回去就是一片空白。"""
        self.seed_bak('{"apps": {}}')

        with self.assertRaises(AppError) as ctx:
            self.svc.restore_snapshot(STAMP)

        self.assertIn("apps", ctx.exception.message)
        self.assertEqual((self.data / "startpage.json").read_text(encoding="utf-8"),
                         '{"apps": []}')                    # 磁盘一个字节没动

    def test_snapshot_points_tolerate_a_vanished_bak(self):
        """盘点与写入并发：轮转删掉一个 .bak 不该让快照列表整个 500。"""
        self.seed_bak()
        store = SnapshotStore(self.data)
        stale = store._scan()
        (self.data / f"node_contents.json.bak-{STAMP}").unlink()  # 扫描之后被轮转清理

        with mock.patch.object(SnapshotStore, "_scan", return_value=stale):
            points = store.points()

        self.assertEqual(points["count"], 1)
        self.assertGreaterEqual(points["items"][0]["bytes"], 0)

    def test_snapshot_restore_works_when_data_dir_is_empty(self):
        """空库（首次启动）没有核心文件：不做安全备份，直接装回快照。"""
        self.seed_bak()
        (self.data / "garden.json").unlink()
        (self.data / "node_contents.json").unlink()

        result = self.svc.restore_snapshot(STAMP)

        self.assertEqual(result["safety_backup"], "")
        self.assertTrue((self.data / "garden.json").is_file())


if __name__ == "__main__":
    unittest.main()
