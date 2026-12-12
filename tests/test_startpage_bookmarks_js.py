"""起始页收藏树纯口径（web/js/start/bmfolder.js）的 Node 侧测试。

树是唯一的存储形状；面板只把树算成「当前视图 / 面包屑 / 搜索结果 / 落点选项」。
这一层用 UMD 尾巴挂 module.exports（浏览器里仍挂 DGStart.bmfolder），
这里用 `node -e` 直接 require，不需要 DOM / jsdom。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BM_JS = ROOT / "web" / "js" / "start" / "bmfolder.js"

TREE = [
    {"id": "f1", "type": "folder", "name": "工作", "children": [
        {"id": "f2", "type": "folder", "name": "前端", "children": [
            {"id": "b1", "name": "MDN 文档", "url": "https://developer.mozilla.org", "at": 1},
            {"id": "b2", "name": "React", "url": "https://react.dev", "at": 2},
        ]},
        {"id": "b3", "name": "周报", "url": "https://report.example.com", "at": 3},
    ]},
    {"id": "f4", "type": "folder", "name": "生活", "children": [
        {"id": "b4", "name": "菜谱", "url": "https://cook.example.com"},
    ]},
    {"id": "b5", "name": "老收藏", "url": "https://old.example.com"},
]


def _node() -> str:
    exe = shutil.which("node")
    if not exe:
        raise unittest.SkipTest("node 不在 PATH，跳过 JS 纯函数测试")
    return exe


def node_eval(expr: str, data=None):
    """在 Node 里求值，`d` 是 Python 传过去的 JSON 数据。"""
    code = ("const c = require(process.argv[1]);"
            "const d = JSON.parse(process.env.BM_DATA || '{}');"
            "process.stdout.write(JSON.stringify(" + expr + "));")
    env = os.environ.copy()
    env["BM_DATA"] = json.dumps({} if data is None else data)
    out = subprocess.run([_node(), "-e", code, str(BM_JS)],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=15)
    if out.returncode != 0:
        raise AssertionError(f"node 执行失败：{out.stderr}")
    return json.loads(out.stdout)


class TestModule(unittest.TestCase):
    def test_能在Node里require且不碰DOM(self) -> None:
        keys = node_eval("Object.keys(c).sort()")
        for name in ("NAME_MAX", "isFolder", "folderOf", "findFolder", "childrenOf",
                     "breadcrumb", "resolveView", "search", "count",
                     "moveTargets", "folderOptions", "folderName"):
            self.assertIn(name, keys)

    def test_node_check语法通过(self) -> None:
        out = subprocess.run([_node(), "--check", str(BM_JS)],
                             capture_output=True, text=True, encoding="utf-8", timeout=15)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_文件夹名上限与后端一致(self) -> None:
        from app.core import bookmark_tree
        self.assertEqual(node_eval("c.NAME_MAX"), bookmark_tree.FOLDER_MAX)


class TestView(unittest.TestCase):
    def test_根层就是树本身(self) -> None:
        got = node_eval("c.childrenOf(d, '').map(n => n.id)", TREE)
        self.assertEqual(got, ["f1", "f4", "b5"])

    def test_文件夹内是该节点的children(self) -> None:
        got = node_eval("c.childrenOf(d, 'f2').map(n => n.id)", TREE)
        self.assertEqual(got, ["b1", "b2"])

    def test_不存在的文件夹当空(self) -> None:
        self.assertEqual(node_eval("c.childrenOf(d, 'nope').length", TREE), 0)

    def test_面包屑从根到当前(self) -> None:
        got = node_eval("c.breadcrumb(d, 'f2')", TREE)
        self.assertEqual(got, [{"id": "f1", "name": "工作"},
                               {"id": "f2", "name": "前端"}])

    def test_根层面包屑为空(self) -> None:
        self.assertEqual(node_eval("c.breadcrumb(d, '')", TREE), [])

    def test_文件夹被删后退回根层(self) -> None:
        self.assertEqual(node_eval("c.resolveView(d, 'f2')", TREE), "f2")
        self.assertEqual(node_eval("c.resolveView(d, 'nope')", TREE), "")
        self.assertEqual(node_eval("c.resolveView(d, '')", TREE), "")


class TestSearch(unittest.TestCase):
    def test_跨文件夹并带完整路径(self) -> None:
        got = node_eval("c.search(d, 'mdn')", TREE)
        self.assertEqual(got, [{
            "id": "b1", "name": "MDN 文档", "url": "https://developer.mozilla.org",
            "at": 1, "folderId": "f2", "path": "工作 / 前端 / MDN 文档"}])

    def test_关键词也搜网址且大小写不敏感(self) -> None:
        got = node_eval("c.search(d, '  REACT  ').map(r => r.id)", TREE)
        self.assertEqual(got, ["b2"])

    def test_根层条目路径就是名字(self) -> None:
        got = node_eval("c.search(d, 'old').map(r => r.path)", TREE)
        self.assertEqual(got, ["老收藏"])

    def test_空关键词不返回结果(self) -> None:
        self.assertEqual(node_eval("c.search(d, '   ').length", TREE), 0)


class TestFolders(unittest.TestCase):
    def test_按id名字路径找文件夹(self) -> None:
        self.assertEqual(node_eval("c.findFolder(d, 'f2').id", TREE), "f2")
        self.assertEqual(node_eval("c.findFolder(d, '生活').id", TREE), "f4")
        self.assertEqual(node_eval("c.findFolder(d, '工作 / 前端').id", TREE), "f2")
        self.assertEqual(node_eval("c.findFolder(d, '不存在')", TREE), None)

    def test_计数含子文件夹(self) -> None:
        self.assertEqual(node_eval("c.count(c.findFolder(d, 'f1'))", TREE), 3)
        self.assertEqual(node_eval("c.count(c.findFolder(d, 'f4'))", TREE), 1)

    def test_移动目标含根目录与全部文件夹(self) -> None:
        got = node_eval("c.moveTargets(d, 'f1')", TREE)
        self.assertEqual([row["path"] for row in got],
                         ["根目录", "工作", "工作 / 前端", "生活"])
        disabled = [row["path"] for row in got if row["disabled"]]
        self.assertEqual(disabled, ["工作"], "当前所在文件夹不可选")

    def test_新建表单的落点不禁用(self) -> None:
        got = node_eval("c.folderOptions(d).filter(r => r.disabled).length", TREE)
        self.assertEqual(got, 0)

    def test_文件夹名清洗(self) -> None:
        self.assertEqual(node_eval("c.folderName('  前端  ')"), "前端")
        self.assertEqual(node_eval("c.folderName('a/b')"), "a／b")
        self.assertEqual(node_eval("c.folderName('a\\n  b')"), "a b")
        self.assertEqual(len(node_eval("c.folderName('长' + '长'.repeat(40))")), 24)

    def test_根层条目不是文件夹(self) -> None:
        self.assertEqual(node_eval("c.isFolder(d[2])", TREE), False)


if __name__ == "__main__":
    unittest.main()
