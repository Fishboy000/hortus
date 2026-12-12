"""内置浏览器「收藏当前页」的第二半：改名 / 换文件夹 / 移除。

为什么这三件事要单独有接口（而不是让前端读一份、改完整份写回）：
收藏面板（起始页那个标签）与内置浏览器面板可能同时开着，读-改-写的窗口里
后写的那份会把对方刚改的盖掉。`update_bookmark` / `remove_bookmark` 都是
「一次读、一次写」，这里钉住的就是它们的行为边界：

1. **按归一化地址定位**：同一页的 http / https、末尾斜杠、#锚点写法都算同一条；
2. **幂等**：改不存在的、删不存在的都回 `updated/removed=False`，不报错
   ——前端是乐观更新，重复删不该弹红字；
3. **只动这一条**：图标盘、壁纸、别的收藏一个字节都不碰。

全部在临时目录里跑真实 Store，不 mock 存储层。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.api.handlers.startpage import StartPageApi
from app.data.startpage_store import GROUP_MAX, StartPageStore
from app.services.startpage_service import StartPageService


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wall = self.root / "wallpapers"
        self.wall.mkdir()
        self.store = StartPageStore(self.root / "startpage.json")
        self.svc = StartPageService(self.store, self.wall)
        self.api = StartPageApi(self.svc)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ---------- 小工具 ----------

    def seed(self) -> None:
        res = self.api.update({"patch": {
            "apps": [{"name": "GitHub", "url": "https://github.com/", "icon": ""}],
            "bookmarks": [
                {"name": "MDN", "url": "https://developer.mozilla.org/docs", "group": "前端"},
                {"name": "React", "url": "https://react.dev/", "group": "前端"},
                {"name": "菜谱", "url": "https://cook.example.com/a", "group": "生活"},
            ],
        }})
        self.assertTrue(res.get("ok"), res)

    def bookmarks(self) -> list[dict]:
        # 树是唯一真相，这里断言的是工具栏口径的扁平行（group = 文件夹路径）
        return self.api.get({})["data"]["bookmarkRows"]

    def names(self) -> list[str]:
        return [row["name"] for row in self.bookmarks()]

    def update(self, **params) -> dict:
        res = self.api.update_bookmark(params)
        self.assertTrue(res.get("ok"), res)
        return res["data"]

    def remove(self, **params) -> dict:
        res = self.api.remove_bookmark(params)
        self.assertTrue(res.get("ok"), res)
        return res["data"]


class TestUpdate(_Case):
    def test_rename_keeps_url_and_folder(self):
        self.seed()
        data = self.update(url="https://react.dev/", name="React 文档")
        self.assertTrue(data["updated"])
        self.assertEqual(self.names(), ["MDN", "React 文档", "菜谱"])
        self.assertEqual(self.bookmarks()[1]["group"], "前端")
        self.assertEqual(self.bookmarks()[1]["url"], "https://react.dev/")

    def test_move_to_another_folder(self):
        self.seed()
        data = self.update(url="https://react.dev/", group="工作")
        self.assertTrue(data["updated"])
        row = next(r for r in self.bookmarks() if r["name"] == "React")
        self.assertEqual(row["group"], "工作")

    def test_move_to_ungrouped(self):
        self.seed()
        self.update(url="https://react.dev/", group="")
        row = next(r for r in self.bookmarks() if r["name"] == "React")
        self.assertEqual(row["group"], "")

    def test_name_and_group_together(self):
        self.seed()
        self.update(url="https://cook.example.com/a", name="下厨房", group="生活")
        self.assertEqual(self.bookmarks()[2]["name"], "下厨房")
        self.assertEqual(self.bookmarks()[2]["group"], "生活")

    def test_same_site_written_differently_is_the_same_row(self):
        # http / 大写主机 / 末尾斜杠 / #锚点都算同一页（与 _url_key 同口径）
        self.seed()
        data = self.update(url="http://REACT.dev/#top", name="改了")
        self.assertTrue(data["updated"])
        self.assertEqual(self.names(), ["MDN", "改了", "菜谱"])

    def test_empty_name_does_not_wipe_it(self):
        # 用户把输入框清空只是没想好，不该把那条变成无名条目
        self.seed()
        data = self.update(url="https://react.dev/", name="   ")
        self.assertFalse(data["updated"])
        self.assertEqual(self.names()[1], "React")

    def test_group_is_trimmed_and_capped(self):
        self.seed()
        self.update(url="https://react.dev/", group="  " + "长" * 40 + "  ")
        row = next(r for r in self.bookmarks() if r["name"] == "React")
        self.assertEqual(row["group"], "长" * GROUP_MAX)

    def test_unknown_url_reports_false_not_error(self):
        self.seed()
        data = self.update(url="https://nope.example.com/", name="X")
        self.assertFalse(data["updated"])
        self.assertIsNone(data["item"])
        self.assertEqual(data["total"], 3)

    def test_missing_url_is_rejected(self):
        self.seed()
        res = self.api.update_bookmark({"name": "X"})
        self.assertFalse(res.get("ok"), res)
        self.assertIn("url", res["error"]["message"])

    def test_noop_patch_reports_unchanged(self):
        self.seed()
        data = self.update(url="https://react.dev/", name="React", group="前端")
        self.assertFalse(data["updated"])
        self.assertEqual(data["item"]["name"], "React")

    def test_does_not_touch_apps_or_other_rows(self):
        self.seed()
        before = self.api.get({})["data"]
        self.update(url="https://react.dev/", group="工作")
        after = self.api.get({})["data"]
        self.assertEqual(after["apps"], before["apps"])
        self.assertEqual(after["wallpaper"], before["wallpaper"])
        for name in ("MDN", "菜谱"):
            self.assertEqual(self._row(after, name), self._row(before, name))

    def _row(self, data, name):
        return next(r for r in data["bookmarkRows"] if r["name"] == name)

    def test_move_by_folder_id(self):
        # 新面板按 id 落点：同名的两个嵌套文件夹不会因为名字含糊而移错
        self.seed()
        res = self.api.batch_bookmarks({"op": "folder_add", "name": "工作"})
        self.assertTrue(res.get("ok"), res)
        fid = res["data"]["folder"]
        data = self.update(url="https://react.dev/", folder=fid)
        self.assertTrue(data["updated"])
        row = next(r for r in self.bookmarks() if r["name"] == "React")
        self.assertEqual((row["folderId"], row["group"]), (fid, "工作"))

    def test_unknown_folder_is_rejected(self):
        self.seed()
        res = self.api.update_bookmark({"url": "https://react.dev/", "folder": "nope"})
        self.assertFalse(res.get("ok"), res)

    def test_new_group_creates_folder(self):
        self.seed()
        data = self.update(url="https://react.dev/", group="阅读")
        self.assertTrue(data["updated"])
        self.assertIn("阅读", self.api.get({})["data"]["groups"])

    def test_survives_reload_from_disk(self):
        self.seed()
        self.update(url="https://react.dev/", name="R", group="新组")
        fresh = StartPageService(StartPageStore(self.root / "startpage.json"), self.wall)
        row = next(r for r in fresh.read()["bookmarkRows"] if r["name"] == "R")
        self.assertEqual(row["group"], "新组")


class TestRemove(_Case):
    def test_removes_one(self):
        self.seed()
        data = self.remove(url="https://react.dev/")
        self.assertTrue(data["removed"])
        self.assertEqual(data["total"], 2)
        self.assertEqual(self.names(), ["MDN", "菜谱"])

    def test_same_site_written_differently(self):
        self.seed()
        self.assertTrue(self.remove(url="http://REACT.dev#x")["removed"])
        self.assertEqual(self.names(), ["MDN", "菜谱"])

    def test_missing_row_is_idempotent(self):
        self.seed()
        data = self.remove(url="https://nope.example.com/")
        self.assertFalse(data["removed"])
        self.assertEqual(data["total"], 3)
        self.assertEqual(len(self.bookmarks()), 3)

    def test_twice(self):
        self.seed()
        self.assertTrue(self.remove(url="https://react.dev/")["removed"])
        self.assertFalse(self.remove(url="https://react.dev/")["removed"])
        self.assertEqual(len(self.bookmarks()), 2)

    def test_missing_url_is_rejected(self):
        self.seed()
        res = self.api.remove_bookmark({})
        self.assertFalse(res.get("ok"), res)
        self.assertIn("url", res["error"]["message"])

    def test_removing_last_one_leaves_a_valid_file(self):
        res = self.api.update({"patch": {"bookmarks": [
            {"name": "唯一", "url": "https://only.example.com/", "group": ""}]}})
        self.assertTrue(res.get("ok"), res)
        self.assertTrue(self.remove(url="https://only.example.com/")["removed"])
        self.assertEqual(self.bookmarks(), [])
        fresh = StartPageService(StartPageStore(self.root / "startpage.json"), self.wall)
        self.assertEqual(fresh.read()["bookmarks"], [])

    def test_does_not_touch_apps(self):
        self.seed()
        before = self.api.get({})["data"]["apps"]
        self.remove(url="https://cook.example.com/a")
        self.assertEqual(self.api.get({})["data"]["apps"], before)


if __name__ == "__main__":
    unittest.main()
