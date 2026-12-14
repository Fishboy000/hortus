# -*- coding: utf-8 -*-
"""正文任务列表的复选框是真能点的（2026-12-13）。

用户原话：「md 格式中的复选框语法现在只有形式的渲染，但实际上并不能交互」。
渲染层（`web/js/markdown.js`）给每个任务项写下**原文行号** `data-line`，
预览层（`web/js/views/docview.js`）在正文区把它接成可点的复选框，
点击后由 `web/js/views/edit.js::toggleTask` 翻源码、`Editor::applyText` 走同一条防抖落盘。

这里钉三件最容易在重构里坏掉的事：
  1. 行号必须对得上原文——代码块折叠会把后面的行号整体前移，占位符要补齐换行；
  2. `toggleTask` 只改目标那一行，非任务行 / 越界返回 null，CRLF 不被洗掉；
  3. `applyText` 要置脏并安排一次保存，文本没变则什么也不做。
有序任务（`1. [ ]` / `1) [x]`）与无序任务同一套：渲染保住 `ol start`，回写认两套标记。

Node 不在 PATH 时跳过行为用例（与 `tests/test_editor_exit_save.py` 同一口径）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EDITOR_JS = ROOT / "web" / "js" / "components" / "editor.js"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ---------------------------------------------------------------- 渲染 + 翻转（Node）
MARKDOWN_PROBE = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = process.argv[1];
const files = ['web/js/ui.js', 'web/js/markdown-media.js',
  'web/js/markdown-table.js', 'web/js/markdown.js'];
const sandbox = { window: {}, console };
sandbox.window.Garden = {};
vm.createContext(sandbox);
for (const f of files) {
  vm.runInContext(fs.readFileSync(path.join(root, f), 'utf8'), sandbox, { filename: f });
}
const md = sandbox.window.Garden.markdown;
const out = {};
out.tasks = md.renderMarkdown('- [ ] 待办\n- [x] 已办');
out.nested = md.renderMarkdown('- 父项\n  - [ ] 子项\n- [x] 尾项');
out.fence = md.renderMarkdown('```\n- [ ] 不是任务\n```\n\n- [ ] 真任务');
out.on = md.toggleTask('- [ ] 待办\n- [x] 已办', 0);
out.off = md.toggleTask('- [x] 待办\n- [x] 已办', 1);
out.crlf = md.toggleTask('- [ ] a\r\n- [ ] b', 1);
out.plain = md.toggleTask('- 普通列表项', 0);
out.oob = md.toggleTask('- [ ] 只有一行', 9);
out.ol = md.renderMarkdown('1. [ ] 有序一\n2. [x] 有序二');
out.olstart = md.renderMarkdown('3. [ ] 从三开始');
out.olnest = md.renderMarkdown('1. [ ] 父\n  1. [ ] 子');
out.olOn = md.toggleTask('1. [ ] 甲\n2. [x] 乙', 0);
out.olParen = md.toggleTask('1) [x] 甲', 0);
process.stdout.write(JSON.stringify(out));
"""


# ---------------------------------------------------------------- applyText（Node）
EDITOR_PROBE = r"""
const pending = [];
const saved = [];
const statuses = [];
global.window = {
  addEventListener() {},
  localStorage: {
    getItem: () => null, setItem() {}, removeItem() {},
  },
  Garden: { ui: {
    debounce: (fn) => { const w = () => { pending.push(fn); }; w.cancel = () => {}; return w; },
    esc: (s) => String(s),
    toast() {},
  } },
};
Object.defineProperty(global, 'navigator', {
  configurable: true,
  value: { sendBeacon: () => true },
});
require(process.argv[1]);
const { Editor } = window.Garden.editor;
const body = { classList: { add() {}, remove() {} }, innerHTML: '' };
const ed = new Editor({
  bodyEl: body,
  onSave: async (id, text) => { saved.push({ id, text }); },
  onStatus: (kind) => statuses.push(kind),
  delay: 1,
});
ed.load(5, '- [ ] 待办');
const changed = ed.applyText('- [x] 待办');
const after = { changed, text: ed.text, dirty: ed.dirty, pending: pending.length,
                statuses: statuses.slice() };
const same = ed.applyText('- [x] 待办');
const repeat = { same, pending: pending.length, dirty: ed.dirty };

(async () => {
  while (pending.length) await pending.shift()();
  process.stdout.write(JSON.stringify({
    after, repeat, saved, dirty: ed.dirty, statuses,
  }));
})();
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


class TestToggleTask(_NodeProbe):
    probe = MARKDOWN_PROBE
    args = [str(ROOT)]

    def test_任务项带原文行号(self):
        html = self.got["tasks"]
        self.assertIn('class="tbox" data-line="0"', html)
        self.assertIn('class="tbox on" data-line="1"', html)

    def test_嵌套任务各记自己那一行(self):
        html = self.got["nested"]
        self.assertIn('data-line="1"', html)
        self.assertIn('data-line="2"', html)

    def test_代码块折叠后行号不乱(self):
        html = self.got["fence"]
        self.assertIn('data-line="4"', html)
        self.assertNotIn('data-line="1"', html)     # 代码块里的任务不渲染，行号也不漂

    def test_勾上只改目标行(self):
        on = self.got["on"]
        self.assertTrue(on["done"])
        self.assertEqual(on["text"], "- [x] 待办\n- [x] 已办")

    def test_取消只改目标行(self):
        off = self.got["off"]
        self.assertFalse(off["done"])
        self.assertEqual(off["text"], "- [x] 待办\n- [ ] 已办")

    def test_CRLF_原样保留(self):
        self.assertEqual(self.got["crlf"]["text"], "- [ ] a\r\n- [x] b")

    def test_非任务行与越界返回_null(self):
        self.assertIsNone(self.got["plain"])
        self.assertIsNone(self.got["oob"])

    def test_有序任务也出复选框(self):
        html = self.got["ol"]
        self.assertTrue(html.startswith("<ol"))
        self.assertIn('class="tbox" data-line="0"', html)
        self.assertIn('class="tbox on" data-line="1"', html)

    def test_有序任务保留原文序号(self):
        self.assertIn('<ol start="3">', self.got["olstart"])
        self.assertIn('data-line="0"', self.got["olstart"])

    def test_嵌套有序任务各记自己那一行(self):
        html = self.got["olnest"]
        self.assertEqual(html.count("<ol"), 2)
        self.assertEqual(html.count("data-line="), 2)

    def test_有序任务能翻且只改目标行(self):
        on = self.got["olOn"]
        self.assertTrue(on["done"])
        self.assertEqual(on["text"], "1. [x] 甲\n2. [x] 乙")
        paren = self.got["olParen"]
        self.assertFalse(paren["done"])
        self.assertEqual(paren["text"], "1) [ ] 甲")


class TestApplyText(_NodeProbe):
    probe = EDITOR_PROBE
    args = [str(EDITOR_JS)]

    def test_改文本要置脏并安排落盘(self):
        after = self.got["after"]
        self.assertTrue(after["changed"])
        self.assertEqual(after["text"], "- [x] 待办")
        self.assertTrue(after["dirty"])
        self.assertEqual(after["pending"], 1)
        self.assertEqual(after["statuses"], ["typing"])

    def test_文本没变不重复安排(self):
        repeat = self.got["repeat"]
        self.assertFalse(repeat["same"])
        self.assertEqual(repeat["pending"], 1)      # 还是上面那一次
        self.assertTrue(repeat["dirty"])

    def test_防抖到点真的写盘(self):
        self.assertEqual(self.got["saved"], [{"id": 5, "text": "- [x] 待办"}])
        self.assertFalse(self.got["dirty"])


class TestWiring(unittest.TestCase):
    """预览层的接线：docview 加 role/tabindex 并转发回调，edit.js 翻源码后走 applyText。"""

    def test_正文区才挂交互(self):
        src = _read("web/js/views/docview.js")
        self.assertIn("bindTasks(bodyEl, onTask)", src)
        self.assertIn("setAttribute('role', 'checkbox')", src)
        self.assertIn("aria-checked", src)
        self.assertIn("event.key !== ' ' && event.key !== 'Enter'", src)

    def test_点击落到_toggleTask_和_applyText(self):
        src = _read("web/js/views/edit.js")
        self.assertIn("G.markdown.toggleTask(ed.text, line)", src)
        self.assertIn("ed.applyText(res.text)", src)

    def test_样式只给正文区的复选框指针(self):
        css = _read("web/css/markdown.css")
        self.assertIn(".md .tbox.live", css)
        self.assertIn("cursor: pointer", css)


if __name__ == "__main__":
    unittest.main()
