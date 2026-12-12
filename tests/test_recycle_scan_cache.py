"""回收站扫描缓存：只有第一次要读 `$I`，读过的（含「不属于本库」的）都记下来。

真机上 8.9 万个 `$I` 串行读 23.6 秒，是「打开回收站要等二十秒」的全部原因。
缓存要保证两件事：**条目没变就不再读盘**，**条目变了（新增 / 消失）立刻反映**。
"""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data import recycle_bin, recycle_scan_cache

# 假库根：不写死盘符（`map_check` 把源码里的绝对路径当禁区），拼在系统临时目录下即可
BASE = Path(tempfile.gettempdir()) / "dg_scan_fixture"
ROOT = str(BASE / "attachments")
OUTSIDE = str(BASE / "别处" / "别人的.txt")


def _write_pair(bucket: Path, key: str, orig: str, payload: bytes = b"x") -> None:
    """造一对 `$I` / `$R`：格式与 Vista 之后的回收站一致（UTF-16LE 路径）。"""
    (bucket / ("$R" + key[2:])).write_bytes(payload)
    head = struct.pack("<QQQ", 2, len(payload), 0) + struct.pack("<I", len(orig))
    (bucket / key).write_bytes(head + orig.encode("utf-16-le"))


def _fake_buckets(bucket: Path):
    """替代 `_buckets`：只产出一个假桶，`$I` / `$R` 现扫现算。"""
    def gen(roots=None):
        names = {p.name for p in bucket.iterdir()}
        metas = [p for p in bucket.iterdir() if p.name.startswith("$I")]
        yield bucket, metas, {n for n in names if n.startswith("$R")}
    return gen


@unittest.skipUnless(sys.platform == "win32", "回收站读取只在 Windows 上可用")
class TestRecycleScanCache(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dg_scan_cache_"))
        self.bucket = self.tmp / "bucket"
        self.bucket.mkdir()
        self.cache = self.tmp / "recycle_scan.json"
        self.patch = mock.patch.object(recycle_bin, "_buckets", _fake_buckets(self.bucket))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _list(self):
        return recycle_bin.list_under([ROOT], cache_path=self.cache)

    def test_二次打开不再读盘(self):
        _write_pair(self.bucket, "$Iaaaaaa.txt", ROOT + r"\a\一.txt")
        _write_pair(self.bucket, "$Ibbbbbb.txt", ROOT + r"\b\二.txt")
        self.assertEqual(len(self._list()), 2)
        self.assertTrue(self.cache.exists())

        with mock.patch.object(recycle_bin, "parse_meta",
                               side_effect=AssertionError("不该再读 $I")):
            self.assertEqual(len(self._list()), 2)      # 命中缓存，一次盘都不读

    def test_范围外条目也只读一次(self):
        """回收站里绝大多数不是本库的：记住名字就够，别每次重读。"""
        _write_pair(self.bucket, "$Iinside.txt", ROOT + r"\a\库内.txt")
        _write_pair(self.bucket, "$Ioutside.txt", OUTSIDE)
        self.assertEqual(len(self._list()), 1)

        with mock.patch.object(recycle_bin, "parse_meta",
                               side_effect=AssertionError("不该再读 $I")):
            self.assertEqual(len(self._list()), 1)      # 库外的进了排除名单

    def test_新条目会补读_旧条目仍走缓存(self):
        _write_pair(self.bucket, "$Iold.txt", ROOT + r"\a\旧.txt")
        self._list()
        _write_pair(self.bucket, "$Inew.txt", ROOT + r"\a\新.txt")
        seen = []
        real = recycle_bin.parse_meta

        def counted(path):
            seen.append(Path(path).name)
            return real(path)

        with mock.patch.object(recycle_bin, "parse_meta", side_effect=counted):
            self.assertEqual(len(self._list()), 2)
        self.assertEqual(seen, ["$Inew.txt"])            # 只读了新来的那条

    def test_条目消失后缓存跟着修剪(self):
        _write_pair(self.bucket, "$Igone.txt", ROOT + r"\a\要走.txt")
        _write_pair(self.bucket, "$Istay.txt", ROOT + r"\a\留下.txt")
        self.assertEqual(len(self._list()), 2)
        (self.bucket / "$Igone.txt").unlink()
        (self.bucket / "$Rgone.txt").unlink()
        self.assertEqual(len(self._list()), 1)
        doc = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(sorted(doc["items"]), ["$Istay.txt"])

    def test_缓存坏了就当没有(self):
        _write_pair(self.bucket, "$Iaaaaaa.txt", ROOT + r"\a\一.txt")
        self.cache.write_text("{ 不是 json", encoding="utf-8")
        self.assertEqual(len(self._list()), 1)           # 坏文件不该弄崩扫描
        self.assertIn("$Iaaaaaa.txt",
                      json.loads(self.cache.read_text(encoding="utf-8"))["items"])

    def test_版本不对当没有(self):
        _write_pair(self.bucket, "$Iaaaaaa.txt", ROOT + r"\a\一.txt")
        self.cache.write_text(json.dumps({"version": 1, "items": {}}), encoding="utf-8")
        self.assertEqual(len(self._list()), 1)

    def test_不传缓存路径就每次全读(self):
        _write_pair(self.bucket, "$Iaaaaaa.txt", ROOT + r"\a\一.txt")
        self.assertEqual(len(recycle_bin.list_under([ROOT])), 1)
        self.assertFalse(self.cache.exists())            # 默认不落缓存
        with mock.patch.object(recycle_bin, "parse_meta",
                               side_effect=AssertionError("无缓存就该每次读")):
            with self.assertRaises(AssertionError):
                recycle_bin.list_under([ROOT])

    def test_空壳条目不算_也不进缓存(self):
        """`$R` 没了（用户手动删过）只剩 `$I`：不该显示，也不该占缓存。"""
        (self.bucket / "$Ihalf.txt").write_bytes(b"x" * 40)
        self.assertEqual(self._list(), [])
        doc = json.loads(self.cache.read_text(encoding="utf-8")) if self.cache.exists() else {}
        self.assertNotIn("$Ihalf.txt", doc.get("items", {}))


class TestScanCacheRoundTrip(unittest.TestCase):
    def test_记录能原样重建(self):
        import datetime
        when = datetime.datetime(2026, 12, 12, 9, 30, 0)
        item = {"key": "$Iabc.txt", "name": "书.pdf",
                "orig": ROOT + r"\a\书.pdf", "size": 12,
                "deleted_at": when, "meta_path": Path("m"), "data_path": Path("d")}
        rec = recycle_scan_cache.record(item)
        back = recycle_scan_cache.rebuild("$Iabc.txt", rec, Path("m"))
        self.assertEqual(back["orig"], item["orig"])
        self.assertEqual(back["size"], 12)
        self.assertEqual(back["deleted_at"], when)

    def test_坏记录返回空(self):
        self.assertIsNone(recycle_scan_cache.rebuild("$Ix.txt", {"orig": ""}, Path("m")))
        self.assertIsNone(recycle_scan_cache.rebuild("$Ix.txt", {}, Path("m")))


if __name__ == "__main__":
    unittest.main()
