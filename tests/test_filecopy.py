"""copy_any 的 Android 共享存储回退口径。

2026-12-20 BlueStacks 实测：数据根挪到 /storage/emulated/0/Documents/Hortus 后，
shutil.copy2 内部的 copystat 抛 PermissionError [Errno 1]（FUSE 不让 App chmod / utime），
导致新建白板（copy_file → copy2）直接 INTERNAL 报错、JSON .bak 快照每次写盘都失败。
copy_any 的契约：copy2 不行就退回 copyfile 只拷字节，内容必须完整落下。
"""
from __future__ import annotations

import errno
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data import json_store
from app.data.attachment_files import copy_file
from app.data.filecopy import copy_any


def _eperm() -> PermissionError:
    return PermissionError(errno.EPERM, "Operation not permitted")


class TestCopyAny(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.src = self.root / "src.txt"
        self.src.write_text("hello hortus", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_normal_copy_keeps_content(self) -> None:
        dst = self.root / "dst.txt"
        copy_any(self.src, dst)
        self.assertEqual(dst.read_text(encoding="utf-8"), "hello hortus")

    def test_copystat_denied_falls_back_to_bytes(self) -> None:
        """copy2 抛 EPERM（共享存储拒改元数据）时仍要落下一份完整内容。"""
        dst = self.root / "dst.txt"
        with mock.patch.object(shutil, "copy2", side_effect=_eperm()):
            copy_any(self.src, dst)
        self.assertEqual(dst.read_text(encoding="utf-8"), "hello hortus")

    def test_real_error_still_raises(self) -> None:
        """回退也失败时不能吞异常：源不存在就该抛。"""
        dst = self.root / "dst.txt"
        with self.assertRaises(FileNotFoundError):
            copy_any(self.root / "missing.txt", dst)

    def test_attachment_copy_file_works_without_metadata(self) -> None:
        dst = self.root / "sub" / "note.md"
        with mock.patch.object(shutil, "copy2", side_effect=_eperm()):
            self.assertEqual(copy_file(self.src, dst), "copied")
        self.assertEqual(dst.read_text(encoding="utf-8"), "hello hortus")


class TestSnapshotFallback(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_snapshot_written_when_link_and_copy2_denied(self) -> None:
        """硬链接不行 + copy2 元数据被拒（共享存储）时，.bak 快照仍要写出来。"""
        p = self.root / "garden.json"
        p.write_text('{"nodes": [1, 2]}', encoding="utf-8")
        with mock.patch.object(os, "link", side_effect=_eperm()), \
                mock.patch.object(shutil, "copy2", side_effect=_eperm()):
            json_store._snapshot(p, keep=3)
        baks = [x for x in self.root.iterdir() if ".bak-" in x.name]
        self.assertTrue(baks, "应当留下一份 .bak 快照")
        self.assertEqual(baks[0].read_text(encoding="utf-8"), '{"nodes": [1, 2]}')


if __name__ == "__main__":
    unittest.main()