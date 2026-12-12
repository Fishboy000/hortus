"""收藏夹小窗（components/browser-bm.js）的 Node 侧测试。

TestSyntax  先 `node --check` 两个源文件——脚本加载顺序错了先炸在这；
TestDomSmoke 驱动 tools/_browser_bm.js 的假 DOM 冒烟（30 条断言）：
  - model 纯口径（分组名单 / 作用域回落 / 区间选择 / urlsOf 地址换算）；
  - 小窗开合（dockHold 让位配对、Esc / 点外关闭、拆掉后 heal 还位）；
  - 页签与搜索、点条目新标签打开并收窗；
  - 行菜单（打开 / 复制 / 编辑 / 移动到平铺且当前组禁用 / 删除）；
  - 写链路 payload（move / remove / group_add / update 走地址口径）与
    saving 闸门（写挂着时连点不重发——afterWrite 收工厂函数那一条）。
用 unittest 包装以并入 Python 全量（与 test_startpage_bookmarks_js.py 同一路数）。
"""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ["web/js/bm/model.js", "web/js/components/browser-bm.js"]
SMOKE = "tools/_browser_bm.js"


class TestSyntax(unittest.TestCase):
    """node --check：源文件语法 / 加载顺序的第一道闸。"""

    def test_两个源文件语法通过(self) -> None:
        for rel in SRC:
            result = subprocess.run(
                ["node", "--check", str(ROOT / rel)],
                capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, f"{rel}:\n{result.stderr}")


class TestDomSmoke(unittest.TestCase):
    """假 DOM 冒烟：挂掉时输出里能看到是哪一条断言。"""

    def test_冒烟全绿(self) -> None:
        result = subprocess.run(
            ["node", str(ROOT / SMOKE)],
            capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=str(ROOT))
        self.assertEqual(
            result.returncode, 0,
            f"exit={result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-1000:]}")


if __name__ == "__main__":
    unittest.main()
