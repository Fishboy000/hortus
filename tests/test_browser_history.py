"""浏览器历史（P1-7）的服务端行为测试。

四件必须做对、不能指望前端的事：
1. **同一页去重**——访问一百次是一条记录、`visits` 累加，不是一百条；
2. **两个保留闸门**——30 天与 200 条，先按时间淘汰再按条数封顶；
3. **不该记的不记**——搜索结果页（地址栏已经按关键词记过）、应用内部页；
4. **删除 / 清空幂等**——重复删回 False，清某时间段只动那个时间段。

外加输入历史（`input` → 目标条目）的衰减与孤儿清理。全部在临时目录里跑真实
Store，不 mock 存储层。
"""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from app.api.handlers.browser_history import BrowserHistoryApi
from app.core import browser_history as rules
from app.data.backup_archive import OPTIONAL_NAMES, optional_problem
from app.data.browser_history_store import BrowserHistoryStore
from app.services.browser_history_service import BrowserHistoryService


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = BrowserHistoryStore(self.root / "browser_history.json")
        self.svc = BrowserHistoryService(self.store)
        self.api = BrowserHistoryApi(self.svc)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ---------- 小工具 ----------

    def add(self, url="https://a.example.com/p", title="某站", **extra) -> dict:
        params = {"kind": "page", "url": url, "title": title}
        params.update(extra)
        res = self.api.add(params)
        self.assertTrue(res.get("ok"), res)
        return res["data"]

    def search(self, query, **extra) -> dict:
        params = {"kind": "search", "query": query}
        params.update(extra)
        res = self.api.add(params)
        self.assertTrue(res.get("ok"), res)
        return res["data"]

    def entries(self) -> list[dict]:
        return self.api.get({})["data"]["entries"]

    # ---------- 去重与合并 ----------

    def test_同一页两次只留一条并累加次数(self) -> None:
        self.add(url="https://a.example.com/p")
        self.add(url="https://a.example.com/p?")   # 末尾斜杠不算差异
        rows = self.entries()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["visits"], 2)
        self.assertEqual(rows[0]["url"], "https://a.example.com/p")

    def test_查询串不同算两页(self) -> None:
        self.add(url="https://a.example.com/p?x=1")
        self.add(url="https://a.example.com/p?x=2")
        self.assertEqual(len(self.entries()), 2)

    def test_手敲标记一旦置上不会丢(self) -> None:
        self.add(typed=True)
        self.add(typed=False)
        self.assertTrue(self.entries()[0]["typed"])

    def test_搜索词记成搜索条目(self) -> None:
        self.search("重庆 天气")
        rows = self.entries()
        self.assertEqual(rows[0]["kind"], "search")
        self.assertEqual(rows[0]["query"], "重庆 天气")

    # ---------- 不该记的 ----------

    def test_搜索结果页不再记一条(self) -> None:
        data = self.add(url="https://www.bing.com/search?q=%E5%A4%A9%E6%B0%94")
        self.assertFalse(data["added"])
        self.assertEqual(len(self.entries()), 0)

    def test_应用内部页不记(self) -> None:
        for url in ("http://127.0.0.1:8866/preview?p=x", "http://127.0.0.1:8866/start.html"):
            self.assertFalse(self.add(url=url)["added"])
        self.assertEqual(len(self.entries()), 0)

    def test_非网页协议不记(self) -> None:
        res = self.api.add({"kind": "page", "url": "about:blank"})
        self.assertFalse(res.get("ok"))

    # ---------- 保留 ----------

    def test_超过30天的条目被裁掉(self) -> None:
        now = int(time.time() * 1000)
        self.store.write({"entries": [
            rules.entry({"url": "https://old.example.com/", "title": "旧"}, now - 31 * 86400000),
            rules.entry({"url": "https://new.example.com/", "title": "新"}, now),
        ], "inputs": []})
        self.add(url="https://fresh.example.com/")
        urls = [one["url"] for one in self.entries()]
        self.assertNotIn("https://old.example.com/", urls)
        self.assertIn("https://new.example.com/", urls)

    def test_超过200条按最近优先封顶(self) -> None:
        now = int(time.time() * 1000)
        rows = [rules.entry({"url": f"https://s{i}.example.com/", "title": f"站{i}"},
                            now - i * 60000) for i in range(rules.MAX_ENTRIES)]
        self.store.write({"entries": rows, "inputs": []})
        self.add(url="https://brand-new.example.com/")
        got = self.entries()
        self.assertEqual(len(got), rules.MAX_ENTRIES)
        self.assertEqual(got[0]["url"], "https://brand-new.example.com/")

    def test_非有限时间戳按零处理(self) -> None:
        self.assertEqual(rules._int(float("inf")), 0)
        self.assertEqual(rules._int(float("nan")), 0)

    # ---------- 删除 / 清空 ----------
    def test_删除幂等(self) -> None:
        self.add()
        key = self.entries()[0]["id"]
        self.assertTrue(self.api.remove({"id": key})["data"]["removed"])
        self.assertFalse(self.api.remove({"id": key})["data"]["removed"])

    def test_清空全部(self) -> None:
        self.add(url="https://a.example.com/")
        self.search("某个词")
        data = self.api.clear({"range": "all"})["data"]
        self.assertEqual(data["removed"], 2)
        self.assertEqual(self.entries(), [])

    def test_只清最近一小时(self) -> None:
        now = int(time.time() * 1000)
        self.store.write({"entries": [
            rules.entry({"url": "https://old.example.com/"}, now - 2 * 3600000),
        ], "inputs": []})
        self.add(url="https://now.example.com/")
        self.api.clear({"range": "hour"})
        urls = [one["url"] for one in self.entries()]
        self.assertEqual(urls, ["https://old.example.com/"])

    def test_不认识的时间段报错而不是全清(self) -> None:
        self.add()
        res = self.api.clear({"range": "forever"})
        self.assertFalse(res.get("ok"))
        self.assertEqual(len(self.entries()), 1)

    # ---------- 输入历史 ----------

    def test_输入历史按0点9衰减并封顶(self) -> None:
        self.add(url="https://a.example.com/", input="某站")
        self.add(url="https://a.example.com/", input="某站")
        row = self.store.read()["inputs"][0]
        self.assertAlmostEqual(row["count"], 1.9, places=3)
        for _ in range(80):
            self.add(url="https://a.example.com/", input="某站")
        self.assertGreater(self.store.read()["inputs"][0]["count"], 9.99)
        self.assertLessEqual(self.store.read()["inputs"][0]["count"], rules.INPUT_CAP)

    def test_条目被删后输入历史跟着消失(self) -> None:
        self.add(url="https://a.example.com/", input="某站")
        self.api.remove({"id": self.entries()[0]["id"]})
        self.assertEqual(self.store.read()["inputs"], [])


class TestBackup(unittest.TestCase):
    """历史文件进了备份清单，且坏形状会被整包拒绝（写包与恢复共用这把尺）。"""

    def test_在可选清单里(self) -> None:
        self.assertIn("browser_history.json", OPTIONAL_NAMES)

    def test_坏形状被拒(self) -> None:
        self.assertNotEqual(optional_problem("browser_history.json", {"entries": {}}), "")
        self.assertEqual(optional_problem("browser_history.json",
                                          {"entries": [], "inputs": []}), "")


if __name__ == "__main__":
    unittest.main()
