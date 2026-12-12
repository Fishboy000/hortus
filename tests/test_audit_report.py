# -*- coding: utf-8 -*-
"""体检流水线（tools/audit/）的口径锁：判据错、脚本搬家后路径断了，这里要红。

设计取舍
--------
**不锁真实数据的数字**。库里的节点每天都在变，把 705 / 119 / 81 这些数写死，
第二天加一个节点测试就红，那种红会逼着人改断言 —— 断言一放宽，体检就白做了。

所以这里锁两件事：
1. **口径**：用一份固定的假数据（fixture）跑 audit_hygiene，四种判定必须算出预期值；
2. **可移植性**：脚本不能再依赖某个机器的临时目录，报告必须真的存在且带只读声明。

真实数据的数字对账，靠重跑流水线 + diff（见 tools/audit/README.md），不靠单测。
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "audit"))

from app import config as app_config  # noqa: E402


def _node(node_id, name, parent_id=None, order=1):
    return {"id": node_id, "name": name, "parent_id": parent_id, "type": "folder",
            "order": order, "tags": [], "is_starred": False, "attachments": []}


class AuditHygieneFixture(unittest.TestCase):
    """四种判定在一份可手算的假数据上的结果。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="audit_fixture_"))
        # 1 甲：无正文无子项            → 空节点
        # 2 乙：无正文但有子项 3        → 不算空节点
        # 3 乙：有正文（与 2 重名）      → 重名
        # 4 丙：父级 999 不存在          → 孤儿
        # 5 丁 / 6 戊：同层 order 都是 1 → order 重复
        nodes = [
            _node(1, "甲"),
            _node(2, "乙"),
            _node(3, "乙", parent_id=2),
            _node(4, "丙", parent_id=999),
            _node(5, "丁", order=1),
            _node(6, "戊", order=1),
        ]
        (self.tmp / "garden.json").write_text(
            json.dumps({"nodes": nodes, "recent_nodes": [], "trash": [], "attachments": [],
                        "tags": [], "settings": {}, "version": 1, "data_version": 1},
                       ensure_ascii=False), encoding="utf-8")
        (self.tmp / "node_contents.json").write_text(
            json.dumps({"3": {"c": "有正文", "e": ""}, "_version": 1}, ensure_ascii=False),
            encoding="utf-8")

        self.saved_dir = app_config.CONFIG["data_dir"]
        app_config.CONFIG["data_dir"] = self.tmp
        self.out = self.tmp / "hygiene.json"

    def tearDown(self):
        app_config.CONFIG["data_dir"] = self.saved_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self) -> dict:
        import audit_hygiene
        argv = sys.argv
        sys.argv = ["audit_hygiene.py", "--out", str(self.out)]
        try:
            audit_hygiene.main()
        finally:
            sys.argv = argv
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_empty_nodes(self):
        data = self._run()
        ids = sorted(item["id"] for item in data["empty_nodes"]["items"])
        # 1 甲、4 丙（孤儿也算）、5 丁、6 戊 都是无正文无子项；2 乙有子项，不算
        self.assertEqual(ids, [1, 4, 5, 6])
        self.assertEqual(data["empty_nodes"]["count"], 4)

    def test_textless_parent_not_counted_as_empty(self):
        data = self._run()
        kids = data["no_text_but_has_kids"]
        got = sorted(item["id"] for item in kids["items"])
        self.assertEqual(got, [2], "有子项没正文的是目录，单独计数，不能混进空节点")
        self.assertEqual(kids["count"], 1)

    def test_duplicate_names(self):
        data = self._run()
        dup = data["duplicate_names"]
        # detail 是按名字分组的 dict，不是列表
        groups = {name: sorted(n["id"] for n in rows) for name, rows in dup["detail"].items()}
        self.assertEqual(groups, {"乙": [2, 3]})
        self.assertEqual(dup["groups"], 1)
        self.assertEqual(dup["nodes_involved"], 2)

    def test_orphan_parent(self):
        data = self._run()
        orphan = data["orphan_nodes"]
        self.assertEqual([item["id"] for item in orphan["items"]], [4])
        self.assertEqual(orphan["count"], 1)

    def test_same_order_in_same_level(self):
        data = self._run()
        dup = data["duplicate_order"]
        # 本 fixture 里 1/2/4/5/6 的 order 都是 1 → 根层一组冲突
        self.assertEqual(len(dup["under_parents"]), 1, f"{dup['under_parents']}")
        self.assertEqual(sorted(dup["under_parents"][0]["ids"]), [1, 2, 4, 5, 6])
        # at_root 是同一组的根层视图：孤儿 4（父级 999）不进根层统计
        self.assertEqual(len(dup["at_root"]), 1)
        self.assertEqual(sorted(dup["at_root"][0]["ids"]), [1, 2, 5, 6])


class AuditReportsDelivered(unittest.TestCase):
    """交付的 5 份报告还在、还带只读声明、且没把某台机器的临时路径写进正文。"""

    REPORTS = ["md-render.md", "wikilinks.md", "attachments.md", "data-hygiene.md", "toc.md"]

    @classmethod
    def setUpClass(cls):
        # 报告由真实私库生成，不随仓库分发；没跑过流水线时跳过，跑了就必须全量达标。
        missing = [n for n in cls.REPORTS if not (ROOT / "reports" / n).exists()]
        if missing:
            raise unittest.SkipTest("reports/ 未生成（本地产物），先跑 tools/audit 流水线")

    def test_reports_exist_and_declare_readonly(self):
        for name in self.REPORTS:
            path = ROOT / "reports" / name
            self.assertTrue(path.exists(), f"缺报告 {name}")
            body = path.read_text(encoding="utf-8", errors="replace")
            self.assertIn("只读体检", body, f"{name} 缺只读声明")
            self.assertGreater(len(body), 1000, f"{name} 太短，像是空壳")

    def test_no_temp_dir_hardcoded_in_scripts(self):
        """脚本搬进 tools/audit 后不能还写着别人机器的 %TEMP% 路径。"""
        for path in (ROOT / "tools" / "audit").iterdir():
            if path.suffix not in {".py", ".js"}:
                continue
            body = path.read_text(encoding="utf-8", errors="replace")
            self.assertNotIn("garden_v2" + "_audit", body, f"{path.name} 还含临时目录硬编码")
            # 绝对仓库路径也一并禁掉：拼出来是为了不让本文件自己变成「硬编码路径」
            self.assertNotIn("C:" + chr(92) + "数字花园", body, f"{path.name} 还含绝对仓库路径")

    def test_toc_sample_rows_consistent(self):
        """toc.md 里每个样本的 A（大纲条数）必须等于 B（真实标题数）。"""
        body = (ROOT / "reports" / "toc.md").read_text(encoding="utf-8", errors="replace")
        rows = [ln for ln in body.splitlines() if ln.startswith("| ") and "**" in ln]
        self.assertGreaterEqual(len(rows), 3, "样本行太少，报告口径可能变了")
        for row in rows:
            cells = [c.strip().replace("*", "") for c in row.strip("|").split("|")]
            # 列序：id | 名称 | 字数 | 围栏标记 | 代码块 | A | B | C | 围栏内# | A−B | C−A
            a, b, diff = cells[5], cells[6], cells[9]
            self.assertEqual(a, b, f"A≠B：{row}")
            self.assertEqual(diff, "0", f"A−B 列应为 0：{row}")


if __name__ == "__main__":
    unittest.main()
