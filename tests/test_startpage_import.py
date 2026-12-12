"""起始页配置导出 / 导入（P0-3）的服务端行为测试。

走真实的 `StartPageApi`（含 @envelope 信封）+ 真实 `StartPageStore` 写盘，
覆盖交办单验收：导出 → 清空 → 导入逐条还原；壁纸原件缺失时提示并回落纯色。

另外钉住一条边界：导入走的是同一个 `startpage_set`，只是多带 `importing`
标志；不带标志的普通设置路径**语义一点不变**（壁纸不存在仍然报错）。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.api.handlers.startpage import StartPageApi
from app.core import bookmark_tree
from app.data.startpage_store import StartPageStore
from app.services.startpage_service import StartPageService


def _apps(count: int) -> list[dict]:
    # x/y（自由摆位）与 icon 都是规范化后一定有的字段：没有就按数组顺序补空位
    return [{"id": f"a{i}", "name": f"站点{i}",
             "url": f"https://a{i}.example.com", "icon": "",
             "iconType": "auto", "bg": "", "x": i % 6, "y": i // 6}
            for i in range(count)]


def _bookmarks(count: int) -> list[dict]:
    # group（P1-5 的老字段）与 at（收藏时间）都是规范化前可能出现的键：
    # 无 group 的条目迁移后留在根层，at 未知为 0
    return [{"id": f"b{i}", "name": f"收藏{i}",
             "url": f"https://b{i}.example.com", "group": "", "at": 0}
            for i in range(count)]


def _root_icons(count: int) -> list[dict]:
    # 无分组的收藏迁移后就是根层站点节点
    return [{"id": f"b{i}", "type": "icon", "name": f"收藏{i}",
             "url": f"https://b{i}.example.com", "at": 0}
            for i in range(count)]


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wall = self.root / "wallpapers"
        self.wall.mkdir()
        self.svc = StartPageService(StartPageStore(self.root / "startpage.json"),
                                    self.wall)
        self.api = StartPageApi(self.svc)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _wallpaper(self, name: str = "wp.png") -> str:
        (self.wall / name).write_bytes(b"wallpaper-bytes")
        return name

    def _set(self, **patch) -> dict:
        result = self.api.update({"patch": patch})
        self.assertTrue(result["ok"], result)
        return result["data"]

    def _get(self) -> dict:
        return self.api.get({})["data"]

    def _import(self, patch) -> dict:
        return self.api.update({"patch": patch, "importing": True})


class TestAcceptance(_Case):
    """交办单验收项。"""

    def test_导出清空再导入图标与收藏逐条还原(self) -> None:
        name = self._wallpaper()
        self._set(wallpaper={"file": name, "kind": "image", "dim": 0.5,
                             "blur": 3, "ink": "dark"},
                  apps=_apps(3), bookmarks=_bookmarks(4))
        # 前端导出是 JSON 序列化往返：只有文件名，没有原件字节
        exported = json.loads(json.dumps(self._get()))
        self.assertLess(len(json.dumps(exported)), 2000)
        self.assertEqual(exported["wallpaper"]["file"], name)

        self._set(wallpaper={"file": "", "kind": "none"}, apps=[], bookmarks=[])
        self.assertEqual(self._get()["apps"], [])
        self.assertEqual(self._get()["bookmarks"], [])

        result = self._import(exported)
        self.assertTrue(result["ok"], result)
        data = result["data"]
        self.assertEqual(data["apps"], _apps(3))
        self.assertEqual(data["bookmarks"], _root_icons(4))
        self.assertEqual(data["wallpaper"]["file"], name)
        self.assertEqual(data["wallpaper"]["dim"], 0.5)
        self.assertEqual(data["wallpaper"]["ink"], "dark")
        self.assertFalse(data["missing_wallpaper"])
        self.assertEqual(data["imported"], {"apps": 3, "bookmarks": 4,
                                             "backgrounds": 1})

    def test_壁纸文件缺失时提示并回落纯色(self) -> None:
        exported = {"version": 1,
                    "wallpaper": {"file": "gone.mp4", "kind": "video",
                                  "dim": 0.4, "blur": 2, "ink": "light"},
                    "apps": _apps(2), "bookmarks": _bookmarks(1)}
        result = self._import(exported)
        self.assertTrue(result["ok"], result)
        data = result["data"]
        self.assertEqual(data["wallpaper"]["file"], "")
        self.assertEqual(data["wallpaper"]["kind"], "none")
        self.assertTrue(data["missing_wallpaper"], "前端靠这个标记提示")
        self.assertEqual(data["wallpaper"]["dim"], 0.4, "外观参数不该一起丢")
        self.assertEqual(data["apps"], _apps(2))
        self.assertEqual(data["bookmarks"], _root_icons(1))

    def test_返回值仍是完整view加两个导入标记(self) -> None:
        data = self._import({"apps": [], "bookmarks": []})["data"]
        self.assertEqual(set(data), {"version", "wallpaper", "backgrounds",
                                     "rotation", "apps", "bookmarks",
                                     "groups", "bookmarkRows",
                                     "missing_wallpaper", "imported"})

    def test_文件夹整包还原(self) -> None:
        exported = {"version": 1, "apps": [], "bookmarks": [
            {"type": "folder", "name": "工作", "children": [
                {"name": "MDN", "url": "https://m.example.com"}]}]}
        data = self._import(exported)["data"]
        self.assertEqual(bookmark_tree.tops(data["bookmarks"]), ["工作"])
        self.assertEqual([(row["name"], row["group"]) for row in
                          bookmark_tree.flatten(data["bookmarks"])],
                         [("MDN", "工作")])

    def test_旧扁平导出仍能导入(self) -> None:
        # 升级前导出的文件还是 group 口径：照旧迁移成同名文件夹
        data = self._import({"version": 1, "apps": [], "bookmarks": [
            {"name": "A", "url": "https://a.example.com", "group": "工作"}],
            "groups": ["阅读"]})["data"]
        self.assertEqual([node["name"] for node in data["bookmarks"]], ["阅读", "工作"])


class TestShape(_Case):
    """形状校验必须在服务端做，前端 JSON 不可信。"""

    def test_非对象一律拒绝(self) -> None:
        for raw in (None, [], "text", 42, True):
            with self.subTest(raw=raw):
                result = self._import(raw)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["code"], "INVALID_ARG")

    def test_列表不是数组时拒绝且不写盘(self) -> None:
        for patch in ({"apps": "bad", "bookmarks": []},
                      {"apps": [], "bookmarks": {"a": 1}}):
            with self.subTest(patch=patch):
                result = self._import(patch)
                self.assertFalse(result["ok"])
        self.assertEqual(self._get()["apps"], [])

    def test_壁纸块不是对象时拒绝(self) -> None:
        for wall in ("wp.png", [], 7):
            with self.subTest(wall=wall):
                result = self._import({"wallpaper": wall, "apps": [], "bookmarks": []})
                self.assertFalse(result["ok"])

    def test_脏条目逐条清洗但不污染结果(self) -> None:
        dirty = [
            {"name": "好站点", "url": "https://ok.example.com"},
            {"name": "脚本", "url": "javascript:alert(1)"},
            "not-an-object",
            {"name": "", "url": "https://empty.example.com"},
        ]
        data = self._import({"apps": dirty, "bookmarks": []})["data"]
        self.assertEqual(len(data["apps"]), 1)
        self.assertEqual(data["apps"][0]["url"], "https://ok.example.com")

    def test_收藏只收http地址(self) -> None:
        data = self._import({"apps": [], "bookmarks": [
            {"name": "脚本", "url": "javascript:alert(1)"},
            {"name": "好", "url": "https://ok.example.com"}]})["data"]
        self.assertEqual([node["name"] for node in data["bookmarks"]], ["好"])

    def test_超过列表上限仍报错(self) -> None:
        from app.services.startpage_service import MAX_BOOKMARKS
        too_many = _bookmarks(MAX_BOOKMARKS + 1)
        result = self._import({"apps": [], "bookmarks": too_many})
        self.assertFalse(result["ok"])


class TestBranch(_Case):
    """importing 分支不能改变普通 startpage_set 的语义。"""

    def test_普通设置传不存在的壁纸仍报错(self) -> None:
        result = self.api.update({"patch": {"wallpaper": {"file": "gone.mp4"}}})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INVALID_ARG")

    def test_带importing标志才走回落(self) -> None:
        result = self.api.update({"patch": {"wallpaper": {"file": "gone.mp4"},
                                            "apps": [], "bookmarks": []},
                                  "importing": True})
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["data"]["missing_wallpaper"])

    def test_缺wallpaper块时不动当前壁纸(self) -> None:
        name = self._wallpaper()
        self._set(wallpaper={"file": name, "kind": "image"},
                  apps=[], bookmarks=[])
        data = self._import({"apps": _apps(1), "bookmarks": []})["data"]
        self.assertEqual(data["wallpaper"]["file"], name)

    def test_导出内容不含壁纸原件字节(self) -> None:
        name = self._wallpaper()
        (self.wall / name).write_bytes(b"X" * 4096)
        self._set(wallpaper={"file": name, "kind": "image"},
                  apps=_apps(1), bookmarks=[])
        text = json.dumps(self._get())
        self.assertNotIn("X" * 16, text)
        self.assertIn(name, text)


if __name__ == "__main__":
    unittest.main()
