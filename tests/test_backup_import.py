"""全量 / 增量导回当前库的单测。

重点：只补缺失附件、同大小跳过、冲突整单中止且零写入、失败回滚本次新建文件、
核心 JSON 最后覆盖并触发内存重读、异步任务与锁占用。全部用临时目录。
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.data import backup_chain
from app.data import content_files
from app.data.backup_import import FolderImport
from app.errors import AppError
from app.services.backup_service import BackupService

GARDEN = '{"nodes": []}'
CONTENTS = '{"1": {"c": "x"}}'


class TestFolderImport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.backups = root / "backups"
        self.attachments = root / "attachments"
        self.data.mkdir()
        self.attachments.mkdir()
        (self.data / "garden.json").write_text(GARDEN, encoding="utf-8")
        (self.data / "node_contents.json").write_text(CONTENTS, encoding="utf-8")
        self.store = mock.Mock(backup_keep=3)
        self.svc = BackupService(self.data, self.backups, self.attachments)
        self.svc.store = self.store

    def tearDown(self):
        self.tmp.cleanup()

    def write_att(self, rel: str, content: str) -> Path:
        path = self.attachments / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def make(self, kind: str) -> dict:
        return self.svc._folder.run(kind)

    def full_name(self) -> str:
        return next(self.backups.glob("full_*.zip")).name

    def import_run(self, name: str) -> dict:
        return self.svc._import.run(name)

    def read(self, root: Path, rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8")

    def set_live_core(self, garden: str) -> None:
        (self.data / "garden.json").write_text(garden, encoding="utf-8")

    # ------------------------------------------------------------ 全量
    def test_full_import_restores_core_and_missing_attachments(self):
        path = self.write_att("a.txt", "AAA")
        self.write_att("sub/b.txt", "BBBB")
        stamp = int(time.time() * 1e9) - 10_000_000_000
        os.utime(path, ns=(stamp, stamp))
        saved = path.stat().st_mtime_ns
        full = self.make("full")
        path.unlink()
        (self.attachments / "sub/b.txt").unlink()
        self.set_live_core('{"nodes": [{"id": "live"}]}')

        result = self.import_run(full["name"])

        self.assertEqual(result["copied"], 2)
        self.assertEqual(result["skipped"], 0)
        self.assertEqual(result["chain"], [full["name"]])
        self.assertTrue((self.backups / result["safety"]).is_file())
        self.assertEqual(json.loads(self.read(self.data, "garden.json")), {"nodes": []})
        contents, _ = content_files.load_all(self.data)
        self.assertEqual(contents, {"1": {"c": "x", "e": 0}})
        self.assertEqual(self.read(self.attachments, "a.txt"), "AAA")
        self.assertEqual(self.read(self.attachments, "sub/b.txt"), "BBBB")
        self.assertEqual(path.stat().st_mtime_ns, saved)
        self.store.load.assert_called_once()

    def test_import_restores_wander_config_from_package(self):
        (self.data / "wander_config.json").write_text(
            '{"version": 2, "scope_items": [{"id": 1}]}', encoding="utf-8")
        full = self.make("full")
        (self.data / "wander_config.json").write_text(
            '{"version": 2, "scope_items": [{"id": 9}]}', encoding="utf-8")

        self.import_run(full["name"])

        got = json.loads(self.read(self.data, "wander_config.json"))
        self.assertEqual(got["scope_items"], [{"id": 1}])

    def test_same_size_is_skipped_and_live_extras_are_kept(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        self.write_att("only-live.txt", "KEEP")       # 备份之后新增，不属于这份快照

        result = self.import_run(full["name"])

        self.assertEqual(result["copied"], 0)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(self.read(self.attachments, "a.txt"), "AAA")
        self.assertEqual(self.read(self.attachments, "only-live.txt"), "KEEP")

    def test_no_missing_attachments_still_restores_core(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        self.set_live_core('{"nodes": [{"id": "live"}]}')

        result = self.import_run(full["name"])

        self.assertEqual(result["copied"], 0)
        self.assertEqual(json.loads(self.read(self.data, "garden.json")), {"nodes": []})
        self.store.load.assert_called_once()

    # ------------------------------------------------------------ 链式
    def test_incr_import_pulls_old_files_from_base(self):
        self.write_att("old.txt", "OLD")
        self.write_att("a.txt", "1")
        self.make("full")
        self.write_att("a.txt", "22")
        self.write_att("new.txt", "333")
        incr = self.make("incr")
        for rel in ("old.txt", "a.txt", "new.txt"):
            (self.attachments / rel).unlink()
        self.set_live_core('{"nodes": [{"id": "live"}]}')

        result = self.import_run(incr["name"])

        self.assertEqual(result["copied"], 3)
        self.assertEqual(result["chain"], [incr["name"], self.full_name()])
        self.assertEqual(self.read(self.attachments, "old.txt"), "OLD")   # 来自全量
        self.assertEqual(self.read(self.attachments, "a.txt"), "22")      # 来自增量
        self.assertEqual(self.read(self.attachments, "new.txt"), "333")

    def test_conflict_aborts_before_any_write(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        self.write_att("a.txt", "ZZZZ")                # 现用版本与备份不同
        self.set_live_core('{"nodes": [{"id": "live"}]}')
        backups_before = len(list(self.backups.glob("*.zip")))

        with self.assertRaises(AppError) as ctx:
            self.svc.import_live(full["name"])

        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("不一致", ctx.exception.message)
        self.assertEqual(self.read(self.attachments, "a.txt"), "ZZZZ")
        self.assertEqual(self.read(self.data, "garden.json"), '{"nodes": [{"id": "live"}]}')
        self.assertEqual(len(list(self.backups.glob("*.zip"))), backups_before)

    # ------------------------------------------------------------ 失败路径
    def test_write_failure_rolls_back_created_files(self):
        self.write_att("a.txt", "AAA")
        self.write_att("sub/b.txt", "BBBB")
        full = self.make("full")
        (self.attachments / "a.txt").unlink()
        (self.attachments / "sub/b.txt").unlink()
        (self.attachments / "sub").rmdir()            # 整个目录都缺，才好在失败时回滚
        self.set_live_core('{"nodes": [{"id": "live"}]}')

        with mock.patch.object(FolderImport, "_write_core", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.import_run(full["name"])

        self.assertFalse((self.attachments / "a.txt").exists())
        self.assertFalse((self.attachments / "sub").exists())
        self.assertEqual(list(self.attachments.glob("*.import.tmp")), [])
        self.assertEqual(self.read(self.data, "garden.json"), '{"nodes": [{"id": "live"}]}')
        self.assertEqual(self.svc.stats()["job"]["state"], "error")

    def test_safety_backup_failure_aborts_before_copy(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        (self.attachments / "a.txt").unlink()
        self.set_live_core('{"nodes": [{"id": "live"}]}')
        err = AppError("STORE_FAILED", "备份目录不可写")

        with mock.patch.object(self.svc, "_create_core", side_effect=err):
            with self.assertRaises(AppError) as ctx:
                self.import_run(full["name"])

        self.assertIs(ctx.exception, err)
        self.assertFalse((self.attachments / "a.txt").exists())
        self.assertEqual(self.read(self.data, "garden.json"), '{"nodes": [{"id": "live"}]}')

    def test_insufficient_space_is_rejected(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        (self.attachments / "a.txt").unlink()
        with mock.patch.object(backup_chain.shutil, "disk_usage",
                               return_value=mock.Mock(free=0)):
            with self.assertRaises(AppError) as ctx:
                self.svc.import_live(full["name"])
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("磁盘空间不足", ctx.exception.message)
        self.assertFalse((self.attachments / "a.txt").exists())

    # ------------------------------------------------------------ 入口与任务
    def test_core_and_unsafe_names_are_rejected(self):
        core = self.svc.create("core")
        with self.assertRaises(AppError) as ctx:
            self.svc.import_live(core["name"])
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

        with self.assertRaises(AppError) as ctx:
            self.svc.import_live("../evil.zip")
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_async_import_reports_job_and_finishes(self):
        self.write_att("a.txt", "x" * 4096)
        full = self.make("full")
        (self.attachments / "a.txt").unlink()

        started = self.svc.import_live(full["name"])
        self.assertTrue(started["started"])
        self.assertEqual(started["kind"], "import")
        job = self.wait_job(full["name"])

        self.assertEqual(job["state"], "done")
        self.assertEqual(job["kind"], "import")
        self.assertEqual(job["files"], 1)
        self.assertTrue((self.attachments / "a.txt").is_file())
        self.assertTrue(self.svc._lock.acquire(timeout=2))
        self.svc._lock.release()

    def test_import_busy_while_lock_held(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        (self.attachments / "a.txt").unlink()
        self.assertTrue(self.svc._lock.acquire(blocking=False))
        try:
            with self.assertRaises(AppError) as ctx:
                self.svc.import_live(full["name"])
        finally:
            self.svc._lock.release()
        self.assertEqual(ctx.exception.code, "BUSY")
        self.assertFalse((self.attachments / "a.txt").exists())

    def wait_job(self, name: str) -> dict:
        deadline = time.time() + 10
        while time.time() < deadline:
            job = self.svc.stats()["job"]
            if job and job["name"] == name and job["state"] != "running":
                return job
            time.sleep(0.02)
        self.fail("后台导回没有在 10 秒内结束")


if __name__ == "__main__":
    unittest.main()
