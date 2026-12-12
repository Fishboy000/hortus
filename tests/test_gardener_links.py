"""正文链接改写：修断链只认双链内部文本、目标必须唯一存在、锚点唯一且在代码块外、
移除链接默认删全部且代码块内不处理、撤销按区间还原。纯函数 + 轻量假对象，不碰真实数据。
"""

from __future__ import annotations

import unittest

from app.core import gardener_plan as gp
from app.core import gardener_plan_links as lp
from app.core import gardener_plan_patch as pplan
from app.core.gardener_content_plan import GardenerContentPlan
from app.core.gardener_context import PlanCtx
from app.core.gardener_snapshot import GardenerSnapshot
from app.core.models import Node
from app.errors import (AI_BAD_PLAN, AI_LINK_ANCHOR_AMBIGUOUS,
                        AI_LINK_ANCHOR_NOT_FOUND, AI_LINK_EMPTY, AI_LINK_NOT_FOUND,
                        AI_LINK_ONLY_CODE, AI_LINK_TARGET_AMBIGUOUS,
                        AI_LINK_TARGET_NOT_FOUND, AppError)
from app.services.gardener_service import GardenerService


class TestFixLink(unittest.TestCase):
    def test_only_double_links_and_all_occurrences(self):
        text = "裸文本 老张 不动，[[老张]] 与 [[ 老张 ]] 都要改"
        result, undo = lp.fix(text, {"from_target": "老张", "to_target": "张三"})
        self.assertEqual(result, "裸文本 老张 不动，[[张三]] 与 [[张三]] 都要改")
        self.assertEqual(len(undo["intervals"]), 2)

    def test_code_block_is_ignored(self):
        text = "```\n[[老张]]\n```\n正文 [[老张]]"
        result, _ = lp.fix(text, {"from_target": "老张", "to_target": "张三"})
        self.assertIn("[[老张]]", result)          # 代码块原样
        self.assertTrue(result.endswith("正文 [[张三]]"))

    def test_not_found_is_refused(self):
        with self.assertRaises(AppError) as ctx:
            lp.fix("只有裸文本 老张", {"from_target": "老张", "to_target": "张三"})
        self.assertEqual(ctx.exception.code, AI_LINK_NOT_FOUND)

    def test_same_target_is_empty_op(self):
        with self.assertRaises(AppError) as ctx:
            lp.fix("[[老张]]", {"from_target": "老张", "to_target": "老张"})
        self.assertEqual(ctx.exception.code, AI_LINK_EMPTY)

    def test_revert_restores_exact_raw_spans(self):
        text = "A [[老张]] B [[ 老张 ]] C"
        result, undo = lp.fix(text, {"from_target": "老张", "to_target": "张三"})
        restored = pplan.revert(result, {"result_hash": undo["result_hash"],
                                         "intervals": undo["intervals"],
                                         "new_text": undo["new_text"], "old_text": ""})
        self.assertEqual(restored, text)


class TestAddLink(unittest.TestCase):
    def test_anchor_inserts_right_after_context(self):
        text = "前文。关于这件事，后文。"
        result, _ = lp.add(text, {"target": "张三", "anchor_text": "关于这件事"})
        self.assertEqual(result, "前文。关于这件事[[张三]]，后文。")

    def test_anchor_not_found(self):
        with self.assertRaises(AppError) as ctx:
            lp.add("正文", {"target": "张三", "anchor_text": "不存在的锚点"})
        self.assertEqual(ctx.exception.code, AI_LINK_ANCHOR_NOT_FOUND)

    def test_anchor_ambiguous(self):
        with self.assertRaises(AppError) as ctx:
            lp.add("重复 重复", {"target": "张三", "anchor_text": "重复"})
        self.assertEqual(ctx.exception.code, AI_LINK_ANCHOR_AMBIGUOUS)

    def test_anchor_inside_code_is_not_usable(self):
        with self.assertRaises(AppError) as ctx:
            lp.add("示例 `锚点`", {"target": "张三", "anchor_text": "锚点"})
        self.assertEqual(ctx.exception.code, AI_LINK_ANCHOR_NOT_FOUND)

    def test_no_anchor_appends_at_end(self):
        result, undo = lp.add("正文没有换行", {"target": "张三", "anchor_text": ""})
        self.assertEqual(result, "正文没有换行\n[[张三]]")
        self.assertEqual(undo["intervals"][0]["start"], len("正文没有换行\n"))

    def test_no_anchor_keeps_trailing_newline(self):
        result, _ = lp.add("正文\n", {"target": "张三", "anchor_text": ""})
        self.assertEqual(result, "正文\n[[张三]]")

    def test_revert_removes_inserted_link(self):
        text = "前文后文"
        result, undo = lp.add(text, {"target": "张三", "anchor_text": "前文"})
        restored = pplan.revert(result, {"result_hash": undo["result_hash"],
                                         "intervals": undo["intervals"],
                                         "new_text": undo["new_text"], "old_text": ""})
        self.assertEqual(restored, text)


class TestLinkPlan(unittest.TestCase):
    def test_kinds_registered(self):
        usable, rejects = gp.sanitize_ops([
            {"kind": lp.KIND_FIX_LINK, "node_id": 1, "from_target": "老张",
             "to_target": "张三", "reason": "修断链"},
            {"kind": lp.KIND_ADD_LINK, "node_id": 1, "target": "张三",
             "anchor_text": "前文", "reason": "补链接"}], 60)
        self.assertEqual(rejects, [])
        self.assertEqual([op["kind"] for op in usable], [lp.KIND_FIX_LINK, lp.KIND_ADD_LINK])

    def test_shape_rejects_missing_targets(self):
        _, problem = lp.shape(lp.KIND_FIX_LINK, {"node_id": 1, "from_target": "老张"})
        self.assertIn("to_target", problem["reason"])
        _, problem = lp.shape(lp.KIND_ADD_LINK, {"node_id": 1})
        self.assertIn("target", problem["reason"])

    def test_signature_separates_link_ops(self):
        a = {"kind": lp.KIND_ADD_LINK, "node_id": 1, "target": "张三", "anchor_text": "甲"}
        b = dict(a, anchor_text="乙")
        self.assertNotEqual(lp.signature(a), lp.signature(b))


class FakeNodeService:
    def __init__(self, contents: dict, names: list[str]):
        self._contents = contents
        self.nodes = type("Nodes", (), {"all": lambda self_: [
            Node(id=i + 1, name=n, type="note") for i, n in enumerate(names)]})()

    def get_detail(self, node_id: int) -> dict:
        return {"content": self._contents.get(node_id, "")}


class TestLinkEnrich(unittest.TestCase):
    def setUp(self):
        self.ctx = PlanCtx(None, [Node(id=1, name="日记", type="note")], {})

    def service(self, content: str, names: list[str]) -> GardenerService:
        service = GardenerService.__new__(GardenerService)
        service.node_service = FakeNodeService({1: content}, names)
        service.content_plan = GardenerContentPlan(service.node_service, None)
        return service

    def test_target_must_exist(self):
        service = self.service("[[老张]]", ["日记"])
        op = {"node_id": 1, "kind": lp.KIND_FIX_LINK, "from_target": "老张", "to_target": "张三"}
        with self.assertRaises(AppError) as raised:
            service._enrich_inline(self.ctx, op)
        self.assertEqual(raised.exception.code, AI_LINK_TARGET_NOT_FOUND)

    def test_target_must_be_unique(self):
        service = self.service("[[老张]]", ["日记", "张三", "张三"])
        op = {"node_id": 1, "kind": lp.KIND_FIX_LINK, "from_target": "老张", "to_target": "张三"}
        with self.assertRaises(AppError) as raised:
            service._enrich_inline(self.ctx, op)
        self.assertEqual(raised.exception.code, AI_LINK_TARGET_AMBIGUOUS)

    def test_fix_enrich_writes_label(self):
        service = self.service("[[老张]]", ["日记", "张三"])
        op = {"node_id": 1, "kind": lp.KIND_FIX_LINK, "from_target": "老张", "to_target": "张三"}
        service._enrich_inline(self.ctx, op)
        self.assertIn("修正链接", op["label"])
        self.assertEqual(op["undo"], {})

    def test_add_enrich_marks_append(self):
        service = self.service("正文", ["日记", "张三"])
        op = {"node_id": 1, "kind": lp.KIND_ADD_LINK, "target": "张三", "anchor_text": ""}
        service._enrich_inline(self.ctx, op)
        self.assertIn("追加链接", op["label"])

    def test_encrypted_is_refused(self):
        locked = Node(id=1, name="加密", type="note", is_encrypted=True)
        ctx = PlanCtx(None, [locked], {})
        service = self.service("[[老张]]", ["加密"])
        op = {"node_id": 1, "kind": lp.KIND_FIX_LINK, "from_target": "老张", "to_target": "张三"}
        with self.assertRaises(AppError) as raised:
            service._enrich_inline(ctx, op)
        self.assertIn("加密", raised.exception.message)


class TestRemoveLink(unittest.TestCase):
    def test_remove_all_occurrences(self):
        result, undo = lp.remove("A [[张三]] B [[ 张三 ]] C [[张三]]", {"target": "张三"})
        self.assertEqual(result, "A  B  C ")
        self.assertEqual(len(undo["intervals"]), 3)

    def test_remove_single_occurrence(self):
        result, undo = lp.remove("A [[张三]] B [[张三]] C",
                                 {"target": "张三", "occurrence": 2})
        self.assertEqual(result, "A [[张三]] B  C")
        self.assertEqual(len(undo["intervals"]), 1)

    def test_bare_text_is_not_matched(self):
        with self.assertRaises(AppError) as ctx:
            lp.remove("裸文本 张三", {"target": "张三"})
        self.assertEqual(ctx.exception.code, AI_LINK_NOT_FOUND)

    def test_only_code_block_is_refused(self):
        with self.assertRaises(AppError) as ctx:
            lp.remove("```\n[[张三]]\n```\n正文", {"target": "张三"})
        self.assertEqual(ctx.exception.code, AI_LINK_ONLY_CODE)

    def test_occurrence_out_of_range(self):
        with self.assertRaises(AppError) as ctx:
            lp.remove("[[张三]]", {"target": "张三", "occurrence": 2})
        self.assertEqual(ctx.exception.code, AI_LINK_NOT_FOUND)

    def test_revert_restores_exact_text(self):
        result, undo = lp.remove("A [[张三]] B [[ 张三 ]] C", {"target": "张三"})
        restored = pplan.revert(result, {"result_hash": undo["result_hash"], "intervals":
                                         undo["intervals"], "new_text": "", "old_text": ""})
        self.assertEqual(restored, "A [[张三]] B [[ 张三 ]] C")

    def test_revert_aborts_when_text_changed(self):
        result, undo = lp.remove("A [[张三]]", {"target": "张三"})
        with self.assertRaises(AppError) as ctx:
            pplan.revert(result + "x", {"result_hash": undo["result_hash"], "intervals":
                                        undo["intervals"], "new_text": "", "old_text": ""})
        self.assertEqual(ctx.exception.code, AI_BAD_PLAN)


class TestRemoveLinkPlan(unittest.TestCase):
    def test_kind_registered_and_default_is_all(self):
        usable, rejects = gp.sanitize_ops([{"kind": lp.KIND_REMOVE_LINK, "node_id": 1,
                                            "target": "张三", "reason": "移除链接"}], 60)
        self.assertEqual(rejects, [])
        self.assertEqual(usable[0]["kind"], lp.KIND_REMOVE_LINK)
        self.assertIsNone(usable[0]["occurrence"])

    def test_shape_requires_target(self):
        _, problem = lp.shape(lp.KIND_REMOVE_LINK, {"node_id": 1})
        self.assertIn("target", problem["reason"])

    def test_shape_rejects_zero_occurrence(self):
        _, problem = lp.shape(lp.KIND_REMOVE_LINK,
                              {"node_id": 1, "target": "张三", "occurrence": 0})
        self.assertIn("occurrence", problem["reason"])


class TestRemoveLinkEnrich(unittest.TestCase):
    def setUp(self):
        self.ctx = PlanCtx(None, [Node(id=1, name="日记", type="note")], {})

    def service(self, content: str, names: list[str]) -> GardenerService:
        service = GardenerService.__new__(GardenerService)
        service.node_service = FakeNodeService({1: content}, names)
        service.content_plan = GardenerContentPlan(service.node_service, None)
        return service

    def test_enrich_reports_count(self):
        service = self.service("A [[张三]] B [[ 张三 ]]", ["日记", "张三"])
        op = {"node_id": 1, "kind": lp.KIND_REMOVE_LINK, "target": "张三"}
        service._enrich_remove_link(self.ctx, op)
        self.assertIn("共 2 处", op["label"])
        self.assertEqual(op["remove_count"], 2)
        self.assertIn("本次 2 处", op["from_text"])

    def test_enrich_mentions_code_block_hits(self):
        service = self.service("```\n[[张三]]\n```\n正文 [[张三]]", ["日记", "张三"])
        op = {"node_id": 1, "kind": lp.KIND_REMOVE_LINK, "target": "张三"}
        service._enrich_remove_link(self.ctx, op)
        self.assertIn("代码块内", op["from_text"])
        self.assertEqual(op["remove_count"], 1)

    def test_enrich_only_code_is_refused(self):
        service = self.service("```\n[[张三]]\n```", ["日记", "张三"])
        op = {"node_id": 1, "kind": lp.KIND_REMOVE_LINK, "target": "张三"}
        with self.assertRaises(AppError) as raised:
            service._enrich_remove_link(self.ctx, op)
        self.assertEqual(raised.exception.code, AI_LINK_ONLY_CODE)

    def test_encrypted_is_refused(self):
        locked = Node(id=1, name="加密", type="note", is_encrypted=True)
        ctx = PlanCtx(None, [locked], {})
        service = self.service("[[张三]]", ["加密", "张三"])
        op = {"node_id": 1, "kind": lp.KIND_REMOVE_LINK, "target": "张三"}
        with self.assertRaises(AppError) as raised:
            service._enrich_remove_link(ctx, op)
        self.assertIn("加密", raised.exception.message)


class FakeAttachments:
    def index_by_id(self) -> dict:
        return {}


class TestRemoveLinkUndoCoversHash(unittest.TestCase):
    """撤销预检要靠快照里的 content_hash：移除链接也必须被算进正文类快照。"""

    def _snapshot(self, content: str, op: dict) -> dict:
        return GardenerSnapshot(FakeNodeService({1: content}, ["日记"]), FakeAttachments()).build([op])

    def test_matching_hash_yields_undo_action(self):
        result, undo = lp.remove("A [[张三]]", {"target": "张三"})
        op = {"id": "op1", "kind": lp.KIND_REMOVE_LINK, "node_id": 1, "undo": undo}
        conflicts, actions = gp.decide_undo([op], self._snapshot(result, op))
        self.assertEqual(conflicts, [])
        self.assertEqual(actions[0]["kind"], lp.KIND_REMOVE_LINK)

    def test_changed_text_aborts_whole_batch(self):
        result, undo = lp.remove("A [[张三]]", {"target": "张三"})
        op = {"id": "op1", "kind": lp.KIND_REMOVE_LINK, "node_id": 1, "undo": undo}
        conflicts, actions = gp.decide_undo([op], self._snapshot(result + "x", op))
        self.assertEqual(actions, [])
        self.assertIn("又被改过", conflicts[0]["message"])

if __name__ == "__main__":
    unittest.main()
