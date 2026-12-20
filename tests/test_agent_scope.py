"""外部 agent 的持久范围（纯函数 + AgentScope + 带范围的 IngestService）。

守四件事：
1. 空范围 = 全拒绝，不是「全库」；写权限必须包含读权限。
2. `agent_tree` 无参返回「范围合成根」，每个节点带 writable，agent 才知道落笔处。
3. 越界读 / 写 / 删都报 AGENT_OUT_OF_SCOPE；范围根不能删；覆盖、删除各有总开关。
4. 删除只到回收站；`trash_list` 只列碰到可读范围的条目。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core.agent_scope import AGENT_DEFAULTS, normalize_policy
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.agent_scope import AgentScope
from app.services.ingest_service import IngestGuards, IngestService, NoteSpec, TreeQuery
from app.services.node_service import NodeService


class _Settings:
    def __init__(self, policy=None):
        self.policy = policy if policy is not None else dict(AGENT_DEFAULTS)

    def read(self):
        return {"settings": {"agent": self.policy}}


class _Attachments:
    def __init__(self):
        self._entries = []
        self.deleted = []
        self.imported = []

    def index_by_id(self) -> dict:
        return {}

    def entries(self) -> list:
        return self._entries

    def total(self) -> int:
        return len(self._entries)

    def node_attachments(self, node_id):
        return [e for e in self._entries if e.get("node_id") == node_id]

    def import_file(self, node_id, source, name=""):
        self.imported.append((node_id, source, name))
        return {"id": f"att_{len(self.imported)}", "name": name or Path(source).name,
                "rel": f"{node_id}/{name or Path(source).name}"}

    def delete(self, att_id):
        self.deleted.append(att_id)
        return {"removed": [att_id], "recycled": True}


class _Trash:
    def __init__(self):
        self.allowed = "unset"

    def list_entries(self, allowed=None):
        self.allowed = allowed
        return {"total": 0, "items": []}


class _Audit:
    def __init__(self):
        self.rows = []

    def record(self, action, **fields):
        self.rows.append({"action": action, **fields})


class Base(unittest.TestCase):
    policy = {"scopes": [], "allow_overwrite": False, "allow_delete": False}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        garden = root / "garden.json"
        contents = root / "node_contents.json"
        atomic_write(garden, {"nodes": [], "trash": []})
        atomic_write(contents, {})
        self.store = GardenStore(garden, contents)
        self.store.load()
        self.att = _Attachments()
        self.node_service = NodeService(NodeRepo(self.store), ContentRepo(self.store),
                                        self.att)
        self.root = self.node_service.create_node(name="范围根", parent_id=None,
                                                 node_type="folder")["id"]
        self.child = self.node_service.create_node(name="子笔记", parent_id=self.root,
                                                   node_type="note")["id"]
        self.outside = self.node_service.create_node(name="范围外", parent_id=None,
                                                     node_type="folder")["id"]
        self.settings = _Settings(self._policy())
        self.scope = AgentScope(self.settings, self.node_service)
        self.trash = _Trash()
        self.audit = _Audit()
        self.svc = IngestService(self.node_service, self.att, self.att,
                                 guards=IngestGuards(scope=self.scope, trash=self.trash,
                                                     audit=self.audit))

    def _policy(self):
        return {"scopes": [{"id": self.root, "read": True, "write": True}],
                "allow_overwrite": False, "allow_delete": False}

    def tearDown(self):
        self.tmp.cleanup()

    def _spec(self, **kw):
        kw.setdefault("name", "外部写入")
        kw.setdefault("parent_id", self.root)
        return NoteSpec(**kw)


class TestNormalize(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(normalize_policy(None),
                         {"scopes": [], "allow_overwrite": False, "allow_delete": False})

    def test_write_promotes_read_and_off_row_dropped(self):
        got = normalize_policy({"scopes": [
            {"id": 3, "read": False, "write": True},
            {"id": 4, "read": False, "write": False},
        ]})
        self.assertEqual(got["scopes"], [{"id": 3, "read": True, "write": True}])

    def test_duplicate_and_bad_id_rejected(self):
        for bad in (
            {"scopes": [{"id": 3}, {"id": 3}]},
            {"scopes": [{"id": True}]},
            {"scopes": [{"id": 0}]},
            {"scopes": [{"id": "3"}]},
            {"scopes": "x"},
            {"allow_delete": 1},
            {"nope": 1},
        ):
            with self.assertRaises(AppError):
                normalize_policy(bad)


class TestScopeBody(Base):
    def test_empty_scope_blocks_all(self):
        self.settings.policy = dict(AGENT_DEFAULTS)
        self.assertEqual(self.svc.tree(TreeQuery())["items"], [])
        with self.assertRaises(AppError) as ctx:
            self.svc.upsert(self._spec())
        self.assertEqual(ctx.exception.code, "AGENT_OUT_OF_SCOPE")
        with self.assertRaises(AppError):
            self.svc.note_get(self.root)

    def test_tree_is_synthetic_scope_root(self):
        data = self.svc.tree(TreeQuery(folders_only=False))
        self.assertIsNone(data["parent"])
        self.assertEqual(len(data["items"]), 1)
        root = data["items"][0]
        self.assertEqual(root["id"], self.root)
        self.assertTrue(root["scope_root"])
        self.assertTrue(root["writable"])
        self.assertEqual(root["children"][0]["id"], self.child)
        self.assertTrue(root["children"][0]["writable"])

    def test_tree_dedupes_nested_scope_root(self):
        """父目录已在范围里时，子目录再选一次不能作为第二个顶层重复出现。"""
        self.settings.policy = {
            "scopes": [{"id": self.root, "read": True, "write": True},
                       {"id": self.child, "read": True, "write": False}],
            "allow_overwrite": False, "allow_delete": False,
        }
        data = self.svc.tree(TreeQuery(folders_only=False))
        self.assertEqual([item["id"] for item in data["items"]], [self.root])

    def test_tree_under_outside_is_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.tree(TreeQuery(under=self.outside))
        self.assertEqual(ctx.exception.code, "AGENT_OUT_OF_SCOPE")

    def test_note_get_inside_and_outside(self):
        self.assertEqual(self.svc.note_get(self.child)["node"]["id"], self.child)
        with self.assertRaises(AppError) as ctx:
            self.svc.note_get(self.outside)
        self.assertEqual(ctx.exception.code, "AGENT_OUT_OF_SCOPE")

    def test_upsert_inside_and_outside(self):
        out = self.svc.upsert(self._spec(content="合规正文"))
        self.assertEqual(out["parent_id"], self.root)
        self.assertEqual(self.svc.note_get(out["id"])["content"], "合规正文")
        with self.assertRaises(AppError) as ctx:
            self.svc.upsert(self._spec(name="越界", parent_id=self.outside))
        self.assertEqual(ctx.exception.code, "AGENT_OUT_OF_SCOPE")

    def test_root_write_without_parent_is_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.upsert(self._spec(parent_id=None))
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_overwrite_switch(self):
        self.svc.upsert(self._spec(content="旧"))
        with self.assertRaises(AppError) as ctx:
            self.svc.upsert(self._spec(content="新", reuse=True))
        self.assertEqual(ctx.exception.code, "AGENT_OVERWRITE_DENIED")
        self.settings.policy["allow_overwrite"] = True
        out = self.svc.upsert(self._spec(content="新", reuse=True))
        self.assertTrue(out["reused"])
        self.assertEqual(self.svc.note_get(out["id"])["content"], "新")

    def test_delete_gate_and_root_protection(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.delete_node(self.root)
        self.assertEqual(ctx.exception.code, "AGENT_SCOPE_ROOT")
        with self.assertRaises(AppError) as ctx:
            self.svc.delete_node(self.child)
        self.assertEqual(ctx.exception.code, "AGENT_DELETE_DENIED")
        self.settings.policy["allow_delete"] = True
        out = self.svc.delete_node(self.child, dry_run=False)
        self.assertTrue(out["trash"])
        self.assertNotIn(self.child, [n.id for n in self.node_service.nodes.all()])

    def test_attachment_scope_and_delete_gate(self):
        with self.assertRaises(AppError):
            self.svc.import_attachment(self.outside, "a.txt")
        got = self.svc.import_attachment(self.root, "a.txt")
        self.assertEqual(got["node_id"], self.root)
        self.att._entries = [{"id": "att_1", "original_name": "a.txt",
                              "relative_path": "范围根/a.txt", "node_id": self.root}]
        with self.assertRaises(AppError) as ctx:
            self.svc.delete_attachment("att_1", dry_run=True)
        self.assertEqual(ctx.exception.code, "AGENT_DELETE_DENIED")
        self.settings.policy["allow_delete"] = True
        out = self.svc.delete_attachment("att_1", dry_run=True)
        self.assertTrue(out["dry_run"])

    def test_trash_list_passes_read_scope(self):
        self.svc.trash_list()
        self.assertIn(self.root, self.trash.allowed)
        self.assertIn(self.child, self.trash.allowed)
        self.assertNotIn(self.outside, self.trash.allowed)

    def test_audit_records_writes(self):
        out = self.svc.upsert(self._spec())
        self.assertEqual(self.audit.rows[-1]["action"], "upsert")
        self.assertEqual(self.audit.rows[-1]["id"], out["id"])
        self.svc.import_attachment(self.root, "a.txt")
        self.assertEqual(self.audit.rows[-1]["action"], "attach")


class TestReferenceScope(Base):
    """引用节点（右键「引用」，referenced_node_ids）= 语义上的子节点。

    范围根 引用了未授权区里的 被引目录；被引目录自带真实子笔记，并再引用一层。
    引用目标及其子树按子节点对待：可见、可读、可写、可删（受同一套闸门管），
    但它原本所在的未授权区旁支 / 祖先仍然拒绝。只经引用可见的节点，path 与
    parent_id 走引用方名下的映射位置，不暴露范围外的真实祖先。
    """

    def setUp(self):
        super().setUp()
        ns = self.node_service
        self.far = ns.create_node(name="未授权区", parent_id=self.outside,
                                  node_type="folder")["id"]
        self.sibling = ns.create_node(name="未授权旁支", parent_id=self.far,
                                      node_type="note")["id"]
        self.ref = ns.create_node(name="被引目录", parent_id=self.far,
                                  node_type="folder")["id"]
        self.ref_child = ns.create_node(name="被引子笔记", parent_id=self.ref,
                                        node_type="note")["id"]
        self.ref_far = ns.create_node(name="更深一层", parent_id=None,
                                      node_type="note")["id"]
        ns.save_content(self.ref, "被引正文")
        ns.save_content(self.ref_child, "被引子笔记正文")
        ns.nodes.get(self.root).referenced_node_ids = [self.ref]
        ns.nodes.get(self.ref).referenced_node_ids = [self.ref_far]

    def test_tree_shows_ref_child_with_virtual_path(self):
        data = self.svc.tree(TreeQuery(folders_only=False))
        root_item = data["items"][0]
        self.assertEqual([c["id"] for c in root_item["children"]], [self.child, self.ref])
        ref_item = root_item["children"][1]
        self.assertEqual(ref_item["via"], "ref")
        self.assertEqual(ref_item["path"], "范围根 / 被引目录")
        self.assertTrue(ref_item["writable"])
        self.assertEqual(ref_item["children_count"], 2)   # 真实子项 + 它自己的引用
        self.assertEqual(ref_item["notes_count"], 2)

    def test_read_ref_and_its_subtree(self):
        got = self.svc.note_get(self.ref)
        self.assertEqual(got["content"], "被引正文")
        self.assertEqual(got["node"]["parent_id"], self.root)
        self.assertEqual([p["name"] for p in got["path"]], ["范围根", "被引目录"])
        child = self.svc.note_get(self.ref_child)
        self.assertEqual(child["content"], "被引子笔记正文")
        self.assertEqual([p["name"] for p in child["path"]],
                         ["范围根", "被引目录", "被引子笔记"])
        deep = self.svc.note_get(self.ref_far)              # 多层引用也进范围
        self.assertEqual([p["name"] for p in deep["path"]],
                         ["范围根", "被引目录", "更深一层"])

    def test_untouched_neighbourhood_stays_blocked(self):
        for nid in (self.outside, self.far, self.sibling):
            with self.assertRaises(AppError) as ctx:
                self.svc.note_get(nid)
            self.assertEqual(ctx.exception.code, "AGENT_OUT_OF_SCOPE")
        with self.assertRaises(AppError) as ctx:
            self.svc.tree(TreeQuery(under=self.far))
        self.assertEqual(ctx.exception.code, "AGENT_OUT_OF_SCOPE")

    def test_tree_under_ref_and_virtual_path_lookup(self):
        view = self.svc.tree(TreeQuery(under=self.ref, folders_only=False))
        self.assertEqual(view["parent"]["path"], "范围根 / 被引目录")
        self.assertEqual([i["id"] for i in view["items"]], [self.ref_child, self.ref_far])
        self.assertEqual(view["items"][1]["via"], "ref")
        self.assertEqual(view["items"][1]["path"], "范围根 / 被引目录 / 更深一层")
        found = self.svc.tree(TreeQuery(path="范围根/被引目录/被引子笔记"))
        self.assertEqual(found["parent"]["id"], self.ref_child)

    def test_write_through_ref_is_scope_gated(self):
        self.settings.policy = {
            "scopes": [{"id": self.root, "read": True, "write": False}],
            "allow_overwrite": False, "allow_delete": False,
        }
        with self.assertRaises(AppError) as ctx:
            self.svc.upsert(self._spec(name="经引用写入", parent_id=self.ref))
        self.assertEqual(ctx.exception.code, "AGENT_OUT_OF_SCOPE")
        with self.assertRaises(AppError) as ctx:
            self.svc.import_attachment(self.ref, "a.txt")
        self.assertEqual(ctx.exception.code, "AGENT_OUT_OF_SCOPE")
        self.assertTrue(self.svc.tree(TreeQuery(folders_only=False))["items"][0]
                        ["children"][1].get("writable") is False)
        self.settings.policy = self._policy()
        out = self.svc.upsert(self._spec(name="经引用写入", parent_id=self.ref,
                                         content="经引用写入的正文"))
        self.assertEqual(out["parent_id"], self.ref)
        self.assertEqual(out["path"], "范围根 / 被引目录 / 经引用写入")
        self.assertEqual(self.svc.note_get(out["id"])["content"], "经引用写入的正文")

    def test_delete_ref_node_needs_gate_and_unmaps(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.delete_node(self.ref)
        self.assertEqual(ctx.exception.code, "AGENT_DELETE_DENIED")
        self.settings.policy["allow_delete"] = True
        preview = self.svc.delete_node(self.ref, dry_run=True)
        self.assertEqual(preview["path"], "范围根 / 被引目录")
        self.assertEqual(preview["removed_count"], 2)        # 被引目录 + 真实子笔记
        self.svc.delete_node(self.ref, dry_run=False)
        left = {n.id for n in self.node_service.nodes.all()}
        self.assertNotIn(self.ref, left)
        self.assertNotIn(self.ref_child, left)
        self.assertIn(self.ref_far, left)                    # 它的引用不被连带删
        self.assertEqual(self.node_service.nodes.get(self.root).referenced_node_ids, [])

    def test_delete_holder_keeps_referenced_original(self):
        """删掉引用方（范围根下的子项）只是摘掉映射，被引的原件不动。"""
        ns = self.node_service
        ns.nodes.get(self.root).referenced_node_ids = []
        ns.nodes.get(self.child).referenced_node_ids = [self.ref]
        self.settings.policy["allow_delete"] = True
        out = self.svc.delete_node(self.child, dry_run=False)
        self.assertEqual(out["path"], "范围根 / 子笔记")
        left = {n.id for n in ns.nodes.all()}
        self.assertNotIn(self.child, left)
        self.assertIn(self.ref, left)
        self.assertIn(self.ref_child, left)

    def test_tree_path_must_be_visible_route(self):
        """引用路径（挂在引用方名下）认；真实位置在未授权区，拼真实路径不算。"""
        got = self.svc.tree(TreeQuery(path="范围根/被引目录/被引子笔记"))
        self.assertEqual(got["parent"]["id"], self.ref_child)
        self.assertEqual(self.svc.tree(TreeQuery(path="范围根/子笔记"))["parent"]["id"], self.child)
        for bad in ("范围外/未授权区/被引目录", "范围外/未授权区/被引目录/被引子笔记"):
            with self.assertRaises(AppError) as ctx:
                self.svc.tree(TreeQuery(path=bad))
            self.assertEqual(ctx.exception.code, "NODE_NOT_FOUND")

    def test_path_through_any_visible_holder(self):
        """同一节点被两个可见引用方挂着时，两条来路都认，条目 path 跟着所在层走。"""
        ns = self.node_service
        other = ns.create_node(name="第二引用方", parent_id=None, node_type="folder")["id"]
        ns.nodes.get(other).referenced_node_ids = [self.ref]
        self.settings.policy = {
            "scopes": [{"id": self.root, "read": True, "write": True},
                       {"id": other, "read": True, "write": False}],
            "allow_overwrite": False, "allow_delete": False,
        }
        got = self.svc.tree(TreeQuery(path="第二引用方/被引目录/被引子笔记"))
        self.assertEqual(got["parent"]["id"], self.ref_child)
        sub = self.svc.tree(TreeQuery(under=other, folders_only=False))
        self.assertEqual(sub["items"][0]["id"], self.ref)
        self.assertEqual(sub["items"][0]["path"], "第二引用方 / 被引目录")
        first = next(c for c in sub["items"][0]["children"] if c["id"] == self.ref_child)
        self.assertEqual(first["path"], "第二引用方 / 被引目录 / 被引子笔记")

    def test_depth_one_and_folders_only_with_ref(self):
        view = self.svc.tree(TreeQuery(under=self.root, depth=1, folders_only=True))
        self.assertEqual([i["id"] for i in view["items"]], [self.ref])   # 笔记 child 被滤掉，引用目录留下
        self.assertEqual(view["items"][0]["via"], "ref")
        self.assertTrue(view["items"][0]["has_more"])
        self.assertTrue(view["cut"])
        self.assertTrue(view["parent"]["writable"])

    def test_trash_list_scope_includes_ref_closure(self):
        self.svc.trash_list()
        for nid in (self.ref, self.ref_child, self.ref_far):
            self.assertIn(nid, self.trash.allowed)
        for nid in (self.far, self.sibling):
            self.assertNotIn(nid, self.trash.allowed)

    def test_attachment_and_grandchild_write_through_ref(self):
        out = self.svc.upsert(self._spec(name="更深一篇", parent_id=self.ref_child, content="正文"))
        self.assertEqual(out["parent_id"], self.ref_child)
        self.assertEqual(out["path"], "范围根 / 被引目录 / 被引子笔记 / 更深一篇")
        got = self.svc.import_attachment(self.ref_child, "a.txt")
        self.assertEqual(got["node_id"], self.ref_child)
        self.att._entries = [{"id": "att_9", "original_name": "a.txt",
                              "relative_path": "范围根/被引目录/被引子笔记/a.txt",
                              "node_id": self.ref_child}]
        self.assertEqual([e["id"] for e in self.svc.attachments_of(self.ref_child)["items"]],
                         ["att_9"])

    def test_upsert_same_title_as_ref_does_not_touch_original(self):
        """同父下已有同名引用子项时，新建同名笔记只落在真实子项里，不覆盖被引原件。"""
        out = self.svc.upsert(self._spec(name="被引目录", parent_id=self.root,
                                         content="同名新笔记"))
        self.assertNotEqual(out["id"], self.ref)
        self.assertEqual(self.svc.note_get(self.ref)["content"], "被引正文")
        self.assertEqual(self.node_service.nodes.get(self.ref).parent_id, self.far)

    def test_scope_root_covered_by_ref_closure_is_not_duplicated(self):
        self.settings.policy = {
            "scopes": [{"id": self.root, "read": True, "write": True},
                       {"id": self.ref, "read": True, "write": False}],
            "allow_overwrite": False, "allow_delete": False,
        }
        data = self.svc.tree(TreeQuery(folders_only=False))
        self.assertEqual([item["id"] for item in data["items"]], [self.root])

    def test_mutual_referenced_roots_keep_first_top(self):
        """两个范围根互相引用成环：顶层按范围顺序留第一个，不能两个都判被含住。"""
        ns = self.node_service
        other = ns.create_node(name="互引根", parent_id=None, node_type="folder")["id"]
        ns.nodes.get(other).referenced_node_ids = [self.root]
        ns.nodes.get(self.root).referenced_node_ids = [other]
        self.settings.policy = {
            "scopes": [{"id": self.root, "read": True, "write": True},
                       {"id": other, "read": True, "write": True}],
            "allow_overwrite": False, "allow_delete": False,
        }
        data = self.svc.tree(TreeQuery(folders_only=False))
        self.assertEqual([i["id"] for i in data["items"]], [self.root])
        self.assertEqual(data["total"], len(self.scope.allowed()[1]))
        sub = self.svc.tree(TreeQuery(under=self.root, folders_only=False))
        entry = next(i for i in sub["items"] if i["id"] == other)
        self.assertEqual(entry["via"], "ref")
        self.assertEqual(entry["children_count"], 0)      # 回指 root 的环被掐掉

    def test_stale_scope_root_does_not_inflate_total(self):
        self.settings.policy = {
            "scopes": [{"id": 999999, "read": True, "write": False}],
            "allow_overwrite": False, "allow_delete": False,
        }
        data = self.svc.tree(TreeQuery(folders_only=False))
        self.assertEqual(data["items"], [])
        self.assertEqual(data["total"], 0)

    def test_scope_root_depth_clamped_to_view_max(self):
        ns = self.node_service
        top = ns.create_node(name="深根", parent_id=None, node_type="folder")["id"]
        cur = top
        for i in range(6):
            cur = ns.create_node(name=f"L{i}", parent_id=cur, node_type="folder")["id"]
        self.settings.policy = {
            "scopes": [{"id": top, "read": True, "write": True}],
            "allow_overwrite": False, "allow_delete": False,
        }
        data = self.svc.tree(TreeQuery(depth=10, folders_only=False))
        self.assertEqual(data["depth"], 4)

        def level(item):
            kids = item.get("children") or []
            return 1 + (max(level(k) for k in kids) if kids else 0)

        self.assertEqual(level(data["items"][0]), 4)
        self.assertTrue(data["cut"])

    def test_scope_root_has_more_when_only_notes(self):
        ns = self.node_service
        top = ns.create_node(name="只放笔记", parent_id=None, node_type="folder")["id"]
        ns.create_node(name="里面笔记", parent_id=top, node_type="note")
        self.settings.policy = {
            "scopes": [{"id": top, "read": True, "write": False}],
            "allow_overwrite": False, "allow_delete": False,
        }
        data = self.svc.tree(TreeQuery(depth=1, folders_only=True))
        item = data["items"][0]
        self.assertEqual(item["children_count"], 1)
        self.assertEqual(item["notes_count"], 1)
        self.assertTrue(item["has_more"])                 # 与普通条目的 has_more 口径一致
        self.assertTrue(data["cut"])

    def test_path_with_trailing_newline_name_lookup(self):
        """名字带尾随空白的节点：note_get 给的 path 原样丢回 tree --path 能定位回它。"""
        nid = self.node_service.create_node(name="流星梦\n", parent_id=self.root,
                                            node_type="note")["id"]
        path = " / ".join(p["name"] for p in self.svc.note_get(nid)["path"])
        got = self.svc.tree(TreeQuery(path=path, folders_only=False))
        self.assertEqual(got["parent"]["id"], nid)

    def test_ref_cycle_is_harmless(self):
        self.node_service.nodes.get(self.ref).referenced_node_ids = [self.ref_far, self.root]
        view = self.svc.tree(TreeQuery(under=self.root, depth=4, folders_only=False))
        self.assertEqual(view["parent"]["id"], self.root)
        self.assertEqual(self.svc.note_get(self.ref_child)["content"], "被引子笔记正文")


if __name__ == "__main__":
    unittest.main()