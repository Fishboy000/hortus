"""园丁标签条「整理动作只在右键菜单里」的静态守卫（2026-11-20）。

真机交互在 `tools/_sess_menu_probe.py`（25 项）里验；这里钉住四条已经定下的口径，
防顺手改回「每个标签挂一个 ×」：

1. 标签 HTML 里不许再有 × / data-close —— 抽屉 404px，按钮会把标题压没。
2. 标签右键必须复用面板那份 `menuFor`，不许在标签栏另写一套菜单。
3. 菜单项文案只有一份：`改名… / 归档 / 删除…` 只能出现在 session-panel.js。
4. 归档 / 删除要接 `done` 收尾回调——标签栏靠它重载正文，面板靠它重画列表。
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABS = "web/js/components/gardener-sessions.js"
PANEL = "web/js/components/gardener-session-panel.js"
CSS = "web/css/gardener-sessions.css"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _func(src: str, name: str) -> str:
    start = src.index(f"function {name}(")
    depth = 0
    steps = {"{": 1, "}": -1}
    for i in range(src.index("{", start), len(src)):
        depth += steps.get(src[i], 0)
        if src[i] == "}" and depth == 0:
            return src[start:i + 1]
    raise AssertionError(f"{name} 函数体没找到")


class TestTabHasNoCloseButton(unittest.TestCase):
    def test_标签只渲染标题(self):
        body = _func(_read(TABS), "tabHtml")
        self.assertNotIn("data-close", body)
        self.assertNotIn("icons.html('close'", body)
        self.assertIn("class=\"t\"", body)

    def test_样式里没有_x_按钮规则(self):
        self.assertNotIn(".gd-sess-tab .x", _read(CSS))

    def test_点击只负责切换不再分叉(self):
        body = _func(_read(TABS), "wire")
        self.assertNotIn("[data-close]", body)
        self.assertIn("switchTo(tab.dataset.session)", body)


class TestTabMenuReusesPanelMenu(unittest.TestCase):
    def test_标签右键走面板的_menuFor(self):
        body = _func(_read(TABS), "wire")
        self.assertIn("G.ctxmenu.bind(tabs", body)
        self.assertIn("K.sessionPanel.menuFor(", body)

    def test_标签栏不自己拼菜单项(self):
        """「归档」两个字在这份文件里还出现在注释、cleanup 弹层与 toast 里，
        按文案查会误伤；菜单项的构造特征是 `label:` 键，标签栏一个都不该有。"""
        src = _read(TABS)
        self.assertNotIn("label:", src, "菜单项只该由 " + PANEL + " 的 menuFor 产出")
        self.assertNotIn("danger:", src)

    def test_面板导出_menuFor_与改名弹层(self):
        src = _read(PANEL)
        self.assertIn("K.sessionPanel = { open, close: closeAll, menuFor, renameDialog }", src)

    def test_改名两种形态各归各处(self):
        """标签栏没有行可依附，走弹层；面板里有行，仍是就地输入框。"""
        panel = _read(PANEL)
        self.assertIn("gd-rename-input", panel)          # 弹层版
        self.assertIn("gd-panel-rename", panel)          # 就地版
        tabs = _read(TABS)
        self.assertIn("K.sessionPanel.renameDialog(", tabs)
        self.assertNotIn("gd-rename-input", tabs)


class TestActionsTakeDoneCallback(unittest.TestCase):
    def test_归档与恢复接收尾回调(self):
        src = _read(PANEL)
        self.assertIn("async function archive(item, done)", src)
        self.assertIn("async function restore(item, done)", src)
        self.assertIn("await (done || afterChange)();", src)

    def test_删除也接收尾回调(self):
        src = _read(PANEL)
        self.assertIn("function askDrop(item, archived, done)", src)

    def test_标签栏给了收尾回调且只在当前标签重载正文(self):
        body = _func(_read(TABS), "tabOpts")
        self.assertIn("const wasCurrent = item.id === st.sessionId;", body)
        self.assertIn("if (wasCurrent) await loadHistory();", body)
        self.assertIn("await create();", body, "删空了要自动新开一段，否则对话区没有落脚点")


if __name__ == "__main__":
    unittest.main()
