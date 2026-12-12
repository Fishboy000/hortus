"""起始页数据（图标盘 / 收藏 / 壁纸参数）的备份覆盖。

重点：startpage.json 是可选核心文件——新备份必须带上、旧包没有时必须能恢复且
不把现用的图标清空；形状坏掉的起始页宁可这次不备份，也不能做出「备份成功、
恢复永远失败」的包。
所有用例都在临时目录里造文件，绝不碰真实 data/。
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from app.data.backup_archive import read_core_backup
from app.errors import AppError
from app.services.backup_service import BackupService

STAMP = "20261030_120000"


def page(apps: list[dict], wallpaper: dict | None = None) -> dict:
    return {
        "version": 1,
        "wallpaper": wallpaper or {"file": "", "kind": "none", "dim": 0.35, "blur": 0},
        "apps": apps,
        "bookmarks": [{"id": "b1", "name": "掘金", "url": "https://juejin.cn", "group": ""}],
    }


class TestStartPageBackup(unittest.TestCase):
    def test_non_finite_node_id_is_rejected_as_store_failed(self):
        """Node.from_dict 的 int(inf) 抛 OverflowError，备份校验不能漏成 500。"""
        from app.data.backup_archive import _check_garden
        with self.assertRaises(AppError):
            _check_garden({"nodes": [{"id": float("inf"), "name": "x"}]})

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "data"
        self.backups = root / "backups"
        self.attachments = root / "attachments"
        self.data.mkdir()
        self.attachments.mkdir()
        self.svc = BackupService(self.data, self.backups, self.attachments)
        self.seed_core()

    def tearDown(self):
        self.tmp.cleanup()

    # ------------------------------------------------------------ 工具
    def seed_core(self) -> None:
        (self.data / "garden.json").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / "node_contents.json").write_text('{"1": {"c": "x"}}', encoding="utf-8")

    def write_page(self, doc: dict | str, name: str = "startpage.json") -> None:
        text = doc if isinstance(doc, str) else json.dumps(doc, ensure_ascii=False)
        (self.data / name).write_text(text, encoding="utf-8")

    def read_page(self, name: str = "startpage.json") -> dict:
        return json.loads((self.data / name).read_text(encoding="utf-8"))

    def entries(self, name: str) -> tuple[set[str], dict]:
        with zipfile.ZipFile(self.backups / name) as zf:
            return set(zf.namelist()), json.loads(zf.read("manifest.json"))

    def hand_made_package(self, startpage: object) -> Path:
        """造一份 manifest 本身合法的包，只把起始页的形状弄坏。"""
        self.backups.mkdir(parents=True, exist_ok=True)
        path = self.backups / f"core_{STAMP}.zip"
        rows = [("garden.json", '{"nodes": []}'), ("node_contents.json", '{"1": {"c": "x"}}'),
                ("startpage.json", json.dumps(startpage, ensure_ascii=False))]
        entries = []
        with zipfile.ZipFile(path, "w") as zf:
            for name, text in rows:
                raw = text.encode("utf-8")
                zf.writestr(name, raw)
                entries.append({"name": name, "bytes": len(raw),
                                "sha256": hashlib.sha256(raw).hexdigest()})
            zf.writestr("manifest.json", json.dumps(
                {"version": 1, "kind": "core", "files": entries}))
        return path

    # ------------------------------------------------------------ 核心备份
    def test_core_backup_carries_startpage(self):
        saved = page([{"id": "a1", "name": "GitHub", "url": "https://github.com/dashboard",
                       "icon": ""}],
                     {"file": "sky.mp4", "kind": "video", "dim": 0.5, "blur": 12})
        self.write_page(saved)

        made = self.svc.create("core")
        names, manifest = self.entries(made["name"])

        self.assertIn("startpage.json", names)
        got = {entry["name"]: entry for entry in manifest["files"]}
        raw = (self.data / "startpage.json").read_bytes()
        self.assertEqual(got["startpage.json"]["bytes"], len(raw))
        self.assertEqual(got["startpage.json"]["sha256"], hashlib.sha256(raw).hexdigest())
        # 壁纸只带参数，原件不进包
        self.assertNotIn("wallpapers/sky.mp4", names)

    def test_core_restore_installs_startpage(self):
        saved = page([{"id": "a1", "name": "旧图标", "url": "https://a.example", "icon": ""}])
        self.write_page(saved)
        made = self.svc.create("core")

        self.write_page(page([{"id": "a2", "name": "新图标", "url": "https://b.example",
                              "icon": ""}]))
        result = self.svc.restore(made["name"])

        self.assertIn("startpage.json", result["files"])
        self.assertEqual(self.read_page(), saved)
        self.assertTrue(list(self.data.glob("startpage.json.bak-*")))   # 覆盖前留了旧副本

    def test_old_package_without_startpage_leaves_it_alone(self):
        self.svc.create("core")                     # 包里没有起始页，等同旧格式
        current = page([{"id": "a3", "name": "现在这版", "url": "https://c.example", "icon": ""}])
        self.write_page(current)

        result = self.svc.restore(self.svc.records()["items"][0]["name"])

        self.assertNotIn("startpage.json", result["files"])
        self.assertEqual(self.read_page(), current)

    # ------------------------------------------------------------ 坏形状
    def test_broken_shape_is_left_out_of_package(self):
        """`apps` 写成对象：这次不备份它，但包本身必须仍然可恢复。"""
        self.write_page({"version": 1, "wallpaper": {}, "apps": {}, "bookmarks": []})

        made = self.svc.create("core")
        names, _ = self.entries(made["name"])

        self.assertNotIn("startpage.json", names)
        docs = read_core_backup(self.backups / made["name"])    # 包能被读，不是半残
        self.assertNotIn("startpage.json", docs)

    def test_restore_rejects_package_with_broken_startpage_shape(self):
        self.write_page(page([{"id": "a4", "name": "当前", "url": "https://d.example", "icon": ""}]))
        current = self.read_page()
        target = self.hand_made_package({"version": 1, "wallpaper": "sky.mp4",
                                         "apps": [], "bookmarks": []})

        with self.assertRaises(AppError):
            self.svc.restore(target.name)

        self.assertEqual(self.read_page(), current)             # 一字节都没动

    # ------------------------------------------------------------ 全量 / 增量
    def test_full_backup_carries_startpage(self):
        self.write_page(page([{"id": "a5", "name": "全量", "url": "https://e.example",
                               "icon": ""}]))
        result = self.svc._folder.run("full")
        names, manifest = self.entries(result["name"])

        self.assertIn("startpage.json", names)
        self.assertIn("startpage.json", {entry["name"] for entry in manifest["core"]})

    # ------------------------------------------------------------ 自动快照
    def test_snapshot_restore_rolls_startpage_back(self):
        saved = page([{"id": "a6", "name": "快照里的", "url": "https://f.example", "icon": ""}])
        self.write_page(saved, f"startpage.json.bak-{STAMP}")
        (self.data / f"garden.json.bak-{STAMP}").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / f"node_contents.json.bak-{STAMP}").write_text('{"1": {"c": "x"}}',
                                                                  encoding="utf-8")
        self.write_page(page([{"id": "a7", "name": "后来改的", "url": "https://g.example",
                               "icon": ""}]))

        result = self.svc.restore_snapshot(STAMP)

        self.assertIn("startpage.json", result["files"])
        self.assertEqual(self.read_page(), saved)

    def test_startpage_only_stamp_is_not_listed(self):
        """只改了图标（只有 startpage 的 .bak）凑不出整库恢复，不该占一个时点。"""
        (self.data / f"garden.json.bak-{STAMP}").write_text('{"nodes": []}', encoding="utf-8")
        (self.data / f"node_contents.json.bak-{STAMP}").write_text('{"1": {"c": "x"}}',
                                                                  encoding="utf-8")
        self.write_page(page([]), "startpage.json.bak-20261030_130000")

        data = self.svc.snapshots()

        self.assertEqual(data["count"], 1)
        self.assertEqual([item["stamp"] for item in data["items"]], [STAMP])
        self.assertIn("startpage.json", data["restore_names"])


if __name__ == "__main__":
    unittest.main()
