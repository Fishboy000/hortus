"""前端 `call('x')` ↔ 后端 `Api.x` 的接线护栏。

实测事故（2026-11-04）：`attachments_resolve_many` / `attachments_text_refs` /
`attachments_rename_preview` 三个 handler 写好了、Api 却没接（`calls/library.py`
漏了转发方法）。前端 `callQuiet` 打到不存在的端点后按下默认值吞掉，水合静默
失败——正文里的 `[描述](附件名)` 全都没有 `data-attid`，点一下只提示「附件还没
解析出来」。后端单测全绿、接口逻辑正确，唯独挂在这一层，所以这里静态对齐两侧
名单，任何一侧漏写都会红。

静态扫描而不是实例化 Api：`Api` 由 4 个 calls 类多继承拼成，逐个构造要拖进
store / 十个 service，而方法名是纯文本事实，扫源码就够。
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CALLS_DIR = ROOT / "app" / "api" / "calls"
API_JS = ROOT / "web" / "js" / "api.js"
UI_JS = ROOT / "web" / "js" / "ui.js"
TOAST_JS = ROOT / "web" / "js" / "components" / "feedback-toast.js"
JS_DIR = ROOT / "web" / "js"

# 前端允许调、后端本就不提供的端点（留空：目前一个都不该有）
ALLOW_MISSING: set[str] = set()


def backend_endpoints() -> set[str]:
    """`app/api/calls/*.py` 里的公开方法名 = Api 暴露的端点全集。"""
    names: set[str] = set()
    for path in CALLS_DIR.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        names.update(re.findall(r"^    def ([a-z][a-z0-9_]*)\(", text, re.M))
    return names


def frontend_endpoints() -> set[str]:
    """`api.js` 里 call('x') / callQuiet('x') 的端点名。"""
    text = API_JS.read_text(encoding="utf-8")
    found = re.findall(r"call(?:Quiet)?\(\s*'([a-z][a-z0-9_]*)'", text)
    return set(found)


class TestEndpointWiring(unittest.TestCase):
    def test_every_frontend_call_has_backend_method(self):
        missing = sorted(frontend_endpoints() - backend_endpoints() - ALLOW_MISSING)
        self.assertEqual(missing, [], f"前端调用了后端没有的端点：{missing}")

    def test_link_endpoints_are_wired(self):
        """附件文字链接三件套必须在（这次就是它们漏接造成的故障）。"""
        have = backend_endpoints()
        for name in ("attachments_resolve_many", "attachments_text_refs",
                     "attachments_rename_preview"):
            self.assertIn(name, have)

    def test_scanner_sees_both_call_flavours(self):
        """护栏自身要有效：两种调用写法都得扫进来，否则这条测试形同虚设。"""
        found = frontend_endpoints()
        self.assertIn("attachments_resolve_many", found)   # callQuiet 写法
        self.assertIn("attachments_of", found)             # call 写法

    def test_no_duplicate_definitions(self):
        """同名方法在两个 calls 文件里各写一份会静默覆盖，查出来。"""
        seen: dict[str, str] = {}
        dupes: list[str] = []
        for path in CALLS_DIR.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            for name in re.findall(r"^    def ([a-z][a-z0-9_]*)\(", text, re.M):
                if name in seen:
                    dupes.append(f"{name}({seen[name]} / {path.name})")
                seen[name] = path.name
        self.assertEqual(dupes, [], f"重复定义的端点：{dupes}")


class TestUiExports(unittest.TestCase):
    """`const { x } = G.ui` 里的 x 必须真的在 G.ui 上。

    事故（2026-11-13）：全部对话面板写的是 `const { call, el, toast } = G.ui`，
    而 call 挂在 G.api 上。解构拿到 undefined，`await call(...)` 抛的 TypeError
    正好被外层的 try/catch 和 .catch 吞掉——搜索永远「没有匹配的对话」、
    点归档毫无反应、改完名不回写，界面看着一切正常。后端单测全绿，
    UI 也没有报错弹窗，只有真的去用才看得出来。所以静态对齐导出的名字。
    """

    def test_every_destructured_key_is_exported(self):
        have = ui_exports()
        missing = sorted({f"{path.name}: {name}" for path, name in ui_destructures() if name not in have})
        self.assertEqual(missing, [], f"从 G.ui 解构了没导出的名字：{missing}")

    def test_scanner_is_effective(self):
        """护栏自身要有效：至少得扫到现存的多键解构，否则上面那条等于空跑。"""
        found = {name for _, name in ui_destructures()}
        self.assertIn("el", found)
        self.assertIn("toast", found)


def ui_exports() -> set[str]:
    """G.ui 上实际暴露的名字：ui.js 的对象字面量 + feedback-toast.js 的挂载。"""
    body = re.search(r"G\.ui = \{([^}]*)\}", UI_JS.read_text(encoding="utf-8"))
    assert body is not None, "ui.js 里找不到 G.ui = {…}，本测试需要跟着改"
    have = {part.split(":")[0].strip() for part in body.group(1).split(",") if part.strip()}
    toast_text = TOAST_JS.read_text(encoding="utf-8")
    have.update(re.findall(r"G\.ui\.([A-Za-z_]\w*)", toast_text))
    return have


def ui_destructures() -> list[tuple[Path, str]]:
    """扫出所有 `const { … } = G.ui;` 解构出来的名字（含 `a: b` 别名取左边）。"""
    out: list[tuple[Path, str]] = []
    for path in JS_DIR.rglob("*.js"):
        text = path.read_text(encoding="utf-8")
        for names in re.findall(r"const\s*\{([^}]*)\}\s*=\s*G\.ui\s*;", text):
            out.extend((path, part.split(":")[0].strip())
                       for part in names.split(",") if part.strip())
    return out


if __name__ == "__main__":
    unittest.main()
