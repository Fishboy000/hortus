"""浏览历史的前端侧测试（与 test_browser_bm_js.py 同一路数）。

TestSyntax    `node --check` 三个文件：面板脚本必须先过语法，注入到网页里才不至于
              让整段 `web.init` 编译失败（那会把收藏夹 / 翻译器一起带下水）。
TestSmoke     tools/_browser_history.js 的假环境冒烟：分组 / 过滤 / 1 秒驻留 /
              跳转作废 / 内部页不记 / 手敲标记 / 面板动作转发。
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ["web/js/bm/history-model.js", "web/js/bm/history-panel.js",
       "web/js/components/browser-history.js"]
SMOKE = "tools/_browser_history.js"


class TestSyntax(unittest.TestCase):
    def test_三个源文件语法通过(self) -> None:
        for rel in SRC:
            result = subprocess.run(
                ["node", "--check", str(ROOT / rel)],
                capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, f"{rel}:\n{result.stderr}")


class TestSmoke(unittest.TestCase):
    def test_冒烟全绿(self) -> None:
        result = subprocess.run(
            ["node", str(ROOT / SMOKE)],
            capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=str(ROOT))
        self.assertEqual(
            result.returncode, 0,
            f"exit={result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-1000:]}")


if __name__ == "__main__":
    unittest.main()
