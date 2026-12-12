// 左树「引用」组的一次性 DOM 级回归：真跑 web/js/components/refinline.js。
//
// 盯的是四件容易写错的事：
//   ① 只认 referenced_node_ids（右键「添加到其他列表（引用）」），不碰正文 [[双链]]；
//   ② 按 currentId 取清单、跳过自引用与悬空 id，空的就不画组；
//   ③ 组头折叠 / 5 行预览 / 过滤态全露，三个状态各走各的 sessionStorage 键；
//   ④ 右键移除的方向：ref_remove(source=清单里那一项, target=清单所属节点)，
//      成功后内存与左树同步摘掉，不重拉整棵树。
//
// 用法：node tools/_refinline_dom.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const SRC = path.join(__dirname, '..', 'web', 'js', 'components', 'refinline.js');

/* ---------------- 最小 DOM：够 refinline 的 group / rows / row 三层用 ---------------- */
function matchOne(el, sel) {
  let s = sel;
  const nots = [];
  s = s.replace(/:not\(([^)]+)\)/g, (_, inner) => { nots.push(inner.trim()); return ''; });
  const cls = (s.match(/\.[\w-]+/g) || []).map((x) => x.slice(1));
  const tag = (s.match(/^[a-z]+/i) || [])[0];
  if (tag && el.tag !== tag) return false;
  if (!cls.every((c) => el._classes.has(c))) return false;
  return !nots.some((n) => matchOne(el, n));
}

function matchSel(el, sel) {
  return String(sel).split(',').some((one) => matchOne(el, one.trim()));
}

function walk(root, out) {
  const acc = out || [];
  for (const child of root.children || []) {
    acc.push(child);
    walk(child, acc);
  }
  return acc;
}

function fakeEl(tag, cls, text) {
  const classes = new Set(String(cls || '').split(/\s+/).filter(Boolean));
  const node = {
    tag,
    _classes: classes,
    children: [],
    dataset: {},
    style: {},
    listeners: {},
    parentElement: null,
    hidden: false,
    type: '',
    textContent: text || '',
    classList: {
      add: (...names) => names.forEach((n) => classes.add(n)),
      remove: (...names) => names.forEach((n) => classes.delete(n)),
      contains: (n) => classes.has(n),
      toggle: (n, on) => {
        const want = on === undefined ? !classes.has(n) : on;
        if (want) classes.add(n); else classes.delete(n);
        return want;
      },
    },
    appendChild(child) { node.children.push(child); child.parentElement = node; return child; },
    append(...kids) { kids.forEach((kid) => node.appendChild(kid)); },
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    fire(type, ev) {
      const event = Object.assign({ preventDefault() {}, stopPropagation() {} }, ev || {});
      for (const fn of node.listeners[type] || []) fn(event);
      return event;
    },
    remove() {
      if (!node.parentElement) return;
      node.parentElement.children = node.parentElement.children.filter((c) => c !== node);
      node.parentElement = null;
    },
    querySelector(sel) { return walk(node).find((el) => matchSel(el, sel)) || null; },
    querySelectorAll(sel) { return walk(node).filter((el) => matchSel(el, sel)); },
  };
  return node;
}

/* ---------------- 假 store：节点表 + 引用清单就地维护 ---------------- */
const nodes = new Map([
  [1, { id: 1, name: '工作', type: 'folder', children: [], referenced_node_ids: [2, 3, 99, 1] }],
  [2, { id: 2, name: '周报', type: 'note', children: [] }],
  [3, { id: 3, name: '月报', type: 'note', children: [], is_starred: true }],
]);
const state = { currentId: 1, selectedId: 2, activeTags: [], filterQ: '' };
let notifies = 0;

const subs = new Set();
const store = {
  get: () => state,
  subscribe(fn) { subs.add(fn); return () => subs.delete(fn); },
  setCurrent(id) { state.currentId = id; subs.forEach((fn) => fn()); },
  nodeOf: (id) => nodes.get(id) || null,
  whiteboardOf: () => null,
  attachmentCountOf: () => 0,
  addReferenced(ownerId, refId) {
    const refs = nodes.get(ownerId).referenced_node_ids;
    if (!refs.includes(refId)) refs.push(refId);
    notifies += 1;
  },
  removeReferenced(ownerId, refId) {
    const owner = nodes.get(ownerId);
    owner.referenced_node_ids = owner.referenced_node_ids.filter((id) => id !== refId);
    notifies += 1;
  },
};

/* ---------------- 其它依赖 ---------------- */
const session = new Map();
const calls = { select: [], enter: [], hover: 0, leave: 0, toast: [], outlinks: 0, backlinks: 0, graph: 0 };
let dialog = null;
let nextRow = null;
let removeResult = { changed: true };

const G = {
  store,
  api: { api: { refRemove: async (...args) => { calls.refRemove = args; return removeResult; } } },
  ui: {
    el: fakeEl,
    toast: (msg) => calls.toast.push(msg),
    focusAdjacentRow: () => nextRow,
    ICONS: { folder: '<svg class="folder-icon"></svg>' },
  },
  persist: {
    readSession: (key, fallback) => (session.has(key) ? session.get(key) : fallback),
    writeSession: (key, value) => session.set(key, value),
  },
  ctxmenuDialog: { open: (opts) => { dialog = opts; } },
  shell: { dom: {} },
  editView: { openId: () => 1 },
  rightpanel: {
    renderOutlinks: () => { calls.outlinks += 1; },
    renderBacklinks: () => { calls.backlinks += 1; },
  },
  graphview: { invalidate: () => { calls.graph += 1; } },
};

const win = { Garden: G };
// 引用组的折叠/铺开动画转交给了 inlineanim（共用模块），先把它装上再装 refinline
const ANIM = path.join(__dirname, '..', 'web', 'js', 'components', 'inlineanim.js');
new Function('window', fs.readFileSync(ANIM, 'utf8'))(win);
new Function('window', 'JSON', 'String', 'Number', 'Set', fs.readFileSync(SRC, 'utf8'))(
  win, JSON, String, Number, Set);
const refinline = G.refinline;

/* ---------------- 断言器 ---------------- */
let passed = 0;
let failed = 0;
function eq(actual, expected, label) {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a === e) {
    passed += 1;
    console.log(`  ok   ${label}`);
  } else {
    failed += 1;
    console.log(`  FAIL ${label}\n       期望 ${e}\n       实际 ${a}`);
  }
}

function freshTree() {
  const tree = fakeEl('nav');
  G.shell.dom.tree = tree;
  return tree;
}

function opts() {
  return {
    onSelect: (node, event) => calls.select.push([node.id, !!(event && event.ctrlKey)]),
    onEnter: (id) => calls.enter.push(id),
    onHover: () => { calls.hover += 1; },
    onLeave: () => { calls.leave += 1; },
  };
}

(async () => {

/* ---------------- 1. 取清单 ---------------- */
console.log('取清单');
eq(refinline.refsOf(state).map((n) => n.id), [3, 2], '星标优先 + 按名称排，跳过自引用 1 与悬空 99');
nodes.get(1).referenced_node_ids.push(2);
eq(refinline.refsOf(state).map((n) => n.id), [3, 2], '重复引用只画一行');
nodes.get(1).referenced_node_ids.pop();
state.currentId = null;
eq(refinline.refsOf(state), [], '根层没有归属节点 → 空');
state.currentId = 1;

/* ---------------- 2. 画组 ---------------- */
console.log('画组');
let tree = freshTree();
const empty = fakeEl('div', 'list-empty', '（此文件夹为空）');
tree.appendChild(empty);
refinline.render(tree, state, opts());
let groups = tree.querySelectorAll('.ref-group');
eq(groups.length, 1, '当前层有引用 → 画一个 .ref-group');
eq(tree.children.includes(empty), false, '空态卡被摘掉，不再说「此文件夹为空」');
eq(groups[0].children[0].children[1].textContent, '引用', '组头写「引用」，不再带 🔗');
eq(groups[0].children[0].children[2].textContent, '2', '组头计数 = 现有引用数');
let rows = groups[0].children[1];
eq(rows.children.map((r) => r.dataset.id), [3, 2], '行按星标 + 名称排（月报 ★ 在前），data-id 是真节点 id');
eq(rows.children[1].dataset.name, '周报', 'dataset.name 供层级过滤与 ↑↓ 使用');
eq(rows.children[0]._classes.has('ref-inline-row'), true, '行带 ref-inline-row（拖拽判定要排掉）');
eq(rows.children[1]._classes.has('active'), true, '选中项高亮');
eq(rows.children[0].children.map((c) => c.textContent).includes('★'), true, '星标照旧显示');
eq(rows.children[0].children[1].innerHTML.includes('folder-icon'), true,
  '行图标与树行同一个 ICONS.folder，不再用 🔗');
eq(rows.children[0].children[rows.children[0].children.length - 1].textContent, '引用',
  '行尾挂「引用」小签，与同层的文章拉齐观感');

/* ---------------- 3. 5 行预览与折叠 ---------------- */
console.log('预览与折叠');
const showall = groups[0].children[0].children[3];
eq(showall.hidden, true, '2 条 ≤ 5 → 不显示「显示全部」');
eq(rows._classes.has('folded'), true, '默认收起（只露前 5 行由 CSS 负责）');
showall.fire('click');
eq(rows._classes.has('folded'), false, '点「显示全部」→ 铺开');
eq(showall.textContent, '收起', '按钮文案改为「收起」');
eq(session.get('dg-ref-inline-open'), '["1"]', '铺开状态按节点记在 sessionStorage');
showall.fire('click');
eq(rows._classes.has('folded'), true, '再点 → 收回');

const bar = groups[0].children[0];
bar.fire('click');
eq(groups[0]._classes.has('collapsed'), true, '点组头 → 整组收起');
eq(session.get('dg-ref-inline-collapsed'), '1', '组折叠状态走自己的键');
bar.fire('click');
eq(groups[0]._classes.has('collapsed'), false, '再点 → 展开');
eq(session.get('dg-ref-inline-collapsed'), '0', '折叠状态同步');

/* ---------------- 4. 行交互 ---------------- */
console.log('行交互');
rows.children[0].fire('click', { ctrlKey: true });
eq(calls.select, [[3, true]], '单击把节点与事件交给 onSelect（Ctrl 也透传）');
rows.children[0].fire('dblclick');
eq(calls.enter, [3], '双击打开该节点');
eq(refinline.navParentOf(3), 1, '双击进入：引用方 1 成为节点 3 的虚拟父级');
eq(refinline.navParentOf(2), undefined, '没进入的引用行没有虚拟父级');
eq(refinline.parentOf(3, new Map([[3, 9]])), 1, '面包屑优先用虚拟父级');
eq(refinline.parentOf(2, new Map([[2, 9]])), 9, '没进入的节点退回真实父级');
store.setCurrent(3);
eq(refinline.navParentOf(3), 1, '当前层仍停在这个引用节点：来源上下文保留');
store.setCurrent(4);
eq(refinline.navParentOf(3), undefined, '当前层换到别处：来源上下文作废');
store.setCurrent(1);
rows.children[0].fire('mouseenter');
rows.children[0].fire('mouseleave');
eq([calls.hover, calls.leave], [1, 1], '悬停卡照常弹出 / 收起');
nextRow = { dataset: { id: '2' } };
rows.children[0].fire('keydown', { key: 'ArrowDown' });
eq(calls.select[calls.select.length - 1], [2, false], '↓ 把选择带到下一行');
rows.children[0].fire('keydown', { key: 'Enter' });
eq(calls.enter, [3, 3], 'Enter 直接打开');

/* ---------------- 5. 右键移除（方向 + 同步） ---------------- */
console.log('右键移除');
rows.children[1].fire('contextmenu');
eq(dialog.title, '移除引用', '右键弹确认层');
eq(dialog.hint.includes('周报') && dialog.hint.includes('工作'), true, '提示写明从哪条清单摘哪一项');
await dialog.onOk(() => {});
eq(calls.refRemove, [2, 1], 'ref_remove(source=周报, target=工作)：方向不能反');
eq(nodes.get(1).referenced_node_ids, [3, 99, 1], '内存里摘掉 2，其余原样');
eq(notifies >= 1, true, 'store 更新后 notify');
eq(calls.toast.length, 1, '成功 toast 一次');
eq(calls.outlinks, 1, '编辑器正显示清单所属节点 → 出链区块重刷');
eq(calls.graph, 1, '引用边变了 → 图谱缓存作废');
groups = tree.querySelectorAll('.ref-group');
eq(groups[0].children[1].children.map((r) => r.dataset.id), [3], '左树组就地重画，只剩月报');

/* 幂等：后端说没变 → 不报成功、不动内存 */
removeResult = { changed: false };
rows = groups[0].children[1];
rows.children[0].fire('contextmenu');
await dialog.onOk(() => {});
eq(nodes.get(1).referenced_node_ids, [3, 99, 1], 'changed=false 时内存不动');
eq(calls.toast[calls.toast.length - 1], '这条引用已经不在了', '并明确告知引用已不在');

/* ---------------- 6. 新增回填 ---------------- */
console.log('新增回填');
refinline.add(1, 2);
eq(nodes.get(1).referenced_node_ids, [3, 99, 1, 2], '新引用追加到清单末尾（与后端 append 一致）');
groups = tree.querySelectorAll('.ref-group');
eq(groups[0].children[1].children.map((r) => r.dataset.id), [3, 2], '组里重新出现周报');

/* ---------------- 7. 过滤态 ---------------- */
console.log('过滤态');
state.filterQ = '周';
tree = freshTree();
refinline.render(tree, state, opts());
rows = tree.querySelectorAll('.ref-group')[0].children[1];
eq(rows._classes.has('has-q'), true, '有过滤词 → 收起也全露，匹配项不会被第 6 行截掉');
eq(rows.children.map((r) => r.style.display), ['none', ''], '只留名字命中的行');
state.filterQ = '';

state.activeTags = ['情绪'];
tree = freshTree();
refinline.render(tree, state, opts());
eq(tree.querySelectorAll('.ref-group').length, 0, '标签筛选态是跨层结果 → 不插组');
state.activeTags = [];

state.currentId = null;
tree = freshTree();
refinline.render(tree, state, opts());
eq(tree.querySelectorAll('.ref-group').length, 0, '根层没有归属节点 → 不插组');

console.log(`\n${failed ? 'FAIL' : 'OK'}  passed=${passed} failed=${failed}`);
process.exit(failed ? 1 : 0);

})();

