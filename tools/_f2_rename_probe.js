/* 附件 F2 改名三项行为的假 DOM 冒烟：
 *   1. F2 优先改选中的附件，没选附件才改节点标题；
 *   2. 改名输入框默认只选主名、不带后缀；
 *   3. 改名弹层的 Enter 两阶段确认（按钮/textarea 聚焦时不抢、关闭后不残留）。
 * 用法：node tools/_f2_rename_probe.js
 */
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failed = 0;
function ok(name, cond, extra) {
  if (cond) console.log('ok   ' + name);
  else { failed += 1; console.log('FAIL ' + name + (extra ? '  → ' + extra : '')); }
}
function loadText(src, win, doc) {
  const ctx = { window: win, document: doc, console, Promise, Array, String, RegExp };
  vm.createContext(ctx);
  vm.runInContext(src, ctx);
  return win.Garden;
}
function load(rel, win, doc) {
  return loadText(fs.readFileSync(path.join(__dirname, '..', rel), 'utf8'), win, doc);
}

/* ---------- 1. F2 分派：改谁看焦点，不看 attmulti 是否非空 ---------- */
{
  const calls = { rename: [], title: 0 };
  const item = { id: 'att_1', name: '华游蛇.jpeg' };
  const ATT_SEL = '#attachList .att-row[data-id], .att-inline-row[data-attid]';
  const NODE_SEL = '#tree .node:not(.att-inline-row), #recentList .side-row, #favList .side-row';
  // 焦点替身：closest 认两类选择器——附件行与节点行（app-keys 的 focusedAtt/focusedNode 都要判）
  const row = (kind, nested) => ({
    tagName: nested ? 'SPAN' : 'DIV',
    closest(sel) {
      if (nested) return sel === ATT_SEL ? this : null;
      return sel === ATT_SEL && kind === 'att' ? this
        : sel === NODE_SEL && kind === 'node' ? this : null;
    },
    __kind: kind,
  });
  const doc = { activeElement: null, addEventListener() {} };
  let nodeSel = 1;
  const G = {
    store: { get: () => ({ selectedId: nodeSel, sideView: 'tree' }) },
    shell: { dom: {} },
    keys: {
      isRecording: () => false,
      find: (e) => (e.key === 'F2' ? { id: 'rename', skipTyping: true } : null),
    },
    appnode: { beginTitleEdit: () => { calls.title += 1; } },
    attmulti: { size: () => 1, leadId: () => 'att_1' },   // 附件选中集一直留着（复现误判场景）
    attachmenu: { selectedItem: () => item, rename: (it) => calls.rename.push(it) },
  };
  const win = { Garden: G };
  load('web/js/app-keys.js', win, doc);
  const key = (target) => ({ key: 'F2', target: target || { tagName: 'DIV' }, preventDefault() {} });

  // 用户场景 1：点节点 → 焦点在节点行 → 即使附件选中集非空也改节点标题
  doc.activeElement = row('node');
  G.appkeys.onGlobalKey(key());
  ok('F2：节点高亮 → 改节点标题', calls.title === 1 && calls.rename.length === 0,
    'title=' + calls.title + ' rename=' + calls.rename.length);

  // 用户场景 2：单击附件 → 焦点在附件行 → 改附件名
  doc.activeElement = row('att');
  G.appkeys.onGlobalKey(key());
  ok('F2：附件高亮 → 改附件名', calls.rename.length === 1 && calls.rename[0] === item,
    JSON.stringify(calls.rename));
  ok('F2：附件高亮 → 不动节点标题', calls.title === 1, 'title=' + calls.title);

  // 焦点在附件行里的子元素（名字 span）：closest 仍要找到行
  doc.activeElement = row('att', true);
  G.appkeys.onGlobalKey(key());
  ok('F2：焦点在附件行子元素 → 仍改附件', calls.rename.length === 2,
    'rename=' + calls.rename.length);

  // 焦点被空白 / 高亮重画带走（BODY），附件还选着 → 改附件（哪怕当前选中着节点）
  doc.activeElement = { tagName: 'BODY', closest: () => null };
  G.appkeys.onGlobalKey(key());
  ok('F2：焦点不在行上但附件还选着（节点也选中）→ 改附件',
    calls.rename.length === 3 && calls.rename[2] === item && calls.title === 1,
    'title=' + calls.title + ' rename=' + calls.rename.length);

  G.appkeys.onGlobalKey(key({ tagName: 'INPUT', isContentEditable: false }));
  ok('F2：输入框里不抢键', calls.title === 1);

  // 焦点不在行上、附件选中集也空了：才退回改节点标题
  G.attachmenu.selectedItem = () => null;
  doc.activeElement = { tagName: 'BODY', closest: () => null };
  G.appkeys.onGlobalKey(key());
  ok('F2：既没焦点也没附件选中 → 退回改节点标题',
    calls.title === 2 && calls.rename.length === 3,
    'rename=' + calls.rename.length + ' title=' + calls.title);
  G.attachmenu.selectedItem = () => item;

  // 反向验证：把焦点守卫换回旧的「attmulti 非空就改附件」，节点高亮那一下必须复现误判
  const oldSrc = fs.readFileSync(path.join(__dirname, '..', 'web/js/app-keys.js'), 'utf8')
    .replace('if (!onNode && G.attachmenu && G.attachmenu.selectedItem) {',
             'if (G.attmulti.size()) {');
  const bad = { rename: 0, title: 0 };
  const win2 = { Garden: {
    store: G.store, shell: G.shell, keys: G.keys,
    appnode: { beginTitleEdit: () => { bad.title += 1; } },
    attmulti: G.attmulti,
    attachmenu: { selectedItem: () => item, rename: () => { bad.rename += 1; } },
  } };
  const nodeDoc = { activeElement: { tagName: 'DIV', closest: () => null }, addEventListener() {} };
  loadText(oldSrc, win2, nodeDoc);
  win2.Garden.appkeys.onGlobalKey(key());
  ok('反向验证：旧口径确实把节点名误改成附件', bad.rename === 1 && bad.title === 0,
    'rename=' + bad.rename + ' title=' + bad.title);
}

/* ---------- 2. 主名默认选中 ---------- */
function menuSetup() {
  const dlg = {
    body: { children: [], appendChild(c) { this.children.push(c); return c; } },
    hintEl: { textContent: '' }, okBtn: { textContent: '' }, close() {},
  };
  const calls = { preview: [], rename: [] };
  const G = {
    api: { api: {
      attachmentsRenamePreview: (id, name) => { calls.preview.push(name); return Promise.resolve({ ok: true, total: 0 }); },
      attachmentsRename: (id, name) => { calls.rename.push(name); return Promise.resolve({ sync: {} }); },
    } },
    ui: {
      toast: () => {},
      el(tag) {
        const n = {
          tagName: tag, value: '', selection: null,
          focus() {}, select() { this.selection = [0, this.value.length]; },
          setSelectionRange(a, b) { this.selection = [a, b]; },
        };
        return n;
      },
    },
    store: { nodeOf: () => null, clearContent() {} },
    ctxmenuDialog: { open(conf) { dlg.conf = conf; return dlg; } },
    attachpanel: { refreshAll() {} },
  };
  const win = { Garden: G };
  load('web/js/components/attachmenu.js', win, {});
  return { menu: win.Garden.attachmenu, dlg };
}
{
  const { menu, dlg } = menuSetup();
  menu.rename({ id: 'att_1', name: '华游蛇.jpeg' });
  const input = dlg.body.children[0];
  ok('主名选择：华游蛇.jpeg → [0,3]', JSON.stringify(input.selection) === '[0,3]',
    JSON.stringify(input.selection));

  const b = menuSetup();
  b.menu.rename({ id: 'att_2', name: 'archive.tar.gz' });
  ok('主名选择：最后一个点算后缀', JSON.stringify(b.dlg.body.children[0].selection) === '[0,11]',
    JSON.stringify(b.dlg.body.children[0].selection));

  const c = menuSetup();
  c.menu.rename({ id: 'att_3', name: '.gitignore' });
  ok('主名选择：隐藏文件全选', JSON.stringify(c.dlg.body.children[0].selection) === '[0,10]',
    JSON.stringify(c.dlg.body.children[0].selection));

  const d = menuSetup();
  d.menu.rename({ id: 'att_4', name: '无后缀' });
  ok('主名选择：无后缀全选', JSON.stringify(d.dlg.body.children[0].selection) === '[0,3]',
    JSON.stringify(d.dlg.body.children[0].selection));

  ok('改名弹层开了 enterOk', dlg.conf.enterOk === true, JSON.stringify(dlg.conf.enterOk));
}

/* ---------- 3. Enter 确认 ---------- */
function dialogSetup() {
  const mk = (tag) => ({ tagName: tag, textContent: '', hidden: false,
    classList: { add() {} }, addEventListener(type, fn) { this[type + 'Handler'] = fn; },
    __mask: true });
  const parts = {
    '.ctxdlg': mk('DIV'), '.ctxdlg-body': mk('DIV'), '[data-ok]': mk('BUTTON'),
    '[data-alt]': mk('BUTTON'), '.ctxdlg-hint': mk('SPAN'),
    '.ctxdlg-head span': mk('SPAN'), '.ctxdlg-x': mk('BUTTON'), '[data-cancel]': mk('BUTTON'),
  };
  const mask = {
    __mask: true,
    innerHTML: '',
    querySelector(sel) { return parts[sel]; },
    addEventListener() {},
    contains(node) { return !!(node && node.__mask); },
    remove() { this.removed = true; },
  };
  const handlers = {};
  const doc = {
    body: { appendChild() {} },
    activeElement: parts['.ctxdlg-body'],
    addEventListener(type, fn) { (handlers[type] = handlers[type] || []).push(fn); },
    removeEventListener(type, fn) { handlers[type] = (handlers[type] || []).filter((f) => f !== fn); },
  };
  const win = { Garden: {
    ui: { el: () => mask },
    icons: { html: () => '' },
    ctxmenu: { isOpen: () => false },
  } };
  load('web/js/components/ctxmenu-dialog.js', win, doc);
  const fire = () => (handlers.keydown || []).slice().forEach((fn) => fn({
    key: 'Enter', preventDefault() {}, stopPropagation() {},
  }));
  return { G: win.Garden, fire, doc, parts, mask };
}
{
  const { G, fire, doc, parts } = dialogSetup();
  let oks = 0;
  const dlg = G.ctxmenuDialog.open({ title: 't', enterOk: true, onOk: () => { oks += 1; } });
  fire();
  ok('Enter：第一次提交', oks === 1, 'oks=' + oks);
  fire();
  ok('Enter：第二段确认也能提交', oks === 2, 'oks=' + oks);
  doc.activeElement = parts['[data-ok]'];
  fire();
  ok('Enter：按钮聚焦时不重复提交', oks === 2, 'oks=' + oks);
  doc.activeElement = parts['.ctxdlg-body'];
  dlg.close();
  fire();
  ok('Enter：关闭后监听已摘掉', oks === 2 && !G.ctxmenuDialog.isOpen(), 'oks=' + oks);

  const b = dialogSetup();
  let count = 0;
  b.G.ctxmenuDialog.open({ title: 't', onOk: () => { count += 1; } });
  b.fire();
  ok('Enter：没开 enterOk 的弹层不受影响', count === 0, 'count=' + count);

  const c = dialogSetup();
  let ta = 0;
  c.G.ctxmenuDialog.open({ title: 't', enterOk: true, onOk: () => { ta += 1; } });
  c.doc.activeElement = { tagName: 'TEXTAREA', __mask: true };
  c.fire();
  ok('Enter：textarea 里不抢换行', ta === 0, 'ta=' + ta);
}

console.log(failed ? `\n${failed} 条未通过` : '\n全部断言通过');
process.exit(failed ? 1 : 0);
