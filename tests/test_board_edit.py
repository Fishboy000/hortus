"""白板 AI 提案（board_edit.build_proposal）与工具按开板注入：校验、边界与整形。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import board_edit, board_tools
from app.core.ai_tools import tool_specs
from app.core.models import Node

NODES = [
    Node(id=1, name="甲", parent_id=None),
    Node(id=2, name="乙", parent_id=1),
    Node(id=3, name="丙", parent_id=None),
]
ENTRIES = [
    {"id": "att_img", "relative_path": "甲/照片.png", "original_name": "照片.png", "node_id": 1},
    {"id": "att_other", "relative_path": "丙/秘密.png", "original_name": "秘密.png", "node_id": 3},
    {"id": "att_board", "relative_path": "甲/板.canvas", "original_name": "板.canvas", "node_id": 1},
]


def board(**patch):
    data = {"attId": "att_board", "nodeId": 1, "readonly": False,
            "cards": [{"id": "n1", "type": "text", "text": "已有", "x": 0, "y": 0, "w": 200, "h": 80}],
            "edges": []}
    data.update(patch)
    return board_tools.sanitize(data)


def build(args, b=None, allowed=None):
    return board_edit.build_proposal(args, board() if b is None else b, NODES, ENTRIES, allowed)


class TextCardCase(unittest.TestCase):
    def test_defaults_and_key_fallback(self):
        out = build({"ops": [{"kind": "add_card", "text": "根节点"}]})
        self.assertNotIn("error", out)
        self.assertTrue(out["id"].startswith("bp-"))
        self.assertEqual(out["layout"], "right")
        self.assertEqual(out["counts"], {"cards": 1, "edges": 0, "updated_cards": 0,
                                         "deleted_cards": 0, "updated_edges": 0, "deleted_edges": 0})
        card = out["cards"][0]
        self.assertEqual(card, {"key": "c1", "type": "text", "text": "根节点"})
        self.assertIn("预览", out["state"])

    def test_down_layout_and_title(self):
        out = build({"title": "下面的组织图", "layout": "down",
                     "ops": [{"kind": "add_card", "key": "a", "text": "甲"}]})
        self.assertEqual(out["layout"], "down")
        self.assertEqual(out["title"], "下面的组织图")
        self.assertEqual(build({"layout": "weird", "ops": [{"kind": "add_card", "text": "x"}]})["layout"], "right")

    def test_center_rules(self):
        out = build({"ops": [
            {"kind": "add_card", "key": "a", "text": "A", "center": {"x": 12.345, "y": -20}},
            {"kind": "add_card", "key": "b", "text": "B", "center": {"x": 999999, "y": 0}},
            {"kind": "add_card", "key": "c", "text": "C", "center": {"x": "x", "y": 1}},
        ]})
        self.assertEqual(out["cards"][0]["center"], {"x": 12.3, "y": -20})
        self.assertNotIn("center", out["cards"][1])
        self.assertNotIn("center", out["cards"][2])

    def test_text_limits(self):
        self.assertIn("不能为空", build({"ops": [{"kind": "add_card", "text": "   "}]})["error"])
        self.assertIn("超过上限", build({"ops": [{"kind": "add_card", "text": "字" * 2001}]})["error"])
        ok = build({"ops": [{"kind": "add_card", "text": "字" * 2000}]})
        self.assertEqual(len(ok["cards"][0]["text"]), 2000)

    def test_bad_type_key(self):
        self.assertIn("不支持", build({"ops": [{"kind": "add_card", "type": "image", "text": "x"}]})["error"])
        self.assertIn("不合法", build({"ops": [{"kind": "add_card", "key": "a b", "text": "x"}]})["error"])
        self.assertIn("重复", build({"ops": [
            {"kind": "add_card", "key": "a", "text": "1"},
            {"kind": "add_card", "key": "a", "text": "2"}]})["error"])
        self.assertIn("重名", build({"ops": [{"kind": "add_card", "key": "n1", "text": "x"}]})["error"])


class RefCardCase(unittest.TestCase):
    def test_note_resolves_path(self):
        out = build({"ops": [{"kind": "add_card", "key": "n", "type": "note", "node_id": 2}]})
        card = out["cards"][0]
        self.assertEqual(card["ref"], "甲/乙.md")
        self.assertEqual(card["name"], "乙")
        self.assertEqual(card["node_id"], 2)

    def test_note_errors(self):
        self.assertIn("整数 node_id", build({"ops": [{"kind": "add_card", "type": "note", "node_id": "2"}]})["error"])
        self.assertIn("找不到节点", build({"ops": [{"kind": "add_card", "type": "note", "node_id": 99}]})["error"])
        out = build({"ops": [{"kind": "add_card", "type": "note", "node_id": 3}]}, allowed={1})
        self.assertIn("工作范围之外", out["error"])

    def test_attachment_ok_and_exclusions(self):
        out = build({"ops": [{"kind": "add_card", "key": "p", "type": "attachment", "att_id": "att_img"}]})
        card = out["cards"][0]
        self.assertEqual(card["ref"], "甲/照片.png")
        self.assertEqual(card["name"], "照片.png")
        self.assertEqual(card["att_id"], "att_img")
        self.assertIn("找不到附件", build({"ops": [{"kind": "add_card", "type": "attachment", "att_id": "att_board"}]})["error"])
        self.assertIn("找不到附件", build({"ops": [{"kind": "add_card", "type": "attachment", "att_id": "att_none"}]})["error"])
        self.assertIn("工作范围之外", build({"ops": [
            {"kind": "add_card", "type": "attachment", "att_id": "att_other"}]}, allowed={1})["error"])

    def test_attachment_index_accepts_dict_from_service(self):
        """真实 GardenerService 传的是 index_by_id() 的 {id: 记录} 字典，不是列表。"""
        indexed = {e["id"]: e for e in ENTRIES}
        out = board_edit.build_proposal(
            {"ops": [{"kind": "add_card", "key": "p", "type": "attachment", "att_id": "att_img"}]},
            board(), NODES, indexed, None)
        self.assertNotIn("error", out)
        self.assertEqual(out["cards"][0]["ref"], "甲/照片.png")
        self.assertEqual(out["cards"][0]["name"], "照片.png")


class EdgeCase(unittest.TestCase):
    def test_new_and_existing_endpoints(self):
        out = build({"ops": [
            {"kind": "add_card", "key": "a", "text": "A"},
            {"kind": "add_edge", "from": "n1", "to": "a", "dir": "both", "label": "关联"},
            {"kind": "add_edge", "from": "a", "to": "n1", "dir": "none"},
        ]})
        self.assertEqual((out["counts"]["cards"], out["counts"]["edges"]), (1, 2))
        self.assertEqual(out["edges"][0], {"from": "n1", "to": "a", "dir": "both", "label": "关联"})
        self.assertEqual(out["edges"][1]["dir"], "none")

    def test_edge_errors(self):
        self.assertIn("自己", build({"ops": [{"kind": "add_card", "key": "a", "text": "A"},
                                              {"kind": "add_edge", "from": "a", "to": "a"}]})["error"])
        self.assertIn("既不是", build({"ops": [{"kind": "add_card", "key": "a", "text": "A"},
                                            {"kind": "add_edge", "from": "a", "to": "zz"}]})["error"])
        self.assertIn("方向", build({"ops": [{"kind": "add_card", "key": "a", "text": "A"},
                                           {"kind": "add_edge", "from": "a", "to": "n1", "dir": "x"}]})["error"])
        self.assertIn("超过上限", build({"ops": [{"kind": "add_card", "key": "a", "text": "A"},
                                             {"kind": "add_edge", "from": "a", "to": "n1", "label": "字" * 121}]})["error"])
        self.assertIn("字符串", build({"ops": [{"kind": "add_card", "key": "a", "text": "A"},
                                             {"kind": "add_edge", "from": "a", "to": "n1", "label": 3}]})["error"])
        self.assertIn("非空", build({"ops": [{"kind": "add_edge", "from": "", "to": "n1"}]})["error"])


class LimitsAndBoardCase(unittest.TestCase):
    def test_batch_limits(self):
        cards = [{"kind": "add_card", "key": f"k{i}", "text": "x"} for i in range(81)]
        self.assertIn("超过单批上限", build({"ops": cards})["error"])
        ok = build({"ops": cards[:80]})
        self.assertEqual(ok["counts"]["cards"], 80)
        edges = [{"kind": "add_edge", "from": "n1", "to": "n1"}] * 201
        self.assertIn("超过单批上限", build({"ops": edges})["error"])

    def test_board_guards(self):
        self.assertIn("没有打开的白板", board_edit.build_proposal({"ops": [{"kind": "add_card", "text": "x"}]}, None, NODES, ENTRIES, None)["error"])
        self.assertIn("只读", build({"ops": [{"kind": "add_card", "text": "x"}]}, b=board(readonly=True))["error"])
        self.assertIn("工作范围之外", build({"ops": [{"kind": "add_card", "text": "x"}]}, allowed={3})["error"])
        self.assertIn("ops 不能为空", build({"ops": []})["error"])
        self.assertIn("ops 不能为空", build({})["error"])
        self.assertIn("不支持", build({"ops": [{"kind": "flip_card", "id": "n1"}]})["error"])
        self.assertIn("不能为空", build({"ops": [{"kind": "add_card", "text": " "}]})["error"])


class EditCase(unittest.TestCase):
    def pair_board(self, **patch):
        data = {"attId": "att_board", "nodeId": 1, "readonly": False,
                "cards": [{"id": "n1", "type": "text", "label": "甲卡", "text": "甲", "x": 0, "y": 0, "w": 200, "h": 80},
                          {"id": "n2", "type": "text", "label": "乙卡", "text": "乙", "x": 300, "y": 0, "w": 200, "h": 80}],
                "edges": [{"id": "e1", "f": "n1", "t": "n2", "dir": "forward", "label": "旧线"}]}
        data.update(patch)
        return board(**data)

    def test_update_card_move_resize_text_color(self):
        out = build({"ops": [{"kind": "update_card", "id": "n1", "center": {"x": 500, "y": 260},
                              "w": 320, "h": 180, "text": "新正文", "color": "#7f77dd"}]})
        u = out["updates"][0]
        self.assertEqual((u["id"], u["center"], u["w"], u["h"], u["text"], u["color"]),
                         ("n1", {"x": 500.0, "y": 260.0}, 320.0, 180.0, "新正文", "#7f77dd"))
        self.assertEqual(out["counts"]["updated_cards"], 1)
        self.assertEqual(out["deletes"], [])
        self.assertNotIn("color", build({"ops": [{"kind": "update_card", "id": "n1", "center": {"x": 1, "y": 2}}]})["updates"][0])

    def test_update_card_errors(self):
        self.assertIn("找不到卡片", build({"ops": [{"kind": "update_card", "id": "zz", "center": {"x": 0, "y": 0}}]})["error"])
        self.assertIn("至少要给", build({"ops": [{"kind": "update_card", "id": "n1"}]})["error"])
        self.assertIn("center 必须", build({"ops": [{"kind": "update_card", "id": "n1", "center": {"x": "a", "y": 0}}]})["error"])
        self.assertIn("w 必须在", build({"ops": [{"kind": "update_card", "id": "n1", "w": 50}]})["error"])
        self.assertIn("不合法", build({"ops": [{"kind": "update_card", "id": "n1", "color": "red"}]})["error"])
        self.assertIn("重复修改", build({"ops": [{"kind": "update_card", "id": "n1", "w": 200},
                                                {"kind": "update_card", "id": "n1", "h": 90}]})["error"])
        f = board(cards=[{"id": "f1", "type": "file", "ref": "甲/照片.png", "x": 0, "y": 0, "w": 200, "h": 100}])
        self.assertIn("只有文本卡", build({"ops": [{"kind": "update_card", "id": "f1", "text": "x"}]}, b=f)["error"])
        
    def test_delete_card_and_conflicts(self):
        out = build({"ops": [{"kind": "delete_card", "id": "n1"}]})
        self.assertEqual(out["deletes"], [{"id": "n1", "label": "卡片"}])
        self.assertEqual(out["counts"]["deleted_cards"], 1)
        self.assertIn("找不到卡片", build({"ops": [{"kind": "delete_card", "id": "zz"}]})["error"])
        self.assertIn("重复删除", build({"ops": [{"kind": "delete_card", "id": "n1"},
                                                 {"kind": "delete_card", "id": "n1"}]})["error"])
        self.assertIn("不能同时修改又删除", build({"ops": [{"kind": "update_card", "id": "n1", "w": 220},
                                                          {"kind": "delete_card", "id": "n1"}]})["error"])
        self.assertIn("被删除了", build({"ops": [{"kind": "delete_card", "id": "n1"},
                                                {"kind": "add_edge", "from": "n1", "to": "n2"}]})["error"])

    def test_update_and_delete_edge(self):
        out = build({"ops": [{"kind": "update_edge", "id": "e1", "dir": "both", "label": "新线", "color": "#d9534f"}]},
                    b=self.pair_board())
        u = out["edge_updates"][0]
        self.assertEqual((u["id"], u["dir"], u["label"], u["color"]), ("e1", "both", "新线", "#d9534f"))
        out2 = build({"ops": [{"kind": "update_edge", "id": "e1", "from": "n2", "to": "n1"}]}, b=self.pair_board())
        self.assertEqual((out2["edge_updates"][0]["from"], out2["edge_updates"][0]["to"]), ("n2", "n1"))
        self.assertIn("自己连自己", build({"ops": [{"kind": "update_edge", "id": "e1", "from": "n1", "to": "n1"}]},
                                         b=self.pair_board())["error"])
        self.assertIn("找不到连线", build({"ops": [{"kind": "update_edge", "id": "zz", "dir": "both"}]}, b=self.pair_board())["error"])
        self.assertIn("至少要给", build({"ops": [{"kind": "update_edge", "id": "e1"}]}, b=self.pair_board())["error"])
        self.assertIn("一端卡片在本批被删除", build({"ops": [{"kind": "delete_card", "id": "n2"},
                                                          {"kind": "update_edge", "id": "e1", "dir": "both"}]},
                                                 b=self.pair_board())["error"])
        self.assertIn("不能同时修改又删除", build({"ops": [{"kind": "update_edge", "id": "e1", "dir": "none"},
                                                          {"kind": "delete_edge", "id": "e1"}]},
                                                 b=self.pair_board())["error"])
        out3 = build({"ops": [{"kind": "delete_edge", "id": "e1"}]}, b=self.pair_board())
        self.assertEqual(out3["edge_deletes"], [{"id": "e1", "name": "旧线"}])
        self.assertIn("重复删除", build({"ops": [{"kind": "delete_edge", "id": "e1"},
                                                {"kind": "delete_edge", "id": "e1"}]}, b=self.pair_board())["error"])

    def test_colors_and_new_edges_to_existing(self):
        out = build({"ops": [{"kind": "add_card", "key": "a", "text": "A", "color": "#1d9e75"},
                             {"kind": "add_edge", "from": "a", "to": "n1", "color": "#5f9ea0"}]})
        self.assertEqual(out["cards"][0]["color"], "#1d9e75")
        self.assertEqual(out["edges"][0]["color"], "#5f9ea0")
        self.assertIn("颜色", build({"ops": [{"kind": "add_card", "text": "A", "color": "#12"}]})["error"])
        e = build({"ops": [{"kind": "add_edge", "from": "n1", "to": "n2", "color": ""}]}, b=self.pair_board())["edges"][0]
        self.assertEqual(e["color"], "")

    def test_edit_limits(self):
        cards = [{"kind": "update_card", "id": "n1", "w": 200} for _ in range(81)]
        self.assertIn("超过单批上限", build({"ops": cards})["error"])
        edges = [{"kind": "update_edge", "id": "e1", "dir": "both"} for _ in range(201)]
        self.assertIn("超过单批上限", build({"ops": edges}, b=self.pair_board())["error"])


class ToolInjectionCase(unittest.TestCase):
    def test_board_tools_only_when_board_open(self):
        profile = SimpleNamespace(tools=("search_notes", "board_read", "board_propose", "propose_plan"))
        names = lambda specs: [s["function"]["name"] for s in specs]  # noqa: E731
        self.assertIn("board_propose", names(tool_specs(profile)))          # 默认保持全量，兼容旧调用方
        self.assertNotIn("board_propose", names(tool_specs(profile, has_board=False)))
        self.assertNotIn("board_read", names(tool_specs(profile, has_board=False)))
        self.assertIn("propose_plan", names(tool_specs(profile, has_board=False)))
        opened = names(tool_specs(profile, has_board=True))
        self.assertIn("board_read", opened)
        self.assertIn("board_propose", opened)


if __name__ == "__main__":
    unittest.main()