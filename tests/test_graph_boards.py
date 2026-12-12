"""图谱里的白板节点：`.canvas` 附件落成一个「默认显示的附件节点」。

数据模型不动——白板仍是 garden.json 里挂在节点下的附件记录；这里只验
app/services/graph_service.py 有没有按附件记录把板放进图、边和统计对不对。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.services.graph_service import BOARD_PREFIX, GraphService


def _note(nid: int, name: str, parent=None, starred=False) -> dict:
    return {"id": nid, "name": name, "parent_id": parent, "type": "note", "order": nid,
            "attachment_ids": [], "referenced_node_ids": [], "is_starred": starred}


def _canvas(att_id: str, node_id, rel="甲/白板.canvas", name="白板.canvas") -> dict:
    return {"id": att_id, "node_id": node_id, "relative_path": rel,
            "original_name": name, "attachment_ids": [], "referenced_node_ids": []}


class BaseGraph(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, nodes: list, attachments: list) -> GraphService:
        atomic_write(self.root / "garden.json", {"nodes": nodes, "attachments": attachments})
        atomic_write(self.root / "node_contents.json", {})
        store = GardenStore(self.root / "garden.json", self.root / "node_contents.json")
        store.load()
        return GraphService(NodeRepo(store), ContentRepo(store))

    def parts(self, data: dict) -> tuple[list, list]:
        boards = [n for n in data["nodes"] if n["type"] == "board"]
        edges = [l for l in data["links"] if l["type"] == "canvas"]
        return boards, edges


class TestBoardNodes(BaseGraph):
    def test_board_becomes_node_with_canvas_edge(self):
        svc = self.load([_note(1, "甲"), _note(2, "李四", 1)],
                        [_canvas("att_b1", 1, "甲/净化流程.canvas", "净化流程.canvas")])
        data = svc.build()
        boards, edges = self.parts(data)
        self.assertEqual(len(boards), 1)
        board = boards[0]
        self.assertEqual(board["id"], BOARD_PREFIX + "att_b1")
        self.assertEqual(board["name"], "净化流程")          # 去掉 .canvas，提示里的人话名
        self.assertEqual(board["owner"], 1)
        self.assertEqual(board["owner_name"], "甲")
        self.assertFalse(board["has_content"])
        self.assertEqual(edges, [{"source": 1, "target": BOARD_PREFIX + "att_b1",
                                 "type": "canvas"}])

    def test_stats_keep_board_out_of_node_count(self):
        svc = self.load([_note(1, "甲"), _note(2, "李四", 1)],
                        [_canvas("att_b1", 1)])
        stats = svc.build()["stats"]
        self.assertEqual(stats["nodes"], 2)                  # 板不是节点，别把 3 报成节点数
        self.assertEqual(stats["canvas"], 1)
        self.assertEqual(stats["links"], 2)                  # 一条 parent + 一条 canvas

    def test_only_canvas_records_become_boards(self):
        entries = [_canvas("att_b1", 1),
                   {"id": "att_png", "node_id": 1, "relative_path": "甲/图.png",
                    "original_name": "图.png"}]
        svc = self.load([_note(1, "甲")], entries)
        boards, edges = self.parts(svc.build())
        self.assertEqual([b["id"] for b in boards], [BOARD_PREFIX + "att_b1"])
        self.assertEqual(len(edges), 1)

    def test_owner_hidden_by_starred_only_takes_board_with_it(self):
        svc = self.load([_note(1, "甲"), _note(2, "李四", 1, starred=True)],
                        [_canvas("att_b1", 1), _canvas("att_b2", 2)])
        data = svc.build(starred_only=True)
        boards, edges = self.parts(data)
        self.assertEqual([b["owner"] for b in boards], [2])
        self.assertEqual(edges, [{"source": 2, "target": BOARD_PREFIX + "att_b2",
                                 "type": "canvas"}])

    def test_record_without_id_is_skipped(self):
        broken = _canvas("", 1)
        svc = self.load([_note(1, "甲")], [broken])
        boards, edges = self.parts(svc.build())
        self.assertEqual(boards, [])
        self.assertEqual(edges, [])

    def test_orphan_record_with_unknown_node_is_skipped(self):
        svc = self.load([_note(1, "甲")], [_canvas("att_b1", 99)])
        boards, edges = self.parts(svc.build())
        self.assertEqual(boards, [])
        self.assertEqual(edges, [])

    def test_two_boards_under_one_owner_both_appear(self):
        svc = self.load([_note(1, "甲")],
                        [_canvas("att_b1", 1, "甲/一.canvas", "一.canvas"),
                         _canvas("att_b2", 1, "甲/二.canvas", "二.canvas")])
        boards, edges = self.parts(svc.build())
        self.assertEqual([b["id"] for b in boards],
                         [BOARD_PREFIX + "att_b1", BOARD_PREFIX + "att_b2"])
        self.assertEqual([e["source"] for e in edges], [1, 1])

    def test_name_falls_back_when_original_name_missing(self):
        entry = _canvas("att_b1", 1, "甲/没有名字字段.canvas", "")
        svc = self.load([_note(1, "甲")], [entry])
        boards, _ = self.parts(svc.build())
        self.assertEqual(boards[0]["name"], "白板")            # 拿不到名字就别给空标签


if __name__ == "__main__":
    unittest.main()
