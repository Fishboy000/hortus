"""全量 / 增量还原的边界回归：恶意索引路径与损坏包。

主流程在 test_backup_folder_restore.py；这里只钉边界：非规范 / 大小写重复 /
文件与目录同名都要在写盘前拒绝，坏包要给出中文可读原因且不留半成品。
"""

from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app.config import CONFIG
from app.errors import AppError
from app.services.backup_service import BackupService


class TestFolderRestoreEdges(unittest.TestCase):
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
        (self.data / "node_contents.json").write_text("{}", encoding="utf-8")
        (self.attachments / "a.txt").write_text("AAA", encoding="utf-8")
        with mock.patch.dict(CONFIG, {"restore_dir": str(self.restore)}):
            self.svc = BackupService(self.data, self.backups, self.attachments)

    def tearDown(self):
        self.tmp.cleanup()

    def full(self) -> str:
        self.svc._folder.run("full")
        real = next(p for p in self.backups.glob("full_*.zip"))
        edge = self.backups / "full_edge.zip"
        edge.write_bytes(real.read_bytes())
        return edge.name

    def forge(self, source: str, stem: str, index: dict) -> str:
        target = self.backups / f"{stem}.zip"
        with zipfile.ZipFile(self.backups / source) as zf, zipfile.ZipFile(target, "w") as out:
            for info in zf.infolist():
                raw = zf.read(info)
                if info.filename == "manifest.json":
                    manifest = json.loads(raw)
                    manifest["attachments"] = index
                    raw = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
                out.writestr(info, raw)
        return target.name

    def dest(self, name: str) -> Path:
        return self.restore / Path(name).stem

    def reject(self, source: str, index: dict, stem: str, why: str) -> None:
        forged = self.forge(source, stem, index)
        with self.assertRaises(AppError) as ctx:
            self.svc._restore.run(forged)
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn(why, ctx.exception.message)
        self.assertFalse(self.dest(forged).exists())
        self.assertEqual(list(self.restore.glob(".*.tmp")), [])

    def test_noncanonical_paths_rejected(self):
        source = self.full()
        for i, rel in enumerate(["./a.txt", "a//b.txt", "dir/", ".", "a/./b.txt"]):
            self.reject(source, {rel: {"bytes": 1}}, f"full_norm_{i}", "不安全")

    def test_casefold_and_file_dir_conflicts_rejected(self):
        source = self.full()
        cases = [{"A.txt": {"bytes": 1}, "a.txt": {"bytes": 1}},
                 {"x": {"bytes": 1}, "x/y": {"bytes": 1}}]
        for i, index in enumerate(cases):
            self.reject(source, index, f"full_conflict_{i}", "索引路径")

    def test_corrupt_attachment_reports_readable_error(self):
        self.full()
        (self.attachments / "a.txt").write_text("AAAA", encoding="utf-8")
        incr = self.svc._folder.run("incr")
        path = self.backups / incr["name"]
        raw = bytearray(path.read_bytes())
        pos = raw.find(b"AAAA")
        self.assertNotEqual(pos, -1)
        raw[pos] = ord("X")
        path.write_bytes(raw)

        with self.assertRaises(AppError) as ctx:
            self.svc._restore.run(incr["name"])
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("损坏", ctx.exception.message)
        self.assertFalse(self.dest(incr["name"]).exists())
        self.assertEqual(list(self.restore.glob(".*.tmp")), [])
        job = self.svc.stats()["job"]
        self.assertEqual(job["state"], "error")
        self.assertIn("损坏", job["error"])

    def test_restore_dir_blocked_by_file_is_reported(self):
        self.full()
        self.restore.write_text("keep", encoding="utf-8")
        name = next(p.name for p in self.backups.glob("full_2*.zip"))
        with self.assertRaises(AppError) as ctx:
            self.svc._restore.run(name)
        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertEqual(self.restore.read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
