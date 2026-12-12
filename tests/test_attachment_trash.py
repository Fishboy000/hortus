"""附件回收站：删除 → 系统回收站 → 软件里列出 → 恢复回来。

**分两层验**（2026-12-11 拆）：

- 业务链路走 `FakeBin`（内存版回收站），毫秒级，验「谁该出现 / 能不能恢复 /
  清空只抹本库 / 缓存什么时候失效」。这一层占绝大多数用例。
- 系统集成单独一条 `RealBinSmoke`，默认跳过：它真的要读 Windows 的 `$Recycle.Bin`，
  在回收站条目多的机器上一次枚举十秒起（本机 17 万条、8.6 万个 `$I`），
  还会被 `WinError 5` 打断——那是环境问题，不该让业务用例跟着红。

跑真机那条：`GARDEN_SLOW_TESTS=1 python -m unittest tests.test_attachment_trash`。
非 Windows 直接跳过：那里没有可读的回收站，功能本身就是关闭的。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from app.data import recycle_bin
from app.data.attachment_files import to_recycle_bin, unique_path
from app.data.recycle_bin import _prefix, _under
from app.data.repository import GardenStore
from app.errors import AppError
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_service import AttachmentService
from app.services.attachment_trash import AttachmentTrash

PAYLOAD = bytes(range(256)) * 200
NAME = "源文件 带空格.txt"


class FakeBin:
    """内存版系统回收站：文件真的搬进临时「桶」，但不碰 Windows 的 `$Recycle.Bin`。

    接口与 `app.data.recycle_bin` 对齐（available / list_under / find / restore / purge），
    额外多一个 `drop()` 给 `AttachmentOps.to_bin` 用。`fail_next` 用来演「回收站拒收」。
    """

    def __init__(self, root: Path):
        self.dir = Path(root) / "_fake_bin"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.items: dict[str, dict] = {}
        self.seq = 0
        self.fail_next = False
        self.residue_next = False       # 演「能读不能删」：还原只复制、条目留着
        self.fail_purge = False         # 演「锁着回收站」：删不掉、但条目仍在（不是没了）

    def available(self) -> bool:
        return True

    def drop(self, path: Path) -> str:
        if self.fail_next:
            self.fail_next = False
            raise OSError("OLE error 0x80270021")
        self.seq += 1
        key = f"$I{self.seq:06d}"
        data = self.dir / key
        shutil.move(str(path), str(data))
        self.items[key] = {
            "key": key, "name": Path(path).name, "orig": str(path),
            "size": data.stat().st_size, "deleted_at": datetime.now(),
            "meta_path": self.dir / ("$i" + key[2:]), "data_path": data,
        }
        return key

    def list_under(self, roots, cache_path=None) -> list[dict]:
        # cache_path 是真实后端省「重读 $I」用的；内存版没有读盘成本，忽略即可
        prefixes = [p for p in (_prefix(r) for r in roots) if p]
        out = [v for v in self.items.values()
               if any(_under(v["orig"], [p]) for p in prefixes)]
        return sorted(out, key=lambda x: x["deleted_at"], reverse=True)

    def find(self, key: str, roots) -> dict | None:
        item = self.items.get(key)
        if item is None or not item["data_path"].exists():
            return None
        return item

    def restore(self, item: dict, dup: str = "({n})") -> dict:
        if not item["data_path"].exists() and not item["meta_path"].exists():
            return {"ok": False, "gone": True, "reason": "条目不在了"}
        orig = Path(item["orig"])
        orig.parent.mkdir(parents=True, exist_ok=True)
        dst = unique_path(orig.parent, orig.name, dup)
        if self.residue_next:                   # 安全软件锁着回收站：只能复制
            self.residue_next = False
            shutil.copy2(str(item["data_path"]), str(dst))
            return {"ok": True, "gone": True, "path": dst,
                    "renamed": str(dst) != str(orig), "residue": True}
        shutil.move(str(item["data_path"]), str(dst))
        item["meta_path"].unlink(missing_ok=True)
        self.items.pop(item["key"], None)
        return {"ok": True, "gone": True, "path": dst, "renamed": str(dst) != str(orig)}

    def purge(self, item: dict) -> dict:
        if self.fail_purge:
            return {"ok": False, "gone": False, "reason": "WinError 5（模拟安全软件锁回收站）"}
        # `$I` / `$i` 在 Windows 上可能是同一个文件（大小写不敏感），删两次不会报错
        try:
            for p in (item["data_path"], item["meta_path"]):
                p.unlink(missing_ok=True)
        except OSError as exc:
            return {"ok": False, "gone": False, "reason": str(exc)}
        self.items.pop(item["key"], None)
        return {"ok": True, "gone": True}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(sys.platform == "win32", "系统回收站读取只在 Windows 上可用")
class TestAttachmentTrash(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dg_att_trash_"))
        self.root = self.tmp / "attachments"
        self.root.mkdir(parents=True)
        self.store = GardenStore(self.tmp / "garden.json", self.tmp / "contents.json")
        self.store.load()
        self.store.raw["nodes"] = [{"id": 1, "name": "测试节点", "type": "note",
                                    "parent_id": None}]
        self.store.invalidate()
        self.service = AttachmentService(self.store, self.root, self.tmp / "index.json", set())
        self.maint = AttachmentMaintenance(self.service)
        self.bin = FakeBin(self.tmp)
        self.ops = AttachmentOps(self.store, self.service, self.maint,
                                 {"to_bin": self.bin.drop})
        self.trash = AttachmentTrash(self.service, self.maint, {}, bin=self.bin)

    def tearDown(self):
        self.bin.fail_purge = False              # 用例里演「锁着」可能没复位
        # 用例中途失败也可能留下条目，先清干净再删目录
        for item in self.trash.list_entries()["items"]:
            self.trash.purge(item["key"])
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------------- 帮手 ----------------
    def _import(self, name: str = NAME, payload: bytes = PAYLOAD) -> dict:
        src = self.tmp / name
        src.write_bytes(payload)
        return self.ops.import_file(1, str(src))

    def _delete(self, att_id: str) -> None:
        self.ops.delete(att_id)

    def _file(self, name: str = NAME) -> Path:
        return self.root / "测试节点" / name

    # ---------------- 列表 ----------------
    def test_empty_when_nothing_deleted(self):
        data = self.trash.list_entries()
        self.assertTrue(data["supported"])
        self.assertEqual(data["total"], 0)

    def test_deleted_attachment_shows_up(self):
        res = self._import()
        self._delete(res["id"])
        data = self.trash.list_entries()
        self.assertEqual(data["total"], 1)
        item = data["items"][0]
        self.assertEqual(item["name"], NAME)
        self.assertEqual(item["size"], len(PAYLOAD))
        self.assertEqual(item["node_id"], 1)
        self.assertEqual(item["node_name"], "测试节点")
        self.assertEqual(item["path"], f"测试节点/{NAME}")
        self.assertTrue(item["restorable"])

    def test_list_entries_hits_short_cache(self):
        """切 tab / 反复打开不该每次都重扫回收站。"""
        res = self._import()
        self._delete(res["id"])
        calls = []
        real = self.bin.list_under

        def counted(roots, cache_path=None):
            calls.append(1)
            return real(roots, cache_path)

        with mock.patch.object(self.bin, "list_under", side_effect=counted):
            self.assertEqual(self.trash.list_entries()["total"], 1)
            self.assertEqual(self.trash.list_entries()["total"], 1)
        self.assertEqual(len(calls), 1)

    def test_entry_vanishes_from_list_after_restore(self):
        """系统回收站里没了，软件里就得跟着没。"""
        res = self._import()
        self._delete(res["id"])
        key = self.trash.list_entries()["items"][0]["key"]
        self.trash.restore(key)
        self.assertEqual(self.trash.list_entries()["total"], 0)

    def test_还原后条目清不掉时不再列出(self):
        """安全软件锁着回收站：数据复制回来了，`$R`/`$I` 删不掉，列表也得算它没了。"""
        res = self._import()
        self._delete(res["id"])
        key = self.trash.list_entries()["items"][0]["key"]
        self.bin.residue_next = True
        got = self.trash.restore(key)
        self.assertTrue(got["residue"])
        self.assertTrue(self._file().exists())
        self.assertIn(key, self.bin.items)          # 底层条目还在（模拟锁着）
        self.assertEqual(self.trash.list_entries()["total"], 0)

    def test_已还原清单随回收站清空自动修剪(self):
        res = self._import()
        self._delete(res["id"])
        key = self.trash.list_entries()["items"][0]["key"]
        self.bin.residue_next = True
        self.trash.restore(key)
        self.assertIn(key, self.trash._restored())
        self.bin.items.pop(key, None)               # 用户去资源管理器清空了
        self.trash.list_entries()
        self.assertEqual(self.trash._restored(), set())

    # ---------------- 恢复 ----------------
    def test_restore_returns_same_bytes(self):
        res = self._import()
        want = _sha(self._file())
        self._delete(res["id"])
        self.assertFalse(self._file().exists())
        key = self.trash.list_entries()["items"][0]["key"]
        got = self.trash.restore(key)
        self.assertTrue(got["recorded"])
        self.assertFalse(got["renamed"])
        self.assertTrue(self._file().exists())
        self.assertEqual(_sha(self._file()), want)

    def test_restore_rebuilds_record_and_node_link(self):
        res = self._import()
        self._delete(res["id"])
        key = self.trash.list_entries()["items"][0]["key"]
        self.trash.restore(key)
        records = [a for a in self.store.raw["attachments"]
                   if a.get("relative_path") == f"测试节点/{NAME}"]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["node_id"], 1)
        self.assertIn(records[0]["id"], self.store.nodes[0].attachment_ids)
        # 记录能重新索引到，前端列表才拿得到它
        self.assertIn(records[0]["id"], {e.get("id") for e in self.service.entries()})

    def test_restore_does_not_clobber_existing_file(self):
        """原位已经有同名文件时不能覆盖——恢复是救数据，不是毁数据。"""
        res = self._import()
        self._delete(res["id"])
        newcomer = b"i was here first"
        self._file().write_bytes(newcomer)
        key = self.trash.list_entries()["items"][0]["key"]
        got = self.trash.restore(key)
        self.assertTrue(got["renamed"])
        self.assertEqual(self._file().read_bytes(), newcomer)
        self.assertTrue((self.root / "测试节点" / "源文件 带空格 (2).txt").exists())

    def test_restore_twice_reports_gone(self):
        res = self._import()
        self._delete(res["id"])
        key = self.trash.list_entries()["items"][0]["key"]
        self.trash.restore(key)
        with self.assertRaises(Exception) as ctx:
            self.trash.restore(key)                 # 同一 key 第二次：$I 已经没了
        self.assertIn("不在系统回收站", str(ctx.exception))

    def test_restore_unknown_key(self):
        with self.assertRaises(Exception):
            self.trash.restore("$INOSUCHFILE.txt")

    def test_删不掉时不重扫回收站(self):
        """安全软件锁着：直接报错就行，别为了「确认是不是缓存过期」再翻一遍十几万条。"""
        res = self._import()
        self._delete(res["id"])
        key = self.trash.list_entries()["items"][0]["key"]
        self.trash._cache_at -= 999              # 模拟列表已经放了很久
        self.bin.fail_purge = True
        calls = []
        original = self.bin.list_under
        self.bin.list_under = lambda roots, cache_path=None: (
            calls.append(1), original(roots, cache_path))[1]
        with self.assertRaises(Exception) as ctx:
            self.trash.purge(key)
        self.assertIn("WinError 5", str(ctx.exception))
        self.assertEqual(len(calls), 0)          # 一次都没重扫

    def test_缓存放久了删除也不重扫(self):
        res = self._import()
        self._delete(res["id"])
        key = self.trash.list_entries()["items"][0]["key"]
        self.trash._cache_at -= 999              # 早已超过 CACHE_TTL
        calls = []
        original = self.bin.list_under
        self.bin.list_under = lambda roots, cache_path=None: (
            calls.append(1), original(roots, cache_path))[1]
        got = self.trash.purge(key)
        self.assertEqual(got["name"], NAME)
        self.assertEqual(len(calls), 0)

    # ---------------- 彻底删除 ----------------
    def test_purge_clears_bin_entry(self):
        res = self._import()
        self._delete(res["id"])
        key = self.trash.list_entries()["items"][0]["key"]
        # 内部对象才有 $R 路径，列表只给用户看的字段
        raw = self.bin.find(key, [self.root])
        data_path = raw["data_path"]
        self.assertTrue(data_path.exists())
        self.trash.purge(key)
        self.assertEqual(self.trash.list_entries()["total"], 0)
        self.assertIsNone(self.bin.find(key, [self.root]))
        self.assertFalse(data_path.exists())

    def test_purge_unknown_key(self):
        with self.assertRaises(Exception):
            self.trash.purge("$INOSUCHFILE.txt")

    # ---------------- 清空 ----------------
    def test_empty_purges_all_entries(self):
        res = self._import()
        self._delete(res["id"])
        res2 = self._import("第二个.bin", b"second payload")
        self._delete(res2["id"])
        keys = [i["key"] for i in self.trash.list_entries()["items"]]
        data_paths = [self.bin.find(k, [self.root])["data_path"] for k in keys]
        got = self.trash.empty()
        self.assertEqual(got["count"], 2)
        self.assertEqual(got["failed"], [])
        self.assertEqual(self.trash.list_entries()["total"], 0)
        for key, path in zip(keys, data_paths):
            self.assertIsNone(self.bin.find(key, [self.root]))
            self.assertFalse(path.exists())

    def test_empty_when_nothing_deleted(self):
        self.assertEqual(self.trash.empty(), {"count": 0, "failed": []})

    def test_empty_leaves_outside_entries(self):
        """清空只抹本库条目；回收站里范围外的东西一个都不碰。"""
        res = self._import()
        self._delete(res["id"])
        outside = {"key": "$IOUTSIDE", "name": "范围外.txt",
                   "orig": str(self.tmp / "范围外.txt")}
        real_list, real_purge = self.bin.list_under, self.bin.purge
        purged = []

        def fake_list(roots, cache_path=None):
            return real_list(roots, cache_path) + [outside]

        def fake_purge(item):
            purged.append(item["key"])
            return real_purge(item)

        with mock.patch.object(self.bin, "list_under", side_effect=fake_list), \
                mock.patch.object(self.bin, "purge", side_effect=fake_purge):
            got = self.trash.empty()
        self.assertEqual(got["count"], 1)
        self.assertNotIn("$IOUTSIDE", purged)
        self.assertEqual(self.trash.list_entries()["total"], 0)


    def test_delete_ghost_record_when_file_already_gone(self):
        """用户在系统里删了原件：记录还能在软件里清掉，不再报内部错误。"""
        res = self._import()
        self._file().unlink()
        self.ops.delete(res["id"])
        self.assertFalse(any(a.get("id") == res["id"]
                             for a in self.store.raw["attachments"]))
        self.assertNotIn(res["id"], self.store.nodes[0].attachment_ids or [])

    def test_recycle_failure_keeps_record_and_reports_friendly(self):
        res = self._import()
        self.bin.fail_next = True
        with self.assertRaises(AppError) as ctx:
            self.ops.delete(res["id"])
        self.assertIn("回收站拒绝", str(ctx.exception))
        self.assertTrue(self._file().exists())
        self.assertTrue(any(a.get("id") == res["id"]
                            for a in self.store.raw["attachments"]))


@unittest.skipUnless(sys.platform == "win32", "系统回收站读取只在 Windows 上可用")
class TestRecycleBinParse(unittest.TestCase):
    """`$I` 是别人的地盘，脏数据不该让整个列表塌掉。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dg_$I_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, name: str, data: bytes) -> Path:
        path = self.tmp / name
        path.write_bytes(data)
        return path

    def test_rejects_short_file(self):
        self.assertIsNone(recycle_bin.parse_meta(self._write("$Ishort", b"ab")))

    def test_rejects_unknown_version(self):
        import struct
        blob = struct.pack("<QQQ", 9, 10, 0) + struct.pack("<I", 3) + b"x\0y\0z\0"
        self.assertIsNone(recycle_bin.parse_meta(self._write("$Iver", blob)))

    def test_parses_v2_path(self):
        import struct
        # 不带盘符：`$I` 里存的就是这个形状，用例不必绑定具体机器
        orig = os.path.join("data", "attachments", "附件 名字.txt")
        body = orig.encode("utf-16-le")
        blob = (struct.pack("<QQQ", 2, 1234, 0) + struct.pack("<I", len(orig))
                + body + b"\0\0")
        meta = recycle_bin.parse_meta(self._write("$Iok", blob))
        self.assertEqual(meta["size"], 1234)
        self.assertEqual(meta["orig"], orig)

    def test_prefix_match_is_not_substring(self):
        """`attachments2` 不该被 `attachments` 的前缀命中。"""
        base = os.path.join("garden", "attachments")
        self.assertFalse(recycle_bin._under(os.path.join(base + "2", "a.txt"),
                                            [base + os.sep]))
        self.assertTrue(recycle_bin._under(os.path.join(base, "a.txt"),
                                           [base + os.sep]))


@unittest.skipUnless(sys.platform == "win32", "系统回收站读取只在 Windows 上可用")
@unittest.skipUnless(os.environ.get("GARDEN_SLOW_TESTS") == "1",
                     "真机回收站用例：设 GARDEN_SLOW_TESTS=1 才跑（一次枚举十秒级）")
class RealBinSmoke(unittest.TestCase):
    """Windows 那一层只在这里验：能删进回收站、能列出来、能还原。

    业务链路（谁该出现 / 清空只抹本库 / 缓存何时失效）在 `TestAttachmentTrash` 用
    FakeBin 验。这里是「真的读写 $Recycle.Bin」的唯一一条，回收站条目多的机器上
    单次枚举十秒起，所以默认跳过。
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dg_att_real_"))
        self.path = self.tmp / "真机回收站.txt"
        self.path.write_bytes(b"real bin smoke")

    def tearDown(self):
        # 万一还留着，彻底删掉，别把测试垃圾丢进用户的回收站
        for item in recycle_bin.list_under([self.tmp]):
            recycle_bin.purge(item)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_删进去_列出来_还原回来(self):
        to_recycle_bin(self.path)
        self.assertFalse(self.path.exists())

        items = recycle_bin.list_under([self.tmp])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], self.path.name)

        got = recycle_bin.restore(items[0])
        self.assertTrue(got["ok"])
        self.assertTrue(self.path.exists())
        self.assertEqual(self.path.read_bytes(), b"real bin smoke")


if __name__ == "__main__":
    unittest.main()
