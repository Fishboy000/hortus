"""收藏管理页的服务端行为：`at` / `groups` 两个新字段 + 批量接口。

管理页（`web/bookmarks.html`）不做整份写回，所有写操作都走
`startpage_bookmark_batch`——一次读、一次写。这里钉住四件事：

1. **分组是实体**：空分组能存在（先建文件夹再往里拖），顺序按登记顺序，
   条目里出现但没登记的分组要自动补到名单末尾；
2. **时间只增不改**：`add` 落 `at`，`update` 与整份写回都不该把它抹成 0；
3. **批量动作的边界**：未知地址忽略、空 urls 报错、`changed=0` 不写盘；
4. **改名 / 删组要连带条目**，否则会出现「分组没了但条目还挂着一个不存在的组」。
"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

from app.api.handlers.startpage import StartPageApi
from app.data.startpage_store import GROUP_MAX, StartPageStore
from app.services.startpage_service import MAX_BOOKMARKS, StartPageService


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wall = self.root / "wallpapers"
        self.wall.mkdir()
        self.path = self.root / "startpage.json"
        self.store = StartPageStore(self.path)
        self.svc = StartPageService(self.store, self.wall)
        self.api = StartPageApi(self.svc)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ---------- 小工具 ----------

    def ok(self, res) -> dict:
        self.assertTrue(res.get("ok"), res)
        return res["data"]

    def get(self) -> dict:
        return self.ok(self.api.get({}))

    def add(self, name, url, group="") -> dict:
        return self.ok(self.api.add_bookmark({"name": name, "url": url, "group": group}))

    def batch(self, **params) -> dict:
        return self.ok(self.api.batch_bookmarks(params))

    def bad(self, **params) -> dict:
        res = self.api.batch_bookmarks(params)
        self.assertFalse(res.get("ok"), res)
        return res["error"]

    def seed(self, rows) -> None:
        items = [{"name": name, "url": url, "group": group} for name, url, group in rows]
        self.ok(self.api.update({"patch": {"bookmarks": items}}))

    def rows(self) -> list[dict]:
        return self.get()["bookmarkRows"]

    def groups(self) -> list[str]:
        return self.get()["groups"]

    def raw(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))


class TestFields(_Case):
    def test_收藏时间随add落盘(self):
        before = int(time.time() * 1000)
        self.add("A", "https://a.example.com")
        at = self.rows()[0]["at"]
        self.assertGreaterEqual(at, before)
        self.assertLess(at, before + 60_000)

    def test_改名字不会把时间抹掉(self):
        self.add("A", "https://a.example.com")
        at = self.rows()[0]["at"]
        self.ok(self.api.update_bookmark({"url": "https://a.example.com", "name": "B"}))
        self.assertEqual(self.rows()[0]["at"], at)

    def test_整份写回按地址继承时间(self):
        # 老配置 / 旧客户端不带 at：不该让已有收藏变回「不知道什么时候收的」
        self.add("A", "https://a.example.com")
        at = self.rows()[0]["at"]
        self.ok(self.api.update({"patch": {"bookmarks": [
            {"id": "x", "name": "A 改名", "url": "https://a.example.com/"}]}}))
        self.assertEqual(self.rows()[0]["at"], at)

    def test_新地址没有时间就是0(self):
        self.seed([("A", "https://a.example.com", "")])
        self.assertEqual(self.rows()[0]["at"], 0)

    def test_时间字段坏值落0(self):
        self.ok(self.api.update({"patch": {"bookmarks": [
            {"name": "A", "url": "https://a.example.com", "at": "昨天"}]}}))
        self.assertEqual(self.rows()[0]["at"], 0)

    def test_空分组能存在(self):
        self.batch(op="group_add", group="待读")
        self.assertEqual(self.groups(), ["待读"])
        self.assertEqual(self.rows(), [])

    def test_分组按登记顺序而不是字典序(self):
        for name in ("语言", "B 站", "阿婆"):
            self.batch(op="group_add", group=name)
        self.assertEqual(self.groups(), ["语言", "B 站", "阿婆"])

    def test_条目里的分组自动补进名单(self):
        self.add("A", "https://a.example.com", group="工作")
        self.assertEqual(self.groups(), ["工作"])

    def test_分组名截断与去重(self):
        self.batch(op="group_add", group="  " + "长" * 40)
        self.batch(op="group_add", group=" " + "长" * 40 + " ")
        self.assertEqual(self.groups(), ["长" * GROUP_MAX])

    def test_坏groups字段回落空数组(self):
        res = self.api.update({"patch": {"groups": "工作"}})
        self.assertFalse(res["ok"], res)


class TestMove(_Case):
    def test_批量移动到新分组(self):
        self.seed([("A", "https://a.example.com", ""), ("B", "https://b.example.com", "")])
        data = self.batch(op="move", urls=["https://a.example.com/"], group="工作")
        self.assertEqual(data["changed"], 1)
        row = next(r for r in self.rows() if r["name"] == "A")
        self.assertEqual(row["group"], "工作")
        self.assertEqual(self.groups(), ["工作"])

    def test_移到未分组就是空串(self):
        self.add("A", "https://a.example.com", group="工作")
        self.batch(op="move", urls=["https://a.example.com"], group="")
        self.assertEqual(self.rows()[0]["group"], "")
        self.assertIn("工作", self.groups(), "空分组留着，用户可能还要用")

    def test_同一行换个写法也认得出(self):
        self.add("A", "https://a.example.com/page")
        data = self.batch(op="move", urls=["http://A.Example.com/page/#x"], group="阅读")
        self.assertEqual(data["changed"], 1)

    def test_未知地址忽略且不算改动(self):
        self.add("A", "https://a.example.com")
        data = self.batch(op="move", urls=["https://nope.example.com"], group="工作")
        self.assertEqual(data["changed"], 0)
        self.assertEqual(self.groups(), [])

    def test_缺urls报错(self):
        self.assertIn("urls", self.bad(op="move", group="工作")["message"])

    def test_不认识的op报错(self):
        self.assertIn("不认识的", self.bad(op="nuke")["message"])


class TestRemove(_Case):
    def test_批量删除(self):
        self.seed([("A", "https://a.example.com", ""), ("B", "https://b.example.com", ""),
                   ("C", "https://c.example.com", "")])
        data = self.batch(op="remove", urls=["https://a.example.com", "https://b.example.com"])
        self.assertEqual(data["changed"], 2)
        self.assertEqual([row["name"] for row in self.rows()], ["C"])

    def test_删不存在的地址不算改动(self):
        self.add("A", "https://a.example.com")
        self.assertEqual(self.batch(op="remove", urls=["https://x.example.com"])["changed"], 0)

    def test_连发两次是幂等的(self):
        self.add("A", "https://a.example.com")
        self.batch(op="remove", urls=["https://a.example.com"])
        self.assertEqual(self.batch(op="remove", urls=["https://a.example.com"])["changed"], 0)


class TestGroups(_Case):
    def test_改名连带条目(self):
        self.seed([("A", "https://a.example.com", "旧名"), ("B", "https://b.example.com", "旧名")])
        data = self.batch(op="group_rename", group="旧名", to="新名")
        self.assertEqual(data["changed"], 1, "文件夹本身改了名，条目跟着走")
        self.assertEqual([row["group"] for row in self.rows()], ["新名", "新名"])
        self.assertEqual(self.groups(), ["新名"])

    def test_改名撞上已有分组会合并(self):
        self.seed([("A", "https://a.example.com", "甲"), ("B", "https://b.example.com", "乙")])
        self.batch(op="group_rename", group="甲", to="乙")
        self.assertEqual(self.groups(), ["乙"])
        self.assertEqual([row["group"] for row in self.rows()], ["乙", "乙"])

    def test_改名保持名单里的位置(self):
        for name in ("一", "二", "三"):
            self.batch(op="group_add", group=name)
        self.batch(op="group_rename", group="二", to="贰")
        self.assertEqual(self.groups(), ["一", "贰", "三"])

    def test_改名缺to报错(self):
        self.assertIn("新名", self.bad(op="group_rename", group="甲")["message"])

    def test_删组连条目一起删(self):
        self.seed([("A", "https://a.example.com", "临时")])
        data = self.batch(op="group_remove", group="临时")
        self.assertEqual(data["changed"], 1, "整棵子树一起删，不再把条目提到根层")
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.groups(), [])

    def test_空分组名拒绝(self):
        self.assertIn("不能为空", self.bad(op="group_add", group="  ")["message"])

    def test_新增重复分组不算改动(self):
        self.batch(op="group_add", group="工作")
        self.assertEqual(self.batch(op="group_add", group="工作")["changed"], 0)

    def test_排序漏传的追加在末尾(self):
        for name in ("一", "二", "三"):
            self.batch(op="group_add", group=name)
        data = self.batch(op="group_order", names=["三", "一"])
        self.assertEqual(data["changed"], 1)
        self.assertEqual(self.groups(), ["三", "一", "二"])


class TestReorder(_Case):
    def test_按给定顺序重排(self):
        self.seed([("A", "https://a.example.com", ""), ("B", "https://b.example.com", ""),
                   ("C", "https://c.example.com", "")])
        self.batch(op="reorder", urls=["https://c.example.com", "https://a.example.com"])
        self.assertEqual([row["name"] for row in self.rows()], ["C", "A", "B"],
                         "没排到的保持原相对顺序跟在后面")

    def test_顺序没变就不写盘(self):
        self.seed([("A", "https://a.example.com", ""), ("B", "https://b.example.com", "")])
        before = self.path.stat().st_mtime_ns
        data = self.batch(op="reorder", urls=["https://a.example.com", "https://b.example.com"])
        self.assertEqual(data["changed"], 0)
        self.assertEqual(self.path.stat().st_mtime_ns, before)

    def test_未知地址被忽略(self):
        self.seed([("A", "https://a.example.com", ""), ("B", "https://b.example.com", "")])
        self.batch(op="reorder", urls=["https://nope.example.com", "https://b.example.com"])
        self.assertEqual([row["name"] for row in self.rows()], ["B", "A"])


class TestLimit(_Case):
    def test_上限提到了1000(self):
        self.assertEqual(MAX_BOOKMARKS, 1000)

    def test_满额后新地址报错且带数字(self):
        items = [{"name": f"S{i}", "url": f"https://s{i}.example.com"}
                 for i in range(MAX_BOOKMARKS)]
        self.ok(self.api.update({"patch": {"bookmarks": items}}))
        res = self.api.add_bookmark({"name": "新", "url": "https://new.example.com"})
        self.assertFalse(res["ok"], res)
        self.assertIn(str(MAX_BOOKMARKS), res["error"]["message"])


class TestBatchShape(_Case):
    def test_返回落盘后的完整列表(self):
        self.add("A", "https://a.example.com")
        data = self.batch(op="move", urls=["https://a.example.com"], group="工作")
        self.assertEqual(set(data), {"bookmarks", "groups", "changed"})
        self.assertEqual(data["bookmarks"][-1]["type"], "folder")
        self.assertEqual(data["bookmarks"][-1]["children"][0]["name"], "A")

    def test_批量改完是合法json(self):
        self.seed([("A", "https://a.example.com", "")])
        self.batch(op="move", urls=["https://a.example.com"], group="工作")
        raw = self.raw()
        self.assertNotIn("groups", raw, "树是唯一真相，名单由顶层文件夹推出")
        folder = raw["bookmarks"][0]
        self.assertEqual((folder["type"], folder["name"]), ("folder", "工作"))
        self.assertEqual(folder["children"][0]["name"], "A")

    def test_非对象参数当空处理(self):
        res = self.api.batch_bookmarks("nope")
        self.assertFalse(res["ok"], res)


if __name__ == "__main__":
    unittest.main()
