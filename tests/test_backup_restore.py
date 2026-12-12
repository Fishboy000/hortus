"""核心备份恢复的单测。

重点：校验不过时现有数据一个字节都不动；恢复前自动留安全备份；
覆盖后磁盘与 GardenStore 内存副本同时换成备份里的内容。
所有用例都在临时目录里造文件，绝不碰真实 data/。
"""

from __future__ import annotations

import hashlib
import json
import struct
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

from app.api.handlers.backup import BackupApi
from app.data import content_files
from app.data.repository import ContentRepo, GardenStore
from app.errors import AppError
from app.services.backup_service import BackupService

STAMP = datetime(2026, 10, 30, 12, 0, 0)


def break_compression(path: Path, method: int = 99) -> None:
    """把 zip 的压缩法改成 99（7-Zip 的 Deflate64/ZSTD 之类），模拟受支持目录但读不出来。"""
    raw = bytearray(path.read_bytes())
    raw[8:10] = struct.pack("<H", method)          # 本地文件头
    pos = raw.find(b"PK\x01\x02")
    while pos != -1:                               # 中央目录里每个条目都要改
        raw[pos + 10:pos + 12] = struct.pack("<H", method)
        pos = raw.find(b"PK\x01\x02", pos + 4)
    path.write_bytes(raw)


class TestBackupRestore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.backups = root / "backups"
        self.data.mkdir()
        self.store = GardenStore(self.data / "garden.json",
                                 self.data / "node_contents.json")
        self.svc = BackupService(self.data, self.backups, root / "attachments")
        self.svc.store = self.store

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, path: Path, content: str) -> None:
        path.write_text(content, encoding="utf-8")

    def seed_library(self, nodes: list[dict], contents: dict) -> None:
        self.touch(self.data / "garden.json",
                   json.dumps({"nodes": nodes, "password": "p"}, ensure_ascii=False))
        self.touch(self.data / "node_contents.json",
                   json.dumps(contents, ensure_ascii=False))

    def seed_core(self) -> None:
        self.touch(self.data / "garden.json", '{"nodes": []}')
        self.touch(self.data / "node_contents.json", '{"1": {"c": "x"}}')

    def make_backup(self, garden: str, contents: str = "{}") -> Path:
        """造一份 manifest 本身合法的包，用来单独试 garden.json 的内容形状。"""
        self.backups.mkdir(parents=True, exist_ok=True)
        path = self.backups / "core_20260101_000000.zip"
        entries = []
        with zipfile.ZipFile(path, "w") as zf:
            for name, text in (("garden.json", garden), ("node_contents.json", contents)):
                data = text.encode("utf-8")
                zf.writestr(name, data)
                entries.append({"name": name, "bytes": len(data),
                                "sha256": hashlib.sha256(data).hexdigest()})
            zf.writestr("manifest.json", json.dumps(
                {"version": 1, "kind": "core", "files": entries}))
        return path

    def test_restore_replaces_files_and_reloads_store(self):
        self.seed_library([{"id": 1, "name": "备份里的笔记", "type": "note"}],
                          {"1": "备份正文"})
        self.svc._now = lambda: STAMP
        made = self.svc.create("core")

        self.seed_library([{"id": 2, "name": "当前库", "type": "note"}], {"2": "当前正文"})
        self.store.load()
        self.assertEqual([n.id for n in self.store.nodes], [2])

        result = self.svc.restore(made["name"])
        self.assertEqual(result["name"], made["name"])
        self.assertEqual(result["files"], ["garden.json", "node_contents.json"])
        self.assertNotEqual(result["safety_backup"], made["name"])
        self.assertTrue((self.backups / result["safety_backup"]).is_file())

        on_disk = json.loads((self.data / "garden.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["password"], "p")
        self.assertEqual([n["name"] for n in on_disk["nodes"]], ["备份里的笔记"])
        contents, _ = content_files.load_all(self.data)
        self.assertEqual(contents, {"1": {"c": "备份正文", "e": 0}})
        self.assertEqual([n.id for n in self.store.nodes], [1])
        self.assertEqual(ContentRepo(self.store).get(1), "备份正文")
        self.assertFalse(ContentRepo(self.store).is_encrypted(1))
        self.assertTrue(list(self.data.glob("garden.json.bak-*")))

        with zipfile.ZipFile(self.backups / result["safety_backup"]) as zf:
            safety = json.loads(zf.read("garden.json"))
        self.assertEqual([n["name"] for n in safety["nodes"]], ["当前库"])

    def test_restore_installs_wander_config_from_backup(self):
        self.seed_library([{"id": 1, "name": "旧", "type": "note"}], {"1": "旧"})
        saved = {"version": 2, "scope_items": [{"id": 1, "name": "旧", "created_at": ""}]}
        self.touch(self.data / "wander_config.json", json.dumps(saved))
        self.svc._now = lambda: STAMP
        made = self.svc.create("core")

        current = {"version": 2, "scope_items": [{"id": 9, "name": "新", "created_at": "x"}]}
        self.touch(self.data / "wander_config.json", json.dumps(current))
        result = self.svc.restore(made["name"])

        self.assertIn("wander_config.json", result["files"])
        on_disk = json.loads((self.data / "wander_config.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk, saved)
        with zipfile.ZipFile(self.backups / made["name"]) as zf:
            self.assertIn("wander_config.json", zf.namelist())

    def test_old_backup_without_wander_config_leaves_it_alone(self):
        self.seed_core()
        self.svc._now = lambda: STAMP
        made = self.svc.create("core")              # 包里没有漫游配置，等同旧格式
        current = {"version": 2, "scope_items": [{"id": 2, "name": "现在", "created_at": ""}]}
        self.touch(self.data / "wander_config.json", json.dumps(current))

        result = self.svc.restore(made["name"])

        self.assertNotIn("wander_config.json", result["files"])
        on_disk = json.loads((self.data / "wander_config.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk, current)

    def test_restore_rejects_tampered_payload(self):
        self.seed_library([{"id": 1, "name": "旧", "type": "note"}], {"1": "旧"})
        self.svc._now = lambda: STAMP
        made = self.svc.create("core")
        path = self.backups / made["name"]
        with zipfile.ZipFile(path) as zf:
            manifest = zf.read("manifest.json")
            contents = zf.read("node_contents.json")
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("garden.json", '{"nodes": [{"id": 9}]}')
            zf.writestr("node_contents.json", contents)
            zf.writestr("manifest.json", manifest)

        self.seed_library([{"id": 2, "name": "当前库", "type": "note"}], {"2": "当前正文"})
        before = (self.data / "garden.json").read_bytes()
        with self.assertRaises(AppError) as ctx:
            self.svc.restore(made["name"])
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertEqual((self.data / "garden.json").read_bytes(), before)
        self.assertEqual(len(self.svc.records()["items"]), 1)

    def test_restore_rejects_non_core_and_broken_manifest(self):
        self.backups.mkdir()
        full = self.backups / "core_20260101_000000.zip"
        with zipfile.ZipFile(full, "w") as zf:
            zf.writestr("manifest.json", json.dumps({"version": 1, "kind": "full"}))
        with self.assertRaises(AppError) as ctx:
            self.svc.restore(full.name)
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

        broken = self.backups / "core_20260102_000000.zip"
        with zipfile.ZipFile(broken, "w") as zf:
            zf.writestr("garden.json", '{"nodes": []}')
        with self.assertRaises(AppError) as ctx:
            self.svc.restore(broken.name)
        self.assertEqual(ctx.exception.code, "STORE_FAILED")

        parsed = self.backups / "core_20260103_000000.zip"
        with zipfile.ZipFile(parsed, "w") as zf:
            zf.writestr("manifest.json", "x" * 10)
        with self.assertRaises(AppError) as ctx:
            self.svc.restore(parsed.name)
        self.assertEqual(ctx.exception.code, "STORE_FAILED")

    def test_restore_validates_name_and_busy(self):
        self.seed_core()
        self.svc._now = lambda: STAMP
        made = self.svc.create("core")
        with self.assertRaises(AppError) as ctx:
            self.svc.restore("../evil.zip")
        self.assertEqual(ctx.exception.code, "INVALID_ARG")
        with self.assertRaises(AppError) as ctx:
            self.svc.restore("core_20200101_000000.zip")
        self.assertEqual(ctx.exception.code, "NOT_FOUND")

        self.assertTrue(self.svc._lock.acquire(blocking=False))
        try:
            with self.assertRaises(AppError) as ctx:
                self.svc.restore(made["name"])
        finally:
            self.svc._lock.release()
        self.assertEqual(ctx.exception.code, "BUSY")

    def test_restore_rejects_archive_that_cannot_be_read(self):
        self.seed_library([{"id": 1, "name": "旧", "type": "note"}], {"1": "旧"})
        self.svc._now = lambda: STAMP
        made = self.svc.create("core")
        break_compression(self.backups / made["name"])

        self.seed_library([{"id": 2, "name": "当前库", "type": "note"}], {"2": "当前"})
        before = (self.data / "garden.json").read_bytes()
        with self.assertRaises(AppError) as ctx:
            self.svc.restore(made["name"])
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("无法读取", ctx.exception.message)
        self.assertEqual((self.data / "garden.json").read_bytes(), before)
        self.assertEqual(len(self.svc.records()["items"]), 1)

    def test_restore_rejects_unusable_nodes(self):
        self.seed_library([{"id": 2, "name": "当前库", "type": "note"}], {"2": "当前"})
        before = (self.data / "garden.json").read_bytes()
        for garden in ('{"nodes": [1, 2]}', '{"nodes": [{"name": "缺 id"}]}',
                       '{"nodes": [{"id": 1, "parent_id": "abc"}]}',
                       '{"nodes": [{"id": 1, "attachment_ids": 5}]}'):
            path = self.make_backup(garden)
            with self.assertRaises(AppError) as ctx:
                self.svc.restore(path.name)
            self.assertEqual(ctx.exception.code, "STORE_FAILED")
            self.assertEqual((self.data / "garden.json").read_bytes(), before)
        self.assertEqual(len(self.svc.records()["items"]), 1)

    def test_restore_into_empty_library_skips_safety_backup(self):
        self.seed_library([{"id": 1, "name": "备份里的笔记", "type": "note"}], {"1": "备份正文"})
        self.svc._now = lambda: STAMP
        made = self.svc.create("core")
        (self.data / "garden.json").unlink()
        (self.data / "node_contents.json").unlink()

        result = self.svc.restore(made["name"])
        self.assertEqual(result["safety_backup"], "")
        self.assertEqual([n.id for n in self.store.nodes], [1])
        self.assertEqual(ContentRepo(self.store).get(1), "备份正文")
        self.assertFalse(ContentRepo(self.store).is_encrypted(1))
        self.assertEqual(len(self.svc.records()["items"]), 1)

    def test_restore_keeps_real_content_record_shape(self):
        """真实库里正文是 {"c": 文本, "e": 加密标记}，恢复要原样装回去。"""
        record = {"c": "正文带加密标记", "e": 0}
        self.seed_library([{"id": 1, "name": "备份里的笔记", "type": "note"}], {"1": record})
        made = self.svc.create("core")
        self.seed_library([{"id": 2, "name": "当前库", "type": "note"}],
                          {"2": {"c": "当前", "e": 0}})
        self.store.load()

        self.svc.restore(made["name"])
        self.assertEqual(ContentRepo(self.store).get(1), "正文带加密标记")
        self.assertFalse(ContentRepo(self.store).is_encrypted(1))

    def test_api_restore_envelope(self):
        self.seed_core()
        made = self.svc.create("core")
        api = BackupApi(self.svc)
        restored = api.restore({"name": made["name"]})
        self.assertTrue(restored["ok"])
        self.assertEqual(restored["data"]["name"], made["name"])

        missing = api.restore({})
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"]["code"], "INVALID_ARG")


if __name__ == "__main__":
    unittest.main()
