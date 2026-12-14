// 回收站面板的「附件」视图：真实执行 trashpanel.js + trashattach.js，断言
// 「只有附件自动落到附件视图、点恢复/删除发的是哪个 key、清空只清当前视图」。
//
// 不用浏览器：最小 DOM stub，跑的是真代码（沿用 _ad_drop.js 的路子）。
// 用法：node tools/_tp_att.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');

const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');

/* ---------------- 最小 DOM stub ---------------- */
function klass() {
  const set = new Set();
  return {
    add: (...n) => n.forEach((x) => set.add(x)),
    remove: (...n) => n.forEach((x) => set.delete(x)),
    contains: (n) => set.has(n),
    toggle: (n, on) => { if (on) set.add(n); else set.delete(n); },
  };
}

function parseSel(sel) {
  const m = String(sel).match(/^([a-zA-Z*]*)(?:\.([\w-]+))?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/);
  if (!m) return null;
  return { tag: m[1], cls: m[2], attr: m[3], val: m[4] };
}

function matches(node, spec) {
  if (!spec) return false;
  if (spec.tag && spec.tag !== '*' && node.tagName !== spec.tag.toUpperCase()) return false;
  if (spec.cls && !(node.className || '').split(/\s+/).includes(spec.cls)) return false;
  if (spec.attr) {
    // data-index → dataset.index：先剥掉 data- 前缀再转驼峰
    const key = spec.attr.replace(/^data-/, '')
      .replace(/-([a-z])/g, (_, c) => c.toUpperCase());
    if (node.dataset[key] === undefined) return false;
    if (spec.val !== undefined && String(node.dataset[key]) !== spec.val) return false;
  }
  return true;
}

function makeEl(tag) {
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    nodeType: 1,
    className: '',
    classList: klass(),
    style: {},
    dataset: {},
    children: [],
    childElementCount: 0,
    hidden: false,
    type: '',
    title: '',
    innerHTML: '',
    _listeners: {},
    _parent: null,
    appendChild(child) {
      child._parent = node;
      node.children.push(child);
      node.childElementCount = node.children.length;
      return child;
    },
    remove() {
      if (!node._parent) return;
      node._parent.children = node._parent.children.filter((x) => x !== node);
      node._parent.childElementCount = node._parent.children.length;
    },
    addEventListener(type, fn) { (node._listeners[type] ||= []).push(fn); },
    dispatch(type, event) { (node._listeners[type] || []).slice().forEach((fn) => fn(event)); },
    closest(sel) {
      const spec = parseSel(sel);
      let cur = node;
      while (cur) {
        if (matches(cur, spec)) return cur;
        cur = cur._parent;
      }
      return null;
    },
    querySelector(sel) {
      const spec = parseSel(sel);
      const walk = (n) => {
        for (const child of n.children) {
          if (matches(child, spec)) return child;
          const hit = walk(child);
          if (hit) return hit;
        }
        return null;
      };
      return walk(node);
    },
    querySelectorAll(sel) {
      const spec = parseSel(sel);
      const out = [];
      const walk = (n) => {
        for (const child of n.children) {
          if (matches(child, spec)) out.push(child);
          walk(child);
        }
      };
      walk(node);
      return out;
    },
  };
  let text = '';
  Object.defineProperty(node, 'textContent', {
    get: () => text,
    set: (v) => {
      text = v === null || v === undefined ? '' : String(v);
      if (!text) { node.children = []; node.childElementCount = 0; }
    },
  });
  return node;
}

/* ---------------- 被测环境 ---------------- */
let listData = null;
const apiCalls = [];
const toasts = [];

const G = {
  ui: {
    el: (tag, cls, text) => {
      const node = makeEl(tag);
      if (cls) node.className = cls;
      if (text !== undefined) node.textContent = text;
      return node;
    },
    toast: (text) => toasts.push(text),
    failCard: () => makeEl('div'),
    busyScope: () => () => {},
  },
  api: {
    api: {
      trashList: async () => listData,
      trashAttachmentRestore: async (key) => {
        apiCalls.push(['restore', key]);
        return { name: key };
      },
      trashAttachmentPurge: async (key) => {
        apiCalls.push(['purge', key]);
        return { name: key };
      },
      trashRestore: async (index) => { apiCalls.push(['node-restore', index]); },
      trashPurge: async (index) => { apiCalls.push(['node-purge', index]); },
      trashEmpty: async () => { apiCalls.push(['empty']); },
      trashAttachmentEmpty: async () => {
        apiCalls.push(['att-empty']);
        return { count: 2, failed: [] };
      },
      trashDetail: async () => null,
    },
  },
  appdata: { refreshAttachmentCounts: () => {} },
  trashskel: {
    schedule: () => {},
    clear: () => {},
    consume: () => false,
    fadeIn: () => {},
  },
  attachview: { reload: () => {} },
  editView: { renderPreview: () => {} },
  // 首屏骨架屏只管观感，不参与这批断言：给它一套什么都不做的桩，
  // 让 reload 走到真实列表逻辑（consume 恒 false = 当成「骨架没上过」）。
  trashskel: { schedule() {}, clear() {}, consume: () => false, fadeIn() {} },
};

const refs = {};
['mask', 'list', 'count', 'close', 'clear', 'foot'].forEach((name) => {
  refs[name] = makeEl('div');
  refs[name].id = 'trash' + name[0].toUpperCase() + name.slice(1);
});
refs.mask.hidden = true;

// 顶部 tab：笔记 / 附件。badge 是 refs 顶层成员，供 init 里的 getElementById 取用。
refs.tabs = makeEl('div');
refs.tabs.id = 'trashTabs';
function makeTab(view) {
  const btn = makeEl('button');
  btn.className = 'trash-tab' + (view === 'nodes' ? ' active' : '');
  btn.dataset.view = view;
  const badge = makeEl('span');
  badge.className = 'trash-tab-badge';
  badge.id = 'trashTab' + (view === 'nodes' ? 'Nodes' : 'Atts');
  btn.appendChild(badge);
  refs[view === 'nodes' ? 'tabNodes' : 'tabAtts'] = badge;
  return btn;
}
const nodeTabBtn = makeTab('nodes');
const attTabBtn = makeTab('attachments');
refs.tabs.appendChild(nodeTabBtn);
refs.tabs.appendChild(attTabBtn);

const doc = {
  getElementById: (id) => Object.values(refs).find((x) => x.id === id) || null,
  addEventListener: () => {},
  createElement: makeEl,
};

function load(src) {
  return new Function('window', 'document', 'setTimeout', 'clearTimeout', src);
}

const win = { Garden: G, setTimeout, clearTimeout };
load(JS('components/trashtabs.js'))(win, doc, setTimeout, clearTimeout);
load(JS('components/trashexpand.js'))(win, doc, setTimeout, clearTimeout);
load(JS('components/trashpanel.js'))(win, doc, setTimeout, clearTimeout);
load(JS('components/trashattach.js'))(win, doc, setTimeout, clearTimeout);

/* ---------------- 断言 ---------------- */
let passed = 0;
let failed = 0;
function eq(got, want, label) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { passed += 1; console.log('  ok   ' + label); }
  else {
    failed += 1;
    console.log(`  FAIL ${label}\n        得到 ${JSON.stringify(got)}\n        期望 ${JSON.stringify(want)}`);
  }
}
function ok(cond, label) { eq(!!cond, true, label); }

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function att(key, name, extra) {
  return Object.assign({
    key, name, path: '草稿箱/' + name, size: 2048,
    deleted_at: '2026-11-03 09:08:31', node_id: 1021,
    node_name: '1111111', restorable: true, reason: '',
  }, extra || {});
}

const nodeRow = (index, name) => ({
  index, name, type: 'note', deleted_at: '2026-11-03 08:00:00',
  snippet: '正文', count: 1, where: '草稿箱',
});

// 模拟点 tab 切换视图：onTabClick 里 reload 是 fire-and-forget，等一个 tick 让它渲染完
async function switchTo(view) {
  const tab = refs.tabs.children.find((c) => c.dataset && c.dataset.view === view);
  refs.tabs.dispatch('click', { target: tab });
  await sleep(10);
}

async function main() {
  G.trashpanel.init({});
  console.log('只有附件：自动落到附件视图，不再显示「回收站是空的」');
  listData = { total: 0, items: [], attachments: { total: 2, items: [att('$IAAA.txt', '密钥.txt'), att('$IBBB.mp4', '钓鱼.mp4', { size: 3478206 })], supported: true } };
  await G.trashpanel.open();
  const empty = refs.list.children.find((x) => (x.className || '').includes('trash-empty'));
  eq(empty, undefined, '不出现空态卡片');
  eq(refs.count.textContent, '2 项', '附件视图计数 = 附件数');
  eq(refs.clear.hidden, false, '附件视图下清空按钮可见');
  const sec = refs.list.children.find((x) => (x.className || '').includes('trash-attsec'));
  ok(sec, '有附件分组');
  const rows = sec.querySelectorAll('.trash-att');
  eq(rows.length, 2, '两条附件行');
  eq(rows[0].querySelector('.trash-name').textContent, '密钥.txt', '第一行名字');
  ok(rows[1].querySelector('.trash-snippet').textContent.includes('3.3 MB'), '大小按 MB 显示');
  ok(rows[1].querySelector('.trash-snippet').textContent.includes('原位置'), '显示原位置');
  eq(sec.querySelector('.trash-atthd').textContent, '附件（2）· 来自系统回收站', '分组标题写明来源');

  console.log('\n节点与附件并存：默认视图是笔记，附件在另一个 tab');
  listData = { total: 1, items: [nodeRow(0, '被删的笔记')], attachments: { total: 1, items: [att('$ICCC.jpg', '照片.jpg')], supported: true } };
  await G.trashpanel.open();
  eq(refs.count.textContent, '1 项', '笔记视图计数只数笔记');
  eq(refs.clear.hidden, false, '笔记视图下有节点时清空按钮可见');
  eq(refs.list.querySelectorAll('.trash-row[data-index]').length, 1, '笔记视图只有节点行');

  console.log('\n都为空：还是那句空态');
  listData = { total: 0, items: [], attachments: { total: 0, items: [], supported: true } };
  await G.trashpanel.open();
  ok(refs.list.children.find((x) => (x.className || '').includes('trash-empty')), '空态卡片出现');
  eq(refs.count.textContent, '', '计数清空');

  console.log('\n非 Windows：不支持就不显示附件 tab，列表里也没有附件分组');
  listData = { total: 0, items: [], attachments: { total: 0, items: [], supported: false } };
  await G.trashpanel.open();
  eq(refs.list.children.filter((x) => (x.className || '').includes('trash-attsec')).length, 0, '没有附件分组');
  ok(attTabBtn.hidden, '附件 tab 隐藏');

  console.log('\n切到附件视图：点「恢复」发的是 key，而且不许冒泡到节点操作');
  listData = { total: 1, items: [nodeRow(0, '笔记')], attachments: { total: 1, items: [att('$IDDD.txt', '密钥.txt')], supported: true } };
  await G.trashpanel.open();
  await switchTo('attachments');
  apiCalls.length = 0;
  const sec2 = refs.list.children.find((x) => (x.className || '').includes('trash-attsec'));
  const row2 = sec2.querySelector('.trash-att');
  const restoreBtn = row2.querySelector('[data-op="restore"]') || row2.children[2].children[0];
  eq(restoreBtn.dataset.op, 'restore', '拿到恢复按钮');
  let stopped = false;
  const evt = {
    target: restoreBtn,
    stopPropagation: () => { stopped = true; },
  };
  // 冒泡是从内层往外：section 的监听器先跑，stopPropagation 才拦得住 #trashList
  sec2.dispatch('click', evt);
  if (!stopped) refs.list.dispatch('click', evt);
  await sleep(10);
  eq(stopped, true, '附件按钮拦住了冒泡');
  eq(apiCalls, [['restore', '$IDDD.txt']], '只发了一次附件恢复，没发节点恢复');

  console.log('\n附件视图下点「删除」：第一次只变红，第二次才真删');
  listData = { total: 0, items: [], attachments: { total: 1, items: [att('$IEEE.txt', '密钥.txt')], supported: true } };
  await G.trashpanel.open();   // 只有附件，自动落到附件视图
  apiCalls.length = 0;
  const sec3 = refs.list.children.find((x) => (x.className || '').includes('trash-attsec'));
  const row3 = sec3.querySelector('.trash-att');
  const purgeBtn = row3.children[2].children[1];
  eq(purgeBtn.dataset.op, 'purge', '拿到删除按钮');
  const stop = () => {};
  sec3.dispatch('click', { target: purgeBtn, stopPropagation: stop });
  await sleep(10);
  eq(apiCalls.length, 0, '第一次点击不删');
  ok(purgeBtn.textContent.includes('确认删除？'), '按钮变成二次确认');
  sec3.dispatch('click', { target: purgeBtn, stopPropagation: stop });
  await sleep(10);
  eq(apiCalls, [['purge', '$IEEE.txt']], '第二次点击才真删');

  console.log('\n附件视图点「清空」：只清附件，二次确认带条数');
  listData = { total: 1, items: [nodeRow(0, '笔记')], attachments: { total: 2, items: [att('$IFFF.txt', '一.txt'), att('$IGGG.txt', '二.txt')], supported: true } };
  await G.trashpanel.open();
  await switchTo('attachments');
  apiCalls.length = 0;
  eq(refs.clear.hidden, false, '附件视图清空可见');
  refs.clear.dispatch('click', { target: refs.clear });
  await sleep(10);
  eq(apiCalls.length, 0, '第一次点击不清');
  ok(refs.clear.textContent.includes('确认清空 2 项'), '确认文案带附件条数');
  refs.clear.dispatch('click', { target: refs.clear });
  await sleep(10);
  eq(apiCalls, [['att-empty']], '第二次点击发附件清空，不碰笔记清空');
  ok(toasts.some((t) => t.includes('已清空附件回收站')), '清空附件的 toast');

  console.log('\n笔记视图点「清空」：还是只清笔记');
  await switchTo('nodes');
  apiCalls.length = 0;
  refs.clear.dispatch('click', { target: refs.clear });
  await sleep(10);
  refs.clear.dispatch('click', { target: refs.clear });
  await sleep(10);
  eq(apiCalls, [['empty']], '笔记视图清空发 trash_empty');

  console.log(`\n${failed ? 'FAILED' : 'OK'}  passed=${passed} failed=${failed}`);
  process.exit(failed ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
