"""内置浏览器「收藏当前页」（P1-6）的服务端行为测试。

这个接口只为工具栏按钮存在，所以它必须自己把三件事做对，不能指望前端：
1. **重复点不产生第二条**——判重按 `_url_key` 归一化后的地址比（协议 / 大小写 /
   默认端口 / 末尾斜杠 / #锚点都不算差异，query 算）；
2. **满了要有话说**——收藏到 `MAX_BOOKMARKS` 时报错，而不是静默丢掉；
   但「加一条已经在里面的地址」永远回 duplicate，不因为满了就变成报错；
3. **id 自己生成**——不能用 `url[:64]` 兜底，同站两条（同前缀 URL）会撞 id。

全部在临时目录里跑真实 Store，不 mock 存储层。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.api.handlers.startpage import StartPageApi
from app.data.startpage_store import StartPageStore
from app.services.startpage_service import MAX_BOOKMARKS, StartPageService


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

    def add(self, name="某站", url="https://a.example.com/", **extra) -> dict:
        """调一次接口，返回 data；失败直接让用例炸掉。"""
        params = {"name": name, "url": url}
        params.update(extra)
        res = self.api.add_bookmark(params)
        self.assertTrue(res.get("ok"), res)
        return res["data"]

    def fill(self, count: int) -> None:
        items = [{"name": f"站点{i}", "url": f"https://s{i}.example.com/"}
                 for i in range(count)]
        res = self.api.update({"patch": {"bookmarks": items}})
        self.assertTrue(res.get("ok"), res)

    def bookmarks(self) -> list[dict]:
        # 工具栏口径的扁平行：树是唯一真相，group / folderId 由投影带出来
        return self.api.get({})["data"]["bookmarkRows"]


class TestAdd(_Case):
    def test_adds_one(self):
        data = self.add(name="GitHub", url="https://github.com/")
        self.assertTrue(data["added"])
        self.assertFalse(data["duplicate"])
        self.assertEqual(data["total"], 1)
        saved = self.bookmarks()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["name"], "GitHub")
        self.assertEqual(saved[0]["url"], "https://github.com/")

    def test_returns_only_counts_not_the_whole_list(self):
        # 前端只拿它来提示，不需要搬 300 条回去
        data = self.add()
        self.assertEqual(sorted(data), ["added", "duplicate", "total"])

    def test_id_is_generated(self):
        self.add(url="https://a.example.com/one")
        self.add(name="二", url="https://a.example.com/two")
        ids = [b["id"] for b in self.bookmarks()]
        self.assertEqual(len(set(ids)), 2, ids)

    def test_group_is_kept(self):
        self.add(name="文档", url="https://doc.example.com/", group="工作")
        self.assertEqual(self.bookmarks()[0]["group"], "工作")

    def test_group_defaults_to_empty(self):
        self.add()
        self.assertEqual(self.bookmarks()[0]["group"], "")

    def test_folder_id_is_kept(self):
        # 新面板按 id 落点；工具栏仍按名字写，两种参数都要认
        res = self.api.batch_bookmarks({"op": "folder_add", "name": "工作"})
        self.assertTrue(res.get("ok"), res)
        fid = res["data"]["folder"]
        self.add(url="https://doc.example.com/", folder=fid)
        row = self.bookmarks()[0]
        self.assertEqual((row["folderId"], row["group"]), (fid, "工作"))

    def test_missing_folder_is_rejected(self):
        res = self.api.add_bookmark({"name": "文档", "url": "https://doc.example.com/",
                                     "folder": "nope"})
        self.assertFalse(res.get("ok"), res)


class TestDuplicate(_Case):
    def test_same_url_twice_makes_one(self):
        self.add()
        data = self.add()
        self.assertFalse(data["added"])
        self.assertTrue(data["duplicate"])
        self.assertEqual(data["total"], 1)
        self.assertEqual(len(self.bookmarks()), 1)

    def test_name_does_not_matter(self):
        # 同一页被收藏两次时标题可能不一样（SPA 改了 title），仍算同一条
        self.add(name="旧标题", url="https://a.example.com/")
        data = self.add(name="新标题", url="https://a.example.com/")
        self.assertFalse(data["added"])
        self.assertEqual(self.bookmarks()[0]["name"], "旧标题")

    def test_trailing_slash_is_the_same_page(self):
        self.add(url="https://a.example.com/page/")
        data = self.add(url="https://a.example.com/page")
        self.assertFalse(data["added"], data)

    def test_anchor_is_the_same_page(self):
        self.add(url="https://a.example.com/doc#intro")
        data = self.add(url="https://a.example.com/doc#ch2")
        self.assertFalse(data["added"], data)

    def test_scheme_and_host_case_are_the_same_site(self):
        self.add(url="http://A.Example.com/x")
        data = self.add(url="https://a.example.com/x")
        self.assertFalse(data["added"], data)

    def test_default_port_is_the_same_site(self):
        self.add(url="https://a.example.com:443/x")
        data = self.add(url="https://a.example.com/x")
        self.assertFalse(data["added"], data)

    def test_query_string_is_a_different_page(self):
        # 搜索结果的 ?q= 不同就是不同内容，不能并成一条
        self.add(url="https://a.example.com/s?q=一")
        data = self.add(name="二", url="https://a.example.com/s?q=二")
        self.assertTrue(data["added"], data)
        self.assertEqual(len(self.bookmarks()), 2)

    def test_other_path_is_a_different_page(self):
        self.add(url="https://a.example.com/one")
        data = self.add(name="二", url="https://a.example.com/two")
        self.assertTrue(data["added"], data)


class TestReject(_Case):
    def bad(self, params) -> dict:
        res = self.api.add_bookmark(params)
        self.assertFalse(res.get("ok"), res)
        return res["error"]

    def test_missing_name(self):
        err = self.bad({"url": "https://a.example.com/"})
        self.assertIn("名称", err["message"])

    def test_missing_url(self):
        self.bad({"name": "某站"})

    def test_non_http_scheme(self):
        # 收藏夹只放网页；file:// / javascript: 之类一律不进
        for url in ("file:///C:/x.html", "javascript:alert(1)", "ftp://a.example.com/"):
            self.bad({"name": "某站", "url": url})

    def test_not_an_object(self):
        self.bad("https://a.example.com/")


class TestLimit(_Case):
    def test_full_list_rejects_new_url(self):
        self.fill(MAX_BOOKMARKS)
        err = self.bad_new("https://new.example.com/")
        self.assertIn(str(MAX_BOOKMARKS), err["message"])

    def test_full_list_still_reports_duplicate(self):
        # 满了以后点收藏一个**已经收过**的页面，应该是「已收藏」而不是「最多 300 个」
        self.fill(MAX_BOOKMARKS)
        data = self.add(name="站点0", url="https://s0.example.com")
        self.assertTrue(data["duplicate"])
        self.assertEqual(data["total"], MAX_BOOKMARKS)

    def bad_new(self, url: str) -> dict:
        res = self.api.add_bookmark({"name": "新站", "url": url})
        self.assertFalse(res.get("ok"), res)
        return res["error"]


class TestUrlKey(unittest.TestCase):
    """`url_key` 单独钉一遍：它是判重的唯一口径，别被后面「顺手优化」改坏。

    口径实现在 `app/core/bookmark_rules.py`（服务层 400 行红线，纯函数搬去 core），
    前端 `urlKey`（browser-fav.js / bm/model.js）必须与它同口径。
    """

    def key(self, url: str) -> str:
        from app.core.bookmark_rules import url_key
        return url_key(url)

    def test_shapes(self):
        same = [
            "https://a.com/x",
            "http://a.com/x",
            "https://a.com/x/",
            "https://A.COM/x",
            "https://a.com:443/x",
            "https://a.com/x#top",
        ]
        keys = {self.key(u) for u in same}
        self.assertEqual(len(keys), 1, keys)

    def test_query_kept(self):
        self.assertNotEqual(self.key("https://a.com/s?q=1"), self.key("https://a.com/s?q=2"))

    def test_non_default_port_kept(self):
        self.assertNotEqual(self.key("https://a.com:8443/x"), self.key("https://a.com/x"))

    def test_malformed_port_falls_back_to_raw(self):
        # 端口不是数字时 urlsplit 会在取 .port 时抛，别让整个收藏动作跟着炸
        raw = "https://a.com:abc/x"
        self.assertEqual(self.key(raw), raw)

    def test_ipv6_host_keeps_brackets(self):
        # 方括号是 IPv6 的边界：[::1]:8080 与 [::1:8080] 是两条不同的地址
        self.assertEqual(self.key("http://[::1]:8080/x"), "//[::1]:8080/x")
        self.assertNotEqual(self.key("http://[::1]:8080/x"),
                            self.key("http://[::1:8080]/x"))
        self.assertEqual(self.key("https://[::1]/x"), "//[::1]/x")


if __name__ == "__main__":
    unittest.main()
