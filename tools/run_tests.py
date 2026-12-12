"""测试运行器：把「纯逻辑」和「要真窗口 / 真系统资源」的测试分开跑。

为什么需要它：`python -m unittest discover -s tests` 会把 161 个文件一次性拖进来，
其中一批要真 Tk 窗、真 WebView2、真系统回收站（native_host / webview_* /
browser_tabs / attachment_trash），实测跑十几分钟还没个头 —— 结果是没人跑，
测试等于没有。这里按文件名分组，默认只跑快组（目标一分钟内出结果）。

用法：
    python tools/run_tests.py            # 快组（默认）
    python tools/run_tests.py --gui      # 只跑要窗口 / 系统资源的那组
    python tools/run_tests.py --all      # 两组都跑（慢）
    python tools/run_tests.py tests.test_graph_service   # 指定模块（可多个）
    python tools/run_tests.py --list     # 看分组结果

分组口径按实测耗时定（见 logs/_archive/<YYYY-MM>/test_probe.json），不是靠猜：
单个文件跑过 8 秒或超时的，进慢组。
"""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 慢组：实测跑得动的（逐个文件计时：用一次性探针 tools/_test_probe.py 量，_ 前缀不入库，按需重建）。
# 三个是卡死（要真系统回收站 / 真媒体子进程，25 秒超时都跑不完），
# 三个是单文件就要 7–12 秒。
# 加新测试时先量一次（单文件 > 6 秒或超时）再往这里加 ——
# 别按"名字里有 native / webview 就一定慢"猜：实测 native_host、webview_* 都只要 1 秒级。
SLOW = (
    "test_attachment_trash", "test_media_compress", "test_media_jobs",
    "test_auth", "test_data_version", "test_ws",
)


def collect(names: list[str]) -> tuple[list, list]:
    fast, slow = [], []
    for name in names:
        (slow if any(part in name for part in SLOW) else fast).append(name)
    return fast, slow


def modules() -> tuple[list[str], list[str]]:
    files = sorted((ROOT / "tests").glob("test_*.py"))
    fast, slow = collect([f.stem for f in files])
    return ["tests." + n for n in fast], ["tests." + n for n in slow]


def norm(name: str) -> str:
    """命令行给的可以是 tests.xxx，也可以只写文件名 / 类名路径。"""
    if name.startswith("tests."):
        return name
    if (ROOT / "tests" / f"{name}.py").exists():
        return "tests." + name
    return name


def loader_failure(err: Exception):
    """导入阶段就失败（缺依赖 / 语法错）时，让它带名字变成一个失败用例，别只打印一行。"""
    def boom():
        raise AssertionError(f"模块导入失败：{err}")
    return boom


def build(mod_names: list[str]) -> unittest.TestSuite:
    loader = unittest.defaultTestLoader
    suite = unittest.TestSuite()
    for mod in mod_names:
        try:
            suite.addTests(loader.loadTestsFromName(mod))
        except Exception as err:                     # noqa: BLE001 - 模块导入失败要算失败
            print(f"  [LOAD-FAIL] {mod}: {err}")
            suite.addTest(unittest.FunctionTestCase(loader_failure(err)))
    return suite


def main(argv: list[str]) -> int:
    args = argv[1:]
    fast, slow = modules()
    if "--list" in args:
        print("快组 %d 个：" % len(fast))
        for m in fast:
            print("  " + m)
        print("慢组 %d 个（要窗口 / 系统资源）：" % len(slow))
        for m in slow:
            print("  " + m)
        return 0
    if "--gui" in args:
        targets, label = slow, "慢组"
    elif "--all" in args:
        targets, label = fast + slow, "全部"
    else:
        explicit = [a for a in args if not a.startswith("-")]
        targets = [norm(a) for a in explicit] if explicit else fast
        label = "指定" if explicit else "快组"
    print("%s：%d 个模块" % (label, len(targets)))
    started = time.time()
    suite = build(targets)
    result = unittest.TextTestRunner(verbosity=1, buffer=True).run(suite)
    cost = time.time() - started
    bad = len(result.failures) + len(result.errors)
    print("\n结论：%s  %d 个用例，失败 %d，耗时 %.1fs"
          % ("PASS" if not bad else "FAIL", result.testsRun, bad, cost))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
