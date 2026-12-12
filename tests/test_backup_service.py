"""备份盘点与核心备份写入的单测。

重点：扫描不能顺手造目录、认不出名字的文件不能当备份、快照时间戳要能配对到秒；
核心备份要能被 zip 解开、manifest 的 sha256 对得上、同秒连点不覆盖、轮转按份数删旧。
所有用例都在临时目录里造文件，绝不碰真实 data/。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest import mock

from app.api.handlers.backup import BackupApi
from app.data.backup_archive import MANIFEST_NAME, MANIFEST_VERSION, read_core_backup
from app.errors import AppError
from app.services.backup_service import BackupService

STAMP = datetime(2026, 10, 30, 12, 0, 0)


class TestBackupService(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.backups = root / "backups"
        self.data.mkdir()
        self.svc = BackupService(self.data, self.backups, root / "attachments")

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, path: Path, content: str = "{}") -> Path:
        path.write_text(content, encoding="utf-8")
        return path

    def make_zip(self, name: str, size: int = 10) -> Path:
        self.backups.mkdir(exist_ok=True)
        path = self.backups / name
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("manifest.json", "x" * size)
        return path

    def make_manifest_zip(self, name: str, kind: str, base: str = "") -> Path:
        """造一份清单能读的包：删基点的护栏要读 manifest.base，假包不够用。"""
        self.backups.mkdir(exist_ok=True)
        path = self.backups / name
        manifest = {"version": MANIFEST_VERSION, "kind": kind, "base": base,
                    "created_at": "2026-10-30 12:00:00", "core": [],
                    "attachments": {}, "changed": [], "deleted": []}
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr(MANIFEST_NAME, json.dumps(manifest))
        return path

    def seed_core(self) -> None:
        self.touch(self.data / "garden.json", '{"nodes": []}')
        self.touch(self.data / "node_contents.json", '{"1": {"c": "x"}}')

    def test_scan_does_not_create_dirs(self):
        stats = self.svc.stats()
        self.assertEqual(stats["backup_count"], 0)
        self.assertEqual(stats["snapshot_count"], 0)
        self.assertEqual(stats["last_write"], "")
        self.assertEqual(stats["snapshot_latest"], "")
        self.assertFalse(self.backups.exists())

    def test_records_parse_and_sort(self):
        core = self.make_zip("core_20261030_120000.zip", 10)
        self.make_zip("incr_20261029_180000.zip", 20)
        self.make_zip("core_20261028_090000.zip", 30)
        other = self.make_zip("notes.zip", 5)
        old = datetime(2026, 10, 27, 8, 0, 0).timestamp()
        os.utime(other, (old, old))
        self.touch(self.backups / "readme.txt")

        items = self.svc.records()["items"]
        self.assertEqual([i["name"] for i in items[:3]],
                         ["core_20261030_120000.zip", "incr_20261029_180000.zip",
                          "core_20261028_090000.zip"])
        self.assertEqual(items[0]["kind"], "core")
        self.assertEqual(items[0]["label"], "核心")
        self.assertEqual(items[0]["at"], "2026-10-30 12:00:00")
        self.assertEqual(items[0]["bytes"], core.stat().st_size)
        self.assertEqual(items[3]["kind"], "other")

        stats = self.svc.stats()
        self.assertEqual(stats["backup_count"], 4)
        self.assertEqual(stats["backup_bytes"], sum(i["bytes"] for i in items))

    def test_snapshot_count_and_latest(self):
        self.touch(self.data / "garden.json.bak-20261030_120000")
        self.touch(self.data / "node_contents.json.bak-20261030_120000")
        self.touch(self.data / "garden.json.bak-20261030_130000_123")
        self.touch(self.data / "garden.json.bak-broken")

        stats = self.svc.stats()
        self.assertEqual(stats["snapshot_count"], 2)
        self.assertEqual(stats["snapshot_latest"], "2026-10-30 13:00:00")

    def test_last_write_uses_newest_data_file(self):
        old = self.touch(self.data / "garden.json")
        new = self.touch(self.data / "node_contents.json")
        os.utime(old, (STAMP.timestamp(), STAMP.timestamp()))
        os.utime(new, (STAMP.timestamp() + 3600, STAMP.timestamp() + 3600))

        stats = self.svc.stats()
        self.assertEqual(stats["last_write"], "2026-10-30 13:00:00")
        self.assertEqual([f["name"] for f in stats["files"]],
                         ["garden.json", "node_contents.json"])

    def test_open_dir_missing_reports_and_does_not_create(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.open_dir()
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertFalse(self.backups.exists())

    def test_open_dir_calls_platform_opener(self):
        self.backups.mkdir()
        with mock.patch("app.services.backup_service._open_path") as opener:
            result = self.svc.open_dir()
        opener.assert_called_once_with(self.backups)
        self.assertEqual(result["path"], str(self.backups))

    def test_api_envelope(self):
        ok = BackupApi(self.svc).stats({})
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["data"]["backup_count"], 0)

        missing = BackupApi(self.svc).open_dir({})
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"]["code"], "STORE_FAILED")

    def test_create_core_writes_zip_with_manifest(self):
        self.seed_core()
        self.svc._now = lambda: STAMP
        result = self.svc.create("core")

        self.assertEqual(result["name"], "core_20261030_120000.zip")
        path = self.backups / result["name"]
        self.assertTrue(path.is_file())
        self.assertEqual(list(self.backups.glob(".*.tmp")), [])
        with zipfile.ZipFile(path) as zf:
            self.assertEqual(set(zf.namelist()),
                             {"garden.json", "node_contents.json", "manifest.json"})
            manifest = json.loads(zf.read("manifest.json"))
        self.assertEqual(manifest["kind"], "core")
        self.assertEqual(manifest["created_at"], "2026-10-30 12:00:00")
        got = {entry["name"]: entry for entry in manifest["files"]}
        for name in ("garden.json", "node_contents.json"):
            data = (self.data / name).read_bytes()
            self.assertEqual(got[name]["bytes"], len(data))
            self.assertEqual(got[name]["sha256"], hashlib.sha256(data).hexdigest())

        items = self.svc.records()["items"]
        self.assertEqual(items[0]["name"], result["name"])
        self.assertEqual(items[0]["at"], "2026-10-30 12:00:00")

    def test_create_core_requires_data_files(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.create("core")
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertFalse(self.backups.exists())

    def test_folder_backups_precheck_before_writing(self):
        """附件目录不存在：全量 / 增量都在开跑前被拒，不留下空目录。"""
        self.seed_core()
        for kind in ("full", "incr"):
            with self.assertRaises(AppError) as ctx:
                self.svc.create(kind)
            self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertFalse(self.backups.exists())

    def test_create_same_second_does_not_overwrite(self):
        self.seed_core()
        self.svc._now = lambda: STAMP
        first = self.svc.create("core")
        second = self.svc.create("core")
        self.assertEqual(first["name"], "core_20261030_120000.zip")
        self.assertEqual(second["name"], "core_20261030_120000_2.zip")
        self.assertTrue((self.backups / second["name"]).is_file())
        self.assertEqual(len(self.svc.records()["items"]), 2)

    def test_create_rotates_old_backups(self):
        self.seed_core()
        self.svc.keep_manual = 3
        for day in (21, 22, 23):
            self.make_zip(f"core_202610{day}_120000.zip")
        self.svc._now = lambda: STAMP
        result = self.svc.create("core")

        names = sorted(p.name for p in self.backups.glob("core_*.zip"))
        self.assertEqual(len(names), 3)
        self.assertNotIn("core_20261021_120000.zip", names)
        self.assertIn(result["name"], names)
        self.assertEqual(result["removed"], 1)

    def test_create_rotates_same_second_in_creation_order(self):
        """同秒 12 份：序号要一直加，轮转和列表都得按创建顺序认最新。"""
        self.seed_core()
        self.svc.keep_manual = 3
        self.svc._now = lambda: STAMP
        made = [self.svc.create("core")["name"] for _ in range(12)]

        left = sorted(p.name for p in self.backups.glob("core_*.zip"))
        self.assertEqual(left, sorted(made[-3:]))
        listed = [item["name"] for item in self.svc.records()["items"]]
        self.assertEqual(listed, list(reversed(made[-3:])))

    def test_same_second_numbering_skips_freed_name(self):
        """删掉 base 后不能补回 base：新备份会被排到 _N 前面，下次轮转先删它。"""
        self.seed_core()
        self.svc._now = lambda: STAMP
        first = self.svc.create("core")["name"]
        second = self.svc.create("core")["name"]
        self.assertEqual(second, "core_20261030_120000_2.zip")

        self.svc.delete(first)
        third = self.svc.create("core")["name"]
        self.assertEqual(third, "core_20261030_120000_3.zip")
        self.assertEqual(self.svc.records()["items"][0]["name"], third)

    def test_manifest_describes_bytes_actually_written(self):
        """保存正好落在备份途中：manifest 必须描述 zip 里真正装的那份字节，否则以后恢复必被拒。"""
        self.seed_core()
        late = '{"nodes": [{"id": 9, "name": "晚到的保存"}]}'
        real_write = zipfile.ZipFile.write
        real_read = Path.read_bytes

        def hit(path: Path) -> None:
            if path.name == "garden.json":
                path.write_text(late, encoding="utf-8")

        def racing_write(zf, filename, arcname=None, compress_type=None, compresslevel=None):
            real_write(zf, filename, arcname, compress_type, compresslevel)
            hit(Path(filename))

        def racing_read(path):
            data = real_read(path)
            hit(path)
            return data

        with mock.patch.object(zipfile.ZipFile, "write", racing_write), \
                mock.patch.object(Path, "read_bytes", racing_read):
            made = self.svc.create("core")

        docs = read_core_backup(self.backups / made["name"])
        self.assertEqual(docs["garden.json"]["nodes"], [])

    def test_create_busy_when_locked(self):
        self.seed_core()
        self.assertTrue(self.svc._lock.acquire(blocking=False))
        try:
            with self.assertRaises(AppError) as ctx:
                self.svc.create("core")
        finally:
            self.svc._lock.release()
        self.assertEqual(ctx.exception.code, "BUSY")

    def test_delete_refuses_base_still_referenced_by_incr(self):
        """删基点以前是直接 unlink：后面那些增量会永久还原不了（体检 P1-9）。"""
        full = self.make_manifest_zip("full_20261029_100000.zip", "full")
        incr = self.make_manifest_zip("incr_20261030_100000.zip", "incr", base=full.name)

        with self.assertRaises(AppError) as ctx:
            self.svc.delete(full.name)
        self.assertEqual(ctx.exception.code, "INVALID_ARG")
        self.assertIn("基点", ctx.exception.message)   # 说清楚为什么不让删
        self.assertTrue(full.is_file())                 # 一个字节都没删

        self.svc.delete(incr.name)                      # 先把引用的增量删掉
        self.assertTrue(self.svc.delete(full.name)["backup_count"] >= 0)
        self.assertFalse(full.is_file())

    def test_delete_allows_unreferenced_full_and_broken_incr(self):
        """链外的全量照删；清单读不出来的增量不算引用（它本来就恢复不了）。"""
        old_full = self.make_manifest_zip("full_20261001_100000.zip", "full")
        self.make_zip("incr_20261002_100000.zip", 20)    # manifest 是坏 JSON
        self.svc.delete(old_full.name)
        self.assertFalse(old_full.is_file())

    def test_delete_validates_name_and_removes(self):
        self.seed_core()
        self.svc._now = lambda: STAMP
        made = self.svc.create("core")
        self.assertEqual(self.svc.delete(made["name"])["backup_count"], 0)
        self.assertFalse((self.backups / made["name"]).exists())

        with self.assertRaises(AppError) as ctx:
            self.svc.delete("../evil.zip")
        self.assertEqual(ctx.exception.code, "INVALID_ARG")
        with self.assertRaises(AppError) as ctx:
            self.svc.delete("core_20200101_000000.zip")
        self.assertEqual(ctx.exception.code, "NOT_FOUND")

    def test_api_create_and_delete(self):
        self.seed_core()
        api = BackupApi(self.svc)
        created = api.create({"kind": "core"})
        self.assertTrue(created["ok"])
        name = created["data"]["name"]
        listed = api.records({})
        self.assertEqual(listed["data"]["items"][0]["name"], name)

        removed = api.delete({"name": name})
        self.assertTrue(removed["ok"])
        self.assertEqual(removed["data"]["backup_count"], 0)

        refused = api.create({"kind": "full"})
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"]["code"], "STORE_FAILED")


if __name__ == "__main__":
    unittest.main()
