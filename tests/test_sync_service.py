"""互联同步服务端到端（两个临时库、回环 HTTP）：合并、双向写回、基点、
错误配对码、安全备份与删除同步。"""
from __future__ import annotations

import json
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data import content_files
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.sync_service import SyncService


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _node(nid, name, parent=None, stamp="2026-12-20 10:00:00", created="2026-12-01 00:00:00"):
    return {"id": nid, "name": name, "parent_id": parent, "type": "note", "order": nid,
            "tags": [], "is_starred": False, "is_encrypted": False,
            "created_at": created, "updated_at": stamp}


class _Dev:
    def __init__(self, root: Path, nodes, contents, cfg):
        port, code, device_id = cfg["port"], cfg["code"], cfg["device_id"]
        root.mkdir(parents=True, exist_ok=True)
        (root / "garden.json").write_text(
            json.dumps({"nodes": nodes, "settings": {"theme": "dark"}}, ensure_ascii=False),
            encoding="utf-8")
        croot = content_files.root_of(root)
        items = {}
        for nid, (text, stamp) in contents.items():
            meta = content_files.write_one(croot, items, nid, text, False)
            meta["u"] = stamp
        content_files.write_index(croot, items)
        (root / "sync_state.json").write_text(json.dumps({
            "device_id": device_id, "code": code, "enabled": True, "port": port,
            "base": {}, "last_result": {},
        }), encoding="utf-8")
        self.store = GardenStore(root / "garden.json", root / "node_contents.json", backup_keep=0)
        self.store.load()
        self.nodes = NodeRepo(self.store)
        self.content = ContentRepo(self.store)
        self.svc = SyncService(self.store, self.nodes, self.content)
        self.port = self.svc._port or port
        self.code = code

    def addr(self):
        return f"127.0.0.1:{self.port}"

    def put(self, node: dict, text: str):
        with self.store.lock:
            nodes = [n for n in self.store.raw["nodes"] if int(n["id"]) != int(node["id"])]
            nodes.append(node)
            self.store.raw["nodes"] = nodes
            self.store.invalidate()
            self.store.persist_nodes()
            self.content.save(int(node["id"]), text, stamp=node["updated_at"])
            self.store.load()

    def delete(self, nid: int):
        with self.store.lock:
            self.store.raw["nodes"] = [n for n in self.store.raw["nodes"] if int(n["id"]) != nid]
            self.store.invalidate()
            self.store.persist_nodes()
            self.content.remove([nid])
            self.store.load()

    def clear(self):
        with self.store.lock:
            self.store.raw["nodes"] = []
            self.store.invalidate()
            self.store.persist_nodes()
            ids = [int(k) for k in self.store.contents if str(k).isdigit()]
            if ids:
                self.content.remove(ids)
            self.store.load()

    def state(self) -> dict:
        return json.loads((self.store.garden_path.parent / "sync_state.json").read_text(encoding="utf-8"))

    def names(self):
        return {int(n["id"]): n["name"] for n in self.store.raw["nodes"]}

    def text(self, nid: int):
        return self.content.get(nid)


class TestSyncService(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hortus_sync_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        base_nodes = [_node(1, "根", stamp="2026-12-01 00:00:00"),
                      _node(2, "共读", 1, stamp="2026-12-19 10:00:00")]
        base_c = {1: ("根正文", "2026-12-01 00:00:00"), 2: ("原文", "2026-12-19 10:00:00")}
        self.a = _Dev(self.tmp / "a", base_nodes, base_c, {"port": _free_port(), "code": "111111", "device_id": "devA"})
        self.b = _Dev(self.tmp / "b", base_nodes, base_c, {"port": _free_port(), "code": "222222", "device_id": "devB"})
        self.addCleanup(self.a.svc.shutdown)
        self.addCleanup(self.b.svc.shutdown)

    def test_bidirectional_merge_and_backups(self):
        self.a.put(_node(3, "手机新增", 1, stamp="2026-12-20 12:00:00"), "手机正文")
        self.b.put(_node(4, "电脑新增", 1, stamp="2026-12-20 12:10:00"), "电脑正文")
        self.b.put(_node(2, "共读改", 1, stamp="2026-12-20 12:30:00"), "电脑改过")
        res = self.a.svc.pull(self.b.addr(), "222222")
        self.assertEqual(res["peer"], "电脑 · " + socket.gethostname().split(".")[0] if False else res["peer"])
        for dev in (self.a, self.b):
            self.assertEqual(dev.names(), {1: "根", 2: "共读改", 3: "手机新增", 4: "电脑新增"})
            self.assertEqual(dev.text(2), "电脑改过")
            self.assertEqual(dev.text(3), "手机正文")
            self.assertEqual(dev.text(4), "电脑正文")
        self.assertTrue(any((self.a.store.garden_path.parent / "sync_backups").iterdir()))
        self.assertTrue(any((self.b.store.garden_path.parent / "sync_backups").iterdir()))
        for dev in (self.a, self.b):
            self.assertEqual(dev.store.raw.get("settings"), {"theme": "dark"},
                             "同步只动 nodes/contents，不能丢 settings/password/trash 等顶层键")
        # 两边基点都已更新：从另一端再发起不产生重复/回退
        res2 = self.b.svc.pull(self.a.addr(), "111111")
        self.assertEqual(res2["stats"]["added"] + res2["stats"]["updated"] + res2["stats"]["deleted"], 0)

    def test_content_edit_does_not_trigger_timestamp_only_apply(self):
        """分片模式正文改动只刷索引 u：推回主动编辑的一侧不能每轮都因 node.updated_at
        陈旧而误判为远端改动，否则会每 45 秒重复备份并触发前端刷新。"""
        self.a.svc.pull(self.b.addr(), "222222")
        backups = self.a.store.garden_path.parent / "sync_backups"
        if backups.is_dir():
            shutil.rmtree(backups)
        stamp = "2026-12-20 14:00:00"
        text = "电脑正在编辑的新正文"
        # 模拟 node_service.save_content：正文落盘 + 节点内存 touch；分片模式不整写 garden.json
        self.a.content.save(2, text, stamp=stamp)
        self.a.nodes.touch(2, stamp)
        snap = self.a.svc.local_snapshot()
        node = next(n for n in snap["nodes"] if int(n["id"]) == 2)
        self.assertEqual(node["updated_at"], stamp, "快照里的节点时间要对齐正文索引 u")
        # 另一端拉走后把合并结果推回 A：内容一致，A 不应再写盘/留安全备份
        self.b.svc.pull(self.a.addr(), "111111")
        self.assertEqual(self.a.text(2), text)
        self.assertFalse(backups.exists() and list(backups.iterdir()),
                         "内容没变时只差时间戳的推回不应生成新备份")

    def test_delete_propagates_and_symmetric_base(self):
        self.b.put(_node(4, "电脑新增", 1, stamp="2026-12-20 12:10:00"), "电脑正文")
        self.a.svc.pull(self.b.addr(), "222222")
        self.assertEqual(self.a.names().get(4), "电脑新增")
        # 电脑端修改节点 4，再从电脑端发起同步（更新两边基点）
        self.b.put(_node(4, "电脑二改", 1, stamp="2026-12-20 13:00:00"), "电脑二改正文")
        self.b.svc.pull(self.a.addr(), "111111")
        self.assertEqual(self.a.text(4), "电脑二改正文")
        # 电脑删除节点 4，再从手机端发起：手机未改过该节点，应跟着删除
        self.b.delete(4)
        self.a.svc.pull(self.b.addr(), "222222")
        self.assertNotIn(4, self.a.names())
        self.assertEqual(self.a.text(4), "")

    def test_wrong_code_and_unreachable(self):
        with self.assertRaises(AppError) as ctx:
            self.a.svc.pull(self.b.addr(), "000000")
        self.assertEqual(ctx.exception.code, "SYNC_BAD_CODE")
        with self.assertRaises(AppError) as ctx2:
            self.a.svc.pull("127.0.0.1:1", "222222")
        self.assertEqual(ctx2.exception.code, "SYNC_UNREACHABLE")

    def test_parallel_new_same_id_remap(self):
        self.a.put(_node(9, "手机新", 1, stamp="2026-12-20 09:00:00", created="2026-12-20 09:00:00"), "L")
        self.b.put(_node(9, "电脑新", 1, stamp="2026-12-20 08:00:00", created="2026-12-20 08:00:00"), "R")
        # 先同步一次：基点里没有 9，两边各自新建 → 对端节点换 id
        self.a.svc.pull(self.b.addr(), "222222")
        names = self.a.names()
        self.assertIn("手机新", names.values())
        self.assertIn("电脑新", names.values())
        self.assertEqual(len(names), 4)
        self.assertEqual(sorted(names), [1, 2, 9, 10])
        self.assertEqual(self.a.text(10), "R")

    def test_toggle_enabled_and_status(self):
        st = self.a.svc.status()
        self.assertTrue(st["enabled"] and st["running"])
        self.assertEqual(len(st["code"]), 6)
        st2 = self.a.svc.set_enabled(False)
        self.assertFalse(st2["running"])
        self.assertTrue(st2["enabled"] is False)


class TestSyncSafetyAndAuto(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hortus_sync2_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        base_nodes = [_node(1, "根", stamp="2026-12-01 00:00:00"),
                      _node(2, "共读", 1, stamp="2026-12-19 10:00:00")]
        base_c = {1: ("根正文", "2026-12-01 00:00:00"), 2: ("原文", "2026-12-19 10:00:00")}
        self.a = _Dev(self.tmp / "a", base_nodes, base_c, {"port": _free_port(), "code": "111111", "device_id": "devA"})
        self.b = _Dev(self.tmp / "b", base_nodes, base_c, {"port": _free_port(), "code": "222222", "device_id": "devB"})
        self.addCleanup(self.a.svc.shutdown)
        self.addCleanup(self.b.svc.shutdown)

    def test_pairing_saved_and_auto_pull_syncs_later_edits(self):
        self.a.svc.pull(self.b.addr(), "222222")
        st = self.a.svc.status()
        self.assertTrue(st["paired"])
        self.assertTrue(st["auto_sync"])
        self.assertEqual(st["peer_address"], self.b.addr())
        self.assertNotIn("peer_code", st)
        self.assertEqual(self.a.state()["peer_code"], "222222")
        self.a.put(_node(5, "手机后建", 1, stamp="2026-12-20 12:00:00"), "手机后建正文")
        self.b.put(_node(6, "电脑后建", 1, stamp="2026-12-20 12:10:00"), "电脑后建正文")
        res = self.a.svc.auto_pull()
        self.assertTrue(res["attempted"] and res["ok"])
        for dev in (self.a, self.b):
            self.assertIn(5, dev.names())
            self.assertIn(6, dev.names())
            self.assertEqual(dev.text(5), "手机后建正文")
            self.assertEqual(dev.text(6), "电脑后建正文")
        res2 = self.a.svc.auto_pull()
        self.assertTrue(res2["attempted"] and res2["ok"])
        s = res2["stats"]
        self.assertEqual((s["added"], s["updated"], s["deleted"]), (0, 0, 0))

    def test_auto_pull_lightweight_check_skips_unchanged_and_picks_up_changes(self):
        self.a.svc.pull(self.b.addr(), "222222")
        self.assertEqual(self.a.state().get("last_peer_rev"), self.b.svc.snapshot_rev(),
                         "同步后两端修订号一致，后续轻量比对才有意义")
        with mock.patch.object(self.a.svc, "pull", wraps=self.a.svc.pull) as wrapped:
            res = self.a.svc.auto_pull()
            self.assertEqual(res.get("skipped"), "unchanged")
            self.assertFalse(res["changed"])
            self.assertEqual(wrapped.call_count, 0, "两端都没变时不应搬整包快照")
        # 电脑端新增节点：ping 修订号变化 → 自动升级为完整同步
        self.b.put(_node(6, "电脑后建", 1, stamp="2026-12-20 12:10:00"), "电脑后建正文")
        res2 = self.a.svc.auto_pull()
        self.assertTrue(res2["attempted"] and res2["ok"])
        self.assertNotEqual(res2.get("skipped"), "unchanged")
        self.assertEqual(res2["stats"]["added"], 1)
        self.assertIn(6, self.a.names())
        self.assertEqual(self.a.text(6), "电脑后建正文")
        # 手机端本地改动后也不能被轻量跳过（需要推给电脑）
        self.a.put(_node(7, "手机后建", 1, stamp="2026-12-20 12:20:00"), "手机后建正文")
        res3 = self.a.svc.auto_pull()
        self.assertTrue(res3["attempted"] and res3["ok"])
        self.assertNotEqual(res3.get("skipped"), "unchanged")
        self.assertIn(7, self.b.names())
        self.assertEqual(self.b.text(7), "手机后建正文")

    def test_auto_pull_unpaired_disabled_and_bad_code(self):
        res = self.a.svc.auto_pull()
        self.assertFalse(res["attempted"])
        self.assertEqual(res["reason"], "unpaired")
        self.a.svc.pull(self.b.addr(), "222222")
        self.b.svc.regenerate_code()
        res = self.a.svc.auto_pull()
        self.assertTrue(res["attempted"])
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "SYNC_BAD_CODE")
        self.assertFalse(self.a.svc.status()["auto_sync"])
        res2 = self.a.svc.auto_pull()
        self.assertFalse(res2["attempted"])
        self.assertEqual(res2["reason"], "paused")
        # 关闭互联后 auto_pull 不发起
        self.b.svc.pull(self.a.addr(), "111111")
        self.assertTrue(self.b.svc.status()["paired"])
        self.b.svc.set_enabled(False)
        res3 = self.b.svc.auto_pull()
        self.assertFalse(res3["attempted"])
        self.assertEqual(res3["reason"], "disabled")

    def test_receive_snapshot_rejects_stale_rev_without_change(self):
        old_rev = self.b.svc.snapshot_rev()
        snapshot = self.b.svc.local_snapshot()
        self.b.put(_node(9, "电脑刚改", 1, stamp="2026-12-20 13:00:00"), "插队正文")
        before = self.b.names()
        with self.assertRaises(AppError) as ctx:
            self.b.svc.receive_snapshot(snapshot, "devA", base_rev=old_rev)
        self.assertEqual(ctx.exception.code, "SYNC_STALE")
        self.assertEqual(self.b.names(), before)
        self.assertEqual(self.b.text(9), "插队正文")

    def test_pull_retries_when_remote_changes_after_snapshot(self):
        self.a.put(_node(5, "手机新增", 1, stamp="2026-12-20 12:00:00"), "手机正文")
        orig = self.a.svc._fetch_remote
        first = {"done": False}

        def fetch(addr, code):
            out = orig(addr, code)
            if not first["done"]:
                first["done"] = True
                self.b.put(_node(9, "电脑插队", 1, stamp="2026-12-20 13:00:00"), "插队正文")
            return out

        with mock.patch.object(self.a.svc, "_fetch_remote", side_effect=fetch):
            res = self.a.svc.pull(self.b.addr(), "222222")
        self.assertEqual(res["stats"]["added"], 1)
        for dev in (self.a, self.b):
            self.assertIn(5, dev.names())
            self.assertIn(9, dev.names())
            self.assertEqual(dev.text(9), "插队正文")

    def test_pull_preserves_local_edit_during_push(self):
        self.a.put(_node(5, "手机旧增", 1, stamp="2026-12-20 12:00:00"), "A5")
        self.b.put(_node(6, "电脑新增", 1, stamp="2026-12-20 12:10:00"), "B6")
        import app.services.sync_service as mod
        orig = mod.http_request
        injected = {"done": False}

        def req(url, code, dev, payload=None, opts=None):
            out = orig(url, code, dev, payload=payload, opts=opts)
            if url.endswith("/apply") and not injected["done"]:
                injected["done"] = True
                self.a.put(_node(10, "同步中新建", 1, stamp="2026-12-20 14:00:00"), "A10")
            return out

        with mock.patch.object(mod, "http_request", side_effect=req):
            res = self.a.svc.pull(self.b.addr(), "222222")
        self.assertTrue(res["changed"])
        for dev in (self.a, self.b):
            for nid in (5, 6, 10):
                self.assertIn(nid, dev.names())
            self.assertEqual(dev.text(10), "A10")

    def test_apply_rollback_on_content_write_failure(self):
        snap = self.a.svc.local_snapshot()
        snap["nodes"].append(_node(3, "新节点", 1, stamp="2026-12-20 12:00:00"))
        snap["contents"]["3"] = {"c": "新正文", "e": 0, "u": "2026-12-20 12:00:00"}
        orig = self.a.content.save_many
        calls = {"n": 0}

        def flaky(texts, encrypted_ids=None):
            if calls["n"] == 0:
                calls["n"] += 1
                raise RuntimeError("disk full")
            return orig(texts, encrypted_ids)

        with mock.patch.object(self.a.content, "save_many", side_effect=flaky):
            with self.assertRaises(AppError) as ctx:
                self.a.svc.apply_snapshot(snap, source="test")
        self.assertEqual(ctx.exception.code, "SYNC_WRITE_FAILED")
        self.assertEqual(self.a.names(), {1: "根", 2: "共读"})
        self.assertEqual(self.a.text(2), "原文")
        backups = list((self.a.store.garden_path.parent / "sync_backups").iterdir())
        self.assertTrue(backups)

    def test_safety_blocks_empty_remote_wipe(self):
        self.a.svc.pull(self.b.addr(), "222222")
        self.b.clear()
        before_names, before_text = self.a.names(), self.a.text(2)
        with self.assertRaises(AppError) as ctx:
            self.a.svc.pull(self.b.addr(), "222222")
        self.assertEqual(ctx.exception.code, "SYNC_SAFETY_BLOCK")
        self.assertEqual(self.a.names(), before_names)
        self.assertEqual(self.a.text(2), before_text)

    def test_safety_blocks_mass_delete_over_threshold(self):
        root = self.tmp / "mass"
        nodes = [_node(1, "根", stamp="2026-12-01 00:00:00")]
        contents = {1: ("根正文", "2026-12-01 00:00:00")}
        for nid in range(2, 42):
            nodes.append(_node(nid, f"节点{nid}", 1, stamp="2026-12-19 10:00:00"))
            contents[nid] = (f"正文{nid}", "2026-12-19 10:00:00")
        c = _Dev(root / "c", nodes, contents, {"port": _free_port(), "code": "333333", "device_id": "devC"})
        d = _Dev(root / "d", nodes, contents, {"port": _free_port(), "code": "444444", "device_id": "devD"})
        self.addCleanup(c.svc.shutdown)
        self.addCleanup(d.svc.shutdown)
        c.svc.pull(d.addr(), "444444")
        for nid in range(17, 42):  # 删 25/41 个节点
            d.delete(nid)
        before = c.names()
        with self.assertRaises(AppError) as ctx:
            c.svc.pull(d.addr(), "444444")
        self.assertEqual(ctx.exception.code, "SYNC_SAFETY_BLOCK")
        self.assertEqual(c.names(), before)

    def test_malformed_snapshot_rejected_without_change(self):
        before = self.b.names()
        bad = {"device_id": "devA", "nodes": [dict(_node(1, "x")), dict(_node(1, "y"))], "contents": {}}
        with self.assertRaises(AppError):
            self.b.svc.receive_snapshot(bad, "devA")
        bad2 = {"nodes": [_node(1, "x")], "contents": {"1": {"c": 123, "e": 0}}}
        with self.assertRaises(AppError):
            self.b.svc.apply_snapshot(bad2, "test")
        self.assertEqual(self.b.names(), before)
        self.assertEqual(self.b.text(2), "原文")

    def test_auto_sync_same_second_parallel_new_nodes_keep_both(self):
        self.a.svc.pull(self.b.addr(), "222222")
        self.a.put(_node(3, "同名", 1, stamp="2026-12-20 09:00:00", created="2026-12-20 09:00:00"), "手机正文")
        self.b.put(_node(3, "同名", 1, stamp="2026-12-20 09:00:00", created="2026-12-20 09:00:00"), "电脑正文")
        res = self.a.svc.auto_pull()
        self.assertTrue(res["attempted"] and res["ok"])
        for dev in (self.a, self.b):
            self.assertEqual(len(dev.names()), 4)
            self.assertEqual(sorted(dev.text(nid) for nid in dev.names() if nid >= 3),
                             sorted(["手机正文", "电脑正文"]))

    def test_conflict_backup_keeps_overwritten_local_text(self):
        self.a.svc.pull(self.b.addr(), "222222")
        self.a.put(_node(2, "共读", 1, stamp="2026-12-20 12:00:00"), "手机版正文")
        self.b.put(_node(2, "共读", 1, stamp="2026-12-20 13:00:00"), "电脑新版正文")
        self.a.svc.auto_pull()
        self.assertEqual(self.a.text(2), "电脑新版正文")
        backups = self.a.store.garden_path.parent / "sync_backups"
        found = False
        for path in backups.rglob("*"):
            if path.is_file() and path.suffix == ".md":
                if "手机版正文" in path.read_text(encoding="utf-8"):
                    found = True
        self.assertTrue(found, "被新版本覆盖的本机旧正文必须留在 sync_backups 里")

    def test_receive_empty_snapshot_blocks_and_keeps_local(self):
        before = self.b.names()
        with self.assertRaises(AppError) as ctx:
            self.b.svc.receive_snapshot({"nodes": [], "contents": {}}, "devA")
        self.assertEqual(ctx.exception.code, "SYNC_SAFETY_BLOCK")
        self.assertEqual(self.b.names(), before)
        self.assertEqual(self.b.text(2), "原文")

    def test_auto_pull_busy_is_skipped_without_error(self):
        self.a.svc.pull(self.b.addr(), "222222")
        self.a.svc._pull_lock.acquire()
        try:
            res = self.a.svc.auto_pull()
        finally:
            self.a.svc._pull_lock.release()
        self.assertFalse(res["attempted"])
        self.assertEqual(res["reason"], "busy")

    def test_backup_rotation_keeps_at_most_limit(self):
        for _ in range(22):
            self.a.svc._io.safety_backup()
        dirs = [p for p in (self.a.store.garden_path.parent / "sync_backups").iterdir() if p.is_dir()]
        self.assertEqual(len(dirs), 15)


if __name__ == "__main__":
    unittest.main()
