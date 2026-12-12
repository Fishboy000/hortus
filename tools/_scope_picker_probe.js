// 范围选择器交互探针：不启浏览器、不启后端，用最小 DOM stub 真跑一遍
// ctxmenu-move.js 的 openScopePicker / openTarget 与 gardener-scope.js 的接线。
// 覆盖：搜索过滤、点一行加一个、连续点、单个移除、清空、确定/取消、单选未回归。
// 用法：node tools/_scope_picker_probe.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');

const WEB = path.join(__dirname, '..', 'web');
const NODES = [];
let pass = 0;
let fail = 0;
function ok(cond, name, extra) {
  if (cond) { pass += 1; return; }
  fail += 1;
  console.log('  FAIL ' + name + (extra ? '  << ' + extra : ''));
}
function eq(a, b, name) {
  const same = JSON.stringify(a) === JSON.stringify(b);
  ok(same, name, same ? '' : `got=${JSON.stringify(a)} want=${JSON.stringify(b)}`);
}

/* ---------------- 最小 DOM ---------------- */
function el(tag, cls, text) {
  const handlers = {};
  const classes = new Set(String(cls || '').split(/\s+/).filter(Boolean));
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    _children: [], _text: '', _handlers: handlers,
    style: {}, dataset: {}, title: '', value: '', type: '', disabled: false,
    hidden: false, innerHTML: '', placeholder: '',
    classList: {
      add: (...n) => n.forEach((x) => classes.add(x)),
      remove: (...n) => n.forEach((x) => classes.delete(x)),
      contains: (n) => classes.has(n),
      toggle: (n, force) => {
        const on = force === undefined ? !classes.has(n) : !!force;
        if (on) classes.add(n); else classes.delete(n);
        return on;
      },
    },
    get className() { return [...classes].join(' '); },
    set className(v) { classes.clear(); String(v).split(/\s+/).filter(Boolean).forEach((x) => classes.add(x)); },
    get children() { return node._children; },
    get textContent() { return node._text; },
    set textContent(v) { node._text = String(v == null ? '' : v); if (v === '') node._children = []; },
    appendChild(c) { node._children.push(c); return c; },
    append(c) { node._children.push(c); return c; },
    remove() {},
    setAttribute() {}, getAttribute() { return null; },
    focus() {}, click() { if (node.disabled) return; node.fire('click'); },
    addEventListener(t, fn) { (handlers[t] = handlers[t] || []).push(fn); },
    removeEventListener() {},
    fire(t, ev) {
      const e = ev || { target: node, preventDefault() {}, stopPropagation() {} };
      for (const fn of (handlers[t] || []).slice()) fn(e);
    },
    findAll(sel) {
      const want = sel.replace(/^\./, '');
      const out = [];
      const walk = (n) => {
        for (const c of n._children) {
          if (c.classList.contains(want)) out.push(c);
          walk(c);
        }
      };
      walk(node);
      return out;
    },
    querySelector(sel) { return node.findAll(sel)[0] || null; },
    querySelectorAll(sel) { return node.findAll(sel); },
    contains() { return false; },
  };
  if (text !== undefined) node.textContent = text;
  NODES.push(node);
  return node;
}

/* ---------------- fixture 树 ---------------- */
const TREE = [
  { id: 1, name: '日记', type: 'folder', children: [
    { id: 2, name: '2026-06', type: 'folder', children: [
      { id: 3, name: '海边', type: 'note', children: [] },
    ] },
    { id: 4, name: '读书笔记', type: 'note', children: [] },
  ] },
  { id: 5, name: '项目', type: 'folder', children: [
    { id: 6, name: '数字花园', type: 'folder', children: [] },
  ] },
  { id: 7, name: '灵感', type: 'folder', children: [] },
  { id: 8, name: '收集箱', type: 'folder', children: [] },
];
const INDEX = new Map();
const PARENT = new Map();
(function walk(list, pid) {
  for (const n of list) { INDEX.set(n.id, n); PARENT.set(n.id, pid); walk(n.children || [], n.id); }
})(TREE, null);

const store = {
  get: () => ({ tree: TREE, currentId: 1, stats: { nodes: 6 }, parentOf: PARENT }),
  nodeOf: (id) => INDEX.get(id) || null,
  childrenOf: (id) => { const n = INDEX.get(id); return n && n.children ? n.children : []; },
  pathNames: (id) => {
    const names = [];
    let cur = id;
    while (cur !== null && cur !== undefined && INDEX.has(cur)) {
      names.unshift(INDEX.get(cur).name); cur = PARENT.get(cur);
    }
    return names;
  },
  subscribe() {},
};

/* ---------------- G 全局 ---------------- */
const toasts = [];
const dialog = { last: null, closed: 0 };
const G = {
  store,
  icons: { html: () => '', fill() {} },
  api: { call: async () => ({}), api: {} },
  ui: { el, esc: (s) => String(s == null ? '' : s), toast: (s) => toasts.push(s), clear: (n) => { n.textContent = ''; } },
  ctxmenuDialog: {
    isOpen: () => false,
    open(conf) {
      const ui = { body: el('div', 'ctxdlg-body'), okBtn: el('button'), hintEl: el('span') };
      ui.okBtn.disabled = !!conf.okDisabled;
      const close = () => { dialog.closed += 1; };
      ui.okBtn.addEventListener('click', () => conf.onOk && conf.onOk(close));
      dialog.last = { conf, ui, close };
      return ui;
    },
  },
};
G.window = G;
G.Garden = G;                 // 模块第一行 window.Garden = window.Garden || {} 拿到的必须是同一个 G

const dom = {
  scopePop: el('div', 'gd-scope-pop'),
  scopeLabel: el('span'),
  scopeCurrentDesc: el('span'),
  scopeAllDesc: el('span'),
  customDesc: el('span'),
  capPop: el('div'),
  status: el('div'),
  deepBtn: el('button'),
  drawer: el('aside'),
};
const opt = (mode) => {
  const row = el('div', 'gd-scope-opt');
  row.dataset.scope = mode;
  row.appendChild(el('span', 'mark', '○'));
  return row;
};
dom.scopePop.appendChild(opt('current'));
dom.scopePop.appendChild(opt('all'));
dom.scopePop.appendChild(opt('custom'));

const st = { scope: 'current', prevScope: 'current', custom: [], dom, open: true };
const K = {
  st, $,
  agents: {
    activeMeta: () => ({ name: '园丁', can_write: true }),
    state: () => ({ status: null }),
    opList: () => [], syncCatalog() {},
  },
  nodeName: (id) => (INDEX.get(id) || {}).name || '（已不存在）',
  trail: (id) => store.pathNames(id).join(' / ') || '根目录',
  currentNode: () => 1,
  CAP_ICON: {},
  chat: { renderHistory() {} },
};
function $(id) { return dom[id] || null; }
G.gardenerKit = K;

function load(rel) {
  const code = fs.readFileSync(path.join(WEB, rel), 'utf8');
  new Function('window', 'document', 'console', code)(G, { body: el('body'), addEventListener() {} }, console);
}
load('js/components/scope-picker.js');   // 与 index.html 顺序一致：范围规则先于渲染管线
load('js/components/ctxmenu-move.js');
load('js/components/gardener-scope.js');

/* ---------------- 小工具 ---------------- */
function rows(ui) { return ui.body.children[1].children.filter((n) => n.classList.contains('pick')); }
function named(ui, name) {
  return rows(ui).find((r) => r.children.some((c) => c.classList.contains('pn') && c.textContent === name));
}
function bar(ui) { return ui.body.children[0]; }
function scopeBox(ui) { return bar(ui).children[1]; }        // .pick-scope
function scopeList(ui) { return scopeBox(ui).children[2]; }  // head / warn / chips
function warn(ui) { return scopeBox(ui).children[1]; }
function count(ui) { return scopeBox(ui).children[0].children[0].textContent; }
function chips(ui) { return scopeList(ui).children.filter((n) => n.classList.contains('pick-chip')); }
function chipNames(ui) { return chips(ui).map((c) => c.children[0].textContent); }
function pm(ui, name) {
  return named(ui, name).children.find((c) => c.classList.contains('pm')).textContent;
}
function lastToast() { return toasts[toasts.length - 1] || ''; }
function search(ui, q) { const input = bar(ui).children[0]; input.value = q; input.fire('input'); }

/* ---------------- 1. 单选 openTarget 未回归 ---------------- */
let single = 'NOT_CALLED';
G.ctxmenuMove.openTarget({
  title: '移动 海边', banned: new Set(), current: undefined, allowRoot: true,
  onPick: (id, close) => { single = id; close(); },
});
const ui1 = dialog.last.ui;
eq(ui1.okBtn.disabled, true, '单选：初始确定按钮禁用');
eq(rows(ui1).length, 5, '单选：默认只铺第一层 + 根目录行（4 个顶层）');
named(ui1, '日记').click();
eq(ui1.okBtn.disabled, false, '单选：点行后确定可用');
ui1.okBtn.click();
eq(single, 1, '单选：确定回调拿到单个 id');

/* ---------------- 2. 打开自定义范围选择器 ---------------- */
st.custom = [3, 5];
st.scope = 'custom';
K.scope.openPicker();
const ui = dialog.last.ui;
eq(dialog.last.conf.okText, '应用范围', '范围选择器：确定按钮文案');
eq(ui1 === ui, false, '范围选择器：新开了一个弹层');
eq(bar(ui).children.length, 2, '范围选择器：吸顶区含搜索框 + 范围管理器');
eq(chips(ui).length, 2, '范围管理器：带出已选的 2 个节点');
eq(count(ui), '已选范围 · 2 / 200', '范围管理器：计数带上 200 上限');
ok(!!named(ui, '海边'), '已选的深层节点：祖先链自动展开，打开就看得见');
eq(K.scope.scopePayload(), { mode: 'custom', ids: [3, 5] }, '接线：初始 payload 未被打开动作改动');

/* ---------------- 3. 搜索 + 连续点选 + 父子覆盖 ---------------- */
search(ui, '数字');
const hitNames = rows(ui).map((r) => r.children.find((c) => c.classList.contains('pn')).textContent);
eq(hitNames, ['项目', '数字花园'], '搜索：只留命中项与祖先链');
eq(chips(ui).length, 2, '搜索：已选范围不因过滤而丢失');
named(ui, '数字花园').click();                  // 父「项目」已经在范围里
eq(chips(ui).length, 2, '父子同选：子节点被上层范围包含时不加入');
ok(named(ui, '数字花园').classList.contains('covered'), '被覆盖的行标 covered');
eq(pm(ui, '数字花园'), '已包含', '被覆盖的行尾显示「已包含」');
ok(lastToast().includes('已在「项目」范围内'), '被覆盖时给出文字提醒');
search(ui, '');
ok(!!named(ui, '灵感'), '清空搜索：树恢复第一层');
named(ui, '读书笔记').click();
eq(chips(ui).length, 3, '点一行：纳入 1 个范围，管理器即时多一条');
ok(named(ui, '读书笔记').classList.contains('on'), '点一行：该行标记为已加入');
eq(pm(ui, '读书笔记'), '已加入', '点一行：行尾显示「已加入」');
named(ui, '读书笔记').click();
eq(chips(ui).length, 3, '重复点同一行：不重复加入');
named(ui, '灵感').click();
eq(chips(ui).length, 4, '可连续点多次：一次一个，累计 4 个');
eq(chipNames(ui), ['海边', '项目', '读书笔记', '灵感'], '管理器按加入顺序列出');

/* ---------------- 4. 管理器：单个移除 / 清空 ---------------- */
const before = chips(ui).length;
chips(ui)[0].children[1].click();                       // × 移出范围
eq(chips(ui).length, before - 1, '范围管理器：单个移除生效');
eq(count(ui), `已选范围 · ${before - 1} / 200`, '范围管理器：计数同步');
scopeBox(ui).children[0].children[1].click();           // 清空
eq(chips(ui).length, 0, '范围管理器：清空后无 chip');
eq(scopeBox(ui).children[0].children[1].disabled, true, '范围管理器：清空按钮置灰');
eq(scopeList(ui).children[0].textContent,
  '点下面的节点加入范围，可连续选多个', '范围管理器：空态提示');
eq(warn(ui).hidden, true, '未达上限：常驻提醒隐藏');

/* ---------------- 5. 确定（清空）→ 回退档位 ---------------- */
const closesBefore = dialog.closed;
ui.okBtn.click();
eq(st.custom, [], '确定：清空后 st.custom 为空');
eq(st.scope, 'current', '确定：清空自定义范围回退上一档');
eq(K.scope.scopePayload(), { mode: 'current', ids: [1] }, '确定：payload 跟着回退');
ok(dialog.closed > closesBefore, '确定：弹层关闭');

/* ---------------- 6. 确定（有选中）→ custom payload ---------------- */
K.scope.openPicker();
const ui2 = dialog.last.ui;
named(ui2, '日记').click();
named(ui2, '项目').click();
ui2.okBtn.click();
eq(st.scope, 'custom', '确定：切到自定义档');
eq(st.custom, [1, 5], '确定：写入选中的两个节点');
eq(K.scope.scopePayload(), { mode: 'custom', ids: [1, 5] }, '确定：后端参数格式不变');
eq(dom.customDesc.textContent, '已选 2 个节点（各含子树）· 点此管理', '下拉档位：显示已选数量摘要');

/* ---------------- 7. 取消不改状态 / 状态刷新不覆盖 custom ---------------- */
K.scope.openPicker();
const ui3 = dialog.last.ui;
named(ui3, '灵感').click();
eq(chips(ui3).length, 3, '取消前：草稿里确实多了一个');
dialog.last.close();                                     // 等价于 × / Esc / 取消
eq(st.custom, [1, 5], '取消：草稿里的新增不落库');
eq(st.scope, 'custom', '取消：档位不变');
K.scope.applyStatus({ agent: { scope_default: 'all' } });
eq(st.scope, 'custom', '状态刷新：不把用户确认的自定义范围打回默认档');

/* ---------------- 8. 历史冗余根：打开即收敛 ---------------- */
st.custom = [3, 2, 1, 5];       // 海边 ⊂ 2026-06 ⊂ 日记，项目独立
K.scope.openPicker();
const ui4 = dialog.last.ui;
eq(chipNames(ui4), ['日记', '项目'], '打开时：只留最上层根，冗余的下层根被合并');
ok(lastToast().includes('已把 2 个'), '收敛时提示合并了几个');
eq(count(ui4), '已选范围 · 2 / 200', '收敛后计数按最小根集合');
eq(K.scope.scopePayload(), { mode: 'custom', ids: [3, 2, 1, 5] },
  '仅打开不应用：调用方状态保持原样（取消也不会被改写）');

/* ---------------- 9. 点父节点吸收已选下层根 ---------------- */
let handed = null;
G.ctxmenuMove.openScopePicker({
  title: '范围', selectedIds: [3, 4],
  onPick: (ids, close) => { handed = ids; close(); },
});
const ui5 = dialog.last.ui;
eq(chipNames(ui5), ['海边', '读书笔记'], '点父前：两个下层根都在');
named(ui5, '日记').click();
eq(chipNames(ui5), ['日记'], '点父节点：吸收 2 个下层根，合并为 1 个');
ok(lastToast().includes('已包含 2 个下层范围'), '合并时给出文字提醒');
eq(pm(ui5, '海边'), '已包含', '合并后：子孙行标为已包含');
named(ui5, '海边').click();
eq(chips(ui5).length, 1, '合并后：再点子孙行不会重新加入');
ok(lastToast().includes('已在「日记」范围内'), '合并后：点子孙行给出文字提醒');
ui5.okBtn.click();
eq(handed, [1], '确定：交回的是最小根集合，后端参数格式不变');

/* ---------------- 10. 上限：满额提醒 + 拦截 ---------------- */
let handed2 = null;
G.ctxmenuMove.openScopePicker({
  title: '范围', maxIds: 2, selectedIds: [1, 5],
  onPick: (ids, close) => { handed2 = ids; close(); },
});
const ui6 = dialog.last.ui;
eq(count(ui6), '已选范围 · 2 / 2', '上限：计数显示 N/max');
eq(warn(ui6).hidden, false, '满额：常驻提醒可见');
ok(warn(ui6).textContent.includes('已达上限 2 个'), '满额：提醒文案');
ok(scopeBox(ui6).children[0].children[0].classList.contains('full'), '满额：计数加 full 标记');
named(ui6, '灵感').click();
eq(chips(ui6).length, 2, '满额：再点节点不加入');
ok(lastToast().includes('最多只能选 2 个范围根'), '满额：toast 提醒');
eq(ui6.okBtn.disabled, false, '正好等于上限：仍可应用');
ui6.okBtn.click();
eq(handed2, [1, 5], '等于上限：正常提交');

/* ---------------- 11. 超上限（历史数据带入）：禁用应用，移除后恢复 ---------------- */
let handed3 = null;
G.ctxmenuMove.openScopePicker({
  title: '范围', maxIds: 2, selectedIds: [1, 5, 7, 8],
  onPick: (ids, close) => { handed3 = ids; close(); },
});
const ui7 = dialog.last.ui;
eq(chips(ui7).length, 4, '超限：历史范围原样带出，不擅自删用户的东西');
eq(warn(ui7).hidden, false, '超限：常驻提醒可见');
ok(warn(ui7).textContent.includes('超出上限 2 个'), '超限：提醒写明超出几个');
ok(scopeBox(ui7).children[0].children[0].classList.contains('over'), '超限：计数加 over 标记');
eq(ui7.okBtn.disabled, true, '超限：应用范围按钮禁用');
ok(lastToast().includes('超过 2 个上限'), '打开时：超限 toast 提醒');
ui7.okBtn.click();
eq(handed3, null, '超限：点应用不提交');
chips(ui7)[0].children[1].click();
eq(ui7.okBtn.disabled, true, '移除 1 个后仍超限：继续禁用');
chips(ui7)[0].children[1].click();
eq(ui7.okBtn.disabled, false, '降到上限内：应用恢复');
ok(warn(ui7).textContent.includes('已达上限 2 个'), '降到上限内：提醒改为满额文案');
ui7.okBtn.click();
eq(handed3, [7, 8], '恢复后可正常应用剩下的范围');

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
