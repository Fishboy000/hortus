// 回收站面板顶部「笔记 / 附件」tab 本身的行为：真实执行 trashpanel.js，
// 断言「默认视图是笔记、自动修正、空 tab 仍可切换、非 Windows 隐藏附件 tab、
// 清空按钮与脚注随视图切换、open 每次重置回笔记」。
//
// 用法：node tools/_tp_tabs.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');

const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');

/* ---------------- 最小 DOM stub（同 _tp_att.js） ---------------- */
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
    const key = spec.attr.replace(/^data-/, '').replace(/-([a-z])/g, (_, c) => c.toUpperCase());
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

const G = {
  ui: {
    el: (tag, cls, text) => {
      const node = makeEl(tag);
      if (cls) node.className = cls;
      if (text !== undefined) node.textContent = text;
      return node;
    },
    toast: () => {},
    failCard: () => makeEl('div'),
  },
  api: { api: { trashList: async () => listData, trashDetail: async () => null } },
  // 骨架屏只管观感，不参与标签页断言：空桩 + consume 恒 false。
  trashskel: { schedule() {}, clear() {}, consume: () => false, fadeIn() {} },
};

const refs = {};
['mask', 'list', 'count', 'close', 'clear', 'foot'].forEach((name) => {
  refs[name] = makeEl('div');
  refs[name].id = 'trash' + name[0].toUpperCase() + name.slice(1);
});
refs.mask.hidden = true;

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

const win = { Garden: G, setTimeout, clearTimeout };
new Function('window', 'document', 'setTimeout', 'clearTimeout', JS('components/trashtabs.js'))(win, doc, setTimeout, clearTimeout);
new Function('window', 'document', 'setTimeout', 'clearTimeout', JS('components/trashexpand.js'))(win, doc, setTimeout, clearTimeout);
new Function('window', 'document', 'setTimeout', 'clearTimeout', JS('components/trashpanel.js'))(win, doc, setTimeout, clearTimeout);
new Function('window', 'document', 'setTimeout', 'clearTimeout', JS('components/trashattach.js'))(win, doc, setTimeout, clearTimeout);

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

function att(key, name) {
  return { key, name, path: '草稿箱/' + name, size: 2048, deleted_at: '2026-11-03 09:08:31', node_id: 1021, node_name: 'n', restorable: true, reason: '' };
}
const nodeRow = (index, name) => ({ index, name, type: 'note', deleted_at: '2026-11-03 08:00:00', snippet: '正文', count: 1, where: '草稿箱' });

async function open() { await G.trashpanel.open(); }
async function switchTo(view) {
  const tab = refs.tabs.children.find((c) => c.dataset && c.dataset.view === view);
  refs.tabs.dispatch('click', { target: tab });
  await sleep(10);
}
const nodeRows = () => refs.list.querySelectorAll('.trash-row[data-index]').length;
const attSec = () => refs.list.children.find((x) => (x.className || '').includes('trash-attsec'));

async function main() {
  G.trashpanel.init({});

  console.log('默认视图是笔记：有节点也有附件，打开后落在笔记侧');
  listData = { items: [nodeRow(0, '笔记A')], attachments: { total: 2, items: [att('$I1.txt', 'a.txt'), att('$I2.txt', 'b.txt')], supported: true } };
  await open();
  ok(nodeTabBtn.classList.contains('active'), '笔记 tab 高亮');
  ok(!attTabBtn.classList.contains('active'), '附件 tab 不高亮');
  eq(refs.tabNodes.textContent, '1', '笔记徽标 1');
  eq(refs.tabAtts.textContent, '2', '附件徽标 2');
  eq(nodeRows(), 1, '列表只有 1 个节点行');
  eq(attSec(), undefined, '列表没有附件分组（附件在另一个 tab）');
  eq(refs.count.textContent, '1 项', '计数 = 笔记数');

  console.log('\n只有附件：自动落到附件视图');
  listData = { items: [], attachments: { total: 2, items: [att('$I3.txt', 'c.txt'), att('$I4.txt', 'd.txt')], supported: true } };
  await open();
  ok(attTabBtn.classList.contains('active'), '附件 tab 高亮');
  ok(!nodeTabBtn.classList.contains('active'), '笔记 tab 不高亮');
  ok(attSec(), '列表有附件分组');
  eq(nodeRows(), 0, '列表没有节点行');
  eq(refs.clear.hidden, false, '附件视图有附件时清空可见');

  console.log('\n空的一侧 tab 仍可切换：附件为空也能切过去看空态');
  listData = { items: [nodeRow(0, '笔记B'), nodeRow(1, '笔记C')], attachments: { total: 0, items: [], supported: true } };
  await open();
  eq(nodeTabBtn.disabled, false, '有笔记，笔记 tab 可点');
  eq(attTabBtn.disabled, false, '无附件，附件 tab 仍可点');
  // 点空的附件 tab：切到附件视图并给出附件空态
  await switchTo('attachments');
  ok(attTabBtn.classList.contains('active'), '点空 tab 后切到附件视图');
  ok(refs.list.children.find((x) => (x.className || '').includes('trash-empty')), '附件视图显示空态');

  console.log('\n切到附件视图：清空随附件、脚注换成附件说明');
  listData = { items: [nodeRow(0, '笔记D')], attachments: { total: 1, items: [att('$I5.txt', 'e.txt')], supported: true } };
  await open();
  eq(refs.clear.hidden, false, '笔记视图下有节点，清空可见');
  ok(refs.foot.textContent.includes('点一行看全文'), '笔记视图脚注');
  await switchTo('attachments');
  eq(refs.clear.hidden, false, '附件视图有附件时清空可见');
  ok(refs.foot.textContent.includes('附件在系统回收站里'), '附件视图脚注换成附件说明');
  eq(nodeRows(), 0, '附件视图无节点行');
  ok(attSec(), '附件视图有附件分组');

  console.log('\nopen 每次都重置回笔记视图');
  listData = { items: [nodeRow(0, '笔记E')], attachments: { total: 1, items: [att('$I6.txt', 'f.txt')], supported: true } };
  await open();
  await switchTo('attachments');          // 切到附件
  ok(attTabBtn.classList.contains('active'), '已切到附件视图');
  await open();                            // 重新打开
  ok(nodeTabBtn.classList.contains('active'), '重新打开回到笔记视图');

  console.log('\n非 Windows：附件 tab 整块隐藏');
  listData = { items: [nodeRow(0, '笔记F')], attachments: { total: 0, items: [], supported: false } };
  await open();
  ok(attTabBtn.hidden, '附件 tab 隐藏');
  ok(!nodeTabBtn.hidden, '笔记 tab 仍在');

  console.log('\n都为空：两个 tab 都可点，各自显示空态');
  listData = { items: [], attachments: { total: 0, items: [], supported: true } };
  await open();
  eq(nodeTabBtn.disabled, false, '笔记 tab 可点');
  eq(attTabBtn.disabled, false, '附件 tab 可点');
  ok(refs.list.children.find((x) => (x.className || '').includes('trash-empty')), '笔记空态出现');
  await switchTo('attachments');
  ok(attTabBtn.classList.contains('active'), '空库也能切到附件视图');
  ok(refs.list.children.find((x) => (x.className || '').includes('trash-empty')), '附件空态出现');

  console.log(`\n${failed ? 'FAILED' : 'OK'}  passed=${passed} failed=${failed}`);
  process.exit(failed ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
