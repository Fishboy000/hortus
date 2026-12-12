"""替换原件遇上 Windows 只读属性：换得动、属性还回去、失败不留垃圾。

2026-11-20 真实报错（`千手观音.mp4`）：原件带只读属性，`os.replace` 抛
`WinError 5 拒绝访问`；同目录的硬链接回滚点继承同一属性，紧接着
`point.unlink()` 又抛一次，异常冲出 `_swap`。用户看到的是
「后台替换失败：[WinError 5] … .bak」和一串堆栈，而不是「文件是只读的」，
目录里还多出 5 个 188MB 的 .bak（同一 inode 的硬链接，不出数据但会一直堆着）。

为什么单独一个文件：这是平台属性的边界，跟「压得值不值、码率门槛」不是一回事，
而且 `test_media_compress.py` 已贴着 600 行红线。
"""

from __future__ import annotations

import os
import random
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from app.services.media_compress_service import MediaCompressService

NT = unittest.skipUnless(os.name == "nt", "只读属性是 Windows 的文件属性")
ATT = "att_big.jpg"


class _Att:
    """最小附件仓：只要 entries / index_by_id / file_for 三个口。"""

    def __init__(self, root: Path):
        self.root = root
        self.data: dict[str, dict] = {}

    def entries(self):
        return list(self.data.values())

    def index_by_id(self):
        return self.data

    def file_for(self, ref: str):
        entry = self.data.get(ref)
        if not entry:
            return None, "missing"
        path = self.root / entry["relative_path"]
        return (path, "ok") if path.is_file() else (None, "missing")


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.att_dir = root / "att"
        self.att_dir.mkdir()
        self.att = _Att(self.att_dir)
        self.svc = MediaCompressService(self.att, root / "compressed")
        self.svc.with_deps(mock.Mock(), self._rename, threading.RLock())
        self.src = self._noise()

    def tearDown(self):
        for path in self.att_dir.iterdir():       # 只读残留会让清理失败
            os.chmod(path, path.stat().st_mode | stat.S_IWRITE)
        self._tmp.cleanup()

    def _rename(self, att_id: str, name: str) -> dict:
        entry = self.att.data[att_id]
        entry["original_name"] = name
        entry["relative_path"] = name
        return {"changed": True, "name": name, "old_rel": name}

    def _noise(self) -> Path:
        size = (1000, 800)
        raw = bytes(random.randrange(256) for _ in range(size[0] * size[1] * 3))
        path = self.att_dir / "big.jpg"
        Image.frombytes("RGB", size, raw).save(path, format="JPEG", quality=98)
        self.att.data[ATT] = {"id": ATT, "original_name": "big.jpg",
                              "relative_path": "big.jpg"}
        return path

    def _only_big(self) -> list[str]:
        return sorted(p.name for p in self.att_dir.iterdir())


class TestReadonlyReplace(Case):
    @NT
    def test_smaller_copy_replaces_and_keeps_the_readonly_flag(self):
        """只读是拷贝 / 网盘留下的痕迹，不是「别动」：换得动，但属性原样还回去。"""
        before = self.src.stat().st_size
        os.chmod(self.src, self.src.stat().st_mode & ~stat.S_IWRITE)
        result = self.svc.compress(ATT, replace=True)
        self.assertTrue(result["ok"], result)
        self.assertLess(self.src.stat().st_size, before)
        self.assertFalse(self.src.stat().st_mode & stat.S_IWRITE)
        self.assertEqual(self._only_big(), ["big.jpg"], "不许留下 .bak / .tmp")

    @NT
    def test_failed_replace_keeps_the_original_flag(self):
        """失败时连属性也不能动：删回滚点会摘掉同一 inode 的只读，必须设回去。"""
        os.chmod(self.src, self.src.stat().st_mode & ~stat.S_IWRITE)
        with mock.patch("app.data.media_swap.commit",
                        return_value="文件是只读的，或当前账户没有写权限"):
            result = self.svc.compress(ATT, replace=True)
        self.assertFalse(result["ok"])
        self.assertFalse(self.src.stat().st_mode & stat.S_IWRITE,
                         "替换失败不该把原件的只读属性弄丢")

    def test_failure_reports_a_reason_and_leaves_no_debris(self):
        """换不动时三件事都要有：一句人话、原件原样、目录干净。"""
        before = self.src.read_bytes()
        with mock.patch("app.data.media_swap.commit",
                        return_value="文件是只读的，或当前账户没有写权限"):
            result = self.svc.compress(ATT, replace=True)
        self.assertFalse(result["ok"])
        self.assertIn("替换原文件失败：文件是只读的", result["error"])
        self.assertEqual(self.src.read_bytes(), before)
        self.assertEqual(self._only_big(), ["big.jpg"])

if __name__ == "__main__":
    unittest.main()
