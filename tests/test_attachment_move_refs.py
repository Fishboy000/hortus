"""附件移动时的归属收敛：attachment_ids 必须跟着记录一起挪。

历史数据把归属另记在 `node.attachment_ids` 上，而 `node_attachments()` 认的是
「attachment_ids 含它 **或** 记录 node_id 命中」。只改记录不动引用的话，
源节点的正文附件区重画后它还在——用户看到的就是「拖了没反应」；
目标节点那边也说不清到底归谁。所以 move 之后引用要一并收拢到新归属。
"""

import unittest

from app.errors import AppError
from app.services.attachment_linker import AttachmentLinker
from tests.test_attachment_flow import BaseFlow


class TestMoveRefs(BaseFlow):
    def setUp(self):
        super().setUp()
        self.add_node(1, "甲")
        self.add_node(2, "乙")

    def refs(self, node_id: int, value=None):
        """读（或先写后读）某个节点的 attachment_ids。"""
        for node in self.store.nodes:
            if node.id == node_id:
                if value is not None:
                    node.attachment_ids = list(value)
                return list(node.attachment_ids or [])
        return None

    def test_relocate_shifts_attachment_ids(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.refs(1, ["att_a"])
        self.refs(2, ["att_a"])                       # 旧数据里两边都挂着
        self.ops.move("att_a", 2)
        self.assertEqual(self.refs(1), [])
        self.assertEqual(self.refs(2), ["att_a"])
        self.assertEqual([i["id"] for i in self.svc.node_attachments(1)], [])
        self.assertEqual([i["id"] for i in self.svc.node_attachments(2)], ["att_a"])

    def test_repoint_also_shifts_attachment_ids(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.refs(1, ["att_a"])
        self.ops.move("att_a", 2, "repoint")
        self.assertEqual(self.refs(1), [])
        self.assertEqual(self.refs(2), ["att_a"])

    def test_claims_unowned_attachment(self):
        """node_id 为空、只靠 attachment_ids 挂在节点上的老记录：归到本层 = 补上归属。"""
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=None)
        self.refs(1, ["att_a"])
        self.ops.move("att_a", 1)
        self.assertEqual(self.svc.index_by_id()["att_a"]["node_id"], 1)
        self.assertEqual(self.refs(1), ["att_a"])

    def test_stale_source_node_reference_survives_move(self):
        """移动过的记录（node_id 已更新、source_node_id 还是旧节点）：
        旧节点上后来加的引用不是「旧归属」，再搬一次不能被顺手清掉。"""
        self.add_node(3, "丙")
        self.mkfile("乙/a.jpg")
        entry = self.add_entry("att_a", "乙/a.jpg", node_id=2)
        entry["source_node_id"] = 1
        self.refs(1, ["att_a"])                       # 旧节点上的引用
        self.refs(2, ["att_a"])                       # 主归属自己的清单
        self.ops.move("att_a", 3, "repoint")
        self.assertEqual(self.refs(1), ["att_a"])     # 旧节点的引用保留
        self.assertEqual(self.refs(2), [])            # 原主归属摘干净
        self.assertEqual(self.refs(3), ["att_a"])     # 新归属挂上

    def test_legacy_source_owner_refs_still_shift(self):
        """老记录只在 source_node_id 记归属：移动后旧节点名单仍要摘干净（回退口径没被改坏）。"""
        self.mkfile("甲/a.jpg")
        entry = self.add_entry("att_a", "甲/a.jpg", node_id=None)
        entry["source_node_id"] = 1
        self.refs(1, ["att_a"])
        self.ops.move("att_a", 2, "repoint")
        self.assertEqual(self.refs(1), [])
        self.assertEqual(self.refs(2), ["att_a"])
        self.assertEqual(self.svc.index_by_id()["att_a"]["node_id"], 2)


class TestMoveKeepsLinks(BaseFlow):
    """移动后正文引用还能不能解析。

    方案 §5.4 的定调是「移动不触发写侧同步」（文件名没变，靠读侧兜底），
    所以兜底链必须真的覆盖三种写法：裸名、attachments/ 路径、id。
    路径写法曾经断在这里——`file_for` 有 basename 兜底、`resolve_ref` 没有，
    于是同一篇笔记里图片显示正常、文字链接却标「附件不存在」。
    """

    def setUp(self):
        super().setUp()
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.mkfile("甲/图.jpg")
        self.add_entry("att_1", "甲/图.jpg", node_id=1)
        self.linker = AttachmentLinker(self.store, self.svc)

    def test_three_forms_survive_move(self):
        self.ops.move("att_1", 2)
        self.assertEqual(self.svc.index_by_id()["att_1"]["relative_path"], "乙/图.jpg")
        for ref in ("图.jpg", "attachments/甲/图.jpg", "attachment://att_1"):
            with self.subTest(ref=ref):
                got = self.linker.resolve(ref, 1)
                self.assertEqual(got["id"], "att_1")
                self.assertEqual(got["path"], "乙/图.jpg")

    def test_path_fallback_reports_new_place(self):
        """路径写法兜底命中后，path 要指到新位置，别把老路径回给前端。"""
        self.ops.move("att_1", 2)
        got = self.linker.resolve("attachments/甲/图.jpg", 1)
        self.assertEqual(got["form"], "path")
        self.assertEqual(got["exists"], True)

    def test_move_rejects_duplicate_name(self):
        """撞名就拒绝移动，不静默改名。

        改成「图 (2).jpg」的话，记录的 original_name 还是「图.jpg」，库里就有两条
        同名记录——正文里的裸名直接变歧义，读侧只能猜，猜错就是打开别人的文件。
        拒绝一次，用户改名或换节点即可。
        """
        target = self.mkfile("乙/图.jpg", "别人的")
        self.add_entry("att_2", "乙/图.jpg", node_id=2)
        with self.assertRaises(AppError) as ctx:
            self.ops.move("att_1", 2)
        self.assertEqual(ctx.exception.code, "INVALID_ARG")
        self.assertIn("「乙」", ctx.exception.message)   # 提示得说出是哪个节点拦下的
        self.assertIn("同名", ctx.exception.message)
        # 磁盘与记录都得原样：源文件没搬、目标没被覆盖、没有多出「图 (2).jpg」
        entry = self.svc.index_by_id()["att_1"]
        self.assertEqual(entry["relative_path"], "甲/图.jpg")
        self.assertEqual(entry["node_id"], 1)
        self.assertTrue((self.att_root / "甲/图.jpg").is_file())
        self.assertEqual(target.read_text(encoding="utf-8"), "别人的")
        self.assertEqual(sorted(p.name for p in (self.att_root / "乙").iterdir()),
                         ["图.jpg"])
        # 正文引用照旧能解析回原处
        got = self.linker.resolve("图.jpg", 1)
        self.assertEqual(got["id"], "att_1")
        self.assertEqual(got["path"], "甲/图.jpg")

    def test_duplicate_name_stays_unresolved(self):
        """同名两条记录时不猜：宁可交候选，也别指到另一个文件上。"""
        self.mkfile("乙/图.jpg")
        self.add_entry("att_2", "乙/图.jpg", node_id=2)
        got = self.linker.resolve("图.jpg", None)   # 不带当前笔记偏好，两条都在候选里
        self.assertEqual(got["id"], "")
        self.assertTrue(got["ambiguous"])


if __name__ == "__main__":
    unittest.main()
