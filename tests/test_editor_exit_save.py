# -*- coding: utf-8 -*-
"""关窗前的最后一笔：正文不能随窗口一起消失（2026-11-18 审查 P1）。

真正的行为验证要真浏览器——`pagehide` 只有真卸载才触发，`sendBeacon` 也得有
真实卸载过程。这里钉住两处最关键、最容易在重构中被顺手删掉的接线：

1. `pagehide` 必须调 `beaconFlush()`，且 beacon 打的是真存在的接口名与字段名；
2. `flush()` 期间又敲的字要尾随再存一轮——防抖已经在本次 flush 里用掉，
   不补这一轮，这段字要等到下一次输入或切节点才落盘。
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


def _method(src: str, name: str) -> str:
    """截出类方法体：按 `名字() {` 定位定义处，再到配对的右花括号。

    不能只找 `名字(` —— 那个字符串在调用点也会出现（构造函数里的 addEventListener）。
    """
    start = src.index(f"{name}() {{")
    depth = 0
    steps = {"{": 1, "}": -1}
    for i in range(src.index("{", start), len(src)):
        depth += steps.get(src[i], 0)
        if src[i] == "}" and depth == 0:
            return src[start:i + 1]
    raise AssertionError(f"{name} 方法体没找到")


class TestPagehideBeacon(unittest.TestCase):
    def test_pagehide_调用_beaconFlush(self):
        src = _read("web/js/components/editor.js")
        self.assertIn("addEventListener('pagehide'", src)
        hook = src[src.index("addEventListener('pagehide'"):]
        self.assertIn("beaconFlush", hook[:120])

    def test_beacon_打的是真接口且字段对得上(self):
        body = _method(_read("web/js/components/editor.js"), "beaconFlush")
        self.assertIn("sendBeacon", body)
        # 接口名与前端封装必须一致：改名后 beacon 会静默 404，正文照样丢。
        self.assertIn("/api/nodes_save_content", body)
        self.assertIn("nodes_save_content", _read("web/js/api.js"))
        self.assertIn("id: this.nodeId", body)
        self.assertIn("content: text", body)
        self.assertIn("application/json", body)
        # 没改动 / 加密未解锁就别发：前者是多余的写盘，后者必然被后端拒
        self.assertIn("this.dirty", body)
        self.assertIn("this.locked", body)


class TestFlushTailRetry(unittest.TestCase):
    def test_保存期间的新输入会再触发一轮(self):
        body = _method(_read("web/js/components/editor.js"), "flush")
        after_save = body[body.index("await this.onSave"):]
        self.assertIn("if (this.dirty) this._autosave();", after_save)

    def test_失败仍然回滚_dirty(self):
        body = _method(_read("web/js/components/editor.js"), "flush")
        self.assertIn("this.dirty = true", body)      # catch 分支要把它放回去


# ---------------------------------------------------------------- 行为（Node）
PROBE = r"""
const path = process.argv[1];
const stash = new Map();
const calls = [];
const toasts = [];
const saved = [];
const pending = [];                     // 假 debounce：记下待执行的回调，由探针自己驱动
global.window = {
  addEventListener() {},
  localStorage: {
    getItem: (k) => (stash.has(k) ? stash.get(k) : null),
    setItem: (k, v) => stash.set(k, String(v)),
    removeItem: (k) => stash.delete(k),
  },
  Garden: { ui: {
    debounce: (fn) => { const w = () => { pending.push(fn); }; w.cancel = () => {}; return w; },
    esc: (s) => String(s),
    toast: (m) => toasts.push(m),
  } },
};
// Node 21+ 自带只读的 navigator 全局，直接赋值会被静默忽略 → 用 defineProperty 覆盖
Object.defineProperty(global, 'navigator', {
  configurable: true,
  value: { sendBeacon: (url, blob) => { calls.push({ url, size: blob.size }); return true; } },
});
require(path);
const KEY = 'garden.editor.draft';
const { Editor } = window.Garden.editor;
const ed = new Editor({ bodyEl: { classList: { add() {}, remove() {} }, innerHTML: '' },
                        onSave: async (id, text) => { saved.push({ id, text }); }, delay: 5 });

(async () => {
  // A：盘上旧正文 + 关窗前留的草稿 → 草稿盖回来、置 dirty、清槽、提示一次、安排落盘
  stash.set(KEY, JSON.stringify({ id: 7, text: '未保存的一段', at: 1 }));
  ed.load(7, '盘上的旧正文');
  const a = { text: ed.text, dirty: ed.dirty, stash: stash.has(KEY),
              toasts: toasts.slice(), pending: pending.length };
  if (pending.length) await pending.shift()();
  a.afterSave = { dirty: ed.dirty, saved: saved.slice(), stash: stash.has(KEY) };

  // B：草稿与盘上一致（beacon 已经写成功）→ 不弹提示、不置 dirty、清槽、不安排落盘
  stash.set(KEY, JSON.stringify({ id: 9, text: '一样', at: 1 }));
  pending.length = 0;
  ed.load(9, '一样');
  const b = { text: ed.text, dirty: ed.dirty, stash: stash.has(KEY),
              toasts: toasts.length, pending: pending.length };

  // C：小正文 → 先写草稿槽，再打 beacon，接口与字段都对
  calls.length = 0;
  pending.length = 0;
  ed.load(11, '');
  ed.draft = 'abc';
  ed.dirty = true;
  const okSmall = ed.beaconFlush();
  const c = { ok: okSmall, calls: calls.length, url: calls[0] && calls[0].url,
              stash: stash.has(KEY) };

  // D：长篇（远超 64KiB beacon 上限）→ 不发 beacon，但草稿必须留在槽里
  calls.length = 0;
  stash.clear();
  ed.draft = 'x'.repeat(200000);
  ed.dirty = true;
  const okBig = ed.beaconFlush();
  const d = { ok: okBig, calls: calls.length, stash: stash.has(KEY) };

  // E：没有改动 → 什么也不做（不写槽、不发请求）
  calls.length = 0;
  stash.clear();
  ed.dirty = false;
  const okIdle = ed.beaconFlush();
  const e = { ok: okIdle, calls: calls.length, stash: stash.has(KEY) };

  // F：加密笔记 → 草稿绝不进 localStorage（锁定后不能留明文），beacon 仍可发
  calls.length = 0;
  stash.clear();
  ed.encrypted = true;
  ed.nodeId = 12;
  ed.draft = '机密正文';
  ed.dirty = true;
  const okEnc = ed.beaconFlush();
  const f = { ok: okEnc, calls: calls.length, stash: stash.has(KEY) };

  // G：保存请求正在飞（dirty 已被 flush 置 false、saving 为真）时关窗 →
  //    正文还只在这块内存里，必须照样落草稿 + 发 beacon，否则就是静默丢字
  calls.length = 0;
  stash.clear();
  ed.encrypted = false;
  ed.nodeId = 13;
  ed.draft = '刚敲完就关窗的字';
  ed.dirty = false;
  ed.saving = true;
  const okFlight = ed.beaconFlush();
  const g = { ok: okFlight, calls: calls.length, stash: stash.has(KEY),
              saved: stash.has(KEY) ? JSON.parse(stash.get(KEY)) : null };
  ed.saving = false;

  process.stdout.write(JSON.stringify({ a, b, c, d, e, f, g }));
})();
"""


class TestDraftRecoveryBehaviour(unittest.TestCase):
    """node 侧真跑一遍：草稿捡回并落盘、beacon 体积闸、无改动不发。"""

    def setUp(self):
        exe = shutil.which("node")
        if not exe:
            raise unittest.SkipTest("node 不在 PATH，跳过 JS 行为测试")
        out = subprocess.run([exe, "-e", PROBE, str(EDITOR_JS)], capture_output=True,
                             text=True, encoding="utf-8", timeout=30, env=os.environ.copy())
        if out.returncode != 0:
            self.fail(f"node 探针失败：{out.stderr[-800:]}")
        self.got = json.loads(out.stdout)

    def test_草稿盖回编辑区并落盘(self):
        a = self.got["a"]
        self.assertEqual(a["text"], "未保存的一段")
        self.assertTrue(a["dirty"])
        self.assertFalse(a["stash"])                  # 捡回后清槽，免得反复提示
        self.assertEqual(len(a["toasts"]), 1)
        self.assertEqual(a["pending"], 1)             # 捡回后要安排一次落盘
        after = a["afterSave"]
        self.assertFalse(after["dirty"])
        self.assertEqual(after["saved"], [{"id": 7, "text": "未保存的一段"}])
        self.assertFalse(after["stash"])

    def test_草稿与盘上一致时不打扰(self):
        b = self.got["b"]
        self.assertEqual(b["text"], "一样")
        self.assertFalse(b["dirty"])
        self.assertFalse(b["stash"])
        self.assertEqual(b["toasts"], 1)              # 只有 A 那一次
        self.assertEqual(b["pending"], 0)             # 没有改动就别多写一次盘

    def test_小正文走_beacon_且接口正确(self):
        c = self.got["c"]
        self.assertTrue(c["ok"])
        self.assertEqual(c["calls"], 1)
        self.assertEqual(c["url"], "/api/nodes_save_content")
        self.assertTrue(c["stash"])

    def test_长篇不发_beacon_但草稿留住(self):
        d = self.got["d"]
        self.assertFalse(d["ok"])
        self.assertEqual(d["calls"], 0)               # 超 64KiB 硬发只会白丢
        self.assertTrue(d["stash"])                   # 真正的保命路径

    def test_无改动不写不花(self):
        e = self.got["e"]
        self.assertFalse(e["ok"])
        self.assertEqual(e["calls"], 0)
        self.assertFalse(e["stash"])

    def test_加密笔记不留本地明文(self):
        """草稿槽是明文的：加密正文落进去就等于「锁定后盘上还有一份明文」。

        beacon 仍然要发——它到后端会被重新加密再写盘，落盘的是密文。
        """
        f = self.got["f"]
        self.assertFalse(f["stash"])
        self.assertEqual(f["calls"], 1)

    def test_保存请求在飞时关窗也不丢字(self):
        """`flush()` 进 await 前就把 dirty 置 false，正文这时只在内存里。

        按 dirty 判会把这种关窗当成「无改动」跳过；unload 又会掐掉那个 fetch。
        判据必须是「还不在盘上」= dirty || saving。
        """
        g = self.got["g"]
        self.assertTrue(g["ok"])
        self.assertTrue(g["stash"])                   # 草稿槽先留住一份
        self.assertEqual(g["saved"]["text"], "刚敲完就关窗的字")
        self.assertEqual(g["calls"], 1)               # 同时照发 beacon，抢在宽限里写盘

