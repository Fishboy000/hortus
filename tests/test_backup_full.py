"""全量 / 增量备份的单测。

重点：全量必须带齐核心 JSON 与全部附件；增量只写变化、把完整索引留在 manifest 里、
连续增量能接着上一份；轮转按类型各留各的；后台任务的状态能被 stats().job 读到。
所有用例都在临时目录里造文件，绝不碰真实 data/ 与 17GB 附件。
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app.api.handlers.backup import BackupApi
from app.config import CONFIG
from app.data import content_files
from app.data.backup_folder import FolderBackup, _warn_oversized
from app.data.backup_snapshot import prune
from app.errors import AppError
from app.services.backup_service import BackupService

CORE_ENTRIES = {"garden.json", "node_contents.json"}


class TestFolderBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.backups = root / "backups"
        self.attachments = root / "attachments"
        self.data.mkdir()
        self.attachments.mkdir()
        self.seed_core()
        self.svc = BackupService(self.data, self.backups, self.attachments)

    def tearDown(self):
        self.tmp.cleanup()

    def seed_core(self) -> None:
        (self.data / "garden.json").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / "node_contents.json").write_text('{"1": {"c": "x"}}', encoding="utf-8")

    def write_att(self, rel: str, content: str) -> Path:
        path = self.attachments / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def make(self, kind: str) -> dict:
        return self.svc._folder.run(kind)

    def manifest(self, name: str) -> tuple[set[str], dict]:
        with zipfile.ZipFile(self.backups / name) as zf:
            return set(zf.namelist()), json.loads(zf.read("manifest.json"))

    # ------------------------------------------------------------ 全量
    def test_full_packs_core_and_every_attachment(self):
        self.write_att("a.txt", "AAA")
        self.write_att("sub/b.bin", "BBBB")

        result = self.make("full")
        names, manifest = self.manifest(result["name"])

        self.assertEqual(names, CORE_ENTRIES | {"manifest.json",
                                                "attachments/a.txt",
                                                "attachments/sub/b.bin"})
        self.assertEqual(manifest["kind"], "full")
        self.assertEqual(manifest["base"], "")
        self.assertEqual(set(manifest["attachments"]), {"a.txt", "sub/b.bin"})
        self.assertEqual(manifest["changed"], ["a.txt", "sub/b.bin"])
        self.assertEqual(manifest["deleted"], [])
        got = {entry["name"]: entry for entry in manifest["core"]}
        for name in CORE_ENTRIES:
            data = (self.data / name).read_bytes()
            self.assertEqual(got[name]["bytes"], len(data))
        self.assertEqual(result["files"], 2)
        self.assertTrue(result["name"].startswith("full_"))

        row = self.svc.records()["items"][0]
        self.assertEqual((row["kind"], row["label"]), ("full", "全量"))

    def test_full_carries_wander_config_when_present(self):
        (self.data / "wander_config.json").write_text(
            '{"version": 2, "scope_items": []}', encoding="utf-8")
        result = self.make("full")
        names, manifest = self.manifest(result["name"])
        self.assertIn("wander_config.json", names)
        self.assertIn("wander_config.json", {e["name"] for e in manifest["core"]})

    def test_corrupt_wander_config_does_not_block_backup(self):
        (self.data / "wander_config.json").write_text("{oops", encoding="utf-8")
        result = self.make("full")
        names, _manifest = self.manifest(result["name"])
        self.assertNotIn("wander_config.json", names)

    def test_full_skips_archive_and_hidden_entries(self):
        self.write_att("keep.txt", "K")
        self.write_att(".trash/old.txt", "O")
        self.write_att("sub/.tmp", "T")

        _, manifest = self.manifest(self.make("full")["name"])
        self.assertEqual(set(manifest["attachments"]), {"keep.txt"})

    def test_full_requires_attachments_dir(self):
        self.attachments.rmdir()
        with self.assertRaises(AppError) as ctx:
            self.make("full")
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertFalse(self.backups.exists())

    def test_full_requires_core_files(self):
        (self.data / "garden.json").unlink()
        with self.assertRaises(AppError) as ctx:
            self.make("full")
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertFalse(self.backups.exists())

    def test_full_cleans_stale_tmp_from_interrupted_run(self):
        """上次关窗留下的半截包没有清单，恢复不了；新任务开始前必须清掉，否则白占一份全量。"""
        self.backups.mkdir()
        stale = self.backups / ".full_20260101_000000.zip.tmp"
        stale.write_bytes(b"half-written")

        result = self.make("full")

        self.assertFalse(stale.exists())
        self.assertTrue((self.backups / result["name"]).is_file())

    def test_full_refuses_when_disk_space_is_short(self):
        """写到一半才发现盘满会留半截包：动手前就拒绝，且不产生 zip / tmp。"""
        self.write_att("big.bin", "x" * (1024 * 1024))
        usage = shutil.disk_usage(self.backups.parent)
        with mock.patch("app.data.backup_folder.shutil.disk_usage",
                        return_value=usage._replace(free=1024)):
            with self.assertRaises(AppError) as ctx:
                self.make("full")
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertFalse(list(self.backups.glob("*.zip")))
        self.assertFalse(list(self.backups.glob(".*.zip.tmp")))

    # ------------------------------------------------------------ 增量
    def test_incr_requires_a_base(self):
        with self.assertRaises(AppError) as ctx:
            self.make("incr")
        self.assertEqual(ctx.exception.code, "INVALID_ARG")
        self.assertFalse(self.backups.exists())

    def test_incr_only_carries_changed_and_deleted(self):
        self.write_att("a.txt", "AAA")
        self.write_att("b.txt", "BBB")
        full = self.make("full")

        self.write_att("a.txt", "AAAA")               # 改
        self.write_att("c.txt", "CCC")                # 增
        (self.attachments / "b.txt").unlink()         # 删
        result = self.make("incr")
        names, manifest = self.manifest(result["name"])

        self.assertEqual(names, CORE_ENTRIES | {"manifest.json",
                                                "attachments/a.txt",
                                                "attachments/c.txt"})
        self.assertEqual(manifest["kind"], "incr")
        self.assertEqual(manifest["base"], full["name"])
        self.assertEqual(manifest["changed"], ["a.txt", "c.txt"])
        self.assertEqual(manifest["deleted"], ["b.txt"])
        self.assertEqual(set(manifest["attachments"]), {"a.txt", "c.txt"})
        self.assertEqual(result["files"], 2)
        self.assertEqual(result["deleted"], 1)

    def test_incr_chains_onto_previous_incr(self):
        self.write_att("a.txt", "AAA")
        self.make("full")
        self.write_att("a.txt", "AAAA")
        first = self.make("incr")
        second = self.make("incr")                    # 无变化

        names, manifest = self.manifest(second["name"])
        self.assertEqual(manifest["base"], first["name"])
        self.assertEqual(manifest["changed"], [])
        self.assertEqual(names, CORE_ENTRIES | {"manifest.json"})
        self.assertEqual(second["files"], 0)
        self.assertEqual(second["bytes"], (self.backups / second["name"]).stat().st_size)

    def test_incr_compares_mtime_as_well_as_size(self):
        path = self.write_att("a.txt", "AAA")
        self.make("full")
        stamp = int(time.time() * 1e9) + 5_000_000_000
        os.utime(path, ns=(stamp, stamp))
        result = self.make("incr")
        self.assertEqual(result["files"], 1)

    # ------------------------------------------------------------ 轮转
    def test_prune_keeps_count_per_kind(self):
        self.write_att("a.txt", "1")
        with mock.patch.dict(CONFIG, {"backup_keep_full": 1,
                                      "backup_keep_incr": 2}):
            self.make("full")
            self.make("full")
            made = []
            for i in range(3):
                self.write_att("a.txt", f"changed-{i}")
                made.append(self.make("incr")["name"])

        fulls = [p.name for p in self.backups.glob("full_*.zip")]
        incrs = [p.name for p in self.backups.glob("incr_*.zip")]
        self.assertEqual(len(fulls), 1)
        self.assertEqual(sorted(incrs), sorted(made[-2:]))

    def test_full_keeps_only_latest_by_default(self):
        """全量默认只留最新一份：一份就是整个附件库的副本，留多了白占盘。"""
        self.write_att("a.txt", "1")
        first = self.make("full")["name"]
        second = self.make("full")["name"]
        self.assertNotEqual(first, second)
        self.assertFalse((self.backups / first).exists())
        self.assertTrue((self.backups / second).exists())

        self.write_att("a.txt", "2")
        third = self.make("full")["name"]
        self.assertEqual([p.name for p in self.backups.glob("full_*.zip")], [third])

    def test_delete_folder_backup(self):
        self.write_att("a.txt", "AAA")
        made = self.make("full")
        self.assertEqual(self.svc.delete(made["name"])["backup_count"], 0)
        self.assertFalse((self.backups / made["name"]).exists())

    # ------------------------------------------------------------ 后台任务
    def test_async_create_reports_job_and_lands_in_records(self):
        self.write_att("a.txt", "x" * 4096)
        api = BackupApi(self.svc)
        started = api.create({"kind": "full"})
        self.assertTrue(started["ok"])
        payload = started["data"]
        self.assertTrue(payload["started"])
        self.assertEqual(payload["job"]["name"], payload["name"])

        job = self.wait_job(payload["name"])
        self.assertEqual(job["state"], "done")
        self.assertEqual(job["bytes"], (self.backups / payload["name"]).stat().st_size)
        self.assertGreater(job["bytes_total"], 0)
        self.assertEqual(self.svc.records()["items"][0]["name"], payload["name"])
        self.assertTrue(self.svc._lock.acquire(timeout=2))
        self.svc._lock.release()

    def test_create_busy_while_lock_held(self):
        self.write_att("a.txt", "AAA")
        self.assertTrue(self.svc._lock.acquire(blocking=False))
        try:
            with self.assertRaises(AppError) as ctx:
                self.svc.create("full")
        finally:
            self.svc._lock.release()
        self.assertEqual(ctx.exception.code, "BUSY")
        self.assertFalse(self.backups.exists())

    # ------------------------------------------------------------ 边界
    def test_large_attachment_is_written_as_zip64(self):
        payload = "z" * 4096
        self.write_att("big.bin", payload)
        self.write_att("big2.bin", payload)
        # 把 zip64 门槛缩到 1KB，等价于真实库出现单个 >2GB 视频的分支
        with mock.patch.object(zipfile, "ZIP64_LIMIT", 1024):
            full = self.make("full")
            self.write_att("big3.bin", payload)
            incr = self.make("incr")            # 基点清单同样是 zip64 包
            with zipfile.ZipFile(self.backups / full["name"]) as zf:
                self.assertEqual(zf.read("attachments/big.bin"), payload.encode())
                self.assertEqual(zf.read("attachments/big2.bin"), payload.encode())
        _, manifest = self.manifest(incr["name"])
        self.assertEqual(manifest["base"], full["name"])
        self.assertEqual(manifest["changed"], ["big3.bin"])

    def test_write_failure_removes_hidden_tmp(self):
        self.write_att("a.txt", "A")

        def boom(_folder, tmp, _plan):
            Path(tmp).write_bytes(b"partial")
            raise RuntimeError("zip64 boom")

        with mock.patch.object(FolderBackup, "_write_package", boom):
            with self.assertRaises(RuntimeError):
                self.make("full")
        self.assertEqual(list(self.backups.glob(".*.tmp")), [])
        self.assertEqual(self.svc.stats()["job"]["state"], "error")

    def wait_job(self, name: str) -> dict:
        deadline = time.time() + 10
        while time.time() < deadline:
            job = self.svc.stats()["job"]
            if job and job["name"] == name and job["state"] != "running":
                return job
            time.sleep(0.02)
        self.fail("后台备份没有在 10 秒内结束")


# ---------------------------------------------------------------- 轮转双上限
# 份数之外再加总体积上限：全量会把活库附件整份再打一遍，活库 17 GiB 时
# 一份就顶满磁盘，旧版只按份数轮转，keep_full=2 能堆到 33 GiB。
RETENTION_STAMPS = ["20261031_070000", "20261031_080000", "20261031_090000",
                    "20261031_100000", "20261031_110000"]


class TestPruneRetention(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def seed(self, n: int, size: int = 10) -> list[Path]:
        paths = []
        for i in range(n):
            path = self.dir / f"full_{RETENTION_STAMPS[i]}.zip"
            path.write_bytes(b"x" * size)
            paths.append(path)
        return paths

    def names(self) -> list[str]:
        return sorted(p.name for p in self.dir.glob("full_*.zip"))

    def test_count_only_is_backward_compatible(self):
        """max_bytes 不传时行为与旧版完全一致：按份数删最旧的。"""
        paths = self.seed(5)
        removed = prune(self.dir, "full", keep=2)
        self.assertEqual(removed, 3)
        self.assertEqual(self.names(), sorted(p.name for p in paths[-2:]))

    def test_max_bytes_removes_oldest_until_under_limit(self):
        """5 份 × 10B，keep=10、上限 25B → 删到剩 2 份且总体积达标。"""
        paths = self.seed(5)
        removed = prune(self.dir, "full", keep=10, max_bytes=25)
        self.assertEqual(removed, 3)
        self.assertEqual(self.names(), sorted(p.name for p in paths[-2:]))
        left = sum(p.stat().st_size for p in self.dir.glob("full_*.zip"))
        self.assertLessEqual(left, 25)

    def test_two_rules_do_not_double_delete(self):
        """份数规则与体积规则叠加时，返回值是实际删除数，不重复计数。"""
        paths = self.seed(5)
        removed = prune(self.dir, "full", keep=3, max_bytes=10)
        self.assertEqual(removed, 4)
        self.assertEqual(self.names(), [paths[-1].name])

    def test_latest_is_never_deleted(self):
        """唯一恢复点绝不自动删：单份就超限也只记 warning。"""
        paths = self.seed(1, size=100)
        with self.assertLogs("app.data.backup_snapshot", level="WARNING") as logs:
            removed = prune(self.dir, "full", keep=10, max_bytes=10)
        self.assertEqual(removed, 0)
        self.assertEqual(self.names(), [paths[0].name])
        self.assertIn("唯一恢复点", logs.output[0])

    def test_zero_limit_disables_byte_rule(self):
        self.seed(4)
        removed = prune(self.dir, "full", keep=10, max_bytes=0)
        self.assertEqual(removed, 0)
        self.assertEqual(len(self.names()), 4)

    def test_other_kind_is_untouched(self):
        self.seed(3)
        other = self.dir / "incr_20261031_070000.zip"
        other.write_bytes(b"x" * 10)
        prune(self.dir, "full", keep=10, max_bytes=10)
        self.assertTrue(other.exists())

    def test_empty_dir_returns_zero(self):
        self.assertEqual(prune(self.dir, "full", keep=2, max_bytes=10), 0)


class TestShardModeFull(unittest.TestCase):
    """正文搬进 data/contents/ 分片后，全量备份不能还拿磁盘上的 node_contents.json 当门槛。

    2026-12-13 用户实测：迁移把旧文件改成了 node_contents.legacy-*.json，前置校验
    仍逐文件查 CORE_NAMES，于是全量备份直接报「数据文件缺失」，一次都做不成。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data, self.backups = root / "data", root / "backups"
        self.attachments = root / "attachments"
        self.data.mkdir()
        self.attachments.mkdir()
        (self.data / "garden.json").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / "node_contents.json").write_text(
            '{"_version": 1, "1": {"c": "分片前的正文", "e": 0}}', encoding="utf-8")
        content_files.migrate(self.data)
        self.svc = BackupService(self.data, self.backups, self.attachments)

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_packs_the_exported_legacy_copy(self):
        self.assertFalse((self.data / "node_contents.json").exists())
        result = self.svc._folder.run("full")
        with zipfile.ZipFile(self.backups / result["name"]) as zf:
            docs = json.loads(zf.read("node_contents.json"))
        self.assertEqual(docs["1"]["c"], "分片前的正文")

    def test_missing_shards_and_legacy_still_refuses(self):
        shutil.rmtree(content_files.root_of(self.data))
        with self.assertRaises(AppError) as ctx:
            self.svc._folder.run("full")
        self.assertIn("node_contents.json", ctx.exception.message)


class TestOversizeWarning(unittest.TestCase):
    def test_full_warns_before_writing(self):
        plan = {"kind": "full",
                "index": {"a.mp4": {"bytes": 2 * 1024 ** 3}},
                "changed": ["a.mp4"]}
        with self.assertLogs("app.data.backup_folder", level="WARNING") as logs:
            _warn_oversized(plan, 1024 ** 3)
        self.assertIn("历史快照", logs.output[0])

    def test_small_full_and_incr_do_not_warn(self):
        plan = {"kind": "full",
                "index": {"a.txt": {"bytes": 3}}, "changed": ["a.txt"]}
        with self.assertNoLogs("app.data.backup_folder", level="WARNING"):
            _warn_oversized(plan, 1024 ** 3)
        plan["kind"] = "incr"
        plan["index"]["a.txt"]["bytes"] = 2 * 1024 ** 3
        with self.assertNoLogs("app.data.backup_folder", level="WARNING"):
            _warn_oversized(plan, 1024 ** 3)


if __name__ == "__main__":
    unittest.main()
