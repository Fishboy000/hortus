"""浏览器工具栏的状态链路测试包装（应用页侧 Node 冒烟 + 网页内浮层真 Chromium 冒烟）。

探针各管一段，缺哪一段都会漏：

- `tools/_browser_fav.js`：假 DOM 载入 `web/js/components/browser-fav.js` 与
  `components/browser-fav-away.js`，钉「状态怎么推给网页、动作怎么落库、失败怎么回滚、
  点应用页别处怎么收起」（82 条断言）。
- `tools/_plugin_mgr.js`：假 DOM 载入 `web/js/views/plugin-mgr.js`，钉插件偏好
  （启用/显示）、旧 downloader 偏好不复活、库偏好跨重启覆盖缓存（含翻译 auto/lang
  回灌 browsertab 与 touched 防旧回包）、宿主桥与工具栏图标显隐（46 条断言）。
- `tools/_bm_panel_probe.py`：真 Chromium headless 载入 `bm/panel.js` /
  `bm/panel-form.js` / `bm/save-panel.js` / `bm/plugin-panel.js` + CSS，钉浮层
  本身的渲染与交互（96 条，含翻译/NDM 两行插件列表、三点菜单与灰条目、收藏至卡片的四条关闭路径）。
  假 DOM 跑不出 `adoptedStyleSheets`、`getBoundingClientRect`、事件委托。

后者依赖本机 Edge（`C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe`），
没装的机器跳过而不是红——与 `tools/_start_edge.py` 同一路数。
"""
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ["web/js/components/browser-fav.js", "web/js/components/browser-fav-away.js",
       "web/js/views/plugin-mgr.js"]
SMOKE = "tools/_browser_fav.js"
PLUGIN_SMOKE = "tools/_plugin_mgr.js"
PANEL = "tools/_bm_panel_probe.py"
# 路径从环境变量拼，不写死盘符（与 tools/_bm_panel_probe.py 同一台机器的同一份 Edge）
_PF86 = os.environ.get("ProgramFiles(x86)") or os.environ.get("ProgramFiles") or ""
EDGE = Path(_PF86) / "Microsoft" / "Edge" / "Application" / "msedge.exe"


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                          timeout=timeout, cwd=str(ROOT))


class TestSyntax(unittest.TestCase):
    """node --check：源文件语法 / 加载顺序的第一道闸。"""

    def test_工具栏状态源文件语法通过(self) -> None:
        for rel in SRC:
            result = _run(["node", "--check", str(ROOT / rel)], 30)
            self.assertEqual(result.returncode, 0, f"{rel}:\n{result.stderr}")


class TestDomSmoke(unittest.TestCase):
    """假 DOM 冒烟：挂掉时输出里能看到是哪一条断言。"""

    def test_冒烟全绿(self) -> None:
        result = _run(["node", str(ROOT / SMOKE)], 60)
        self.assertEqual(
            result.returncode, 0,
            f"exit={result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-1000:]}")


class TestPluginMgrSmoke(unittest.TestCase):
    """插件偏好与工具栏图标：偏好丢失 / 图标不刷新都得在这里红。"""

    def test_插件状态冒烟全绿(self) -> None:
        result = _run(["node", str(ROOT / PLUGIN_SMOKE)], 60)
        self.assertEqual(
            result.returncode, 0,
            f"exit={result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-1000:]}")


@unittest.skipUnless(EDGE.exists() or shutil.which("msedge"),
                     "本机没有 Edge，跳过注入浮层的真渲染冒烟")
class TestPanelProbe(unittest.TestCase):
    """真 Chromium：浮层在网页里的渲染与交互。"""

    def test_浮层探针全绿(self) -> None:
        result = _run(["python", str(ROOT / PANEL)], 180)
        self.assertEqual(
            result.returncode, 0,
            f"exit={result.returncode}\n{result.stdout[-3000:]}\n{result.stderr[-1000:]}")


if __name__ == "__main__":
    unittest.main()
