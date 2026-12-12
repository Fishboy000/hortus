"""备份包的容错回归：包内字节与索引不符、外来 zip、同名目录、空库导回。

起因：全量 / 增量备份途中附件被改写时，manifest 里记的是『扫描那一刻』的字节数，
包里装的是『写入那一刻』的字节数。旧实现遇到这种包，整份备份会永远导不回、也还原
不了——一个附件出问题，整条链跟着作废。这里钉住两件事：

1. 写清单以**实际写入**为准（包内字节与索引永远同源）；
2. 已经坏掉的老包，一个附件找不到原件不该拖垮整份（找不到就按缺件报出来）。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app.data.backup_chain import plan_snapshot
from app.data.backup_folder import FolderBackup
from app.errors import AppError
from app.services.backup_service import BackupService


def rewrite_manifest(path: Path, mutate) -> None:
    """就地重写一份包里的 manifest，用来复现旧实现留下的不一致包。"""
    with zipfile.ZipFile(path) as zf:
        members = [(i.filename, zf.read(i.filename), i.compress_type) for i in zf.infolist()]
    texts = {name: raw for name, raw, _c in members}
    manifest = json.loads(texts["manifest.json"].decode("utf-8"))
    mutate(manifest)
    raw = json.dumps(manifest).encode("utf-8")
    tmp = path.with_name(path.name + ".rebuild")
    with zipfile.ZipFile(tmp, "w") as out:
        for name, data, comp in members:
            out.writestr(name, raw if name == "manifest.json" else data, compress_type=comp)
    os.replace(tmp, path)


class TestPackageResilience(unittest.TestCase):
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
        self.svc._restore.restore_dir = root / "restore"   # 别写进仓库的 restore/

    def tearDown(self):
        self.tmp.cleanup()

    def write_att(self, rel: str, text: str) -> Path:
        path = self.attachments / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def make(self, kind: str) -> dict:
        return self.svc._folder.run(kind)

    def item(self, name: str) -> dict:
        return {row["name"]: row for row in self.svc.records()["items"]}[name]

    @staticmethod
    def digest(root: Path) -> dict:
        return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*") if p.is_file()}

    def test_chain_roundtrip_preserves_every_byte(self):
        """全量 + 两轮增量（改 / 删 / 增，跨 1 MiB 分块边界）：还原与导回逐字节一致。"""
        for i, size in enumerate([0, 1, 1024 * 1024 - 1, 1024 * 1024 + 1]):
            folder = self.attachments / f"d{i}"
            folder.mkdir()
            body = bytes(range(256)) * (size // 256) + b"x" * (size % 256)
            (folder / "f.bin").write_bytes(body)
        self.make("full")
        (self.attachments / "d0/f.bin").write_bytes(b"tiny")
        (self.attachments / "d1/f.bin").unlink()
        (self.attachments / "new.bin").write_bytes(b"NEW")
        self.make("incr")
        (self.attachments / "d2/f.bin").unlink()
        (self.attachments / "new.bin").write_bytes(b"NEWER")
        last = self.make("incr")
        want = self.digest(self.attachments)

        done = self.svc._restore.run(last["name"])
        self.assertEqual(self.digest(Path(done["target"]) / "attachments"), want)

        shutil.rmtree(self.attachments)
        self.attachments.mkdir()
        self.svc._import.run(last["name"])
        self.assertEqual(self.digest(self.attachments), want)

    # ------------------------------------------------------------ 写入侧
    def test_manifest_records_bytes_actually_written(self):
        """包里的附件在写入途中长大：清单必须记实际写入的字节，而不是扫描时的。"""
        self.write_att("a.txt", "AAAA")
        self.write_att("b.txt", "BBBB")
        original = FolderBackup._write_package

        def grow_then_write(inner, tmp, plan):
            self.write_att("a.txt", "AAAA追加")        # _plan 扫完之后、落包之前
            return original(inner, tmp, plan)

        with mock.patch.object(FolderBackup, "_write_package", grow_then_write):
            full = self.make("full")

        with zipfile.ZipFile(self.backups / full["name"]) as zf:
            manifest = json.loads(zf.read("manifest.json"))
            member = zf.getinfo("attachments/a.txt").file_size
        self.assertEqual(member, len("AAAA追加".encode("utf-8")))
        self.assertEqual(manifest["attachments"]["a.txt"]["bytes"], member)
        plan = plan_snapshot(self.backups, full["name"])
        self.assertEqual(plan["unsourced"], [])

    # ------------------------------------------------------------ 读取侧
    def test_stale_index_falls_back_to_older_member(self):
        """新包里的字节数与索引不符时，退到链上更旧、但大小对得上的那一份。"""
        self.write_att("a.txt", "AAAA")
        full = self.make("full")
        self.write_att("a.txt", "AAAA----")            # 8 字节
        incr = self.make("incr")
        rewrite_manifest(self.backups / incr["name"],
                         lambda m: m["attachments"]["a.txt"].update(bytes=4))

        plan = plan_snapshot(self.backups, incr["name"])

        self.assertEqual(plan["unsourced"], [])
        self.assertEqual(plan["sources"]["a.txt"], full["name"])
        done = self.svc._restore.run(incr["name"])
        restored = Path(done["target"]) / "attachments" / "a.txt"
        self.assertEqual(restored.read_text(encoding="utf-8"), "AAAA")

    def test_unsourced_after_mismatch_is_reported_with_both_sizes(self):
        """链上没有任何大小对得上的原件：按缺件报出来，而不是「整包读取失败」。"""
        self.write_att("a.txt", "AAAA")
        full = self.make("full")
        rewrite_manifest(self.backups / full["name"],
                         lambda m: m["attachments"]["a.txt"].update(bytes=999))

        plan = plan_snapshot(self.backups, full["name"])

        self.assertEqual(plan["unsourced"], ["a.txt"])
        self.assertEqual(plan["mismatched"]["a.txt"], (full["name"], 4))
        row = self.item(full["name"])
        self.assertEqual(row["problem"], "")            # 包本身没问题
        self.assertEqual(row["unsourced"], 1)           # 但还原不出来
        self.assertFalse(row["restorable"])
        with self.assertRaises(AppError) as ctx:
            self.svc._restore.run(full["name"])
        self.assertIn("a.txt", ctx.exception.message)

    # ------------------------------------------------------------ 目录里混进怪东西
    def test_renamed_package_is_flagged_but_still_usable(self):
        """手工改过名的包：界面上提醒「不进增量链」，但不能禁用恢复——它可能是
        救命的唯一存档（上一轮的 unique_xxx.zip 就是这种）。"""
        self.write_att("a.txt", "A")
        full = self.make("full")
        stray = self.backups / "unique_20260101_000000.zip"
        shutil.copy(self.backups / full["name"], stray)

        row = self.item(stray.name)

        self.assertEqual(row["kind"], "full")        # 按清单里的类型展示，按钮文案才对
        self.assertEqual(row["problem"], "")
        self.assertIn("增量链", row["note"])
        self.assertTrue(row["restorable"])
        with mock.patch.object(self.svc._restore, "start",
                               return_value={"started": True}) as start:
            self.assertEqual(self.svc.restore(stray.name), {"started": True})
        start.assert_called_once_with(stray.name)

    def test_renamed_core_package_restores_by_manifest_not_name(self):
        """改名后的核心包仍能恢复：分流看包里的清单，而不是文件名前缀。"""
        (self.data / "garden.json").write_text('{"nodes": [{"id": 1}]}', encoding="utf-8")
        core = self.svc.create("core")
        renamed = self.backups / "手工改名的备份.zip"
        (self.backups / core["name"]).rename(renamed)
        (self.data / "garden.json").write_text('{"nodes": []}', encoding="utf-8")

        result = self.svc.restore(renamed.name)

        self.assertEqual(result["kind"], "core")
        self.assertEqual(json.loads((self.data / "garden.json").read_text(encoding="utf-8")),
                         {"nodes": [{"id": 1}]})

    def test_foreign_zip_is_not_treated_as_backup(self):
        """随便一个 zip 扔进备份目录：标成「不是备份包」，点了也不会写坏数据。"""
        self.backups.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(self.backups / "full_20260101_000000.zip", "w") as zf:
            zf.writestr("notes.txt", "hello")

        row = self.item("full_20260101_000000.zip")

        self.assertTrue(row["problem"])
        self.assertFalse(row["restorable"])
        with self.assertRaises(AppError):
            self.svc.restore("full_20260101_000000.zip")

    def test_directory_named_like_backup_is_ignored(self):
        """备份目录里同名文件夹不该被当成一份 0 字节备份，也不该抢走基点。"""
        decoy = self.backups / "full_20260101_000000.zip"
        self.backups.mkdir(parents=True, exist_ok=True)
        decoy.mkdir()
        self.write_att("a.txt", "A")
        full = self.make("full")

        names = [row["name"] for row in self.svc.records()["items"]]

        self.assertNotIn(decoy.name, names)
        self.assertTrue(decoy.is_dir())                 # 不删用户的目录
        self.assertEqual(self.make("incr")["base"], full["name"])

    def test_import_reports_corrupt_attachment_in_plain_words(self):
        """包内附件 CRC 坏了：说人话，别把 zipfile 的英文报错原样甩给用户。"""
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        path = self.backups / full["name"]
        raw = bytearray(path.read_bytes())
        pos = raw.find(b"AAA")
        self.assertNotEqual(pos, -1)
        raw[pos] = ord("X")
        path.write_bytes(raw)
        (self.attachments / "a.txt").unlink()          # 逼它从包里读

        with self.assertRaises(AppError) as ctx:
            self.svc._import.run(full["name"])

        self.assertEqual(ctx.exception.code, "STORE_FAILED")
        self.assertIn("损坏", ctx.exception.message)
        self.assertEqual(list(self.attachments.iterdir()), [])    # 回滚干净

    # ------------------------------------------------------------ 空库导回
    def test_import_into_empty_library_restores_core_and_attachments(self):
        """灾难恢复：data/ 被清空后，导回不该因为「没东西可做安全备份」而拒绝。"""
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        for path in list(self.data.iterdir()):
            path.unlink()
        (self.attachments / "a.txt").unlink()

        result = self.svc._import.run(full["name"])

        self.assertEqual(result["copied"], 1)
        self.assertEqual(result["safety"], "")          # 空库没有安全备份可做
        self.assertEqual(json.loads((self.data / "garden.json").read_text(encoding="utf-8")),
                         {"nodes": []})
        self.assertEqual((self.attachments / "a.txt").read_text(encoding="utf-8"), "AAA")

    def test_import_recreates_missing_data_dir(self):
        """连 data/ 目录本身都没了：导回要能把目录建回来。"""
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        shutil.rmtree(self.data)

        self.svc._import.run(full["name"])

        self.assertTrue((self.data / "contents" / "index.json").is_file())
        self.assertTrue((self.data / "garden.json").is_file())

    def test_import_keeps_going_when_only_attachments_were_lost(self):
        """只剩核心文件、附件全丢：导回补附件，安全备份照做。"""
        self.write_att("a.txt", "AAA")
        full = self.make("full")
        (self.attachments / "a.txt").unlink()

        result = self.svc._import.run(full["name"])

        self.assertEqual(result["copied"], 1)
        self.assertTrue(result["safety"].startswith("core_"))


if __name__ == "__main__":
    unittest.main()
