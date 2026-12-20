// 删除快捷键（裸 Delete / 可改键 Ctrl+D）覆盖附件的回归。
//
// 节点与附件是两套互不清空的选中集：旧写法一律走 appnode.deleteSelected，
// 附件视图里选中附件按两下 Delete 删掉的是当前节点。这里钉住：
//   A. 单选附件在眼前（焦点在附件行 / 正文里）→ attachmenu.remove，不碰节点
//   B. Ctrl+D 走同一落点
//   C. 多选 → removeMany，只带原件；全是引用只 toast、不删原件也不删节点
//   D. 焦点在节点行时节点优先（与 F2 同判据）
//   E. 焦点在附件行但已清空选中 / 选中集只剩看不见的行 → toast，不回落到删节点
//   F. 没有附件选中且焦点不在附件区 → 仍删节点
//   G. 同一附件在两处出现按 id 去重
//   H. 带修饰键的 Delete（Ctrl/Shift/Alt）不触发
//   I. 确认框：再按 Delete / Ctrl+D = 点确定；长按重复键 / 右键菜单压顶不点
//   J. ctxmenuDialog.acceptTop 只点栈顶且带 acceptKey 的 okBtn
//   K. attachmenu 两个删除确认框都带 acceptKey=delete
//
// 用法：node tools/_attach_del.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = path.join(__dirname, '..');

let pass = 0;
let fail = 0;
function check(label, ok, extra) {
  if (ok) { pass += 1; console.log(`  ok  ${label}`); }
  else { fail += 1; console.log(`FAIL  ${label}${extra ? ' — ' + extra : ''}`); }
}

const calls = [];
let rows = [];
let selection = new Set();
let overlay = false;
let menuOpen = false;
let dialogAccept = false;

globalThis.window = globalThis;
const BODY = { closest: () => null, tagName: 'DIV' };
function focusOf(kind) {
  return {
    closest(sel) {
      const s = String(sel);
      if (kind === 'node') return s.startsWith('#tree .node:not') ? this : null;
      if (kind === 'att') return s.startsWith('#attachList .att-row') ? this : null;
      return null;
    },
  };
}

globalThis.document = {
  activeElement: BODY,
  querySelectorAll() { return rows; },
  querySelector(sel) { return overlay && String(sel).includes('.ctx') ? {} : null; },
};

globalThis.Garden = {};
const G = Garden;
G.persist = { readJSON: () => null, set() {}, get() {}, readStr: () => null };
G.store = { get: () => ({}) };
G.shell = { dom: {} };
G.ui = { toast: (msg) => calls.push(['toast', msg]) };
G.whiteboard = { isActive: () => false };
G.ctxmenu = { isOpen: () => menuOpen };
G.ctxmenuDialog = {
  acceptTop: (kind) => {
    if (!dialogAccept) return false;
    calls.push(['accept', kind]);
    return true;
  },
};
G.attmulti = {
  has: (id) => selection.has(String(id)),
  size: () => selection.size,
  list: () => [...selection],
  leadId: () => (selection.size ? [...selection][0] : null),
  clear: () => selection.clear(),
  visibleIds: () => rows.map((r) => String(r.dataset.attid !== undefined ? r.dataset.attid : r.dataset.id)),
};
G.attachmenu = {
  remove: (item) => { calls.push(['remove', item.id]); },
  removeMany: (items) => { calls.push(['removeMany', items.map((it) => it.id)]); },
};
G.appnode = { deleteSelected: () => { calls.push(['node-delete']); } };

for (const rel of ['web/js/keys-map.js', 'web/js/app-keys.js']) {
  vm.runInThisContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), { filename: rel });
}

function att(id, isRef, inline) {
  return {
    dataset: inline ? { attid: id } : { id },
    _attItem: { id, is_ref: !!isRef },
    offsetParent: {},
  };
}

function setup(state) {
  calls.length = 0;
  selection = new Set(state.sel || []);
  rows = state.rows || [];
  overlay = !!state.overlay;
  menuOpen = !!state.menuOpen;
  dialogAccept = !!state.dialogAccept;
  document.activeElement = state.focus || BODY;
}

function press(key, opts) {
  const ev = Object.assign(
    { key, target: document.activeElement, preventDefault() {}, stopPropagation() {} },
    opts || {});
  G.appkeys.onGlobalKey(ev);
}

function eq(label, got, want) {
  const a = JSON.stringify(got);
  const b = JSON.stringify(want);
  check(label, a === b, `got ${a} want ${b}`);
}

/* ---- A. 单选附件：裸 Delete / Ctrl+D 都删附件 ---- */
setup({ sel: ['att_a'], rows: [att('att_a', false)], focus: focusOf('att') });
press('Delete');
eq('A1 附件行焦点 + 单选：remove', calls, [['remove', 'att_a']]);
calls.length = 0;
press('d', { ctrlKey: true });
eq('A2 Ctrl+D 同一落点', calls, [['remove', 'att_a']]);
calls.length = 0;
document.activeElement = BODY;
press('Delete');
eq('A3 焦点在正文（非输入）也先删选中的附件', calls, [['remove', 'att_a']]);

/* ---- B. 焦点在节点行时节点优先（与 F2 同判据） ---- */
setup({ sel: ['att_a'], rows: [att('att_a', false)], focus: focusOf('node') });
press('Delete');
eq('B1 焦点在节点行：删节点', calls, [['node-delete']]);

/* ---- C. 多选：只删原件；全是引用只提示 ---- */
setup({
  sel: ['att_a', 'att_b', 'att_c'],
  rows: [att('att_a', false), att('att_b', true), att('att_c', false)],
  focus: focusOf('att'),
});
press('Delete');
eq('C1 多条：removeMany 只带原件', calls, [['removeMany', ['att_a', 'att_c']]]);

setup({
  sel: ['att_b', 'att_d'],
  rows: [att('att_b', true), att('att_d', true)],
  focus: focusOf('att'),
});
press('Delete');
eq('C2 全是引用：toast，不删原件也不删节点',
  calls, [['toast', '选中的都是引用，不能删原件']]);

/* ---- D. 焦点在附件行但选中被 Esc 清空，或选中集只剩看不见的行 ---- */
setup({ sel: [], rows: [att('att_a', false)], focus: focusOf('att') });
press('Delete');
eq('D1 附件焦点 + 空选中：toast，不落到删节点',
  calls, [['toast', '先选中要删除的附件']]);

setup({ sel: ['att_a'], rows: [], focus: BODY });
press('Delete');
eq('D2 选中集还在但眼前没有行：toast，不删节点',
  calls, [['toast', '先选中要删除的附件']]);

/* ---- E. 没有附件上下文：仍删节点 ---- */
setup({ sel: [], rows: [], focus: BODY });
press('Delete');
eq('E1 无附件选中、焦点不在附件区：删节点', calls, [['node-delete']]);
calls.length = 0;
press('d', { ctrlKey: true });
eq('E2 Ctrl+D 同删节点', calls, [['node-delete']]);

/* ---- F. 同一附件出现在两处（左栏附件视图 + 树内附件组）按 id 去重 ---- */
setup({
  sel: ['att_a', 'att_b'],
  rows: [att('att_a', false), att('att_a', false, true), att('att_b', false)],
  focus: focusOf('att'),
});
press('Delete');
eq('F1 去重后 2 条', calls, [['removeMany', ['att_a', 'att_b']]]);

/* ---- G. 弹层开着时不叠第二层 ---- */
setup({ sel: ['att_a'], rows: [att('att_a', false)], focus: focusOf('att'), overlay: true });
press('Delete');
eq('G1 弹层开着：无动作', calls, []);

/* ---- H. 带修饰键的 Delete 不触发 ---- */
setup({ sel: ['att_a'], rows: [att('att_a', false)], focus: focusOf('att') });
press('Delete', { ctrlKey: true });
press('Delete', { shiftKey: true });
press('Delete', { altKey: true });
eq('H1 Ctrl/Shift/Alt+Delete 不触发', calls, []);

/* ---- I. 确认框：再按一次删除键 = 点确定；长按 / 菜单压着不点 ---- */
setup({ sel: ['att_a'], rows: [att('att_a', false)], focus: focusOf('att'),
  overlay: true, dialogAccept: true });
press('Delete');
eq('I1 确认框开着：Delete = 点确定', calls, [['accept', 'delete']]);
calls.length = 0;
press('d', { ctrlKey: true });
eq('I2 确认框开着：Ctrl+D 同样点确定', calls, [['accept', 'delete']]);
calls.length = 0;
press('Delete', { repeat: true });
press('d', { ctrlKey: true, repeat: true });
eq('I3 长按重复键不确认', calls, []);

setup({ sel: ['att_a'], rows: [att('att_a', false)], focus: focusOf('att'),
  overlay: true, dialogAccept: true, menuOpen: true });
press('Delete');
press('d', { ctrlKey: true });
eq('I4 右键菜单压在确认框上：不抢确认', calls, []);

/* ---- J. ctxmenuDialog.acceptTop：只点栈顶且标了 acceptKey 的 okBtn ---- */
function loadIsolated(rel, G, doc) {
  const ctx = { window: { Garden: G }, document: doc, console, Promise, Array, String, RegExp };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  return G;
}

function dialogCtx() {
  const mk = (tag) => ({
    tagName: tag, textContent: '', hidden: false, disabled: false,
    classList: { add() {} },
    addEventListener(type, fn) { this[type + 'Handler'] = fn; },
    click() { if (this.clickHandler) this.clickHandler(); },
  });
  const freshMask = () => {
    const els = {
      '.ctxdlg': mk('DIV'), '.ctxdlg-body': mk('DIV'), '[data-ok]': mk('BUTTON'),
      '[data-alt]': mk('BUTTON'), '.ctxdlg-hint': mk('SPAN'),
      '.ctxdlg-head span': mk('SPAN'), '.ctxdlg-x': mk('BUTTON'), '[data-cancel]': mk('BUTTON'),
    };
    return {
      __mask: true, innerHTML: '',
      querySelector(sel) { return els[sel]; },
      addEventListener() {},
      contains(node) { return !!(node && node.__mask); },
      remove() { this.removed = true; },
    };
  };
  const doc = {
    body: { appendChild() {} },
    activeElement: null,
    addEventListener() {},
    removeEventListener() {},
  };
  const G2 = { ui: { el: () => freshMask() }, icons: { html: () => '' }, ctxmenu: { isOpen: () => false } };
  loadIsolated('web/js/components/ctxmenu-dialog.js', G2, doc);
  return G2.ctxmenuDialog;
}

const dialog = dialogCtx();
let ok1 = 0;
let ok2 = 0;
dialog.open({ title: '删除附件', acceptKey: 'delete', onOk: (close) => { ok1 += 1; close(); } });
check('J1 栈顶标了 delete：acceptTop 触发 okBtn → onOk 并关闭',
  dialog.acceptTop('delete') === true && ok1 === 1 && dialog.isOpen() === false);
check('J2 栈空时 false', dialog.acceptTop('delete') === false);
dialog.open({ title: '删除附件', acceptKey: 'delete', onOk: (close) => { ok2 += 1; close(); } });
check('J3 acceptKey 不匹配不点', dialog.acceptTop('other') === false && ok2 === 0);
const topOther = dialog.open({ title: '别的弹层', onOk: () => {} });
check('J4 另开的弹层压顶时不点下面那层', dialog.acceptTop('delete') === false && ok2 === 0);
topOther.close();
check('J5 关掉顶上那层后回到 delete 确认框', dialog.acceptTop('delete') === true && ok2 === 1);

const dialog2 = dialogCtx();
let ok3 = 0;
dialog2.open({ title: '删除', acceptKey: 'delete', okDisabled: true, onOk: () => { ok3 += 1; } });
check('J6 确定按钮禁用时不点', dialog2.acceptTop('delete') === false && ok3 === 0);

/* ---- K. attachmenu 的两个删除确认框都带 acceptKey=delete ---- */
(async () => {
  const confs = [];
  const G3 = {
    api: { api: { attachmentsReferences: () => Promise.resolve({ items: [] }) } },
    ui: { toast: () => {}, el: () => ({ appendChild() {}, children: [] }) },
    store: { nodeOf: () => null, clearContent() {} },
    ctxmenuDialog: { open(conf) { confs.push(conf); return { body: { appendChild() {} }, close() {} }; } },
    attachpanel: { refreshAll() {}, dropAfter() {} },
  };
  loadIsolated('web/js/components/attachmenu.js', G3, {});
  G3.attachmenu.remove({ id: 'att_a', name: 'a', is_ref: false });
  await new Promise((resolve) => setImmediate(resolve));
  check('K1 单条删除确认框带 acceptKey=delete',
    confs.length === 1 && confs[0].acceptKey === 'delete', JSON.stringify(confs.map((c) => c.acceptKey)));
  G3.attachmenu.removeMany([{ id: 'att_a', name: 'a' }, { id: 'att_b', name: 'b' }]);
  check('K2 批量删除确认框带 acceptKey=delete',
    confs.length === 2 && confs[1].acceptKey === 'delete', JSON.stringify(confs.map((c) => c.acceptKey)));

  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})().catch((err) => { console.error(err); process.exit(1); });
