"""收藏从「平铺 group」迁到「文件夹树」后的服务端行为测试。

2026-11-16 起唯一真相是树：文件夹项带 children，站点项带 url。老文件的
`bookmarks[].group` 与顶层 `groups` 名单在读取时迁移成同名文件夹，写回时只写树。
这里钉住迁移与读形状：

1. 旧 group → 同名文件夹；无 group 的条目留根层；顶层名单的空分组保留；
2. 文件夹名去空格、截断，非字符串也能兜住；
3. 图标（apps）不沾收藏字段；
4. 整份替换只保留本次出现的文件夹，导入则整包还原。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.api.handlers.startpage import StartPageApi
from app.core import bookmark_tree
from app.data import startpage_store
from app.data.startpage_store import StartPageStore
from app.services import startpage_service
from app.services.startpage_service import StartPageService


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

    def _set(self, **patch) -> dict:
        result = self.api.update({"patch": patch})
        self.assertTrue(result["ok"], result)
        return result["data"]

    def _get(self) -> dict:
        return self.api.get({})["data"]

    def _raw(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))


class TestMigration(_Case):
    """读侧：老扁平数据与顶层名单。"""

    def test_旧的group字段迁移成文件夹(self) -> None:
        self._set(bookmarks=[{"id": "b1", "name": "MDN",
                              "url": "https://developer.mozilla.org", "group": "前端"}])
        tree = self._get()["bookmarks"]
        self.assertEqual(tree[0]["type"], bookmark_tree.FOLDER)
        self.assertEqual(tree[0]["name"], "前端")
        self.assertEqual(tree[0]["children"][0]["name"], "MDN")

    def test_根层无分组的旧收藏留在根层(self) -> None:
        self._set(bookmarks=[{"id": "b1", "name": "MDN",
                              "url": "https://developer.mozilla.org"}])
        tree = self._get()["bookmarks"]
        self.assertEqual(tree[0]["type"], bookmark_tree.ICON)
        self.assertEqual(self._get()["bookmarkRows"][0]["group"], "")

    def test_顶层groups的空分组保留成空文件夹(self) -> None:
        self._set(bookmarks=[], groups=["阅读", "工作"])
        tree = self._get()["bookmarks"]
        self.assertEqual([node["name"] for node in tree], ["阅读", "工作"])
        self.assertEqual([node["children"] for node in tree], [[], []])
        self.assertEqual(self._get()["groups"], ["阅读", "工作"])

    def test_直接落在磁盘上的老文件也能读(self) -> None:
        # 模拟升级前留下的 startpage.json：扁平 group + 顶层名单
        self.path.write_text(json.dumps({
            "version": 1,
            "bookmarks": [{"id": "b1", "name": "老收藏",
                           "url": "https://old.example.com", "group": "旧组"}],
            "groups": ["空组"],
        }, ensure_ascii=False), encoding="utf-8")
        data = self.store.read()
        self.assertEqual(bookmark_tree.tops(data["bookmarks"]), ["空组", "旧组"])
        rows = bookmark_tree.flatten(data["bookmarks"])
        self.assertEqual(rows[0]["group"], "旧组")

    def test_文件夹名去空格并截断(self) -> None:
        self._set(bookmarks=[{"id": "b1", "name": "MDN",
                              "url": "https://developer.mozilla.org",
                              "group": "  " + "长" * 40 + "  "}])
        folder = self._get()["bookmarks"][0]
        self.assertEqual(folder["name"], "长" * startpage_store.GROUP_MAX)

    def test_group不是字符串也能兜住(self) -> None:
        self._set(bookmarks=[{"id": "b1", "name": "MDN",
                              "url": "https://developer.mozilla.org", "group": 42}])
        self.assertEqual(self._get()["bookmarks"][0]["name"], "42")

    def test_图标不带分组字段(self) -> None:
        self._set(apps=[{"id": "a1", "name": "GitHub", "url": "https://github.com"}])
        self.assertNotIn("group", self._get()["apps"][0])

    def test_写盘只有树没有groups键(self) -> None:
        self._set(bookmarks=[{"name": "A", "url": "https://a.example.com",
                              "group": "工作"}], groups=["阅读"])
        raw = self._raw()
        self.assertNotIn("groups", raw)
        self.assertEqual([node["name"] for node in raw["bookmarks"]], ["阅读", "工作"])


class TestService(_Case):
    """业务层：名单语义与整包还原。"""

    def test_分组名上限与存储层一致(self) -> None:
        self.assertEqual(startpage_service.GROUP_MAX, startpage_store.GROUP_MAX)

    def test_同一文件夹的条目各自留存(self) -> None:
        data = self._set(bookmarks=[
            {"id": "b1", "name": "A", "url": "https://a.example.com", "group": "工作"},
            {"id": "b2", "name": "B", "url": "https://b.example.com", "group": "工作"},
            {"id": "b3", "name": "C", "url": "https://c.example.com", "group": "生活"},
        ])
        groups = [row["group"] for row in data["bookmarkRows"]]
        self.assertEqual(groups, ["工作", "工作", "生活"])

    def test_整份替换只保留出现的文件夹(self) -> None:
        self._set(bookmarks=[
            {"id": "b1", "name": "A", "url": "https://a.example.com", "group": "工作"},
            {"id": "b2", "name": "B", "url": "https://b.example.com", "group": "生活"},
        ])
        data = self._set(bookmarks=[
            {"id": "b2", "name": "B", "url": "https://b.example.com", "group": "生活"},
        ])
        self.assertEqual(bookmark_tree.tops(data["bookmarks"]), ["生活"])
        self.assertEqual([row["name"] for row in data["bookmarkRows"]], ["B"])

    def test_导入保留文件夹(self) -> None:
        exported = {"apps": [], "bookmarks": [
            {"type": "folder", "name": "工作", "children": [
                {"id": "b1", "name": "A", "url": "https://a.example.com"}]},
            {"id": "b2", "name": "B", "url": "https://b.example.com"},
        ]}
        result = self.api.update({"patch": exported, "importing": True})
        self.assertTrue(result["ok"], result)
        data = result["data"]
        self.assertEqual(bookmark_tree.tops(data["bookmarks"]), ["工作"])
        self.assertEqual([(row["name"], row["group"]) for row in
                          bookmark_tree.flatten(data["bookmarks"])],
                         [("A", "工作"), ("B", "")])

    def test_脏分组名不挡条目入库(self) -> None:
        data = self._set(bookmarks=[{"id": "b1", "name": "A",
                                     "url": "https://a.example.com", "group": "   "}])
        self.assertEqual(len(data["bookmarks"]), 1)
        self.assertEqual(data["bookmarkRows"][0]["group"], "")


if __name__ == "__main__":
    unittest.main()
