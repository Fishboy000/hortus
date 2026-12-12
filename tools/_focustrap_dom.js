// 浮层焦点约束的 DOM 单测（薄 stub，不启浏览器）。用法：node tools/_focustrap_dom.js
// 真机行为另见 tools/_overlay_probe.py --only trap；这里锁的是分支与「不抢 Esc」口径。
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'web/js/components/focustrap.js'), 'utf8');

let passed = 0, failed = 0;
function ok(cond, name, extra) {
  if (cond) passed += 1;
  else { failed += 1; console.log('  FAIL ' + name + (extra ? '  << ' + extra : '')); }
}
const show = (v) => (v && typeof v === 'object')
  ? (v.id ? '#' + v.id : (v.className ? '.' + v.className : v.tagName))
  : JSON.stringify(v);
function eq(a, b, name) { ok(a === b, name, `got=${show(a)} want=${show(b)}`); }

/* ---------------- 薄 DOM stub ---------------- */
const listeners = {};
let observerCb = null;

function makeEl(tag, opts) {
  opts = opts || {};
  const el = {
    tagName: String(tag).toUpperCase(), id: opts.id || '', className: opts.className || '',
    style: opts.style || {}, dataset: {}, hidden: !!opts.hidden,
    disabled: !!opts.disabled, isConnected: opts.isConnected !== false,
    _items: [], _attrs: {}, _parent: null, _rects: opts.rects === false ? [] : [{}],
    getClientRects() { return this._rects; },
    setAttribute(k, v) { this._attrs[k] = v; if (k.startsWith('data-')) this.dataset[k.slice(5)] = v; },
    removeAttribute(k) { delete this._attrs[k]; },
    hasAttribute(k) { return k in this._attrs; },
    closest(sel) {
      let n = this;
      while (n) { if (sel === '[hidden]' && n.hidden) return n; n = n._parent; }
      return null;
    },
    contains(other) {
      let n = other;
      while (n) { if (n === this) return true; n = n._parent; }
      return false;
    },
    querySelectorAll() { return this._items; },
    focus() {
      const prev = doc.activeElement;
      doc.activeElement = this;
      fire('focusin', { target: this, relatedTarget: prev });
    },
  };
  for (const child of (opts.items || [])) { child._parent = el; el._items.push(child); }
  return el;
}

const doc = {
  activeElement: null, body: makeEl('body'),
  dialogs: [],
  querySelectorAll(sel) { return sel.indexOf('role="dialog"') >= 0 ? this.dialogs : []; },
  addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
};
function fire(type, ev) { for (const fn of (listeners[type] || [])) fn(ev); }
function computedStyle(el) {
  if (el.style.display === 'none') return { display: 'none', visibility: 'visible', opacity: '1' };
  return { display: 'flex', visibility: el._visibility || 'visible',
           opacity: el._opacity || '1' };
}

const win = { Garden: {} };
const load = new Function('window', 'document', 'getComputedStyle', 'MutationObserver', SRC);
class MO { constructor(cb) { observerCb = cb; } observe() {} }
load(win, doc, computedStyle, MO);
const G = win.Garden;
const FT = G.focustrap;

/* ---------------- A. 静态口径 ---------------- */
console.log('A. 模块边界');
ok(!!FT, '挂到 G.focustrap');
for (const name of ['init', 'state', 'topModal', 'focusables']) {
  ok(typeof FT[name] === 'function', `导出 ${name}`);
}
ok(!/Escape/.test(SRC), '不处理 Esc：各组件自己的关闭逻辑原样保留');
ok(!/\.inert\s*=|(?:setAttribute|removeAttribute)\(['"]inert/.test(SRC),
  '没有真写 DOM inert 属性（背景约束靠 focusin 拉回，避免把 .app 内的 .mask 一起禁掉）');
ok(!/\.open\(|\.close\(/.test(SRC), '不调用任何组件的 open / close');
ok(/addEventListener\('focusin'/.test(SRC), '注册 document 级 focusin');
ok(/addEventListener\('keydown'/.test(SRC), '注册 document 级 keydown（冒泡，不抢组件自己的 Tab）');
ok(/attributeFilter: \['hidden', 'class', 'style'\]/.test(SRC),
  'MutationObserver 只观察 hidden/class/style（不观察 data-*，避免自触发）');
ok(/event\.defaultPrevented/.test(SRC), '组件已 preventDefault / stopPropagation 的 Tab 直接放过');
ok(/typeof MutationObserver === 'undefined'/.test(SRC), '缺 MutationObserver 的环境安全退出');

/* ---------------- B. init 与可见判定 ---------------- */
console.log('\nB. init / topModal / focusables');
FT.init();
eq((listeners.focusin || []).length, 1, 'focusin 只挂一次');
eq((listeners.keydown || []).length, 1, 'keydown 只挂一次');
ok(!!observerCb, 'MutationObserver 已建立');
FT.init();
eq((listeners.keydown || []).length, 1, 'init 幂等（重复调不再挂监听）');

const bg = makeEl('input', { id: 'gsearch' });
const first = makeEl('button', { id: 'first' });
const last = makeEl('button', { id: 'last' });
const dlg = makeEl('div', { className: 'settings', items: [first, last] });
dlg.setAttribute('role', 'dialog'); dlg.setAttribute('aria-modal', 'true');
const mask = makeEl('div', { id: 'settingsMask', items: [dlg], hidden: false });
dlg._parent = mask;
doc.dialogs = [dlg];
doc.activeElement = bg;

mask.hidden = true;
eq(FT.topModal(), null, '父层 [hidden] 时浮层不可见');
mask.hidden = false;
eq(FT.topModal(), dlg, '去掉 hidden 后成为当前浮层');
dlg._opacity = '0';
eq(FT.topModal(), null, '.lg.out 那种 opacity:0 不算可见');
dlg._opacity = '1';
eq(FT.focusables(dlg).length, 2, '两个可聚焦按钮都在');
first._rects = [];
eq(FT.focusables(dlg).length, 1, '布局尺寸为 0 的按钮被过滤');
first._rects = [{}];

/* ---------------- C. 背景拉回 / Tab 循环 / 焦点归位 ---------------- */
console.log('\nC. 行为分支');
first.focus();                                   // 从 bg 第一次进浮层
eq(FT.state().restore, 'gsearch', '记下打开前的焦点');
eq(FT.state().modal, 'settings', '记下当前浮层');

bg.focus();                                      // 焦点漏到背景
eq(doc.activeElement, first, '背景 focus 被拉回浮层首项');

last.focus();
fire('keydown', { key: 'Tab', shiftKey: false, defaultPrevented: false, preventDefault() {} });
eq(doc.activeElement, first, '末项 Tab 绕回首页');

first.focus();
fire('keydown', { key: 'Tab', shiftKey: true, defaultPrevented: false, preventDefault() {} });
eq(doc.activeElement, last, '首项 Shift+Tab 绕回末项');

first.focus();
fire('keydown', { key: 'Tab', shiftKey: false, defaultPrevented: true, preventDefault() {} });
eq(doc.activeElement, first, '组件已 preventDefault 的 Tab 不抢');

first.focus();
let prevented = false;
fire('keydown', { key: 'Enter', shiftKey: false, defaultPrevented: false,
                  preventDefault() { prevented = true; } });
eq(prevented, false, '非 Tab 键完全不介入');

mask.hidden = true;
observerCb();                                    // 模拟浮层消失
eq(doc.activeElement, bg, '关闭后焦点还给打开前的 gsearch');
eq(FT.state().modal, null, '关闭后状态清空');

console.log(`\n${passed} 通过 / ${failed} 失败`);
process.exit(failed ? 1 : 0);
