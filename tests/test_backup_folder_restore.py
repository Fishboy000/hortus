"""全量 / 增量还原（链式还原到独立目录）的单测。

重点：增量包只有差量，还原时必须沿 base 链把全量里的旧附件补齐；还原只写
restore/<备份名>/，现用数据与附件目录一个字节都不碰；缺基点 / 缺附件 / 路径穿越 /
空间不足都在动盘前失败，且不留半成品。全部用临时目录，绝不碰真实库。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app.config import CONFIG
from app.data import backup_chain
from app.data.backup_restore import FolderRestore
from app.errors import AppError
from app.services.backup_service import BackupService


class TestFolderRestore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.backups = root / "backups"
        self.attachments = root / "attachments"
        self.restore = root / "restore"
        self.data.mkdir()
        self.attachments.mkdir()
        (self.data / "garden.json").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / "node_contents.json").write_text('{"1": {"c": "x"}}', encoding="utf-8")
        with mock.patch.dict(CONFIG, {"restore_dir": str(self.restore)}):
            self.svc = BackupService(self.data, self.backups, self.attachments)

    def tearDown(self):
        self.tmp.cleanup()

    def write_att(self, rel: str, content: str) -> Path:
        path = self.attachments / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def make(self, kind: str) -> dict:
        return self.svc._folder.run(kind)

    def restore_run(self, name: str) -> dict:
        return self.svc._restore.run(name)

    def dest(self, name: str) -> Path:
        return self.restore / Path(name).stem

    def read(self, root: Path, rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8")

    def forge(self, source: str, stem: str, mutate) -> str:
        """按原 zip 复制一份，mutate(manifest) 改清单后另存为新名字。"""
        target = self.backups / f"{stem}.zip"
        with zipfile.ZipFile(self.backups / source) as zf, zipfile.ZipFile(target, "w") as out:
            for info in zf.infolist():
                raw = zf.read(info)
                if info.filename == "manifest.json":
                    manifest = json.loads(raw)
                    mutate(manifest)
                    raw = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
                out.writestr(info, raw)
        return target.name

    # ------------------------------------------------------------ 全量
    def test_full_restore_exports_core_and_attachments(self):
        self.write_att("a.txt", "AAA")
        self.write_att("sub/b.txt", "BBBB")
        full = self.make("full")

        result = self.restore_run(full["name"])
        dest = self.dest(full["name"])

        self.assertEqual(result["target"], str(dest))
        self.assertEqual(result["chain"], [full["name"]])
        self.assertEqual(result["files"], 2)
        self.assertEqual(self.read(dest, "garden.json"), '{"nodes": []}')
        self.assertEqual(self.read(dest, "node_contents.json"), '{"1": {"c": "x"}}')
        self.assertEqual(self.read(dest, "attachments/a.txt"), "AAA")
        self.assertEqual(self.read(dest, "attachments/sub/b.txt"), "BBBB")
        meta = json.loads(self.read(dest, "restore.json"))
        self.assertEqual((meta["source"], meta["kind"]), (full["name"], "full"))
        self.assertEqual(meta["chain"], [full["name"]])
        self.assertEqual(meta["attachments"], 2)

    def test_restore_never_touches_live_data(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        (self.data / "garden.json").write_text('{"nodes": [{"id": "live"}]}', encoding="utf-8")
        self.write_att("a.txt", "LIVE")

        self.restore_run(full["name"])

        self.assertEqual(self.read(self.data, "garden.json"), '{"nodes": [{"id": "live"}]}')
        self.assertEqual(self.read(self.attachments, "a.txt"), "LIVE")

    def test_restored_mtime_follows_index(self):
        path = self.write_att("a.txt", "AAA")
        stamp = int(time.time() * 1e9) - 10_000_000_000
        os.utime(path, ns=(stamp, stamp))
        saved = path.stat().st_mtime_ns          # 文件系统按 100ns 取整，以实际值为准
        full = self.make("full")

        self.restore_run(full["name"])
        got = (self.dest(full["name"]) / "attachments/a.txt").stat().st_mtime_ns
        self.assertEqual(got, saved)

    # ------------------------------------------------------------ 链式还原
    def test_incr_pulls_unchanged_files_from_base(self):
        self.write_att("keep.txt", "K")
        self.write_att("a.txt", "AAA")
        self.make("full")
        self.write_att("a.txt", "AAAA")               # 改
        self.write_att("c.txt", "CCC")                # 增
        (self.attachments / "keep.txt").unlink()      # 删
        incr = self.make("incr")

        result = self.restore_run(incr["name"])
        dest = self.dest(incr["name"])

        self.assertEqual(result["chain"], [incr["name"], self.full_name()])
        self.assertEqual(self.read(dest, "attachments/a.txt"), "AAAA")
        self.assertEqual(self.read(dest, "attachments/c.txt"), "CCC")
        self.assertFalse((dest / "attachments/keep.txt").exists())

    def test_two_incrs_resolve_each_file_from_newest_zip(self):
        self.write_att("old.txt", "OLD")
        self.write_att("a.txt", "1")
        self.make("full")
        self.write_att("a.txt", "22")
        first = self.make("incr")
        self.write_att("b.txt", "333")
        second = self.make("incr")

        result = self.restore_run(second["name"])
        dest = self.dest(second["name"])

        self.assertEqual(result["chain"], [second["name"], first["name"], self.full_name()])
        self.assertEqual(self.read(dest, "attachments/old.txt"), "OLD")   # 来自全量
        self.assertEqual(self.read(dest, "attachments/a.txt"), "22")      # 来自上一份增量
        self.assertEqual(self.read(dest, "attachments/b.txt"), "333")     # 来自本份增量

    def test_empty_incr_still_restores_full_set(self):
        self.write_att("a.txt", "AAA")
        self.write_att("b.txt", "BBB")
        self.make("full")
        incr = self.make("incr")                      # 无变化

        self.restore_run(incr["name"])
        dest = self.dest(incr["name"])
        self.assertEqual(self.read(dest, "attachments/a.txt"), "AAA")
        self.assertEqual(self.read(dest, "attachments/b.txt"), "BBB")

    def full_name(self) -> str:
        return next(self.backups.glob("full_*.zip")).name

    # ------------------------------------------------------------ 失败路径
    def test_missing_base_is_reported_before_writing(self):
        self.write_att("a.txt", "AAA")
        self.make("full")
        self.write_att("a.txt", "AAAA")
        incr = self.make("incr")
        (self.backups / self.full_name()).unlink()

        with self.assertRaises(AppError) as ctx:
            self.restore_run(incr["name"])
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("基点备份不存在", ctx.exception.message)
        self.assertFalse(self.dest(incr["name"]).exists())

    def test_missing_attachment_in_chain_is_reported(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        forged = self.forge(full["name"], "full_20990101_000000",
                            lambda m: m["attachments"].update({"ghost.txt": {"bytes": 3, "mtime_ns": 0}}))

        with self.assertRaises(AppError) as ctx:
            self.restore_run(forged)
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("无法完整还原", ctx.exception.message)
        self.assertFalse(self.dest(forged).exists())

    def test_unsafe_attachment_path_is_rejected(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        forged = self.forge(full["name"], "full_20990101_000001",
                            lambda m: m["attachments"].update({"../evil.txt": {"bytes": 3, "mtime_ns": 0}}))

        with self.assertRaises(AppError) as ctx:
            self.restore_run(forged)
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("不安全", ctx.exception.message)
        self.assertFalse(self.dest(forged).exists())

    def test_core_sha_mismatch_is_rejected(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        forged = self.forge(full["name"], "full_20990101_000002",
                            lambda m: m["core"][0].update({"sha256": "0" * 64}))

        with self.assertRaises(AppError) as ctx:
            self.restore_run(forged)
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("校验失败", ctx.exception.message)
        self.assertFalse(self.dest(forged).exists())

    def test_existing_destination_is_rejected(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        self.dest(full["name"]).mkdir(parents=True)

        with self.assertRaises(AppError) as ctx:
            self.restore_run(full["name"])
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_insufficient_space_is_rejected(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        with mock.patch.object(backup_chain.shutil, "disk_usage",
                               return_value=mock.Mock(free=0)):
            with self.assertRaises(AppError) as ctx:
                self.restore_run(full["name"])
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("磁盘空间不足", ctx.exception.message)
        self.assertFalse(self.dest(full["name"]).exists())

    def test_write_failure_leaves_no_staging(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        with mock.patch.object(FolderRestore, "_write_attachments", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.restore_run(full["name"])
        self.assertEqual(list(self.restore.glob(".*.tmp")), [])
        self.assertFalse(self.dest(full["name"]).exists())
        self.assertEqual(self.svc.stats()["job"]["state"], "error")

    def test_name_traversal_is_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.restore("../evil.zip")
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    # ------------------------------------------------------------ 后台任务
    def test_async_restore_reports_job_and_finishes(self):
        self.write_att("a.txt", "x" * 4096)
        full = self.make("full")

        started = self.svc.restore(full["name"])
        self.assertTrue(started["started"])
        self.assertEqual(started["kind"], "restore")
        job = self.wait_job(full["name"])

        self.assertEqual(job["state"], "done")
        self.assertEqual(job["kind"], "restore")
        self.assertEqual(job["files"], 1)
        self.assertEqual(job["target"], str(self.dest(full["name"])))
        self.assertTrue((self.dest(full["name"]) / "attachments/a.txt").is_file())
        self.assertTrue(self.svc._lock.acquire(timeout=2))
        self.svc._lock.release()

    def test_restore_busy_while_lock_held(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        self.assertTrue(self.svc._lock.acquire(blocking=False))
        try:
            with self.assertRaises(AppError) as ctx:
                self.svc.restore(full["name"])
        finally:
            self.svc._lock.release()
        self.assertEqual(ctx.exception.code, "BUSY")
        self.assertFalse(self.dest(full["name"]).exists())

    def wait_job(self, name: str) -> dict:
        deadline = time.time() + 10
        while time.time() < deadline:
            job = self.svc.stats()["job"]
            if job and job["name"] == name and job["state"] != "running":
                return job
            time.sleep(0.02)
        self.fail("后台还原没有在 10 秒内结束")


class TestRestorePrune(unittest.TestCase):
    """还原目录不能无限堆：每份动辄十几 GB（附件全在里面），旧的要自己清掉。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.restore = self.root / "restore"
        self.restore.mkdir()
        self.svc = FolderRestore(self.root / "backups", threading.Lock(),
                                 mock.Mock(), self.restore)

    def tearDown(self):
        self.tmp.cleanup()

    def _mk(self, name: str, mtime: float) -> Path:
        path = self.restore / name
        path.mkdir()
        (path / "x.txt").write_text("x", encoding="utf-8")
        os.utime(path, (mtime, mtime))
        return path

    def test_只留最近一份(self):
        old = self._mk("full_20260101_000000", 1_700_000_000)
        keep = self._mk("incr_20260102_000000", 1_700_100_000)
        self.svc._prune_old("full_20260301_000000")
        self.assertFalse(old.exists())
        self.assertTrue(keep.exists())

    def test_本次目标不被删_即使它最旧(self):
        target = self._mk("full_20260101_000000", 1_700_000_000)
        keep = self._mk("incr_20260102_000000", 1_700_100_000)
        self.svc._prune_old("full_20260101_000000")
        self.assertTrue(target.exists())
        self.assertTrue(keep.exists())

    def test_不认识的东西一概不碰(self):
        other = self.restore / "我的东西"
        other.mkdir()
        old = self._mk("full_20260101_000000", 1)
        self._mk("incr_20260102_000000", 2)
        self.svc._prune_old("full_20260301_000000")
        self.assertFalse(old.exists())
        self.assertTrue(other.exists())


if __name__ == "__main__":
    unittest.main()
