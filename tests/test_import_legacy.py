"""旧库导入：v1 整份正文与 storage v2 分片都不能丢。

回归点：只拷 `garden.json` 会在 v2 旧库上留下「节点都在、正文全空」；
正文分片目录必须跟着 `contents/index.json` 一起复制。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.migrations.import_legacy import import_from, import_if_missing


class ImportLegacyTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.legacy = self.root / "legacy"
        self.target = self.root / "target"
        self.legacy.mkdir()

    def _write_json(self, path: Path, payload) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def _make_v2(self) -> None:
        self._write_json(self.legacy / "garden.json", {"nodes": []})
        self._write_json(self.legacy / "contents" / "index.json",
                         {"version": 1, "items": {"73": {"n": 3}}})
        shard = self.legacy / "contents" / "000" / "73.md"
        shard.parent.mkdir(parents=True)
        shard.write_text("正文不能丢", encoding="utf-8")

    def test_import_if_missing_copies_v2_content_shards(self) -> None:
        self._make_v2()

        changed = import_if_missing(self.legacy, self.target)

        self.assertTrue(changed)
        self.assertTrue((self.target / "garden.json").is_file())
        self.assertTrue((self.target / "contents" / "index.json").is_file())
        self.assertEqual((self.target / "contents" / "000" / "73.md").read_text(
            encoding="utf-8"), "正文不能丢")
        self.assertFalse((self.target / "node_contents.json").exists())

    def test_import_if_missing_keeps_v1_node_contents(self) -> None:
        self._write_json(self.legacy / "garden.json", {"nodes": []})
        self._write_json(self.legacy / "node_contents.json", {"73": {"c": "v1"}})

        import_if_missing(self.legacy, self.target)

        self.assertTrue((self.target / "node_contents.json").is_file())
        self.assertFalse((self.target / "contents").exists())

    def test_import_from_copies_v2_content_shards(self) -> None:
        self._make_v2()

        count = import_from(self.legacy, self.target)

        self.assertGreaterEqual(count, 2)
        self.assertTrue((self.target / "contents" / "index.json").is_file())
        self.assertTrue((self.target / "contents" / "000" / "73.md").is_file())
        self.assertFalse((self.target / "node_contents.json").exists())


if __name__ == "__main__":
    unittest.main()
