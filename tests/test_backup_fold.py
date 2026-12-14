"""合并备份链 / 级联删除的单测。

重点：增量离了基线就还原不了，所以「删基线」要么被拦住说清楚，要么连同依赖它的
增量一起删；想把最新还原点单独留下来，就先合并成一份自包含的全量。
所有用例都在临时目录里造文件，不碰真实 data/ 与附件。
"""

from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app.data import backup_fold, backup_fold_task
from app.data.backup_chain import plan_snapshot
from app.errors import AppError
from app.services.backup_service import BackupService


class ChainCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.backups = root / "backups"
        self.attachments = root / "attachments"
        self.data.mkdir()
        self.attachments.mkdir()
        (self.data / "garden.json").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / "node_contents.json").write_text('{"1": {"c": "正文"}}', encoding="utf-8")
        self.write_att("a.txt", "A1")
        self.write_att("b.txt", "B1")
        self.svc = BackupService(self.data, self.backups, self.attachments)
        self.full = self.svc._folder.run("full")["name"]
        self.write_att("a.txt", "A2")               # 改一个
        self.write_att("c.txt", "C1")               # 新增一个
        self.inc1 = self.svc._folder.run("incr")["name"]
        (self.attachments / "b.txt").unlink()       # 删一个
        self.inc2 = self.svc._folder.run("incr")["name"]

    def tearDown(self):
        self.tmp.cleanup()

    def write_att(self, rel: str, content: str) -> None:
        path = self.attachments / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def names(self) -> set[str]:
        return {p.name for p in self.backups.glob("*.zip")}

    def member(self, package: str, name: str) -> bytes:
        with zipfile.ZipFile(self.backups / package) as zf:
            return zf.read(name)


class TestFold(ChainCase):
    def test_fold_merges_chain_into_one_full(self):
        result = self.svc._fold.run(self.inc2)

        self.assertTrue(result["name"].startswith("full_"))
        self.assertEqual(self.names(), {result["name"]})
        self.assertEqual(set(result["removed"]), {self.full, self.inc1, self.inc2})

        plan = plan_snapshot(self.backups, result["name"])
        self.assertEqual(plan["kind"], "full")
        self.assertEqual(plan["unsourced"], [])
        self.assertEqual(set(plan["index"]), {"a.txt", "c.txt"})   # b 已删、不留
        self.assertEqual(self.member(result["name"], "attachments/a.txt"), b"A2")
        self.assertEqual(self.member(result["name"], "attachments/c.txt"), b"C1")
        docs = json.loads(self.member(result["name"], "node_contents.json"))
        self.assertEqual(docs["1"]["c"], "正文")

    def test_start_rechecks_after_taking_the_lock(self):
        """预检后、拿锁前又冒出一份增量：锁内复核要拦住，且不留下任务。"""
        with mock.patch.object(backup_fold_task, "foldable_problem",
                               side_effect=["", "后面还有更新的增量引用它"]):
            self.assert_refused(self.inc2, "后面还有更新的增量")
        self.assertFalse(self.svc._folder.lock.locked())
        self.assertEqual(self.names(), {self.full, self.inc1, self.inc2})

    def test_fold_refuses_a_package_that_still_has_increments(self):
        for name in (self.full, self.inc1):
            self.assert_refused(name, "后面还有更新的增量")
        self.assertEqual(self.names(), {self.full, self.inc1, self.inc2})

    def test_fold_refuses_single_full(self):
        lonely = self.svc._folder.run("full")["name"]
        self.assert_refused(lonely, "没有要合并的增量")

    def assert_refused(self, name: str, message: str) -> None:
        with self.assertRaises(AppError) as ctx:
            self.svc._fold.run(name)
        self.assertIn(message, ctx.exception.message)

    def test_write_failure_keeps_the_old_chain(self):
        with mock.patch.object(backup_fold, "_write_package",
                               side_effect=OSError("disk full")):
            with self.assertRaises(AppError) as ctx:
                self.svc._fold.run(self.inc2)
        self.assertIn("合并写入失败", ctx.exception.message)
        self.assertEqual(self.names(), {self.full, self.inc1, self.inc2})
        self.assertFalse(list(self.backups.glob(".*.tmp")))

    def test_background_start_reports_a_job(self):
        start = self.svc.fold(self.inc2)
        self.assertTrue(start["started"])
        self.assertTrue(start["job"]["name"].startswith("full_"))
        self.svc._fold._thread.join(timeout=20)
        job = self.svc.stats()["job"]              # 与界面同一口径：轮询 stats 拿最新 job
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(set(job["removed"]), {self.full, self.inc1, self.inc2})
        self.assertTrue((self.backups / job["name"]).is_file())


class TestCascadeDelete(ChainCase):
    def test_delete_base_is_refused_with_a_count(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.delete(self.full)
        self.assertIn("2 份增量", ctx.exception.message)
        self.assertEqual(self.names(), {self.full, self.inc1, self.inc2})

    def test_delete_base_with_cascade_removes_the_chain(self):
        result = self.svc.delete(self.full, cascade=True)
        self.assertEqual(set(result["removed"]), {self.full, self.inc1, self.inc2})
        self.assertEqual(self.names(), set())

    def test_delete_tip_needs_no_cascade(self):
        result = self.svc.delete(self.inc2)
        self.assertEqual(result["removed"], [self.inc2])
        self.assertEqual(self.names(), {self.full, self.inc1})


class TestRecords(ChainCase):
    def test_records_show_chain_position(self):
        items = {item["name"]: item for item in self.svc.records()["items"]}
        self.assertEqual(items[self.full]["dependents"], 2)
        self.assertFalse(items[self.full]["foldable"])
        self.assertEqual(items[self.inc1]["base"], self.full)
        self.assertEqual(items[self.inc1]["dependents"], 1)
        self.assertTrue(items[self.inc2]["foldable"])
        self.assertEqual(items[self.inc2]["base"], self.inc1)


if __name__ == "__main__":
    unittest.main()
