"""云端同步（WebDAV 加密中转）端到端：两台临时设备 + 本地 WebDAV 替身。

覆盖：首次建 meta 并推送、双端双向同步、无变化不重复推送、错口令/错网盘密码暂停自动同步、
密文被篡改拒绝、旧快照回放拒绝、同秒撞 id 双方保留、删除传播、批量删除护栏、瞬时 503 重试、
换口令/换地址重置身份、旧快照只留最近 3 份、空设备不覆盖有数据的设备、状态不泄露密钥。
"""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from app.core import sync_cloud as layout
from app.core import sync_crypto as sc
from app.core import sync_webdav as sync_webdav
from app.data import content_files
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.cloud_sync import CloudSyncService
from tests.sync_fakes import LocalDavServer

PASS = "正确的同步口令"
USER, APP_PASS = "alice", "app-pass"


def _node(nid, name, parent=None, stamp="2026-12-20 10:00:00", created="2026-12-01 00:00:00"):
    return {"id": nid, "name": name, "parent_id": parent, "type": "note", "order": nid,
            "tags": [], "is_starred": False, "is_encrypted": False,
            "created_at": created, "updated_at": stamp}


class _Dev:
    """一台临时设备：独立数据目录 + CloudSyncService（不监听端口）。"""

    def __init__(self, root: Path, device_id: str, nodes=None, contents=None):
        root.mkdir(parents=True, exist_ok=True)
        (root / "garden.json").write_text(json.dumps(
            {"nodes": nodes or [], "settings": {"theme": "dark"}, "password": {"keep": True}},
            ensure_ascii=False), encoding="utf-8")
        croot = content_files.root_of(root)
        items = {}
        for nid, (text, stamp) in (contents or {}).items():
            meta = content_files.write_one(croot, items, nid, text, False)
            meta["u"] = stamp
        content_files.write_index(croot, items)
        (root / "cloud_sync_state.json").write_text(
            json.dumps({"device_id": device_id}), encoding="utf-8")
        self.root = root
        self.store = GardenStore(root / "garden.json", root / "node_contents.json", backup_keep=0)
        self.store.load()
        self.nodes = NodeRepo(self.store)
        self.content = ContentRepo(self.store)
        self.svc = CloudSyncService(self.store, self.nodes, self.content)

    def configure(self, url, passphrase=PASS, user=USER, password=APP_PASS):
        return self.svc.configure({"url": url, "user": user, "password": password,
                                   "passphrase": passphrase})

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

    def names(self) -> dict[int, str]:
        return {int(n["id"]): n["name"] for n in self.store.raw["nodes"]}

    def text(self, nid: int) -> str:
        return self.content.get(nid)


class TestCloudLayout(unittest.TestCase):
    def test_snapshot_name_roundtrip_and_rejects(self):
        name = layout.snapshot_filename(7, "0123456789abcdefdeadbeef")
        self.assertEqual(name, "000000000007-0123456789abcdef.bin")
        self.assertEqual(layout.parse_snapshot_name(name), (7, "0123456789abcdef"))
        for bad in ("meta.json", "000000000007-short.bin", "000000000000-0123456789abcdef.bin",
                    "000000000007-0123456789abcdef.bin.bak", ""):
            self.assertIsNone(layout.parse_snapshot_name(bad))

    def test_latest_snapshot_and_obsolete_pruning(self):
        names = ["000000000001-aaaaaaaaaaaaaaaa.bin", "000000000003-bbbbbbbbbbbbbbbb.bin",
                 "000000000002-cccccccccccccccc.bin", "notes.txt"]
        self.assertEqual(layout.latest_snapshot(names), (3, "bbbbbbbbbbbbbbbb", "000000000003-bbbbbbbbbbbbbbbb.bin"))
        self.assertEqual(layout.latest_snapshot(["x"]) , None)
        self.assertEqual(layout.obsolete_snapshots(names, keep=2),
                         ["000000000001-aaaaaaaaaaaaaaaa.bin"])

    def test_epoch_helpers_and_replay_rule(self):
        raw = b'{"v":1}'
        mid = layout.meta_id_of(raw)
        self.assertEqual(len(mid), 12)
        self.assertEqual(layout.device_dir(mid, "aaaa00000001"), f"hortus-sync/data/{mid}/devices/aaaa00000001")
        self.assertEqual(layout.snapshot_path(mid, "aaaa00000001", "x.bin"),
                         f"hortus-sync/data/{mid}/devices/aaaa00000001/x.bin")
        self.assertNotEqual(mid, layout.meta_id_of(b'{"v":2}'))
        with self.assertRaises(ValueError):
            layout.device_dir(mid, "../evil")
        self.assertTrue(layout.should_skip_replay(3, 3))
        self.assertTrue(layout.should_skip_replay(3, 2))
        self.assertFalse(layout.should_skip_replay(3, 4))
        self.assertFalse(layout.should_skip_replay(0, 1))
        self.assertTrue(layout.valid_device_id("aaaa00000001"))
        for bad in ("../x", "ABCDEF0000", "short", "zzzz00000001"):
            self.assertFalse(layout.valid_device_id(bad))

        class E:
            def __init__(self, name, is_dir):
                self.name, self.is_dir = name, is_dir

        entries = [E("aaaa00000001", True), E("readme.txt", False), E("bad!", True), E("bbbb00000002", True)]
        self.assertEqual(layout.device_ids_from_listing(entries), ["aaaa00000001", "bbbb00000002"])

    def test_aad_binds_device_and_rev(self):
        self.assertNotEqual(layout.snapshot_aad("aaaa00000001", 1), layout.snapshot_aad("aaaa00000001", 2))
        self.assertNotEqual(layout.snapshot_aad("aaaa00000001", 1), layout.snapshot_aad("bbbb00000002", 1))

    def test_delay_minutes_normalization(self):
        self.assertEqual(layout.DEFAULT_DELAY_MINUTES, 15)
        self.assertEqual(layout.normalize_delay_minutes(0), 0)
        self.assertEqual(layout.normalize_delay_minutes("15"), 15)
        self.assertEqual(layout.normalize_delay_minutes(15.0), 15)
        self.assertEqual(layout.normalize_delay_minutes(1440), 1440)
        for bad in (-1, 1441, 1.5, "1.5", "", "  ", None, True, "abc"):
            with self.assertRaises(AppError) as ctx:
                layout.normalize_delay_minutes(bad)
            self.assertEqual(ctx.exception.code, "INVALID_ARG")
        self.assertEqual(layout.delay_or_default("坏数据"), layout.DEFAULT_DELAY_MINUTES)
        self.assertEqual(layout.delay_or_default(0), 0)


class TestCloudSync(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hortus_cloud_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.dav = LocalDavServer(self.tmp / "dav", USER, APP_PASS)
        self.dav.start()
        self.addCleanup(self.dav.stop)
        base_nodes = [_node(1, "根", stamp="2026-12-01 00:00:00"),
                      _node(2, "共读", 1, stamp="2026-12-19 10:00:00")]
        base_c = {1: ("根正文", "2026-12-01 00:00:00"), 2: ("原文", "2026-12-19 10:00:00")}
        self.a = _Dev(self.tmp / "a", "aaaa00000001", base_nodes, base_c)
        self.b = _Dev(self.tmp / "b", "bbbb00000002", base_nodes, base_c)
        for dev in (self.a, self.b):
            dev.configure(self.dav.url)

    def _cloud_dev_dir(self, dev):
        meta = self.dav.root / "hortus-sync" / "meta.json"
        epoch = layout.meta_id_of(meta.read_bytes()) if meta.is_file() else "missing00000"
        return self.dav.root / "hortus-sync" / "data" / epoch / "devices" / dev.svc.status()["device_id"]

    def _bin_files(self, dev):
        folder = self._cloud_dev_dir(dev)
        return sorted(p.name for p in folder.iterdir() if p.suffix == ".bin") if folder.is_dir() else []

    def test_first_sync_creates_meta_and_pushes(self):
        res = self.a.svc.sync()
        self.assertTrue(res["pushed"])
        self.assertEqual(res["rev"], 1)
        self.assertTrue((self.dav.root / "hortus-sync" / "meta.json").is_file())
        self.assertEqual(len(self._bin_files(self.a)), 1)
        meta = json.loads((self.dav.root / "hortus-sync" / "meta.json").read_text(encoding="utf-8"))
        self.assertNotIn("password", json.dumps(meta).lower())
        self.assertNotIn(PASS, json.dumps(meta, ensure_ascii=False))

    def test_bidirectional_sync_and_convergence(self):
        self.a.svc.sync()                               # A 首推
        self.b.put(_node(3, "电脑新增", 1, stamp="2026-12-20 12:10:00"), "电脑正文")
        res_b = self.b.svc.sync()                       # B 先拉 A 的库再推自己的
        self.assertTrue(res_b["pushed"])
        self.a.put(_node(4, "手机新增", 1, stamp="2026-12-20 12:20:00"), "手机正文")
        self.a.svc.sync()
        self.b.svc.sync()
        for dev in (self.a, self.b):
            self.assertEqual(dev.names(), {1: "根", 2: "共读", 3: "电脑新增", 4: "手机新增"})
            self.assertEqual(dev.text(3), "电脑正文")
            self.assertEqual(dev.text(4), "手机正文")
            self.assertEqual(dev.store.raw.get("settings"), {"theme": "dark"})
            self.assertEqual(dev.store.raw.get("password"), {"keep": True})
        # 已收敛：谁再同步都不该推新修订
        res = self.a.svc.sync()
        self.assertFalse(res["pushed"])
        self.assertEqual(res["rev"], self.a.svc.status()["rev"])

    def test_wrong_passphrase_pauses_auto_sync(self):
        self.a.svc.sync()
        self.b.configure(self.dav.url, passphrase="完全不对的口令")
        with self.assertRaises(AppError) as ctx:
            self.b.svc.sync()
        self.assertEqual(ctx.exception.code, "CLOUD_BAD_PASS")
        status = self.b.svc.status()
        self.assertFalse(status["auto_sync"])
        self.assertEqual(status["last_error"]["code"], "CLOUD_BAD_PASS")
        self.assertEqual(self.b.svc.auto_sync()["reason"], "paused")
        self.assertEqual(self.b.names(), {1: "根", 2: "共读"})   # 本地数据没被动过

    def test_wrong_webdav_password_is_auth_failed_without_retry(self):
        self.b.configure(self.dav.url, password="bad-app-pass")
        before = len(self.dav.log)
        with self.assertRaises(AppError) as ctx:
            self.b.svc.sync()
        self.assertEqual(ctx.exception.code, "CLOUD_AUTH_FAILED")
        self.assertFalse(self.b.svc.status()["auto_sync"])
        self.assertEqual([m for m, _p, _s in self.dav.log[before:] if m == "GET"], ["GET"])

    def test_tampered_snapshot_is_rejected(self):
        self.a.svc.sync()
        target = self._cloud_dev_dir(self.a) / self._bin_files(self.a)[-1]
        raw = bytearray(target.read_bytes())
        raw[sc.HEADER_SIZE + 3] ^= 0x01
        target.write_bytes(bytes(raw))
        with self.assertRaises(AppError) as ctx:
            self.b.svc.sync()
        self.assertEqual(ctx.exception.code, "CLOUD_BAD_DATA")
        self.assertNotIn(9, self.b.names())
        self.assertEqual(self.b.names(), {1: "根", 2: "共读"})

    def test_replayed_old_snapshot_is_rejected(self):
        self.a.svc.sync()                                # A rev1
        self.b.svc.sync()                                # B 见过 A rev1，并推 B rev1
        self.a.put(_node(5, "第二版才有", 1, stamp="2026-12-20 13:00:00"), "新正文")
        self.a.svc.sync()                                # A rev2
        self.b.svc.sync()
        self.assertEqual(self.b.names().get(5), "第二版才有")
        # 攻击者把 A 的 rev2 删掉、只留 rev1（旧快照回放）
        files = self._bin_files(self.a)
        self.assertEqual(len(files), 2)
        (self._cloud_dev_dir(self.a) / files[-1]).unlink()
        self.b.svc.sync()
        self.assertEqual(self.b.names().get(5), "第二版才有", "旧快照回放不能把已同步的新内容抹掉")

    def test_same_second_same_id_conflict_keeps_both(self):
        self.a.svc.sync()
        self.b.svc.sync()
        stamp = "2026-12-20 14:00:00"
        self.a.put(_node(10, "手机同名", 1, stamp=stamp), "手机正文")
        self.b.put(_node(10, "电脑同名", 1, stamp=stamp), "电脑正文")
        self.a.svc.sync()
        self.b.svc.sync()
        self.a.svc.sync()
        self.b.svc.sync()
        for dev in (self.a, self.b):
            self.assertEqual(set(dev.names().values()), {"根", "共读", "手机同名", "电脑同名"})
            texts = sorted(dev.text(nid) for nid in dev.names() if nid not in (1, 2))
            self.assertEqual(texts, ["手机正文", "电脑正文"])

    def test_delete_propagates(self):
        self.a.svc.sync()
        self.b.svc.sync()
        self.a.delete(2)
        self.a.svc.sync()
        self.b.svc.sync()
        self.assertNotIn(2, self.b.names())
        self.assertEqual(self.b.text(2), "")

    def test_mass_delete_is_blocked(self):
        for nid in range(3, 33):
            self.a.put(_node(nid, f"笔记{nid}", 1), f"正文{nid}")
        self.a.svc.sync()
        self.b.svc.sync()
        before = len(self._bin_files(self.b))
        for nid in range(3, 29):                         # 一次删 26 个（>25 且 >30%）
            self.b.delete(nid)
        with self.assertRaises(AppError) as ctx:         # 删的一方自己就被护栏拦住
            self.b.svc.sync()
        self.assertEqual(ctx.exception.code, "CLOUD_SAFETY_BLOCK")
        self.assertEqual(len(self.b.names()), 6)      # 本地删除保留，但不会污染云端
        self.assertEqual(len(self.a.names()), 32)
        self.assertEqual(self.b.svc.status()["last_error"]["code"], "CLOUD_SAFETY_BLOCK")
        self.assertEqual(len(self._bin_files(self.b)), before, "被拦住时不应上传任何新快照")

    def test_transient_503_is_retried(self):
        self.dav.failures["PUT"] = 1
        with mock.patch.object(sync_webdav, "RETRY_DELAYS", (0.01, 0.01, 0.01)):
            res = self.a.svc.sync()
        self.assertTrue(res["pushed"])
        self.assertEqual(self.a.svc.status()["rev"], 1)

    def test_empty_device_does_not_wipe_others(self):
        empty = _Dev(self.tmp / "c", "cccc00000003")
        empty.configure(self.dav.url)
        empty.svc.sync()                                 # 空库先推了一份空快照
        self.a.svc.sync()                                # A 有数据：忽略空快照并推自己的
        self.assertEqual(self.a.names(), {1: "根", 2: "共读"})
        empty.svc.sync()                                 # 空设备再同步：拉到 A 的数据
        self.assertEqual(empty.names(), {1: "根", 2: "共读"})
        self.assertEqual(empty.text(2), "原文")

    def test_prune_keeps_latest_three_snapshots(self):
        self.a.svc.sync()
        for i in range(4):
            self.a.put(_node(20 + i, f"第{i}次", 1, stamp=f"2026-12-20 15:0{i}:00"), f"正文{i}")
            self.a.svc.sync()
        files = self._bin_files(self.a)
        self.assertEqual(len(files), 3)
        revs = [layout.parse_snapshot_name(n)[0] for n in files]
        self.assertEqual(revs, [3, 4, 5])

    def test_configure_resets_identity_only_when_url_or_passphrase_changes(self):
        self.a.svc.sync()
        first = self.a.svc.status()
        self.a.configure(self.dav.url, passphrase=PASS, password="another-app-pass")
        same = self.a.svc.status()
        self.assertEqual(same["device_id"], first["device_id"])
        self.assertEqual(same["rev"], first["rev"])
        self.a.configure(self.dav.url, passphrase="换了一个新口令")
        changed = self.a.svc.status()
        self.assertNotEqual(changed["device_id"], first["device_id"])
        self.assertEqual(changed["rev"], 0)
        with self.assertRaises(AppError) as ctx:
            self.a.svc.sync()                            # 云端 meta 还是旧口令包的
        self.assertEqual(ctx.exception.code, "CLOUD_BAD_PASS")

    def test_configure_validation_and_status_hides_secrets(self):
        with self.assertRaises(AppError):
            self.a.svc.configure({"url": "https://x.test/dav/", "user": "u", "password": "p", "passphrase": "123"})
        with self.assertRaises(AppError):
            self.a.svc.configure({"url": "bad url", "user": "u", "password": "p", "passphrase": "123456"})
        status = self.a.svc.status()
        self.assertTrue(status["configured"] and status["has_password"] and status["has_passphrase"])
        for secret in ("password", "passphrase"):
            self.assertNotIn(secret, status)
        dumped = json.dumps(status, ensure_ascii=False)
        self.assertNotIn(PASS, dumped)
        self.assertNotIn(APP_PASS, dumped)

    def test_cloud_wipe_rebuilds_new_epoch_without_losing_data(self):
        self.a.svc.sync()
        self.b.svc.sync()
        shutil.rmtree(self.dav.root / "hortus-sync")     # 云端整个被清空（新云盘 / 用户重置）
        self.a.svc.sync()                                 # A 重新建 meta（新密钥纪元）并重新上传
        self.assertEqual(self.a.svc.status()["rev"], 1)
        self.assertTrue((self.dav.root / "hortus-sync" / "meta.json").is_file())
        self.b.put(_node(9, "重置后新增", 1, stamp="2026-12-20 16:00:00"), "新正文")
        self.b.svc.sync()                                 # B 发现纪元变了 → 重置游标、读新纪元、合并后上传
        self.a.svc.sync()
        for dev in (self.a, self.b):
            self.assertEqual(dev.names(), {1: "根", 2: "共读", 9: "重置后新增"})
            self.assertEqual(dev.text(9), "新正文")
        self.assertEqual(self.b.svc.status()["rev"], 1)

    def test_unconfigured_sync_is_rejected_and_auto_reports(self):
        fresh = _Dev(self.tmp / "d", "dddd00000004")
        self.assertEqual(fresh.svc.auto_sync()["reason"], "unconfigured")
        with self.assertRaises(AppError):
            fresh.svc.sync()

    def test_pending_tracks_local_changes_vs_last_pushed(self):
        self.assertTrue(self.a.svc.status()["pending"], "从未上传过 → 待上传")
        self.a.svc.sync()
        self.assertFalse(self.a.svc.pending())
        self.a.put(_node(6, "待上传", 1, stamp="2026-12-21 09:00:00"), "新内容")
        self.assertTrue(self.a.svc.pending())
        self.assertTrue(self.a.svc.status()["pending"])
        self.a.svc.sync()
        self.assertFalse(self.a.svc.pending())

    def test_set_delay_persists_and_does_not_reset_on_configure(self):
        res = self.a.svc.set_delay(30)
        self.assertEqual(res["delay_minutes"], 30)
        reloaded = CloudSyncService(self.a.store, self.a.nodes, self.a.content)
        self.assertEqual(reloaded.status()["delay_minutes"], 30)
        self.a.configure(self.dav.url)
        self.assertEqual(self.a.svc.status()["delay_minutes"], 30)
        with self.assertRaises(AppError) as ctx:
            self.a.svc.set_delay(-1)
        self.assertEqual(ctx.exception.code, "INVALID_ARG")
        self.assertEqual(self.a.svc.status()["delay_minutes"], 30)

    def test_flush_on_exit_skips_when_clean_or_inactive(self):
        fresh = _Dev(self.tmp / "e", "eeee00000005")
        self.assertEqual(fresh.svc.flush_on_exit(timeout=1)["reason"], "inactive")
        self.a.svc.sync()
        before = len(self.dav.log)
        res = self.a.svc.flush_on_exit(timeout=2)
        self.assertEqual(res, {"attempted": False, "ok": True, "reason": "clean"})
        self.assertEqual(len(self.dav.log), before, "无改动关闭时不应发起任何网络请求")

    def test_flush_on_exit_uploads_pending_once(self):
        self.a.svc.sync()
        self.a.put(_node(7, "关软件前", 1, stamp="2026-12-21 09:10:00"), "关软件前写的")
        self.assertTrue(self.a.svc.pending())
        res = self.a.svc.flush_on_exit(timeout=3)
        self.assertTrue(res["attempted"])
        self.assertTrue(res["ok"])
        self.assertTrue(res["pushed"])
        self.assertEqual(res["rev"], 2)
        self.assertFalse(self.a.svc.pending())
        again = self.a.svc.flush_on_exit(timeout=1)
        self.assertEqual(again["reason"], "clean")

    def test_flush_on_exit_hard_timeout_keeps_pending(self):
        self.a.svc.sync()
        self.a.put(_node(8, "超时保留", 1, stamp="2026-12-21 09:20:00"), "等下次补")
        started, release = threading.Event(), threading.Event()

        def slow(*args, **kwargs):
            started.set()
            release.wait(2)
            raise RuntimeError("late failure after timeout")

        with mock.patch.object(self.a.svc, "sync", side_effect=slow):
            t0 = time.monotonic()
            res = self.a.svc.flush_on_exit(timeout=0.05)
            elapsed = time.monotonic() - t0
        self.assertTrue(started.is_set())
        self.assertLess(elapsed, 0.5, "关闭兜底必须受硬超时约束")
        self.assertTrue(res["attempted"])
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "CLOUD_EXIT_TIMEOUT")
        self.assertTrue(self.a.svc.pending(), "超时未传成功 → 仍保留待上传，下次再补")
        release.set()

    def test_flush_on_exit_failure_is_reported_and_keeps_pending(self):
        self.a.svc.sync()
        self.a.put(_node(9, "失败保留", 1, stamp="2026-12-21 09:30:00"), "等下次补")
        with mock.patch.object(self.a.svc, "sync",
                               side_effect=AppError("CLOUD_NETWORK", "云端同步网络请求失败")):
            res = self.a.svc.flush_on_exit(timeout=1)
        self.assertTrue(res["attempted"])
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "CLOUD_NETWORK")
        self.assertTrue(self.a.svc.pending())

    def test_pull_if_changed_skips_when_cloud_unchanged(self):
        self.a.svc.sync()
        self.b.svc.sync()                                 # B 已看过 A r1 并推自己的 r1
        before = len(self.dav.log)
        res = self.b.svc.pull_if_changed()
        self.assertTrue(res["attempted"])
        self.assertTrue(res["ok"])
        self.assertFalse(res["changed"])
        self.assertEqual(res["skipped"], "unchanged")
        new = self.dav.log[before:]
        self.assertFalse(any(method == "PUT" for method, _path, _status in new), "无变化不能上传")
        snap_gets = [path for method, path, _status in new if method == "GET" and path.endswith(".bin")]
        self.assertEqual(snap_gets, [], "无变化不能下载解密快照")
        self.assertTrue(any(method == "GET" and path.endswith("meta.json") for method, path, _status in new))
        self.assertTrue(any(method == "PROPFIND" for method, _path, _status in new))

    def test_pull_if_changed_downloads_and_merges_when_peer_has_new_revision(self):
        self.a.svc.sync()
        self.b.svc.sync()
        self.a.put(_node(9, "来自A的新节点", 1, stamp="2026-12-21 11:00:00"), "A 新写的正文")
        self.a.svc.sync()                                 # A r2
        before = len(self.dav.log)
        res = self.b.svc.pull_if_changed()
        self.assertTrue(res["attempted"])
        self.assertTrue(res["ok"])
        self.assertTrue(res["changed"])
        self.assertEqual(res["stats"]["added"], 1)
        self.assertEqual(self.b.names().get(9), "来自A的新节点")
        self.assertEqual(self.b.text(9), "A 新写的正文")
        new = self.dav.log[before:]
        self.assertTrue(any(method == "GET" and path.endswith(".bin") for method, path, _status in new))

    def test_pull_if_changed_reports_unconfigured_and_paused_without_network(self):
        fresh = _Dev(self.tmp / "fresh", "cccc00000003")
        before = len(self.dav.log)
        self.assertEqual(fresh.svc.pull_if_changed()["reason"], "unconfigured")
        self.b.svc.configure({"url": self.dav.url, "user": USER, "password": APP_PASS, "passphrase": PASS})
        with self.b.svc._lock:
            self.b.svc._state["auto_sync"] = False
        self.assertEqual(self.b.svc.pull_if_changed()["reason"], "paused")
        self.assertEqual(len(self.dav.log), before, "未配置/暂停时不能发网络请求")

    def test_state_file_protects_credentials_at_rest_and_restores_after_reload(self):
        state_path = self.a.root / "cloud_sync_state.json"
        raw = state_path.read_text(encoding="utf-8")
        self.assertNotIn(PASS, raw, "同步口令不能明文落盘")
        self.assertNotIn(APP_PASS, raw, "网盘应用密码不能明文落盘")
        disk = json.loads(raw)
        self.assertEqual(disk["password"], "")
        self.assertEqual(disk["passphrase"], "")
        for key in ("password_enc", "passphrase_enc"):
            self.assertIsInstance(disk[key], dict)
            self.assertIn(disk[key]["scheme"], ("dpapi", "localkey"))
            self.assertTrue(disk[key]["data"])
        reloaded = CloudSyncService(self.a.store, self.a.nodes, self.a.content)
        st = reloaded.status()
        self.assertTrue(st["configured"] and st["has_password"] and st["has_passphrase"])
        self.assertEqual(reloaded._snapshot_state()["password"], APP_PASS)
        self.assertEqual(reloaded._snapshot_state()["passphrase"], PASS)
        self.assertTrue(reloaded.sync()["pushed"], "重启后能解密出凭据并正常同步")

    def test_legacy_plaintext_state_is_migrated_to_protected_storage(self):
        state_path = self.a.root / "cloud_sync_state.json"
        state_path.write_text(json.dumps({
            "device_id": "aaaa00000001", "url": self.dav.url, "user": USER,
            "password": APP_PASS, "passphrase": PASS, "auto_sync": True, "delay_minutes": 15,
        }, ensure_ascii=False), encoding="utf-8")
        svc = CloudSyncService(self.a.store, self.a.nodes, self.a.content)
        raw = state_path.read_text(encoding="utf-8")
        self.assertNotIn(PASS, raw)
        self.assertNotIn(APP_PASS, raw)
        disk = json.loads(raw)
        self.assertEqual(disk["password"], "")
        self.assertEqual(disk["passphrase"], "")
        self.assertTrue(disk["password_enc"] and disk["passphrase_enc"])
        self.assertTrue(svc.status()["configured"])
        self.assertTrue(svc.sync()["pushed"])

    def test_corrupted_protected_credentials_degrade_to_unconfigured(self):
        state_path = self.a.root / "cloud_sync_state.json"
        disk = json.loads(state_path.read_text(encoding="utf-8"))
        disk["passphrase_enc"] = {"v": 1, "scheme": "localkey", "data": "坏密文"}
        state_path.write_text(json.dumps(disk, ensure_ascii=False), encoding="utf-8")
        svc = CloudSyncService(self.a.store, self.a.nodes, self.a.content)
        self.assertFalse(svc.status()["configured"])
        self.assertEqual(svc._snapshot_state()["passphrase"], "")
        self.assertEqual(svc._snapshot_state()["password"], APP_PASS)

class TestCloudApi(unittest.TestCase):
    """接口层信封：SyncApi.cloud_* 的入参校验、成功信封与未装配提示。"""

    def setUp(self):
        from app.api.handlers.sync import SyncApi
        self.tmp = Path(tempfile.mkdtemp(prefix="hortus_cloud_api_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.dav = LocalDavServer(self.tmp / "dav", USER, APP_PASS)
        self.dav.start()
        self.addCleanup(self.dav.stop)
        self.dev = _Dev(self.tmp / "a", "aaaa00000001",
                        [_node(1, "根", stamp="2026-12-01 00:00:00")], {1: ("根正文", "2026-12-01 00:00:00")})
        self.api = SyncApi(None, self.dev.svc)

    def test_configure_envelope_hides_secrets_and_validates(self):
        bad = self.api.cloud_configure({"url": self.dav.url, "user": USER, "password": APP_PASS, "passphrase": "123"})
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error"]["code"], "INVALID_ARG")
        res = self.api.cloud_configure({"url": self.dav.url, "user": USER, "password": APP_PASS, "passphrase": PASS})
        self.assertTrue(res["ok"])
        self.assertTrue(res["data"]["configured"])
        dumped = json.dumps(res, ensure_ascii=False)
        self.assertNotIn(PASS, dumped)
        self.assertNotIn(APP_PASS, dumped)

    def test_sync_and_auto_envelopes(self):
        self.api.cloud_configure({"url": self.dav.url, "user": USER, "password": APP_PASS, "passphrase": PASS})
        res = self.api.cloud_sync({})
        self.assertTrue(res["ok"])
        self.assertTrue(res["data"]["pushed"])
        self.assertEqual(res["data"]["rev"], 1)
        auto = self.api.cloud_auto({})
        self.assertTrue(auto["ok"])
        self.assertTrue(auto["data"]["attempted"])
        self.assertFalse(auto["data"]["pushed"])
        check = self.api.cloud_check({})
        self.assertTrue(check["ok"])
        self.assertTrue(check["data"]["attempted"])
        self.assertFalse(check["data"]["changed"])
        self.assertEqual(check["data"]["skipped"], "unchanged")

    def test_cloud_set_delay_envelope_and_validation(self):
        self.api.cloud_configure({"url": self.dav.url, "user": USER, "password": APP_PASS, "passphrase": PASS})
        res = self.api.cloud_set_delay({"minutes": 30})
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["delay_minutes"], 30)
        self.assertTrue(res["data"]["pending"])
        for bad in ({"minutes": -1}, {"minutes": 1441}, {"minutes": 1.5},
                    {"minutes": True}, {}, {"minutes": "abc"}):
            res = self.api.cloud_set_delay(bad)
            self.assertFalse(res["ok"])
            self.assertEqual(res["error"]["code"], "INVALID_ARG")
        self.assertEqual(self.dev.svc.status()["delay_minutes"], 30)

    def test_cloud_status_and_sync_without_service_report_not_implemented(self):
        from app.api.handlers.sync import SyncApi
        api = SyncApi(None, None)
        res = api.cloud_status({})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], "NOT_IMPLEMENTED")
        self.assertFalse(api.cloud_sync({})["ok"])
        self.assertFalse(api.cloud_check({})["ok"])


if __name__ == "__main__":
    unittest.main()
