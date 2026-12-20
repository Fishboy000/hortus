"""互联同步纯合并逻辑：单边改动、双改冲突、删除、ID 撞车重映射。"""
import unittest

from app.core.sync_merge import merge


def node(nid, name, parent=None, updated="2026-12-20 10:00:00", created=None, **extra):
    d = {"id": nid, "name": name, "parent_id": parent, "type": "note",
         "created_at": created or "2026-12-01 00:00:00", "updated_at": updated}
    d.update(extra)
    return d


def rec(text, u="2026-12-20 10:00:00"):
    return {"c": text, "e": 0, "u": u}


class TestSyncMerge(unittest.TestCase):
    def test_one_side_only(self):
        local = {"nodes": [node(1, "本机改", updated="2026-12-20 11:00:00")], "contents": {"1": rec("L")}}
        remote = {"nodes": [node(1, "旧名"), node(2, "电脑新增")],
                  "contents": {"1": rec("B"), "2": rec("R")}}
        base = {"nodes": [node(1, "旧名")], "contents": {"1": rec("B")}}
        out, stats = merge(local, remote, base)
        by = {n["id"]: n for n in out["nodes"]}
        self.assertEqual(by[1]["name"], "本机改")
        self.assertEqual(by[2]["name"], "电脑新增")
        self.assertEqual(out["contents"]["1"]["c"], "L")
        self.assertEqual(out["contents"]["2"]["c"], "R")
        self.assertEqual(stats["added"], 1)
        self.assertEqual(stats["updated"], 0, "stats 是相对本机的变化量：本机侧本来就是这个值")

    def test_both_changed_newest_wins(self):
        local = {"nodes": [node(1, "本机", updated="2026-12-20 10:00:00")],
                 "contents": {"1": rec("L", "2026-12-20 10:00:00")}}
        remote = {"nodes": [node(1, "电脑", updated="2026-12-20 12:00:00")],
                  "contents": {"1": rec("R", "2026-12-20 12:00:00")}}
        base = {"nodes": [node(1, "原", updated="2026-12-19 09:00:00")],
                "contents": {"1": rec("O", "2026-12-19 09:00:00")}}
        out, stats = merge(local, remote, base)
        self.assertEqual(out["nodes"][0]["name"], "电脑")
        self.assertEqual(out["contents"]["1"]["c"], "R")
        self.assertEqual(stats["conflicts"], 1)

    def test_delete_propagates_but_edited_resurrects(self):
        base = {"nodes": [node(1, "一"), node(2, "二")], "contents": {"1": rec("a"), "2": rec("b")}}
        local = {"nodes": [node(1, "一")], "contents": {"1": rec("a")}}          # 本机删了 2
        remote = {"nodes": [node(1, "一"), node(2, "二改", updated="2026-12-20 12:00:00")],
                  "contents": {"1": rec("a"), "2": rec("b2", "2026-12-20 12:00:00")}}
        out, stats = merge(local, remote, base)
        ids = [n["id"] for n in out["nodes"]]
        self.assertIn(2, ids, "对端改过的节点不能被本机的旧删除吞掉")
        self.assertEqual(out["contents"]["2"]["c"], "b2")
        self.assertGreaterEqual(stats["conflicts"], 1)

    def test_delete_unchanged_propagates(self):
        base = {"nodes": [node(1, "一"), node(2, "二")], "contents": {"1": rec("a"), "2": rec("b")}}
        local = {"nodes": [node(1, "一")], "contents": {"1": rec("a")}}
        remote = {"nodes": [node(1, "一"), node(2, "二")], "contents": {"1": rec("a"), "2": rec("b")}}
        out, stats = merge(local, remote, base)
        self.assertEqual([n["id"] for n in out["nodes"]], [1])
        self.assertEqual(stats["deleted"], 0)

    def test_parallel_new_nodes_same_id_remap_remote(self):
        base = {"nodes": [node(1, "根")], "contents": {"1": rec("根")}}
        local = {"nodes": [node(1, "根"), node(2, "手机新", created="2026-12-20 09:00:00")],
                 "contents": {"1": rec("根"), "2": rec("手机正文")}}
        remote = {"nodes": [node(1, "根"), node(2, "电脑新", created="2026-12-20 08:00:00")],
                  "contents": {"1": rec("根"), "2": rec("电脑正文")}}
        out, stats = merge(local, remote, base)
        names = sorted(n["name"] for n in out["nodes"])
        self.assertEqual(names, ["手机新", "根", "电脑新"])
        self.assertEqual(stats["remapped"], 1)
        ids = [n["id"] for n in out["nodes"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(out["contents"]), 3)

    def test_remap_fixes_parent_and_refs(self):
        base = {"nodes": [], "contents": {}}
        local = {"nodes": [node(1, "手机父", created="2026-12-20 09:00:00")], "contents": {"1": rec("a")}}
        remote = {"nodes": [node(1, "电脑父", created="2026-12-20 08:00:00"),
                            node(2, "子", parent=1, created="2026-12-20 08:01:00")],
                  "contents": {"1": rec("r"), "2": rec("c")}}
        out, stats = merge(local, remote, base)
        moved = [n for n in out["nodes"] if n["name"] == "电脑父"][0]
        child = [n for n in out["nodes"] if n["name"] == "子"][0]
        self.assertNotEqual(moved["id"], 1)
        self.assertEqual(child["parent_id"], moved["id"])


class TestSyncMergeSafety(unittest.TestCase):
    def test_parallel_new_same_id_same_second_keeps_both(self):
        base = {"device_id": "devB", "nodes": [node(1, "根", updated="2026-12-01 00:00:00")],
                "contents": {"1": rec("根", "2026-12-01 00:00:00")}}
        local = {"device_id": "devA", "nodes": [node(1, "根", updated="2026-12-01 00:00:00"),
                                               node(2, "同名", created="2026-12-20 09:00:00",
                                                    updated="2026-12-20 09:00:00")],
                 "contents": {"1": rec("根", "2026-12-01 00:00:00"), "2": rec("手机正文", "2026-12-20 09:00:00")}}
        remote = {"device_id": "devB", "nodes": [node(1, "根", updated="2026-12-01 00:00:00"),
                                                node(2, "同名", created="2026-12-20 09:00:00",
                                                     updated="2026-12-20 09:00:00")],
                  "contents": {"1": rec("根", "2026-12-01 00:00:00"), "2": rec("电脑正文", "2026-12-20 09:00:00")}}
        out, stats = merge(local, remote, base)
        self.assertEqual(stats["remapped"], 1)
        self.assertEqual(len(out["nodes"]), 3)
        self.assertEqual(sorted(r["c"] for r in out["contents"].values()), sorted(["手机正文", "根", "电脑正文"]))

    def test_collision_result_symmetric_with_device_ids(self):
        base = {"device_id": "devB", "nodes": [node(1, "根")], "contents": {"1": rec("根")}}
        local = {"device_id": "devA", "nodes": [node(1, "根"), node(2, "手机新", created="2026-12-20 09:00:00")],
                 "contents": {"1": rec("根"), "2": rec("L")}}
        remote = {"device_id": "devB", "nodes": [node(1, "根"), node(2, "电脑新", created="2026-12-20 08:00:00")],
                  "contents": {"1": rec("根"), "2": rec("R")}}
        out1, _ = merge(local, remote, base)
        out2, _ = merge(remote, local, base)
        sig = lambda o: sorted((n["id"], n["name"], o["contents"].get(str(n["id"]), {}).get("c")) for n in o["nodes"])
        self.assertEqual(sig(out1), sig(out2))

    def test_tie_timestamp_conflict_symmetric(self):
        base = {"nodes": [node(1, "原", updated="2026-12-19 09:00:00")], "contents": {"1": rec("O", "2026-12-19 09:00:00")}}
        local = {"device_id": "devA", "nodes": [node(1, "甲", updated="2026-12-20 10:00:00")],
                 "contents": {"1": rec("A", "2026-12-20 10:00:00")}}
        remote = {"device_id": "devB", "nodes": [node(1, "乙", updated="2026-12-20 10:00:00")],
                  "contents": {"1": rec("B", "2026-12-20 10:00:00")}}
        out1, _ = merge(local, remote, base)
        out2, _ = merge(remote, local, base)
        self.assertEqual(out1["nodes"][0]["name"], out2["nodes"][0]["name"])
        self.assertEqual(out1["contents"]["1"]["c"], out2["contents"]["1"]["c"])

    def test_id_reused_after_both_deleted_old_keeps_both_new(self):
        base = {"nodes": [node(1, "根"), node(2, "旧", created="2026-12-01 00:00:00")],
                "contents": {"1": rec("根"), "2": rec("旧正文")}}
        local = {"device_id": "devA", "nodes": [node(1, "根"), node(2, "手机新", created="2026-12-20 09:00:00",
                                                      updated="2026-12-20 09:00:00")],
                 "contents": {"1": rec("根"), "2": rec("新A", "2026-12-20 09:00:00")}}
        remote = {"device_id": "devB", "nodes": [node(1, "根"), node(2, "电脑新", created="2026-12-20 10:00:00",
                                                       updated="2026-12-20 10:00:00")],
                  "contents": {"1": rec("根"), "2": rec("新B", "2026-12-20 10:00:00")}}
        out, stats = merge(local, remote, base)
        self.assertEqual(stats["remapped"], 1)
        texts = sorted(r["c"] for r in out["contents"].values())
        self.assertEqual(texts, ["新A", "新B", "根"])
        self.assertNotIn("旧正文", texts)
        self.assertEqual(len({n["id"] for n in out["nodes"]}), 3)

    def test_one_side_reuses_id_other_edits_old_both_survive(self):
        base = {"nodes": [node(1, "根"), node(2, "旧", created="2026-12-01 00:00:00")],
                "contents": {"1": rec("根"), "2": rec("旧正文")}}
        local = {"device_id": "devA", "nodes": [node(1, "根"), node(2, "手机新", created="2026-12-20 09:00:00",
                                                      updated="2026-12-20 09:00:00")],
                 "contents": {"1": rec("根"), "2": rec("新A", "2026-12-20 09:00:00")}}
        remote = {"device_id": "devB", "nodes": [node(1, "根"), node(2, "旧改", created="2026-12-01 00:00:00",
                                                        updated="2026-12-20 12:00:00")],
                  "contents": {"1": rec("根"), "2": rec("旧改正文", "2026-12-20 12:00:00")}}
        out, stats = merge(local, remote, base)
        self.assertEqual(stats["remapped"], 1)
        names = sorted(n["name"] for n in out["nodes"])
        self.assertEqual(names, sorted(["手机新", "根", "旧改"]))
        texts = sorted(r["c"] for r in out["contents"].values())
        self.assertEqual(texts, ["新A", "旧改正文", "根"])

    def test_orphan_child_reparented_to_root_not_dropped(self):
        base = {"nodes": [node(1, "根"), node(2, "父", parent=1), node(3, "原孩", parent=2)],
                "contents": {"1": rec("根"), "2": rec("父"), "3": rec("原孩")}}
        local = {"device_id": "devA", "nodes": [node(1, "根")], "contents": {"1": rec("根")}}
        remote = {"device_id": "devB", "nodes": [node(1, "根"), node(2, "父", parent=1),
                                                node(3, "原孩", parent=2),
                                                node(4, "新孩", parent=2, created="2026-12-20 12:00:00",
                                                     updated="2026-12-20 12:00:00")],
                  "contents": {"1": rec("根"), "2": rec("父"), "3": rec("原孩"), "4": rec("新孩正文")}}
        out, _ = merge(local, remote, base)
        by = {n["id"]: n for n in out["nodes"]}
        self.assertIn(4, by)
        self.assertIsNone(by[4]["parent_id"], "父节点被删后，新孩子应挂回根层而不是悬空或丢失")
        self.assertEqual(out["contents"]["4"]["c"], "新孩正文")

    def test_empty_base_same_second_same_name_independent_nodes_keep_both(self):
        local = {"device_id": "devA", "nodes": [node(1, "同名", created="2026-12-20 09:00:00",
                                                     updated="2026-12-20 09:00:00")],
                 "contents": {"1": rec("A", "2026-12-20 09:00:00")}}
        remote = {"device_id": "devB", "nodes": [node(1, "同名", created="2026-12-20 09:00:00",
                                                      updated="2026-12-20 09:00:00")],
                  "contents": {"1": rec("B", "2026-12-20 09:00:00")}}
        out, stats = merge(local, remote, {})
        self.assertEqual(stats["remapped"], 1)
        self.assertEqual(sorted(r["c"] for r in out["contents"].values()), ["A", "B"])

    def test_empty_base_single_edited_shared_node_not_duplicated(self):
        local = {"device_id": "devA", "nodes": [node(1, "同篇", created="2026-12-01 00:00:00",
                                                     updated="2026-12-20 10:00:00")],
                 "contents": {"1": rec("手机改", "2026-12-20 10:00:00")}}
        remote = {"device_id": "devB", "nodes": [node(1, "同篇", created="2026-12-01 00:00:00",
                                                      updated="2026-12-01 00:00:00")],
                  "contents": {"1": rec("旧", "2026-12-01 00:00:00")}}
        out, stats = merge(local, remote, {})
        self.assertEqual(stats["remapped"], 0)
        self.assertEqual(len(out["nodes"]), 1)
        self.assertEqual(out["contents"]["1"]["c"], "手机改")


if __name__ == "__main__":
    unittest.main()
