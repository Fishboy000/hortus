# -*- coding: utf-8 -*-
"""园丁屏蔽节点：配置清洗、范围差集、层级漏检与间接泄漏面。

黑名单与工作范围白名单叠加：最终可见 = 工作范围 ∩ (全库 − 屏蔽子树)。
重点钉住两个曾经会漏的口径：树只在根层判 allowed、引用预览不带 allowed。
"""
import sys
import tempfile
import unittest
from pathlib import Path

base = sys.argv[1] if len(sys.argv) > 1 else ""
if base:
    sys.path.insert(0, base)

from app.config import CONFIG                                    # noqa: E402
from app.core.gardener_read import ref_preview                   # noqa: E402
from app.core.tree import build_children_map, build_index        # noqa: E402
from app.data.ai_store import AiConfigStore                      # noqa: E402
from app.services.gardener_service import GardenerService        # noqa: E402
from app.services.tag_service import TagService                  # noqa: E402


class _Node:
    def __init__(self, nid, name, parent=None, tags=()):
        self.id, self.name, self.parent_id = nid, name, parent
        self.type, self.tags = "note", list(tags)
        self.referenced_node_ids = []
        self.is_encrypted, self.attachment_ids = False, []
        self.is_starred, self.order = False, 0


class _Repo:
    def __init__(self, nodes):
        self._nodes = nodes

    def all(self):
        return self._nodes


class _NodeSvc:
    def __init__(self, nodes):
        self.nodes = _Repo(nodes)


class _Deps:
    def __init__(self, nodes):
        self.node_service = _NodeSvc(nodes)
        self.attachments = None

    @property
    def repo(self):
        return self.node_service.nodes


def _service(nodes, blocked=()):
    return GardenerService(_Deps(nodes), None, None, lambda: list(blocked))


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AiConfigStore(Path(self.tmp.name) / "ai_config.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_array_survives_save_as_array(self):
        self.store.save({"blocked_node_ids": [3, 7, 3, "11"]})
        self.assertEqual(self.store.load()["blocked_node_ids"], [3, 7, 11])
        self.assertEqual(self.store.blocked(), [3, 7, 11])

    def test_dirty_values_dropped(self):
        self.store.save({"blocked_node_ids": [0, -1, True, "abc", 2.5, "9", None]})
        self.assertEqual(self.store.blocked(), [9])

    def test_cap_honors_config(self):
        self.store.save({"blocked_node_ids": list(range(1, CONFIG["ai_scope_max_ids"] + 30))})
        self.assertEqual(len(self.store.blocked()), CONFIG["ai_scope_max_ids"])

    def test_scalar_keys_still_stringified(self):
        self.store.save({"model": "deepseek-chat", "blocked_node_ids": [1]})
        data = self.store.load()
        self.assertEqual(data["model"], "deepseek-chat")
        self.assertIsInstance(data["blocked_node_ids"], list)

    def test_public_exposes_ids_but_not_key(self):
        self.store.save({"api_key": "sk-secret", "blocked_node_ids": [4]})
        out = self.store.public({"base_url": "u", "model": "m"})
        self.assertEqual(out["blocked_node_ids"], [4])
        self.assertNotIn("sk-secret", str(out))


class TestResolveScope(unittest.TestCase):
    def setUp(self):
        # P(1) → C(2) → G(3)，另有 X(4)
        self.nodes = [_Node(1, "P"), _Node(2, "C", 1),
                      _Node(3, "G", 2), _Node(4, "X")]

    def test_all_scope_with_blocked_becomes_explicit_set(self):
        allowed, text = _service(self.nodes, [2]).resolve_scope({"mode": "all"})
        self.assertEqual(allowed, {1, 4})
        self.assertIn("可查", text)

    def test_blocking_folder_removes_whole_subtree(self):
        allowed, _ = _service(self.nodes, [1]).resolve_scope({"mode": "all"})
        self.assertEqual(allowed, {4})

    def test_blacklist_wins_over_work_scope(self):
        # 工作范围选中 P 整棵子树（1,2,3），黑名单屏蔽 C 子树（2,3）
        allowed, _ = _service(self.nodes, [2]).resolve_scope(
            {"mode": "custom", "ids": [1]})
        self.assertEqual(allowed, {1})

    def test_no_blocked_keeps_none_for_all(self):
        allowed, text = _service(self.nodes).resolve_scope({"mode": "all"})
        self.assertIsNone(allowed)
        self.assertIn("全库", text)

    def test_stale_id_is_ignored(self):
        allowed, _ = _service(self.nodes, [999]).resolve_scope({"mode": "all"})
        self.assertEqual(allowed, {1, 2, 3, 4})

    def test_dirty_blocked_ids_ignored(self):
        allowed, _ = _service(self.nodes, ["abc", 0, 3]).resolve_scope({"mode": "all"})
        self.assertEqual(allowed, {1, 2, 4})


class TestDeepFilter(unittest.TestCase):
    """深层屏蔽：挂在可见父节点下的屏蔽节点不能从缝里漏出来。"""

    def setUp(self):
        self.nodes = [_Node(1, "P"), _Node(2, "C", 1),
                      _Node(3, "G", 2), _Node(4, "X", 1)]
        self.allowed = {1, 4}          # C(2) 连同子树 G(3) 被屏蔽

    def test_tree_rows_skip_deep_blocked(self):
        from app.core.gardener_read import walk_tree, count_rows
        index = build_index(self.nodes)
        walker = {"groups": build_children_map(self.nodes), "index": index,
                  "depth": 3, "allowed": self.allowed, "rows": [], "total": 0,
                  "texts": {}, "counts": {}, "max_rows": 1000}
        walk_tree(walker, 1, 0)
        self.assertEqual({r["id"] for r in walker["rows"]}, {4})
        self.assertEqual(count_rows(walker, 1), 1)

    def test_ref_preview_hides_blocked_name(self):
        node = _Node(9, "R")
        node.referenced_node_ids = [2, 4, 3, 999]
        index = build_index(self.nodes + [node])
        shown, more, dangling = ref_preview(node, index, 10, self.allowed)
        self.assertEqual(shown, [{"id": 4, "name": "X"}])
        self.assertEqual(dangling, 3)      # 2、3 范围外，999 已删

    def test_ref_preview_invariant_without_scope(self):
        node = _Node(9, "R")
        node.referenced_node_ids = [2, 4, 3, 999]
        index = build_index(self.nodes + [node])
        shown, more, dangling = ref_preview(node, index, 1, None)
        self.assertEqual(len(shown) + more + dangling, 4)

    def test_tag_counts_skip_blocked(self):
        nodes = [_Node(1, "P", tags=["公开"]),
                 _Node(2, "C", 1, tags=["秘密"]),
                 _Node(3, "G", 2, tags=["秘密"])]
        svc = TagService(_Repo(nodes))
        self.assertEqual(svc.counts(), {"公开": 1, "秘密": 2})
        self.assertEqual(svc.counts({1}), {"公开": 1})


class TestFrontendWiring(unittest.TestCase):
    """设置面板的 DOM id 与 JS 接线：少一个就是「点了没反应」的静默故障。"""

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parent.parent
        cls.dom = (root / "web/js/components/gardener-dom.js").read_text(encoding="utf-8")
        cls.scope = (root / "web/js/components/gardener-scope.js").read_text(encoding="utf-8")
        cls.css = (root / "web/css/gardener-config.css").read_text(encoding="utf-8")

    def test_blocked_button_is_in_dom_and_wired(self):
        self.assertIn("id=\"gdBlocked\"", self.dom)
        self.assertIn("id=\"gdBlockedCount\"", self.dom)
        self.assertIn("dom.blocked.addEventListener('click'", self.dom)
        self.assertIn("K.scope.openBlockedPicker()", self.dom)

    def test_scope_exports_picker_and_saves_ids(self):
        self.assertIn("openBlockedPicker,", self.scope)
        self.assertIn("openScopePicker({", self.scope)
        self.assertIn("blocked_node_ids: blockedDraft.slice()", self.scope)
        self.assertIn("model.blocked_node_ids", self.scope)   # 回填已存名单

    def test_styles_exist(self):
        self.assertIn(".gd-blocked", self.css)
        self.assertIn(".gd-hint", self.css)


if __name__ == "__main__":
    unittest.main()
