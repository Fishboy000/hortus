# -*- coding: utf-8 -*-
"""标题下的字数要跟着正文实时走（2026-12-14）。

用户原话：「软件正文区的字数统计没有自动刷新 现在写了文字后标题下方的字数统计还是没有变化」。
根因不在计数规则，而在接线：`web/js/views/edit.js::paintHead` 只在打开节点时跑一次，
打字只改 `Editor.draft`，标题下那行一直停在打开时算出的旧值（空笔记就永远写「未写正文」）。

这里钉四件事：
  1. 计数口径 `web/js/textstat.js`：汉字逐字、英文按词、数字逐位，Markdown 语法、链接地址、
     HTML 标签、表格竖线不计；代码块内容照常计数，代码围栏行不计。
  2. 打开空笔记显示「未写正文」，输入后 150ms 内变成真实字数（十万字级放宽到 400ms）。
  3. 选中正文报「选中 N 字」，失焦或收掉选区后消失。
  4. 切到别的节点 / 白板接管时，迟到的刷新不能把标题区改回上一篇的字数。

Node 不在 PATH 时跳过行为用例（与 `tests/test_markdown_tasks.py` 同一口径）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ---------------------------------------------------------------- 计数口径（Node）
TEXTSTAT_PROBE = r"""
const fs = require('fs');
const vm = require('vm');
const sandbox = { window: {}, console };
sandbox.window.Garden = {};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox, { filename: 'textstat.js' });
const t = sandbox.window.Garden.textstat;
const out = {
  empty: t.count(''),
  blank: t.count('  \n\t'),
  zh: t.count('最近需要做的工作'),
  mixed: t.count('Hello 世界 2026'),
  halfDigits: t.count('12345'),
  fullWidth: t.count('１２３４５'),
  decimal: t.count('3.14'),
  version: t.count('v1.2.3'),
  date: t.count('2026-12-14'),
  fullWidthLetters: t.count('ＡＢＣ'),
  circled: t.count('① ② ③'),
  ling: t.count('〇一二三'),
  syntax: t.count('# 标题\n\n- [ ] 待办\n\n[官网](https://example.com)\n\n![图](a.png)\n\n> 引用'),
  markers: t.count('**加粗** *斜体* ~~删除~~ `代码`'),
  rule: t.count('---'),
  refDef: t.count('[ref]: https://example.com'),
  html: t.count('<div>文字</div>'),
  anchor: t.count('[[返回目录]](# 目录)\n\n# 目录'),
  wikiAlias: t.count('[[张三|别名]]'),
  code: t.count('```python\nprint(1)\n```'),
  fenceTask: t.count('```\n- [ ] 不是任务\n```'),
  table: t.count('| A | B |\n|:--|--:|\n| 1 | 2 |'),
  chars: t.count('你好 a').chars,
  emojiChars: t.count('😀').chars,
  reading: t.count('字'.repeat(600)).minutes,
  emojiWords: t.count('😀').words,
  blankFlag: t.count('😀').blank,
  crlf: t.count('- [ ] a\r\n- [x] b'),
};
process.stdout.write(JSON.stringify(out));
"""


# ---------------------------------------------------------------- 实时刷新（Node 假 DOM）
LIVE_PROBE = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const root = process.argv[1];
const timers = [];
let clock = 0;

const nodes = {
  1150: { id: 1150, name: '最近需要做的事情', children: [{}, {}], is_encrypted: false },
  9: { id: 9, name: '别的笔记', children: [], is_encrypted: false },
};
const editor = { nodeId: 1150, text: '', locked: false, editing: false };
const textarea = { value: '', selectionStart: 0, selectionEnd: 0, addEventListener() {} };
const bodyEl = {
  addEventListener() {},
  contains: (n) => n === bodyEl || n === textarea,
  querySelector: () => textarea,
  classList: { add() {}, remove() {} },
};
const titleEl = { textContent: '' };
const metaEl = { textContent: '', title: '' };
const listeners = {};
const doc = {
  activeElement: null,
  addEventListener(type, fn) { listeners[type] = fn; },
  getElementById: () => ({ classList: { toggle() {} } }),
};
let selection = { isCollapsed: true, rangeCount: 1, anchorNode: null, toString: () => '' };

const G = {
  api: { api: {} },
  ui: { toast() {}, bodyChars: () => 0 },
  store: { get: () => ({}), nodeOf: (id) => nodes[id] || null },
  attachview: { bind() {} },
  attlinks: { bind() {} },
  breadcrumbs: { bind() {}, render() {} },
  hovercard: { hide() {} },
  loadfailview: { isActive: () => false },
  whiteboard: { isActive: () => false },
  docview: {}, markdown: {}, lockedview: {},
};
const sandbox = {
  window: { Garden: G, getSelection: () => selection, addEventListener() {} },
  document: doc,
  console,
  setTimeout: (fn, ms) => { timers.push({ at: clock + ms, fn }); return timers.length; },
  clearTimeout() {},
  Date,
};
sandbox.Garden = G;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(root, 'web/js/textstat.js'), 'utf8'), sandbox, { filename: 'textstat.js' });
vm.runInContext(fs.readFileSync(path.join(root, 'web/js/components/headcount.js'), 'utf8'), sandbox, { filename: 'headcount.js' });
vm.runInContext(fs.readFileSync(path.join(root, 'web/js/views/edit.js'), 'utf8'), sandbox, { filename: 'edit.js' });

const view = G.editView.createView({
  bodyEl, editor, titleEl, metaEl,
  modeToggleEl: { style: {} },
  treeEl: { querySelectorAll: () => [] },
  crumbsEl: {},
  onRenderTree() {}, onRenderRecent() {}, onToggleTag() {}, onClearTags() {},
});
const snap = () => ({ meta: metaEl.textContent, title: metaEl.title, titleText: titleEl.textContent });

const out = {};
view.rebuild();
out.blank = snap();

editor.text = '物理写答案\n选修课ppt演讲';
textarea.value = editor.text;
view.scheduleHead();
view.scheduleHead();                 // 合并：只留一个定时器
out.pending = timers.length;
timers.splice(0).forEach((t) => { clock = t.at; t.fn(); });
out.typed = snap();

editor.text = '12345';               // 数字逐位：标题下要看到 5 字，不是 1 字
textarea.value = editor.text;
view.refreshHead();
out.digits = snap();

editor.text = '复习英语';
textarea.value = editor.text;
editor.editing = true;
textarea.selectionStart = 0;
textarea.selectionEnd = 2;
doc.activeElement = textarea;
view.refreshHead();
out.selected = snap();

doc.activeElement = {};              // 点侧栏：焦点离开编辑器，选区不再算「正在看」
view.refreshHead();
out.blurred = snap();

doc.activeElement = textarea;
view.refreshHead();
textarea.selectionEnd = 0;           // 收掉选区（真实浏览器会再发一次 select）
selection = { isCollapsed: true, rangeCount: 1, anchorNode: bodyEl, toString: () => '' };
if (listeners.selectionchange) listeners.selectionchange();
timers.splice(0).forEach((t) => { clock = t.at; t.fn(); });
out.collapsed = snap();

editor.nodeId = 9;                   // 切到别的节点：迟到的刷新不许改这一篇的标题
out.beforeStale = metaEl.textContent;
view.refreshHead();
out.stale = snap();

editor.nodeId = 1150;
G.whiteboard.isActive = () => true;  // 白板接管标题区时同理
view.refreshHead();
out.whiteboard = snap();
G.whiteboard.isActive = () => false;

editor.text = '字'.repeat(50001);    // 十万字级把合并间隔放宽到 400ms
view.scheduleHead();
out.longDelay = timers.length ? timers[timers.length - 1].at - clock : -1;

process.stdout.write(JSON.stringify(out));
"""


class _NodeProbe(unittest.TestCase):
    """跑一段 node 探针，返回解析后的 JSON；node 不在 PATH 时整类跳过。"""

    probe = ""
    args: list[str] = []

    @classmethod
    def setUpClass(cls):
        exe = shutil.which("node")
        if not exe:
            raise unittest.SkipTest("node 不在 PATH，跳过 JS 行为测试")
        out = subprocess.run([exe, "-e", cls.probe, *cls.args], capture_output=True,
                             text=True, encoding="utf-8", timeout=30, env=os.environ.copy())
        if out.returncode != 0:
            raise AssertionError(f"node 探针失败：{out.stderr[-800:]}")
        cls.got = json.loads(out.stdout)


class TestTextCount(_NodeProbe):
    probe = TEXTSTAT_PROBE
    args = [str(ROOT / "web" / "js" / "textstat.js")]

    def test_空正文与纯空白(self):
        self.assertTrue(self.got["empty"]["blank"])
        self.assertTrue(self.got["blank"]["blank"])
        self.assertEqual(self.got["empty"]["words"], 0)

    def test_汉字逐字(self):
        self.assertEqual(self.got["zh"]["words"], 8)

    def test_中英数字混排(self):
        # Hello(1) + 世界(2) + 2026(4 位)
        self.assertEqual(self.got["mixed"]["words"], 7)

    def test_数字逐位计(self):
        # 2026-12-14 用户确认：12345 记 5 字，不再按一个词
        self.assertEqual(self.got["halfDigits"]["words"], 5)
        self.assertEqual(self.got["halfDigits"]["chars"], 5)

    def test_小数版本号日期里的数字逐位计(self):
        self.assertEqual(self.got["decimal"]["words"], 3)    # 3 / 1 / 4
        self.assertEqual(self.got["version"]["words"], 4)    # v / 1 / 2 / 3
        self.assertEqual(self.got["date"]["words"], 8)       # 2026 / 12 / 14

    def test_全角数字与字母也要计入(self):
        # 中文输入法 / Word 粘贴常见：旧口径漏掉全角，整篇 １２３ 会变 0 字
        self.assertEqual(self.got["fullWidth"]["words"], 5)
        self.assertEqual(self.got["fullWidthLetters"]["words"], 1)

    def test_圈号与〇计入(self):
        self.assertEqual(self.got["circled"]["words"], 3)
        self.assertEqual(self.got["ling"]["words"], 4)   # 〇 也是汉字数字

    def test_Markdown语法与链接地址不计(self):
        # 标题2 + 待办2 + 官网2 + 图1 + 引用2
        self.assertEqual(self.got["syntax"]["words"], 9)

    def test_常见Markdown标记不进字数(self):
        # 强调 / 行内代码 / 删除线：只算文字，标记符号不算
        self.assertEqual(self.got["markers"]["words"], 8)
        # 分隔线、引用定义整行跳过；HTML 标签只留文字
        self.assertEqual(self.got["rule"]["words"], 0)
        self.assertEqual(self.got["refDef"]["words"], 0)
        self.assertEqual(self.got["html"]["words"], 2)

    def test_双方括号加锚点只算文字(self):
        # 返回目录4 + 目录2：`(# 目录)` 的目标文字不能进账
        self.assertEqual(self.got["anchor"]["words"], 6)
        self.assertEqual(self.got["wikiAlias"]["words"], 2)

    def test_代码块内容算围栏行不算(self):
        # print / 1；```python 的 python 不是正文
        self.assertEqual(self.got["code"]["words"], 2)
        self.assertEqual(self.got["fenceTask"]["words"], 4)

    def test_表格只算单元格文字(self):
        # 表头 A/B + 数据行 1/2；分隔行 `|:--|--:|` 不算
        self.assertEqual(self.got["table"]["words"], 4)

    def test_字符数按码点且不计空白(self):
        self.assertEqual(self.got["chars"], 3)          # 你 / 好 / a
        self.assertEqual(self.got["emojiChars"], 1)     # 代理对不能算成两个

    def test_阅读时长按三百字每分钟(self):
        self.assertEqual(self.got["reading"], 2)

    def test_emoji不算字但不算空(self):
        self.assertEqual(self.got["emojiWords"], 0)
        self.assertFalse(self.got["blankFlag"])

    def test_CRLF正文正常计数(self):
        self.assertEqual(self.got["crlf"]["words"], 2)


class TestLiveRefresh(_NodeProbe):
    probe = LIVE_PROBE
    args = [str(ROOT)]

    def test_空笔记先报未写正文(self):
        self.assertIn("未写正文", self.got["blank"]["meta"])

    def test_打字后定时器合并成一次(self):
        self.assertEqual(self.got["pending"], 1)

    def test_打字后字数自动刷新(self):
        # 物理写答案5 + 选修课3 + ppt1 + 演讲2
        self.assertIn("11 字", self.got["typed"]["meta"])
        self.assertNotIn("未写正文", self.got["typed"]["meta"])

    def test_悬停说明带字符数与阅读时长(self):
        self.assertIn("字符", self.got["typed"]["title"])
        self.assertIn("分钟", self.got["typed"]["title"])

    def test_纯数字正文按逐位显示字数(self):
        self.assertIn("5 字", self.got["digits"]["meta"])
        self.assertNotIn("1 字", self.got["digits"]["meta"])

    def test_选中正文报选中字数(self):
        self.assertIn("4 字", self.got["selected"]["meta"])
        self.assertIn("选中 2 字", self.got["selected"]["meta"])

    def test_失焦后不报选中(self):
        self.assertNotIn("选中", self.got["blurred"]["meta"])
        self.assertIn("4 字", self.got["blurred"]["meta"])

    def test_选区和预览选区收掉后清除选中(self):
        self.assertNotIn("选中", self.got["collapsed"]["meta"])

    def test_切节点后迟到刷新不改标题(self):
        self.assertEqual(self.got["stale"]["meta"], self.got["beforeStale"])

    def test_白板接管时不覆盖标题(self):
        self.assertEqual(self.got["whiteboard"]["meta"], self.got["beforeStale"])

    def test_长文放宽合并间隔(self):
        self.assertEqual(self.got["longDelay"], 400)


class TestWiring(unittest.TestCase):
    """接线：脚本顺序、Editor 选区回调、app-wire 的 typing/saved 两拍。"""

    def test_脚本排在ui之前并进了启动自检(self):
        html = _read("web/index.html")
        self.assertLess(html.index('src="js/textstat.js"'), html.index('src="js/ui.js"'))
        self.assertLess(html.index('src="js/components/headcount.js"'), html.index('src="js/views/edit.js"'))
        boot = _read("web/js/bootcheck.js")
        self.assertIn("textstat: 'js/textstat.js'", boot)
        self.assertIn("headcount: 'js/components/headcount.js'", boot)

    def test_ui的字数走textstat(self):
        src = _read("web/js/ui.js")
        self.assertIn("G.textstat.count(text).words", src)
        self.assertNotIn("renderMarkdown(src)", src)

    def test_editor把选区变化转出去(self):
        src = _read("web/js/components/editor.js")
        self.assertIn("this.onSelect = onSelect", src)
        self.assertIn("addEventListener('select', pingSelect)", src)
        self.assertIn("addEventListener('blur', pingSelect)", src)

    def test_打字和落盘都刷新标题(self):
        src = _read("web/js/app-wire.js")
        self.assertIn("if (kind === 'typing') G.editView.scheduleHead()", src)
        self.assertIn("if (kind === 'saved') G.editView.refreshHead()", src)
        self.assertIn("onSelect: () => G.editView.scheduleHead()", src)

    def test_标题刷新只重画meta(self):
        head = _read("web/js/components/headcount.js")
        self.assertIn("function refresh(ctx, nodeId)", head)
        self.assertIn("function schedule()", head)
        self.assertIn("G.headcount = { create }", head)
        edit = _read("web/js/views/edit.js")
        self.assertIn("head.paint(node, text)", edit)
        self.assertIn("G.editView = { createView", edit)
        self.assertIn("refreshHead, scheduleHead", edit)

    def test_切模式时校正一次(self):
        self.assertIn("G.editView.refreshHead()", _read("web/js/app-shell.js"))


if __name__ == "__main__":
    unittest.main()
