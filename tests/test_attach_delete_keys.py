"""删除快捷键（裸 Delete / Ctrl+D）覆盖附件的回归。

节点与附件是两套互不清空的选中集：旧写法一律走 appnode.deleteSelected，
附件视图里选中附件按两下 Delete 删掉的是当前节点。这里跑 node 侧的假 DOM 冒烟
（tools/_attach_del.js），钉住单选 / 多选 / 引用行 / 焦点在节点行 / 空选中 /
重复行去重 / 弹层开着 / 修饰键不触发，以及确认框里再按 Delete / Ctrl+D 等于点确定
（acceptTop 只点栈顶标了 acceptKey 的 okBtn、长按与右键菜单不抢）。
"""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ["web/js/keys-map.js", "web/js/app-keys.js",
       "web/js/components/ctxmenu-dialog.js", "web/js/components/attachmenu.js"]
SMOKE = "tools/_attach_del.js"


class TestSyntax(unittest.TestCase):
    """node --check：改 app-keys / 确认框 / 附件菜单后先把语法钉住。"""

    def test_所用源文件语法通过(self) -> None:
        for rel in SRC:
            result = subprocess.run(
                ["node", "--check", str(ROOT / rel)],
                capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, f"{rel}:\n{result.stderr}")


class TestDeleteSmoke(unittest.TestCase):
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
