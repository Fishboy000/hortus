"""图标盘摆位：`startpage_set` / `startpage_get` 对 x/y 的服务端口径。

前端把「拖到哪一格」写成 (x, y) 随整份 apps 提交；后端 `_app_items` 只做单条
形状，唯一性、缺失兜底与老 slot 升级都归 `app_grid.normalize`。这里从 API 层
（含 @envelope 信封）钉住：合法坐标原样落盘、重复与非法被规范化、老数据也能保存。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.api.handlers.startpage import StartPageApi
from app.core.app_grid import cell_of
from app.core.bookmark_rules import stamp
from app.data.startpage_store import StartPageStore
from app.services.startpage_service import StartPageService


def _app(i: int, x=None, y=None, slot=None, **extra) -> dict:
    row = {"id": f"a{i}", "name": f"站点{i}", "url": f"https://a{i}.example.com",
           "icon": ""}
    if x is not None and y is not None:
        row["x"], row["y"] = x, y
    if slot is not None:
        row["slot"] = slot
    row.update(extra)
    return row


def _coords(rows) -> list[tuple[int, int]]:
    return [(row["x"], row["y"]) for row in rows]


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "wallpapers").mkdir()
        self.svc = StartPageService(StartPageStore(self.root / "startpage.json"),
                                    self.root / "wallpapers")
        self.api = StartPageApi(self.svc)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _save(self, apps) -> list[dict]:
        res = self.api.update({"patch": {"apps": apps}})
        self.assertTrue(res["ok"], res)
        return res["data"]["apps"]

    def _load(self) -> list[dict]:
        return self.api.get({})["data"]["apps"]

    def _seed(self, apps) -> None:
        StartPageStore(self.root / "startpage.json").write({
            "wallpaper": {"file": "", "kind": "none", "dim": 0, "blur": 0, "ink": "auto"},
            "apps": apps, "bookmarks": [], "groups": []})

    def test_坐标随保存落盘并原样读回(self):
        apps = self._save([_app(0, 2, 3), _app(1, 5, 0)])
        self.assertEqual(_coords(apps), [(2, 3), (5, 0)])
        self.assertEqual(_coords(self._load()), [(2, 3), (5, 0)])

    def test_重复格后来者沿同列下移(self):
        apps = self._save([_app(0, 2, 0), _app(1, 2, 0), _app(2, 2, 0)])
        self.assertEqual(_coords(apps), [(2, 0), (2, 1), (2, 2)])

    def test_非法坐标与缺失坐标兜底分配(self):
        apps = self._save([_app(0, -1, 0), _app(1, "abc", 0), _app(2, 5, 3)])
        self.assertEqual(_coords(apps), [(0, 0), (1, 0), (5, 3)])

    def test_NaN_坐标按缺失处理(self):
        """json 里的 NaN 能过 float()，不能让它把整盘坐标清洗炸掉。"""
        self.assertIsNone(cell_of({"x": float("nan"), "y": 0}))
        self.assertIsNone(cell_of({"x": 0, "y": float("inf")}))

    def test_非有限时间戳落零(self):
        self.assertEqual(stamp(float("nan")), 0)
        self.assertEqual(stamp(float("inf")), 0)

    def test_盘上Infinity的slot与NaN坐标不致崩(self):
        """手改 / 导入的 startpage.json 可能带非有限数，读取不能 500。"""
        (self.root / "startpage.json").write_text(json.dumps({
            "wallpaper": {"file": "", "kind": "none", "dim": float("nan"),
                          "blur": 0, "ink": "auto"},
            "apps": [
                {"id": "a0", "name": "站点0", "url": "https://a0.example.com",
                 "slot": float("inf")},
                {"id": "a1", "name": "站点1", "url": "https://a1.example.com",
                 "x": float("nan"), "y": 0},
            ],
            "bookmarks": [], "groups": []}), encoding="utf-8")
        apps = self._load()
        self.assertEqual(_coords(apps), [(0, 0), (1, 0)])

    def test_老前端不带坐标也能保存(self):
        apps = self._save([_app(0), _app(1)])
        self.assertEqual(_coords(apps), [(0, 0), (1, 0)])

    def test_空洞保留(self):
        apps = self._save([_app(0, 0, 0), _app(1, 3, 5)])
        self.assertEqual(_coords(apps), [(0, 0), (3, 5)])

    def test_盘上老slot数据按当前列数转成坐标(self):
        # 列数 6 → 12 之后，老 slot 按新列数折算：slot8 现在是第 8 列第 0 行。
        # 老数据没有记录当时的列数，无法跨列数还原，按当前口径折算即可。
        self._seed([_app(0, slot=8), _app(1, slot=2)])
        self.assertEqual(_coords(self._load()), [(8, 0), (2, 0)])
        self.assertNotIn("slot", self._load()[0])

    def test_第12列合法第13列非法(self):
        apps = self._save([_app(0, 11, 3), _app(1, 12, 0)])
        self.assertEqual(_coords(apps), [(11, 3), (0, 0)])

    def test_盘上非法坐标读侧重排(self):
        self._seed([{"id": "a0", "name": "站点0", "url": "https://a0.example.com",
                     "icon": "", "x": -1, "y": 0},
                    {"id": "a1", "name": "站点1", "url": "https://a1.example.com",
                     "icon": "", "x": 99, "y": 0}])
        self.assertEqual(_coords(self._load()), [(0, 0), (1, 0)])

    def test_图标模式与底色随条目落盘(self):
        apps = self._save([
            _app(0, 0, 0, iconType="text", icon="百", bg="#123456"),
            _app(1, 1, 0, iconType="bad", icon="", bg="red"),
        ])
        self.assertEqual(apps[0]["iconType"], "text")
        self.assertEqual(apps[0]["bg"], "#123456")
        self.assertEqual(apps[1]["iconType"], "auto")
        self.assertEqual(apps[1]["bg"], "")


if __name__ == "__main__":
    unittest.main()
