"""导回当前库的边界回归：目录占位、路径被文件堵住、临时名冲突、规划后目标出现。

全部用临时目录；夹具与 tests/test_backup_import.py 同构，避免两个文件都越过 300 行红线。
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data.backup_import import FolderImport
from app.errors import AppError
from app.services.backup_service import BackupService

GARDEN = '{"nodes": []}'
CONTENTS = '{"1": {"c": "x"}}'


class TestImportEdges(unittest.TestCase):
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

    def import_run(self, name: str) -> dict:
        return self.svc._import.run(name)

    def read(self, root: Path, rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8")

    def set_live_core(self, garden: str) -> None:
        (self.data / "garden.json").write_text(garden, encoding="utf-8")

    def test_zero_byte_and_unicode_paths_are_restored(self):
        self.write_att("空 白.txt", "")
        self.write_att("深 层/文件 名.md", "中文内容")
        full = self.make("full")
        (self.attachments / "空 白.txt").unlink()
        (self.attachments / "深 层/文件 名.md").unlink()
        (self.attachments / "深 层").rmdir()

        result = self.import_run(full["name"])

        self.assertEqual(result["copied"], 2)
        self.assertEqual((self.attachments / "空 白.txt").read_bytes(), b"")
        self.assertEqual(self.read(self.attachments, "深 层/文件 名.md"), "中文内容")

    def test_missing_attachment_root_is_recreated(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        shutil.rmtree(self.attachments)

        result = self.import_run(full["name"])

        self.assertEqual(result["copied"], 1)
        self.assertEqual(self.read(self.attachments, "a.txt"), "AAA")

    def test_directory_at_attachment_path_conflicts_even_for_empty_file(self):
        self.write_att("e.txt", "")
        full = self.make("full")
        (self.attachments / "e.txt").unlink()
        (self.attachments / "e.txt").mkdir()
        self.set_live_core('{"nodes": [{"id": "live"}]}')

        with self.assertRaises(AppError) as ctx:
            self.import_run(full["name"])

        self.assertIn("目录", ctx.exception.message)
        self.assertTrue((self.attachments / "e.txt").is_dir())
        self.assertEqual(self.read(self.data, "garden.json"), '{"nodes": [{"id": "live"}]}')

    def test_file_blocking_attachment_folder_aborts_before_write(self):
        self.write_att("sub/b.txt", "BBBB")
        full = self.make("full")
        (self.attachments / "sub/b.txt").unlink()
        (self.attachments / "sub").rmdir()
        self.write_att("sub", "I am a file")
        self.set_live_core('{"nodes": [{"id": "live"}]}')
        backups_before = len(list(self.backups.glob("*.zip")))

        with self.assertRaises(AppError) as ctx:
            self.import_run(full["name"])

        self.assertIn("被同名文件占住", ctx.exception.message)
        self.assertEqual(self.read(self.attachments, "sub"), "I am a file")
        self.assertEqual(self.read(self.data, "garden.json"), '{"nodes": [{"id": "live"}]}')
        self.assertEqual(len(list(self.backups.glob("*.zip"))), backups_before)

    def test_leftover_import_tmp_is_not_clobbered(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        (self.attachments / "a.txt").unlink()
        leftover = self.attachments / ".a.txt.keep.import.tmp"
        leftover.write_text("USER", encoding="utf-8")

        result = self.import_run(full["name"])

        self.assertEqual(result["copied"], 1)
        self.assertEqual(leftover.read_text(encoding="utf-8"), "USER")
        self.assertEqual(self.read(self.attachments, "a.txt"), "AAA")

    def test_file_appearing_after_plan_is_not_overwritten(self):
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        (self.attachments / "a.txt").unlink()
        self.set_live_core('{"nodes": [{"id": "live"}]}')
        real = self.svc._create_core

        def racy(prune=False):
            self.write_att("a.txt", "RACE")
            return real(prune=prune)

        self.svc._import.safety = racy
        with self.assertRaises(AppError) as ctx:
            self.import_run(full["name"])

        self.assertIn("导回途中目标已存在", ctx.exception.message)
        self.assertEqual(self.read(self.attachments, "a.txt"), "RACE")
        self.assertEqual(self.read(self.data, "garden.json"), '{"nodes": [{"id": "live"}]}')
        self.assertEqual(self.svc.stats()["job"]["state"], "error")

    def test_import_without_attachments_dir_is_rejected(self):
        svc = BackupService(self.data, self.backups, None)
        with self.assertRaises(AppError) as ctx:
            svc.import_live("full_20260101_000000.zip")
        self.assertEqual(ctx.exception.code, "INVALID_ARG")
        self.assertIn("附件目录", ctx.exception.message)


if __name__ == "__main__":
    unittest.main()
