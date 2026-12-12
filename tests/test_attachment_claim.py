# -*- coding: utf-8 -*-
"""附件「认领」的证据分级：什么情况下允许自动判定，什么情况下只列候选。

磁盘是真相，但记录要认领回磁盘上的哪个文件，靠的是证据强度：
路径原样命中 > 指纹 ino 命中 > 同名 / 同大小 / 同时间戳。
最后一级在同名兄弟节点之间会认错，一旦认错，删一条附件会连带删掉另一条。
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from app.core.attachment import (
    STATE_AMBIGUOUS,
    STATE_OK,
    STATE_RELOCATED,
    disk_lookup,
)
from app.data.attachment_files import fingerprint, scan_disk
from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_service import AttachmentService


class BaseClaim(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att = root / "attachments"
        self.att.mkdir()
        self.index = root / "attachments.index.json"
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = AttachmentService(self.store, self.att, self.index, {".trash"})
        self.maint = AttachmentMaintenance(self.svc)

    def tearDown(self):
        self.tmp.cleanup()

    def add_node(self, nid, name, parent=None):
        self.store.raw["nodes"].append({"id": nid, "name": name, "parent_id": parent,
                                        "type": "note", "order": nid, "attachment_ids": []})
        self.store.invalidate()

    def mkfile(self, rel, text="x"):
        path = self.att / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def add_entry(self, att_id, rel, node_id=None):
        self.store.raw.setdefault("attachments", []).append(
            {"id": att_id, "original_name": rel.split("/")[-1], "node_id": node_id,
             "source_node_id": None, "relative_path": rel, "backups": []})
        self.store.persist_nodes()

    def state_of(self, att_id):
        items = self.svc.audit(only_problems=False)["items"]
        return next(it for it in items if it["id"] == att_id)


class TestClaimEvidence(BaseClaim):
    def test_identical_sibling_name_is_not_auto_claimed(self):
        """同名同大小同时间戳的两个文件：真身没了只能列候选，自动认到兄弟节点上会连坐。"""
        self.add_node(1, "报告")
        self.add_node(2, "报告 (2)")
        self.mkfile("报告/a.txt", "S")
        self.mkfile("报告 (2)/a.txt", "S")
        os.utime(self.att / "报告 (2)/a.txt", ns=(os.stat(self.att / "报告/a.txt").st_atime_ns,
                                                  os.stat(self.att / "报告/a.txt").st_mtime_ns))
        self.add_entry("att_a", "报告/a.txt", node_id=1)
        self.maint.rebuild()
        (self.att / "报告/a.txt").unlink()          # 真身消失（等价于被归档进 .trash）

        item = self.state_of("att_a")

        self.assertEqual(item["state"], STATE_AMBIGUOUS)
        self.assertEqual(item["candidates"], ["报告 (2)/a.txt"])

    def test_ambiguous_round_never_adopts_the_guessed_fingerprint(self):
        """没定下来的那一轮：索引里留的必须是这条记录自己的旧指纹，不是猜的那个文件的。"""
        self.mkfile("A/a.bin", "S")
        self.mkfile("B/a.bin", "S")
        ns = os.stat(self.att / "A/a.bin")
        os.utime(self.att / "B/a.bin", ns=(ns.st_atime_ns, ns.st_mtime_ns))
        self.add_entry("att_a", "A/a.bin", node_id=None)
        origin = fingerprint(self.att / "A/a.bin")
        self.maint.rebuild()
        (self.att / "A/a.bin").unlink()

        self.maint.rebuild()
        entry = self.svc.index_data()["entries"]["att_a"]
        self.maint.rebuild()

        self.assertEqual(entry["fingerprint"], origin)
        self.assertEqual(self.state_of("att_a")["state"], STATE_AMBIGUOUS)

    def test_cross_volume_move_is_claimable_with_one_click(self):
        """另存 / 跨盘（ino 变了）：列成候选，人工确认后记录转正。"""
        self.add_node(1, "A")
        self.add_node(2, "B")
        src = self.mkfile("A/a.bin", "SAMEDATA")
        self.add_entry("att_a", "A/a.bin", node_id=1)
        self.maint.rebuild()
        (self.att / "B").mkdir(exist_ok=True)
        shutil.copy2(str(src), str(self.att / "B" / "a.bin"))
        src.unlink()

        item = self.state_of("att_a")
        result = self.maint.apply([item])

        self.assertEqual(item["state"], STATE_AMBIGUOUS)
        self.assertEqual(result["updated"], 1)
        self.assertEqual(self.svc.entries()[0]["relative_path"], "B/a.bin")
        self.assertEqual(self.state_of("att_a")["state"], STATE_OK)
        self.assertEqual(self.svc.audit()["states"][STATE_AMBIGUOUS], 0)

    def test_ino_hit_still_relocates_automatically(self):
        """同一个物理文件被改名挪走：ino 是硬证据，照旧自动判 relocated。"""
        self.add_node(1, "A")
        self.add_node(2, "B")
        src = self.mkfile("A/keep.bin", "x")
        self.add_entry("att_k", "A/keep.bin", node_id=1)
        self.maint.rebuild()
        (self.att / "B").mkdir(exist_ok=True)
        os.rename(str(src), str(self.att / "B" / "moved.bin"))

        item = self.state_of("att_k")

        self.assertEqual(item["state"], STATE_RELOCATED)
        self.assertEqual(item["actual"], "B/moved.bin")


class TestZeroIno(BaseClaim):
    """FAT / exFAT / 网络盘上 st_ino 恒为 0：全库挤在同一个 (dev,0) 键上，不能参与认领。"""

    def disk_for(self, rels, ino=0):
        disk = {}
        for i, rel in enumerate(rels):
            disk[rel] = {"name": rel.split("/")[-1],
                         "fingerprint": {"dev": 7, "ino": ino, "size": 10 + i,
                                         "mtime_ns": 1000 + i}}
        return disk

    def test_zero_ino_files_are_not_indexed_by_ino(self):
        lookups = disk_lookup(self.disk_for(["甲/a.txt", "乙/b.txt"]))
        self.assertEqual(lookups["by_ino"], {})

    def test_record_with_zero_ino_does_not_claim_random_file(self):
        from app.core.attachment import classify
        lookups = disk_lookup(self.disk_for(["甲/a.txt", "乙/其他.txt"]))
        prev = {"dev": 7, "ino": 0, "size": 10, "mtime_ns": 1000}
        item = classify({"id": "att_x", "relative_path": "丢失/x.txt",
                         "original_name": "x.txt"}, lookups, prev)
        self.assertEqual(item["state"], "missing")


class TestFirstScanClaim(BaseClaim):
    """索引被删 / 首次扫盘：没有历史指纹可比，同名唯一命中照旧自动认领（旧库 127 条靠这个）。"""

    def test_unique_name_hit_is_relocated_without_index(self):
        self.add_node(1, "甲")
        self.mkfile("甲/照片.png")
        self.add_entry("att_p", "旧位置/照片.png", node_id=1)

        item = self.state_of("att_p")

        self.assertEqual(item["state"], STATE_RELOCATED)
        self.assertEqual(item["actual"], "甲/照片.png")

    def test_same_name_in_two_nodes_stays_ambiguous_without_index(self):
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.mkfile("甲/照片.png")
        self.mkfile("乙/照片.png")
        self.add_entry("att_p", "旧位置/照片.png", node_id=1)

        self.assertEqual(self.state_of("att_p")["state"], STATE_AMBIGUOUS)


class TestScanDiskHelpers(BaseClaim):
    def test_scan_disk_and_lookup_roundtrip(self):
        self.mkfile("甲/a.png", "hello")
        disk, total = scan_disk(self.att, {".trash"})
        self.assertEqual(total, 1)
        self.assertEqual(sorted(disk), ["甲/a.png"])
        self.assertEqual(disk_lookup(disk)["by_name"]["a.png"], ["甲/a.png"])


class TestAuditDirTarget(BaseClaim):
    """对账提案要带上「点一行去哪个目录」的落点：面板据此摆树 + 开正文。

    丢失的看它该在的目录（记录归属节点），同名的看候选里选中的那个在哪——
    所以候选各带一份，不能只有一个 dir_node。
    """

    def test_missing_falls_back_to_record_owner(self):
        self.add_node(1, "甲")
        self.add_entry("att_a", "旧位置/a.txt", node_id=1)

        item = self.state_of("att_a")

        self.assertEqual(item["state"], "missing")
        self.assertEqual(item["dir_node"], 1)

    def test_missing_without_owner_resolves_recorded_dir(self):
        self.add_node(1, "甲")
        self.add_entry("att_a", "甲/a.txt")          # 老数据：node_id 为空

        item = self.state_of("att_a")

        self.assertEqual(item["state"], "missing")
        self.assertEqual(item["dir_node"], 1)

    def test_ambiguous_candidates_carry_their_own_dir(self):
        self.add_node(1, "报告")
        self.add_node(2, "报告 (2)")
        self.mkfile("报告/a.txt")
        self.mkfile("报告 (2)/a.txt")
        self.add_entry("att_a", "报告/a.txt", node_id=1)
        self.maint.rebuild()                        # 先留指纹：真身没了才降级成 ambiguous
        (self.att / "报告/a.txt").unlink()

        item = self.state_of("att_a")

        self.assertEqual(item["state"], STATE_AMBIGUOUS)
        self.assertEqual(item["candidate_dirs"], {"报告 (2)/a.txt": 2})
        self.assertEqual(item["dir_node"], 2)      # 默认落点跟着提案里的那个候选走


class TestApplyConflict(BaseClaim):
    """应用提案的最后一道闸：一个物理文件只许一条记录指着。

    人工点候选也会点错；两条记录绑到同一个文件之后，删任何一条都会把另一条一起
    带走（delete 按「指向同一 rel 的全部记录」清理），所以要拦在写入之前。
    """

    def proposal(self, att_id, actual):
        return {"id": att_id, "state": "ambiguous", "actual": actual,
                "recorded": "", "name": actual.split("/")[-1]}

    def record(self, att_id):
        return next(e for e in self.svc.entries() if e["id"] == att_id)

    def test_cannot_claim_a_file_another_record_owns(self):
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.mkfile("甲/a.png")
        self.add_entry("att_a", "甲/a.png", node_id=1)
        self.add_entry("att_b", "乙/丢了.png", node_id=2)

        res = self.maint.apply([self.proposal("att_b", "甲/a.png")])

        self.assertEqual((res["updated"], res["conflicts"]), (0, 1))
        self.assertEqual(self.record("att_b")["relative_path"], "乙/丢了.png")
        self.assertEqual(self.state_of("att_a")["state"], STATE_OK)

    def test_same_target_in_one_batch_only_first_lands(self):
        self.add_node(1, "甲")
        self.mkfile("甲/new.png")
        self.add_entry("att_x", "旧/x.png", node_id=1)
        self.add_entry("att_y", "旧/y.png", node_id=1)

        res = self.maint.apply([self.proposal("att_x", "甲/new.png"),
                               self.proposal("att_y", "甲/new.png")])

        self.assertEqual((res["updated"], res["conflicts"]), (1, 1))
        self.assertEqual([e["relative_path"] for e in self.svc.entries()].count("甲/new.png"), 1)

    def test_free_target_still_applies(self):
        self.add_node(1, "甲")
        self.mkfile("甲/a.png")
        self.add_entry("att_b", "乙/b.png", node_id=1)

        res = self.maint.apply([self.proposal("att_b", "甲/a.png")])

        self.assertEqual((res["updated"], res["conflicts"]), (1, 0))
        self.assertEqual(self.state_of("att_b")["state"], STATE_OK)
