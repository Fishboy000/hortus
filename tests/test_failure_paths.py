# -*- coding: utf-8 -*-
"""失败路径不许伪装成成功或空（2026-11-28 体检报告）。

体检挖出来的一类共同毛病：异常被「兜底成默认值」处理掉，界面却按成功口径渲染。
逐条钉住，都对着真实现象：

1. `api.detail` 挂掉被当成「这篇没正文」→ 用户接着打字就把原文覆盖了（P0）。
2. 清空回收站传输失败仍提示「已清空」（P2）。
3. 回收站详情读取失败永久卡「读取中…」（P2）。
4. 搜索请求失败被表现成「没有匹配」（P2）。
5. `nodes_save_content` 缺 `content` 把正文清空（P1）。
6. `nodes_update` 的 patch 不校验类型，一个对象能把全库搜索打崩（P1）。
7. 布尔参数用 Python truthiness：`"false"` 会被判成真（P2）。

前端几条读源码（与 `test_editor_exit_save` / `test_encryption_ui_guards` 同口径），
后端几条直接调 handler / service，走真信封。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.api.dto import as_bool, as_int
from app.api.handlers.nodes import NodesApi
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.node_service import NodeService

ROOT = Path(__file__).resolve().parents[1]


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


# ---------------------------------------------------------------- 行为（Node）
# 用最小假 DOM 真跑一遍 edit.js 的打开流程：detail 抛错时编辑器到底有没有被载入空正文。
# 静态断言挡不住「哪里又多一个 catch」，这条能。
PROBE = r"""
const [editPath, failPath] = process.argv.slice(1);

function mkEl(tag, cls, text) {
  return {
    tag, className: cls || '', textContent: text || '', dataset: {}, style: {},
    children: [], _html: '',
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    appendChild(c) { this.children.push(c); return c; },
    insertAdjacentHTML() {}, querySelector() { return null; }, querySelectorAll() { return []; },
    addEventListener() {}, getBoundingClientRect() { return { top: 0, height: 0 }; },
    get innerHTML() { return this._html; },
    set innerHTML(v) { this._html = v; if (v === '') this.children = []; },
  };
}

const cached = new Map();
const toasts = [];
const retry = { fn: null };

const G = {
  api: { api: {
    detail: async () => { throw new Error('boom'); },
    historyFlush: () => Promise.resolve(),
    touchRecent: () => Promise.resolve(),      // 重试走的是非 quiet 的 openNode
  } },
  store: {
    get: () => ({ selectedId: null, currentId: null, parentOf: new Map(), activeTags: [] }),
    nodeOf: (id) => (id === 7 ? { id: 7, name: '周报', children: [] } : null),
    contentOf: (id) => (cached.has(id) ? cached.get(id) : undefined),
    setContent: (id, t) => cached.set(id, t),
    clearContent: (id) => cached.delete(id),
    clearContents: () => cached.clear(),
    pushRecent() {}, setSelected() {},
  },
  ui: {
    el: mkEl,
    clear: (box) => { box.children = []; box._html = ''; },
    ICONS: { home: '' },
    toast: (m) => toasts.push(m),
    bodyChars: (t) => String(t || '').length,
    // failCard 按真实现形状造：外层 class 带 failcard，按钮上挂 onRetry
    failCard: (o) => {
      const box = mkEl('div', (o.className ? o.className + ' ' : '') + 'failcard');
      box.appendChild(mkEl('b', '', o.text));
      const btn = mkEl('button', 'failcard-retry', '重试');
      retry.fn = o.onRetry;
      box.appendChild(btn);
      return box;
    },
    debounce: (fn) => fn,
    on() {},
  },
  rightpanel: { renderToc() {}, renderBacklinks() {}, renderOutlinks() {} },
  attachview: { bind() {} },
  attlinks: { bind() {} },
  encryption: { state: () => ({ unlocked: true }) },
  // 标题下的实时字数在 components/headcount.js，本探针只关心「读失败有没有灌空正文」，
  // 给最小替身即可（真行为由 tests/test_textstat.py 的 LIVE_PROBE 钉）
  textstat: {
    count: (t) => {
      const s = String(t || '').trim();
      return { blank: !s, words: s.length, chars: s.length, cjk: 0, latin: 0, minutes: s ? 1 : 0 };
    },
  },
  headcount: { create: () => ({ paint() {}, refresh() {}, schedule() {}, bindSelection() {} }) },
};

const editor = {
  nodeId: 7, draft: null, raw: '', dirty: false, saving: false,
  locked: false, encrypted: false, mode: 'preview', loadCalls: [],
  load(id, text) { this.nodeId = id; this.loadCalls.push([id, text]); },
  clear() { this.nodeId = null; },
  async flush() { return true; },
  render() {}, setMode() {},
};

global.window = { addEventListener() {}, Garden: G };
global.document = { getElementById: () => mkEl('button') };
require(failPath);
require(editPath);

const refs = {
  bodyEl: mkEl('div'), editor,
  crumbsEl: mkEl('div'), titleEl: mkEl('div'), metaEl: mkEl('div'),
  modeToggleEl: mkEl('span'), treeEl: mkEl('div'),
  onRenderTree() {}, onRenderRecent() {}, onToggleTag() {}, onClearTags() {}, onWrite() {},
};
G.editView.createView(refs);            // 只为装上 ctx（reload 是模块级导出）

(async () => {
  await G.editView.reload();                 // detail 抛错
  const fail = {
    loadCalls: editor.loadCalls.length,
    nodeId: editor.nodeId,
    cached: cached.has(7),
    active: G.loadfailview.isActive(),
    hasCard: refs.bodyEl.children.some((c) => String(c.className).includes('failcard')),
    toggle: refs.modeToggleEl.style.display,
    meta: refs.metaEl.textContent,
  };

  G.api.api.detail = async () => ({ content: '盘上的原文', locked: false });
  await retry.fn();                          // 点「重试」
  const ok = { loads: editor.loadCalls.slice(), active: G.loadfailview.isActive() };

  G.api.api.detail = async () => ({ content: '', locked: false });
  editor.loadCalls.length = 0;
  await G.editView.reload();
  const blank = { loads: editor.loadCalls.slice(), active: G.loadfailview.isActive() };

  process.stdout.write(JSON.stringify({ fail, ok, blank }));
})();
"""


class TestDetailFailureIsNotBlank(unittest.TestCase):
    """P0：读失败不能被当成「空笔记」。"""

    def test_ensureContent_失败单列一路且不写缓存(self):
        body = _func(_read("web/js/views/edit.js"), "ensureContent")
        self.assertNotIn("catch(() => null)", body)      # 就是这个写法把失败抹成空串
        self.assertIn("failed: true", body)
        # 失败分支必须在写缓存之前 return，否则空串会变成下次保存的基线
        self.assertLess(body.index("failed: true"), body.index("store.setContent(id, text)"))

    def test_读失败交给_loadfailview_锁住编辑(self):
        src = _read("web/js/views/edit.js")
        self.assertIn("loaded.failed", src)
        self.assertIn("G.loadfailview.show(ctx, node, openNode)", src)
        self.assertIn('js/views/loadfailview.js', _read("web/index.html"))

    def test_loadfailview_清空_nodeId_并给重试(self):
        src = _read("web/js/views/loadfailview.js")
        self.assertIn("ctx.editor.clear()", src)          # nodeId 置空：flush / beacon 都不写回
        self.assertIn("store.clearContent(node.id)", src)
        self.assertIn("G.loadfailview = ", src)


class TestTrashFailureNotSuccess(unittest.TestCase):
    """P2：回收站两处假成功 / 卡死。"""

    def test_清空回收站要用真实条数报结果(self):
        body = _func(_read("web/js/components/trashpanel.js"), "onClear")
        self.assertIn("res.count", body)
        self.assertNotIn("await api.trashEmpty();\n        toast('已清空回收站');", body)
        # 兜底不能再是 {count:0}，否则「桥断了」和「真清空 0 项」分不开
        self.assertIn("trashEmpty: () => call('trash_empty', {}, null)", _read("web/js/api.js"))

    def test_详情读取失败要能退回可重试态(self):
        body = _func(_read("web/js/components/trashexpand.js"), "toggleRow")
        self.assertIn("try", body)
        self.assertIn("catch", body)
        # 只有成功才记「已加载」，失败后还能再点一次
        load = body.index("body.dataset.loaded = '1'")
        self.assertLess(load, body.index("catch"))


class TestDetailFailureBehaviour(unittest.TestCase):
    """node 侧真跑：detail 挂掉时编辑器到底有没有被灌进空正文。"""

    def setUp(self):
        exe = shutil.which("node")
        if not exe:
            raise unittest.SkipTest("node 不在 PATH，跳过 JS 行为测试")
        out = subprocess.run(
            [exe, "-e", PROBE, str(ROOT / "web/js/views/edit.js"),
             str(ROOT / "web/js/views/loadfailview.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
            env=os.environ.copy())
        if out.returncode != 0:
            self.fail(f"node 探针失败：{out.stderr[-800:]}")
        self.got = json.loads(out.stdout)

    def test_读失败时编辑器一帧空白都不载入(self):
        fail = self.got["fail"]
        self.assertEqual(fail["loadCalls"], 0)      # 关键：没有 load(id, '')
        self.assertIsNone(fail["nodeId"])           # nodeId 置空 → flush / beacon 都不写回
        self.assertFalse(fail["cached"])            # 空串不进正文缓存
        self.assertTrue(fail["active"])
        self.assertTrue(fail["hasCard"])            # 正文区只剩一张重试卡
        self.assertEqual(fail["toggle"], "none")    # 编辑入口收掉
        self.assertIn("正文读取失败", fail["meta"])

    def test_点重试成功后才正常载入(self):
        ok = self.got["ok"]
        self.assertEqual(ok["loads"], [[7, "盘上的原文"]])
        self.assertFalse(ok["active"])

    def test_真空白笔记照旧能载入(self):
        blank = self.got["blank"]
        self.assertEqual(blank["loads"], [[7, ""]])  # 空串是「真没有正文」，不是失败
        self.assertFalse(blank["active"])


class TestSearchFailureNotEmpty(unittest.TestCase):
    """P2：搜索竞态 + 失败当成没匹配。"""

    def test_迟到结果不覆盖新查询(self):
        src = _read("web/js/components/gssearch.js")
        self.assertIn("seq", src)
        self.assertIn("mine !== seq", src)

    def test_失败不再兜成空数组(self):
        # 只锁「失败兜底是 null」这个意图，不锁参数形状：2026-12 加了 limit 参数后
        # 原来那条整串匹配就废了，但代码行为没变（null 才分得清失败与空结果）。
        line = next(l for l in _read("web/js/api.js").splitlines() if "search_query" in l)
        self.assertTrue(line.rstrip().endswith(", null),"), f"失败兜底必须还是 null：{line.strip()}")
        # 取数搬到 gssearch.js：失败兜底仍是 null，且只有非 null 才进命中缓存（失败不进缓存）
        src = _read("web/js/components/gssearch.js")
        self.assertIn("let hits = null;", src)
        self.assertIn("catch (err) { hits = null; }", src)
        self.assertIn("if (hits !== null)", src)
        self.assertIn("mine !== seq", src)
        self.assertNotIn("hits = []", src)


class HandlerCase(unittest.TestCase):
    """handler 层：走真信封，断言「拒绝」而不是「静默改坏」。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        garden = root / "garden.json"
        contents = root / "node_contents.json"
        atomic_write(garden, {"nodes": [], "trash": []})
        atomic_write(contents, {})
        self.store = GardenStore(garden, contents)
        self.store.load()
        self.nodes = NodeService(NodeRepo(self.store), ContentRepo(self.store))
        self.api = NodesApi(self.nodes)
        self.note = self.nodes.create_node("周报", None, "note")
        self.nodes.save_content(self.note["id"], "原始正文-必须保留")

    def tearDown(self):
        self.tmp.cleanup()

    def test_缺_content_不会清空正文(self):
        res = self.api.save_content({"id": self.note["id"]})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], "INVALID_ARG")
        kept = self.nodes.get_detail(self.note["id"])
        self.assertEqual(kept["content"], "原始正文-必须保留")

    def test_content_不是字符串被拒(self):
        res = self.api.save_content({"id": self.note["id"], "content": {"a": 1}})
        self.assertFalse(res["ok"])
        self.assertEqual(self.nodes.get_detail(self.note["id"])["content"], "原始正文-必须保留")

    def test_patch_name_传对象被拒且节点名不变(self):
        res = self.api.update({"id": self.note["id"], "patch": {"name": {"evil": 1}}})
        self.assertFalse(res["ok"])
        name = self.nodes.get_detail(self.note["id"])["node"]["name"]
        self.assertEqual(name, "周报")

    def test_patch_只放行已知字段(self):
        res = self.api.update({"id": self.note["id"], "patch": {"unknown_field": 1}})
        self.assertFalse(res["ok"])              # 等价于「没有需要更新的字段」
        self.assertEqual(res["error"]["code"], "INVALID_ARG")

    def test_标签数量超上限被拒(self):
        with self.assertRaises(AppError):
            self.nodes.update_node(self.note["id"], {"tags": [f"t{i}" for i in range(65)]})

    def test_move_files_字符串_false_不被当成真(self):
        # `bool("false")` 是 True —— 会「本想保留附件原位却真的移动」
        self.assertFalse(as_bool({"move_files": "false"}, "move_files", True))
        self.assertTrue(as_bool({"move_files": "true"}, "move_files", False))
        self.assertTrue(as_bool({}, "move_files", True))

    def test_布尔和小数不能当整数混进来(self):
        for raw in (True, 1.9, "1.9"):
            with self.assertRaises(AppError):
                as_int({"id": raw}, "id")


if __name__ == "__main__":
    unittest.main()
