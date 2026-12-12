"""storage v2：分片正文 + 索引的迁移、读写与备份兼容。

不碰真实 data/：全部在临时目录造库。重点覆盖
- 迁移前后逐字一致（含 CRLF）、旧文件改名留档、dry-run 不动盘；
- 索引丢失能按文件重建；缺单篇时退回旧库记录；
- 加密/明文切换不留旧扩展名；
- 分片模式下保存正文不重写 garden.json，updated_at 以索引为准；
- 核心备份仍能装出旧格式 node_contents.json 并被旧恢复链读回。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data import content_files
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.services.backup_service import BackupService


def _write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


class ContentFilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self.legacy = {"_version": 1, "7": {"c": "第一行\r\n第二行", "e": 0},
                       "9": {"c": "token", "e": 1}}
        _write_json(self.data / "garden.json", {
            "nodes": [{"id": 7, "name": "七", "updated_at": "2026-12-01 10:00:00"},
                      {"id": 9, "name": "九", "updated_at": "2026-12-02 10:00:00",
                       "is_encrypted": True}],
            "trash": [],
        })
        _write_json(self.data / "node_contents.json", self.legacy)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run_does_not_touch_disk(self):
        result = content_files.migrate(self.data, apply=False)
        self.assertEqual(result["files"], 2)
        self.assertFalse(result["applied"])
        self.assertTrue((self.data / "node_contents.json").is_file())
        self.assertFalse(content_files.root_of(self.data).exists())

    def test_migrate_roundtrip_and_archive(self):
        result = content_files.migrate(self.data)
        self.assertTrue(result["applied"])
        self.assertTrue(content_files.is_ready(self.data))
        self.assertFalse((self.data / "node_contents.json").exists())
        self.assertTrue(list(self.data.glob("node_contents.legacy-*.json")))
        contents, index = content_files.load_all(self.data)
        self.assertEqual(contents["7"]["c"], "第一行\r\n第二行")   # CRLF 不被改写
        self.assertEqual(contents["9"]["e"], 1)
        self.assertEqual(index["7"]["u"], "2026-12-01 10:00:00")
        self.assertEqual(index["9"]["n"], 5)

    def test_index_rebuild_when_missing(self):
        content_files.migrate(self.data)
        content_files.index_path(self.data).unlink()
        contents, index = content_files.load_all(self.data)
        self.assertEqual(set(contents), {"7", "9"})
        self.assertEqual(index["7"]["e"], 0)
        self.assertEqual(index["9"]["e"], 1)

    def test_missing_file_falls_back_to_legacy(self):
        content_files.migrate(self.data)
        (content_files.root_of(self.data) / "000" / "7.md").unlink()
        contents, _ = content_files.load_all(self.data, self.legacy)
        self.assertEqual(contents["7"]["c"], "第一行\r\n第二行")

    def test_switch_encryption_removes_old_suffix(self):
        content_files.migrate(self.data)
        root = content_files.root_of(self.data)
        index = content_files.load_index(self.data)
        meta = content_files.write_one(root, index, 7, "密文", True)
        meta["u"] = "2026-12-03 00:00:00"
        self.assertFalse((root / "000" / "7.md").exists())
        self.assertEqual((root / "000" / "7.enc").read_text(encoding="utf-8"), "密文")

    def test_replace_with_legacy_after_restore(self):
        content_files.migrate(self.data)
        _write_json(self.data / "node_contents.json",
                    {"_version": 1, "7": {"c": "恢复版", "e": 0}})
        result = content_files.replace_with_legacy(self.data)
        self.assertTrue(result["applied"])
        contents, _ = content_files.load_all(self.data)
        self.assertEqual(contents["7"]["c"], "恢复版")
        self.assertNotIn("9", contents)
        self.assertTrue(list(self.data.glob("contents.pre-restore-*")))

    def test_failed_restore_migration_keeps_old_contents(self):
        content_files.migrate(self.data)
        with mock.patch.object(content_files, "migrate",
                               side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                content_files.replace_with_legacy(self.data)
        self.assertTrue(content_files.is_ready(self.data))
        contents, _ = content_files.load_all(self.data)
        self.assertEqual(contents["7"]["c"], "第一行\r\n第二行")

    def test_lazy_load_reads_file_only_on_demand(self):
        content_files.migrate(self.data)
        calls = []
        original = content_files.read_text

        def counted(path):
            calls.append(Path(path))
            return original(path)

        with mock.patch.object(content_files, "read_text", side_effect=counted):
            contents, _ = content_files.load_all(self.data, lazy=True)
            self.assertEqual(calls, [])
            self.assertEqual(contents["7"].get("c"), "第一行\r\n第二行")
            self.assertEqual(len(calls), 1)

    def test_lazy_missing_file_falls_back_to_legacy(self):
        content_files.migrate(self.data)
        contents, _ = content_files.load_all(self.data, self.legacy, lazy=True)
        (content_files.root_of(self.data) / "000" / "7.md").unlink()
        self.assertEqual(contents["7"].get("c"), "第一行\r\n第二行")

    def test_snapshot_pair_is_restorable(self):
        content_files.migrate(self.data)
        contents, _ = content_files.load_all(self.data)
        stamp = content_files.snapshot_legacy(self.data, contents, keep=2)
        from app.data.snapshot_store import SnapshotStore
        snapshots = SnapshotStore(self.data)
        self.assertIn(stamp, [p["stamp"] for p in snapshots.points()["items"]])
        self.assertEqual(snapshots.read_docs(stamp)["node_contents.json"]["7"]["c"],
                         "第一行\r\n第二行")
        self.assertFalse(content_files.snapshot_due(self.data))


class GardenStoreFileModeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        _write_json(self.data / "garden.json", {
            "nodes": [{"id": 7, "name": "七", "updated_at": "old"}], "trash": []})
        _write_json(self.data / "node_contents.json",
                    {"_version": 1, "7": {"c": "旧正文", "e": 0}})
        content_files.migrate(self.data)
        self.store = GardenStore(self.data / "garden.json",
                                 self.data / "node_contents.json")
        self.store.load()
        self.contents = ContentRepo(self.store)
        self.nodes = NodeRepo(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_recovers_when_index_deleted(self):
        content_files.index_path(self.data).unlink()
        self.store.load()
        self.assertTrue(self.store.file_mode)
        self.assertEqual(self.contents.get(7), "旧正文")

    def test_save_writes_one_file_and_does_not_rewrite_garden(self):
        garden_before = (self.data / "garden.json").read_bytes()
        self.contents.save(7, "新正文", stamp="2026-12-09 12:00:00")
        self.nodes.touch(7, "2026-12-09 12:00:00")
        garden_after = (self.data / "garden.json").read_bytes()
        self.assertEqual(garden_before, garden_after)
        self.assertEqual((self.data / "contents" / "000" / "7.md")
                         .read_text(encoding="utf-8"), "新正文")
        index = content_files.load_index(self.data)
        self.assertEqual(index["7"]["u"], "2026-12-09 12:00:00")

    def test_reload_uses_index_updated_at(self):
        self.contents.save(7, "新正文", stamp="2026-12-09 12:00:00")
        self.store.load()
        self.assertEqual(self.store.nodes[0].updated_at, "2026-12-09 12:00:00")


class BackupAfterMigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.data.mkdir()
        _write_json(self.data / "garden.json", {"nodes": [{"id": 7, "name": "七"}],
                                                "trash": []})
        _write_json(self.data / "node_contents.json",
                    {"_version": 1, "7": {"c": "备份正文", "e": 0}})
        content_files.migrate(self.data)
        self.svc = BackupService(self.data, root / "backups", root / "attachments")

    def tearDown(self):
        self.tmp.cleanup()

    def test_core_backup_still_contains_legacy_doc(self):
        info = self.svc.create("core")
        from app.data.backup_archive import read_core_backup
        docs = read_core_backup(Path(self.svc.backups_dir) / info["name"])
        self.assertEqual(docs["node_contents.json"]["7"]["c"], "备份正文")
        self.assertIn("garden.json", docs)

    def test_stats_sees_content_index_as_last_write(self):
        stats = self.svc.stats()
        names = [item["name"] for item in stats["files"]]
        self.assertIn("contents/index.json", names)


class LegacyImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        _write_json(self.data / "garden.json", {"nodes": [{"id": 7, "name": "七"}], "trash": []})
        _write_json(self.data / "node_contents.json",
                    {"_version": 1, "7": {"c": "正文", "e": 0}})
        content_files.migrate(self.data)

    def tearDown(self):
        self.tmp.cleanup()

    def test_startup_does_not_recreate_legacy_after_migration(self):
        from app.migrations.import_legacy import import_if_missing
        self.assertFalse((self.data / "node_contents.json").exists())
        import_if_missing(None, self.data)
        self.assertFalse((self.data / "node_contents.json").exists())
        self.assertTrue(content_files.is_ready(self.data))


if __name__ == "__main__":
    unittest.main()
