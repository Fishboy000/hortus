/* 预览态重画的「这篇是哪篇」：node 必须取编辑器载入的那篇，不能取 selectedId。
 *
 * 背景：附件改名同步后要重读正文，而重读时选中项常常已经被清掉（双击进笔记就是
 * 这种：navigate 会 setSelected(null)）。此时拿 selectedId 去查 node 得到 undefined，
 * 于是 attlinks.hydrate 根本不跑——正文里的附件链接停在「还没解析出来」，点一下只
 * 弹「稍后再点」，得重新打开一次笔记才认得。
 *
 * 没有真 DOM：只撑住 edit.js 顶层解构与 renderPreview 用到的那几个成员。
 */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
let failed = 0;

function ok(name, cond, extra) {
  if (cond) console.log('ok   ' + name);
  else { failed += 1; console.log('FAIL ' + name + (extra ? '  → ' + extra : '')); }
}

const NODES = { 5: { id: 5, name: '草稿', children: [] }, 9: { id: 9, name: '另一篇', children: [] } };
const state = { selectedId: null, currentId: null };
const rec = { docview: [], hydrate: [], attachview: [], locked: [] };

function hostEl() {
  return { addEventListener() {}, querySelectorAll() { return []; } };
}

const Garden = {
  api: { api: {} },
  store: {
    get: () => state,
    nodeOf: (id) => NODES[id],
    setCurrent() {}, setSelected() {}, clearContent() {},
  },
  ui: { el: () => hostEl(), clear() {}, ICONS: {}, toast() {} },
  attachview: { bind() {}, load: (n) => rec.attachview.push(n && n.id) },
  attlinks: { bind() {}, hydrate: (el, id) => rec.hydrate.push(id) },
  docview: { render: (el, n) => rec.docview.push(n ? n.id : null) },
  lockedview: { render: (c, n) => rec.locked.push(n && n.id) },
  markdownMedia: {},
  loadfailview: { isActive: () => false },
  // 标题下的实时字数在 components/headcount.js；本探针只看正文画的是哪一篇
  headcount: { create: () => ({ paint() {}, refresh() {}, schedule() {}, bindSelection() {} }) },
  textstat: { count: (t) => ({ blank: !String(t || '').trim(), words: 0, chars: 0, minutes: 0 }) },
};
const sandbox = { window: { Garden }, Garden, console };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web/js/views/edit.js'), 'utf8'),
  sandbox, { filename: 'edit.js' });

const ctxEditor = { nodeId: 5, text: '看图：[华游蛇](华游蛇.jpeg)', locked: false, editing: false };
const view = sandbox.Garden.editView;
view.createView({
  bodyEl: hostEl(), crumbsEl: hostEl(), editor: ctxEditor, onWrite() {},
  titleEl: hostEl(), metaEl: hostEl(), modeToggleEl: { style: {} },
  onRenderTree() {}, onRenderRecent() {},
});

function clear() {
  for (const k of Object.keys(rec)) rec[k].length = 0;
}

// 1. 选中项为空（双击进笔记 / 改名后重读）：仍然认出编辑器这篇
clear();
state.selectedId = null;
view.renderPreview();
ok('选中为空也画编辑器这篇', rec.docview[0] === 5, JSON.stringify(rec.docview));
ok('选中为空也照样解析附件', rec.hydrate[0] === 5, JSON.stringify(rec.hydrate));
ok('末尾附件概览也刷这篇', rec.attachview[0] === 5, JSON.stringify(rec.attachview));

// 2. 选中项指向别处：正文画的还是编辑器这篇，不能跟着选中项跑
clear();
state.selectedId = 9;
view.renderPreview();
ok('选中别处不串味', rec.docview[0] === 5 && rec.hydrate[0] === 5,
  JSON.stringify([rec.docview, rec.hydrate]));

// 3. 编辑器没有节点（欢迎页 / 空壳）：不解析，也不炸
clear();
ctxEditor.nodeId = null;
view.renderPreview();
ok('没有节点就不解析', rec.hydrate.length === 0 && rec.docview[0] === null,
  JSON.stringify([rec.docview, rec.hydrate]));

// 4. 加密笔记：只画锁占位，正文与解析都不碰
clear();
ctxEditor.nodeId = 5;
ctxEditor.locked = true;
view.renderPreview();
ok('加密笔记只画锁占位', rec.locked[0] === 5 && rec.docview.length === 0 && rec.hydrate.length === 0,
  JSON.stringify(rec));

console.log(failed ? `\n${failed} 条失败` : '\n全部断言通过');
process.exit(failed ? 1 : 0);
