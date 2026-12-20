// 附件「原始 / 引用」显示与写操作的一次性回归：真实执行 attachinline / attachview /
// views/attachments / attachmenu / refpicker，断言
// 「引用条目有没有区分标记、移除引用传的 node_id 是不是当前那一层」。
//
// 不用浏览器：最小 DOM stub，跑的是真代码（沿用 _ad_drop.js 的路子）。
// 用法（两步，缺一不可；无参数打印用法退出 2 是提示，不是测试失败）：
//   .venv/Scripts/python.exe tools/_rf_probe.py 292 tools/_rf_fixture.tmp.json
//   node tools/_rf_check.js tools/_rf_fixture.tmp.json
//   fixture 由 _rf_probe.py 只读真库生成：{node, items:[...], owner:{...}}，跑完删掉。
// 退出码 0 = 全过。

'use strict';
const fs = require('fs');
const path = require('path');

const FIXTURE = process.argv[2];
if (!FIXTURE) {
  console.error('用法：node tools/_rf_check.js <fixture.json>');
  process.exit(2);
}
const fx = JSON.parse(fs.readFileSync(FIXTURE, 'utf8'));
const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');

/* ---------------- 最小 DOM stub ---------------- */
function klass(initial) {
  const set = new Set(String(initial || '').split(/\s+/).filter(Boolean));
  return {
    add: (...n) => n.forEach((x) => set.add(x)),
    remove: (...n) => n.forEach((x) => set.delete(x)),
    contains: (n) => set.has(n),
    toggle: (n, on) => { if (on === undefined) { set.has(n) ? set.delete(n) : set.add(n); } else if (on) set.add(n); else set.delete(n); },
    _set: set,
  };
}

function makeEl(tag) {
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    nodeType: 1,
    children: [],
    childElementCount: 0,
    dataset: {},
    style: {},
    parentElement: null,
    isConnected: true,
    hidden: false,
    tabIndex: 0,
    title: '',
    src: '',
    alt: '',
    type: '',
    _text: '',
    _listeners: {},
    classList: klass(''),
    _className: '',
    appendChild(child) {
      child.parentElement = el;
      el.children.push(child);
      el.childElementCount = el.children.length;
      return child;
    },
    removeChild(child) {
      el.children = el.children.filter((c) => c !== child);
      el.childElementCount = el.children.length;
      child.parentElement = null;
      return child;
    },
    remove() {
      if (el.parentElement) el.parentElement.removeChild(el);
      el.isConnected = false;
    },
    setAttribute(k, v) { el[k] = v; },
    getAttribute(k) { return el[k]; },
    addEventListener(type, fn) { (el._listeners[type] = el._listeners[type] || []).push(fn); },
    dispatch(type, event) {
      const fake = Object.assign({ currentTarget: el, target: el, preventDefault() {}, stopPropagation() {} }, event || {});
      for (const fn of el._listeners[type] || []) fn(fake);
    },
    querySelector(sel) { return find(el, sel)[0] || null; },
    querySelectorAll(sel) { return find(el, sel); },
    focus() {}, select() {}, scrollIntoView() {}, contains() { return false; },
  };
  // 真实 DOM 里 className 与 classList 是同一份数据，stub 也要同步，否则 contains 永远 false
  Object.defineProperty(el, 'className', {
    get() { return [...el.classList._set].join(' '); },
    set(v) {
      el.classList._set.clear();
      String(v || '').split(/\s+/).filter(Boolean).forEach((c) => el.classList._set.add(c));
    },
  });
  Object.defineProperty(el, 'textContent', {
    get() { return el._text + el.children.map((c) => c.textContent).join(''); },
    set(v) { el._text = String(v === undefined || v === null ? '' : v); el.children = []; el.childElementCount = 0; },
  });
  Object.defineProperty(el, 'firstChild', { get() { return el.children[0] || null; } });
  return el;
}

/* 选择器只支持本项目用到的形状：'.a'、'.a .b'、'.a:not(.b)' */
function selectors(sel) {
  return String(sel).trim().split(/\s+/).map((part) => {
    const not = [];
    const core = part.replace(/:not\(([^)]+)\)/g, (_, n) => { not.push(n.replace(/^\./, '')); return ''; });
    return { cls: core.replace(/^\./, ''), not };
  });
}

function matchOne(node, spec) {
  if (node.nodeType !== 1) return false;
  const has = (c) => c === '' || String(node.className || '').split(/\s+/).includes(c);
  return has(spec.cls) && spec.not.every((c) => !has(c));
}

function find(root, sel) {
  const parts = selectors(sel);
  let pool = [root];
  for (const part of parts) {
    const next = [];
    for (const node of pool) walkFind(node, part, next);
    pool = next;
  }
  return pool;
}

function walkFind(node, spec, out) {
  for (const child of node.children || []) {
    if (matchOne(child, spec)) out.push(child);
    walkFind(child, spec, out);
  }
}

const doc = makeEl('body');
const byId = {};
doc.getElementById = (id) => byId[id] || null;
doc.createElement = (tag) => makeEl(tag);
doc.body = doc;
doc.addEventListener = () => {};

const window = { Garden: {} };
const G = window.Garden;
global.window = window;
global.document = doc;
global.requestAnimationFrame = (fn) => fn();
global.setTimeout = setTimeout;
global.clearTimeout = clearTimeout;

/* 左侧工具栏需要的容器：存在即可，init 才不早退 */
for (const id of ['attachList', 'attachCount', 'attachFilter', 'attachRecursive',
  'attachModeBtn', 'attachImportBtn', 'attachAuditBtn', 'toast']) {
  byId[id] = makeEl('div');
}
byId.attachRecursive.checked = false;

/* ---------------- 前置：桩掉协作方，只留被测代码 ---------------- */
const calls = [];
const toasts = [];
let capturedMenu = null;
let lastDialog = null;
let lastDialogBody = null;         // ctxmenuDialog.open 返回的 body（验证确认页里列出的引用清单）
let capturedTarget = null;         // ctxmenuMove.openTarget 收到的配置（改挂 / 移动共用）
let capturedMove = null;           // ctxmenuMove.openAttachment 收到的 (item, from)
let dragMounts = [];

G.persist = { readSession: (k, d) => d, writeSession: () => {} };
G.ui = null;                       // 由真实 ui.js 填
G.icons = { html: () => '', fill: () => {} };
G.ctxmenu = { open(list) { capturedMenu = list; } };
G.ctxmenuDialog = { open(opts) {
  lastDialog = opts;
  lastDialogBody = makeEl('div');
  return { body: lastDialogBody };
} };
G.lightbox = { open() { calls.push(['lightbox']); } };
G.attachdrag = { attach(node, item, owner) { node.__drag = item; dragMounts.push([item.id, owner]); } };
G.ctxmenuMove = {
  openTarget(conf) { capturedTarget = conf; },
  openAttachment(item, from) { capturedMove = { item, from }; },
  nameOf: () => '目标节点',
};
G.markdownMedia = { isImage: (s) => ['jpg', 'jpeg', 'png', 'gif', 'webp'].includes(s), isVideo: (s) => ['mp4', 'mov'].includes(s) };
G.app = { openAttachments() {} };

/* api 桩：只记录，不真发请求；返回形状与后端一致。
   api.js 的导出是 { api, call, callQuiet }，各模块按 `const { api } = G.api` 取它。 */
G.api = { api: {
  attachmentsList: async (id) => { calls.push(['attachmentsList', id]); return { items: fx.items }; },
  attachmentsOf: async (id) => { calls.push(['attachmentsOf', id]); return { items: fx.owner.items }; },
  attachmentsOpen: async (id) => { calls.push(['attachmentsOpen', id]); return null; },
  attachmentsReveal: async (id) => { calls.push(['attachmentsReveal', id]); return null; },
  attachmentsRemoveRef: async (id, nodeId) => { calls.push(['attachmentsRemoveRef', id, nodeId]); return { changed: true }; },
  attachmentsAddRef: async (id, nodeId) => { calls.push(['attachmentsAddRef', id, nodeId]); return { changed: true, target_name: 'x' }; },
  attachmentsMove: async (id, nodeId, mode, from) => { calls.push(['attachmentsMove', id, nodeId, mode, from]); return { changed: true }; },
  attachmentsReferences: async (id) => { calls.push(['attachmentsReferences', id]); return { items: [{ node_id: 999, node_name: '参考节点', count: 1 }] }; },
  attachmentsDelete: async (id) => { calls.push(['attachmentsDelete', id]); return { removed: [] }; },
  attachmentsRename: async (id, name) => { calls.push(['attachmentsRename', id, name]); return { ok: true }; },
} };

/* ---------------- 载入真实模块 ---------------- */
// ui.js 先单独载入并立刻包一层 toast：各模块在 IIFE 里 `const { toast } = G.ui`
// 就把函数引用固定下来了，晚一步再包，后面所有 toast 断言都会静默失效。
// eslint-disable-next-line no-eval
eval(`${JS('ui.js')}\n//# sourceURL=ui.js`);
const rawToast = G.ui.toast;
G.ui.toast = (msg, ms) => { toasts.push(msg); return rawToast(msg, ms); };

// inlineanim 排在 attachinline / refinline 之前：本轮折叠动画抽成共用层后，
// paintRows 会调 G.inlineanim.cancel/fold，缺了会在贴行时直接崩。
// 按 _refinline_dom.js 的口径真载入模块源码，不造假 stub。
for (const file of ['store.js',
  'components/inlineanim.js', 'components/attmulti.js',
  'components/attachscope.js', 'components/attachlist.js',
  'components/attachinline.js', 'components/attfilter.js', 'views/attachments.js',
  'components/attachments-refs.js',
  'components/attachmenu.js', 'components/refpicker.js', 'views/attachview.js']) {
  // eslint-disable-next-line no-eval
  eval(`${JS(file)}\n//# sourceURL=${file}`);
}

/* ---------------- 断言工具 ---------------- */
let passed = 0;
let failed = 0;
function eq(actual, expected, label) {
  const ok = JSON.stringify(actual) === JSON.stringify(expected);
  if (ok) { passed += 1; console.log(`  ok   ${label}`); }
  else { failed += 1; console.log(`  FAIL ${label}\n        期望 ${JSON.stringify(expected)}｜实得 ${JSON.stringify(actual)}`); }
}
function contain(text, needle, label) {
  const ok = String(text).includes(needle);
  if (ok) { passed += 1; console.log(`  ok   ${label}`); }
  else { failed += 1; console.log(`  FAIL ${label}\n        期望包含「${needle}」｜实得「${text}」`); }
}
function lastCall(name) {
  for (let i = calls.length - 1; i >= 0; i -= 1) if (calls[i][0] === name) return calls[i];
  return null;
}

const refs = fx.items.filter((it) => it.is_ref);
const owns = fx.items.filter((it) => !it.is_ref);

/* 异步贴行要等两拍：api 的 Promise 链 + requestAnimationFrame 里的缩略图 */
function settle() {
  return new Promise((r) => setTimeout(r, 0)).then(() => new Promise((r) => setTimeout(r, 0)));
}

(async function run() {
  console.log(`夹具：节点 ${fx.node}，附件 ${fx.items.length} 个（主归属 ${owns.length} / 引用 ${refs.length}）`);
  // 树徽标：att-inline 只在计数非 0 时才插附件组（与真实装配一致）
  G.store.setAttachmentCounts({ [String(fx.node)]: fx.items.length });

  /* ---- 1. 左侧树末尾的「当前层附件组」 ---- */
  console.log('\n[1] 树内附件组：引用条目能不能看出来');
  const treeEl = makeEl('div');
  G.attachinline.render(treeEl, { currentId: fx.node, activeTags: [] });
  await settle();
  const rows = treeEl.querySelectorAll('.att-inline-row');
  eq(rows.length, Math.min(fx.items.length, 60), '行数与后端返回一致');
  const refRow = refs.length ? rows.find((row) => row.textContent.includes(refs[0].name)) : null;
  const ownRow = owns.length ? rows.find((row) => row.textContent.includes(owns[0].name)) : null;
  eq(rows.filter((row) => row.textContent.includes('引用')).length, refs.length,
    `引用行带「引用」标记（应 ${refs.length} 行）`);
  if (ownRow) {
    contain(ownRow.textContent, owns[0].name, '主归属行仍然显示文件名');
    eq(ownRow.textContent.includes('引用'), false, '主归属行不会被误标成引用');
    eq(ownRow.classList.contains('is-ref'), false, '主归属行不带 is-ref');
  }
  if (refRow) {
    contain(refRow.title, refs[0].node_name, '引用行悬停标出「引用自哪个节点」');
    eq(refRow.classList.contains('is-ref'), true, '引用行带 is-ref（样式挂钩）');
  }

  /* ---- 2. 树内引用行的右键写操作 ---- */
  console.log('\n[2] 树内引用行：右键「仅移除引用」');
  if (!refRow) {
    eq(refs.length, 0, '这个节点本来就没有引用条目，跳过写操作');
  } else {
    calls.length = 0;
    toasts.length = 0;
    capturedMenu = null;
    refRow.dispatch('contextmenu', { clientX: 10, clientY: 20 });
    eq(!!capturedMenu, true, '右键能弹出菜单');
    const removeItem = (capturedMenu || []).find((it) => it.label === '仅移除引用');
    eq(!!removeItem, true, '引用条目有「仅移除引用」入口');
    if (removeItem) {
      removeItem.run();
      await new Promise((r) => setTimeout(r, 0));
      contain(lastDialog ? lastDialog.hint : '', refs[0].name, '移除确认写明附件名');
      contain(lastDialog ? lastDialog.hint : '', '原件与其它引用不受影响', '移除确认说明只摘这一层');
      if (lastDialog && lastDialog.onOk) await lastDialog.onOk(() => {});
      await new Promise((r) => setTimeout(r, 0));
      const call = lastCall('attachmentsRemoveRef');
      eq(call ? call[2] : null, fx.node, 'node_id 传的是这一层的节点（不是 undefined / 别的层）');
    }
    eq(toasts.filter((m) => m.includes('先在树里选中')).length, 0, '不该提示「先在树里选中节点」');
  }

  /* ---- 3. 正文附件区 ---- */
  console.log('\n[3] 正文附件区：引用卡片能不能看出来 / 能不能操作');
  const bodyHost = makeEl('div');
  G.attachview.bind(bodyHost);
  await G.attachview.load({ id: fx.node });
  const cards = bodyHost.querySelectorAll('.att-item');
  if (fx.owner.items.length === 0) {
    eq(cards.length, 0, '空节点：正文不渲染附件区（本来就没有，不该画空卡片）');
  } else {
    eq(cards.length > 0, true, '正文卡片渲染出来了');
  }
  const firstRef = fx.owner.items.filter((it) => it.is_ref)[0];
  const refCard = firstRef ? cards.find((c) => c.textContent.includes(firstRef.name)) : null;
  // 正文默认只露前 6 张：期望值按「前 6 条里有几条引用」算，别按总引用数算
  const refCountInBody = fx.owner.items.slice(0, 6).filter((it) => it.is_ref).length;
  eq(cards.filter((c) => c.textContent.includes('引用')).length, refCountInBody,
    `正文引用卡片带「引用」标记（可见 ${refCountInBody} 张）`);
  if (refCard) {
    contain(refCard.title, firstRef.node_name, '正文引用卡片悬停标出「引用自哪个节点」');
    calls.length = 0;
    capturedMenu = null;
    refCard.dispatch('contextmenu', { clientX: 5, clientY: 5 });
    eq(!!capturedMenu, true, '正文引用卡片能右键操作');
  }

  /* ---- 4. 对照：左侧附件总览（这一路本来就对） ---- */
  console.log('\n[4] 对照：左侧附件总览');
  G.attachpanel.init();
  calls.length = 0;
  G.attachpanel.setScope(fx.node);          // 范围现在走 setScope（render 不再收参数）
  await G.attachpanel.render();
  const listRows = byId.attachList.querySelectorAll('.att-row');
  eq(listRows.filter((r) => r.textContent.includes('引用')).length, refs.length, '总览里的引用行有标记');
  calls.length = 0;
  toasts.length = 0;
  capturedMenu = null;
  lastDialog = null;
  const overviewRef = refs.length ? listRows.find((r) => r.textContent.includes(refs[0].name)) : null;
  if (!overviewRef) {
    eq(refs.length, 0, '这个节点没有引用条目，总览无事可做');
  } else {
    overviewRef.dispatch('contextmenu', { clientX: 1, clientY: 1 });
    const ovRemove = (capturedMenu || []).find((it) => it.label === '仅移除引用');
    if (ovRemove) {
      ovRemove.run();
      await new Promise((r) => setTimeout(r, 0));
      if (lastDialog && lastDialog.onOk) await lastDialog.onOk(() => {});
      await new Promise((r) => setTimeout(r, 0));
      const call = lastCall('attachmentsRemoveRef');
      eq(call ? call[2] : null, fx.node, '总览移除引用传的是当前查看节点');
    } else {
      eq(false, true, '总览里的引用行也有「仅移除引用」');
    }
  }

  /* ---- 5. 菜单形态：引用与原件是两套入口 ---- */
  console.log('\n[5] 菜单形态：引用条目不该出现「移动到…」（那会搬走别人的原件）');
  if (!refRow) {
    eq(refs.length, 0, '没有引用条目，跳过');
  } else {
    capturedMenu = null;
    refRow.dispatch('contextmenu', { clientX: 3, clientY: 4 });
    const labels = (capturedMenu || []).map((it) => it.label);
    eq(labels.includes('把这条引用改挂到…'), true, '引用条目有「改挂到…」');
    eq(labels.includes('仅移除引用'), true, '引用条目有「仅移除引用」');
    eq(labels.includes('移动到…'), false, '引用条目没有「移动到…」');
    eq(labels.includes('删除（进回收站）'), false, '引用条目没有原件那套「删除（进回收站）」');
    /* 2026-11-08 拍板 B（功能回归）：已在 web/js/views/attachments.js::menu 的 referenced
       分支补回「重命名原件… / 删除原件…」。取证：web/js/components/attachmenu.js::rename
       与 remove 都保留 is_ref 分支（标题「重命名原件」/「删除原件」、提示明说会波及其它
       引用方），批量菜单也能删引用行——下游实现完整，只是菜单组装漏了入口。
       11-03 的四项菜单口径见 docs/05-施工日志/2026-11-03-引用边界测试.md。 */
    eq(labels.includes('删除原件…'), true, '引用条目若要删原文件，入口写明「删除原件」');
  }
  if (ownRow) {
    capturedMenu = null;
    ownRow.dispatch('contextmenu', { clientX: 3, clientY: 4 });
    const labels = (capturedMenu || []).map((it) => it.label);
    eq(labels.includes('移动到…'), true, '原件条目有「移动到…」');
    eq(labels.includes('仅移除引用'), false, '原件条目不出现「仅移除引用」');
    eq(labels.includes('删除原件…'), false, '原件条目用「删除（进回收站）」而不是「删除原件」');
  }

  /* ---- 6. 改挂：先加到目标，再从这一层摘掉 ---- */
  console.log('\n[6] 引用条目「改挂到…」：加目标 + 摘本层，两步都要落地');
  if (refRow) {
    calls.length = 0;
    toasts.length = 0;
    capturedMenu = null;
    capturedTarget = null;
    refRow.dispatch('contextmenu', { clientX: 3, clientY: 4 });
    const rehangItem = (capturedMenu || []).find((it) => it.label === '把这条引用改挂到…');
    eq(!!rehangItem, true, '拿得到「改挂到…」入口');
    if (rehangItem) {
      rehangItem.run();
      eq(!!capturedTarget, true, '弹出目标选择器');
      await capturedTarget.onPick(777, () => {});
      await settle();
      const addCall = lastCall('attachmentsAddRef');
      const rmCall = lastCall('attachmentsRemoveRef');
      eq(addCall ? addCall[2] : null, 777, '先挂到目标节点');
      eq(rmCall ? rmCall[2] : null, fx.node, '再从这一层摘掉（node_id = 本层）');
      eq(toasts.some((m) => m.includes('已改挂')), true, '提示「已改挂」');
      eq(calls.filter((c) => c[0] === 'attachmentsMove').length, 0, '改挂不能触发「搬文件」');
    }
  }

  /* ---- 7. 引用条目「删除原件」：删的是文件，不是这条引用 ---- */
  console.log('\n[7] 引用条目「删除原件」：先查引用位置，确认框列清单，落到 attachments_delete');
  if (refRow) {
    calls.length = 0;
    toasts.length = 0;
    lastDialog = null;
    lastDialogBody = null;
    capturedMenu = null;
    refRow.dispatch('contextmenu', { clientX: 3, clientY: 4 });
    const delItem = (capturedMenu || []).find((it) => it.label === '删除原件…');
    if (delItem) {
      delItem.run();
      await settle();           // remove 现在是 async：先查引用位置，再弹确认框
      contain(lastDialog ? lastDialog.title : '', '删除原件', '确认框标题写明「删除原件」');
      contain(lastDialog ? lastDialog.hint : '', '引用了它', '确认框说明「有节点引用了它」');
      const ul = lastDialogBody ? lastDialogBody.querySelector('.ctxdlg-reflist') : null;
      eq(!!ul, true, '确认框列出引用清单');
      eq(ul ? ul.children.length : 0, 1, '清单里有 1 个引用方（桩返回 1 个）');
      if (lastDialog && lastDialog.onOk) await lastDialog.onOk(() => {});
      await settle();
      eq(!!lastCall('attachmentsDelete'), true, '落到 attachments_delete');
      eq(calls.filter((c) => c[0] === 'attachmentsRemoveRef').length, 0, '不会退化成「摘引用」');
    }
  }

  /* ---- 7b. 引用条目「重命名原件」：补回的第二项入口也要走 rename 的 is_ref 分支 ---- */
  console.log('\n[7b] 引用条目「重命名原件」：对话框标题与提示区分原件/附件');
  if (refRow) {
    lastDialog = null;
    lastDialogBody = null;
    capturedMenu = null;
    refRow.dispatch('contextmenu', { clientX: 3, clientY: 4 });
    const renItem = (capturedMenu || []).find((it) => it.label === '重命名原件…');
    eq(!!renItem, true, '引用条目有「重命名原件…」入口');
    if (renItem) {
      renItem.run();
      contain(lastDialog ? lastDialog.title : '', '重命名原件', '确认框标题写明「重命名原件」');
      contain(lastDialog ? lastDialog.hint : '', '改名同步所有引用',
        '提示改名会同步到所有引用方');
      eq(lastDialogBody ? lastDialogBody.children.length : 0, 1, '对话框带一个输入框');
    }
  }

  /* ---- 8. 原件「移动到…」：要把「从哪一层点的」带下去 ---- */
  console.log('\n[8] 原件「移动到…」：from 要带本层节点（后端据此摘引用）');
  if (ownRow) {
    capturedMenu = null;
    capturedMove = null;
    ownRow.dispatch('contextmenu', { clientX: 3, clientY: 4 });
    const moveItem = (capturedMenu || []).find((it) => it.label === '移动到…');
    if (moveItem) {
      moveItem.run();
      eq(capturedMove ? capturedMove.from : null, fx.node, 'openAttachment 收到本层节点');
    }
    eq(dragMounts.some(([, owner]) => owner === fx.node), true, '拖拽挂载也带上了本层节点');
  }

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();
