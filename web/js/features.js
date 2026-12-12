window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 小功能注册表：左侧轨道的按钮与设置面板「功能区」共用这一张表。
// 新增功能只需在 FEATURES 里加一条（id 唯一），rail 与设置面板自动同步，不用改两处。
// kind 决定点击行为：view 切左栏并常驻高亮，command 执行一次、不抢高亮。
// 顺序与显示由用户在设置 → 功能区里维护，配置持久化在 localStorage。

const KEY = 'dg-rail-features';
// 轨道只放左栏视图与轻量开关：图谱走顶栏 tab，不再占按钮；
// 附件总览 10-30 曾摘掉（就近看够了），11-04 放回——跨节点找文件时「就近」解决不了。
const DEFAULT_IDS = ['tree', 'attachments', 'recent', 'fav', 'ai'];
const TRIM_KEY = 'dg-rail-trim-v1';
const BACK_KEY = 'dg-rail-attach-back-v1';
const RETIRED = ['graph'];

const FEATURES = [
  { id: 'tree', icon: '🌳', label: '导航树', kind: 'view', tip: '左栏：导航树（再点一次回到根目录）' },
  { id: 'attachments', icon: '📎', label: '附件', kind: 'view', tip: '左栏：当前层级的附件（根层 = 全部，子层含子孙）' },
  { id: 'recent', icon: '🕘', label: '历史浏览', kind: 'view', tip: '左栏：最近访问（最多 10 条）' },
  { id: 'fav', icon: '★', label: '收藏', kind: 'view', tip: '左栏：已加星标的节点' },
  { id: 'quicknote', icon: '⚡', label: '快捷记录', kind: 'command', settings: 'quicknote', tip: '快捷记录（Ctrl+Shift+N）' },
  { id: 'wander', icon: '🎲', label: '随机漫游', kind: 'command', settings: 'wander', tip: '随机漫游：跳到一篇有正文的笔记' },
  { id: 'theme', icon: '🌗', label: '界面主题', kind: 'command', tip: '主题管理：明暗与色调' },
  { id: 'ai', icon: '🤖', label: 'AI 助手', kind: 'command', tip: 'AI 助手：检索 / 移动 / 标签，改动先出计划再确认' },
];

const BY_ID = new Map(FEATURES.map((f) => [f.id, f]));
let ids = load();
let activeId = 'tree';
let wired = null;

function load() {
  // persist 层：localStorage 先行（本会话最新），后端 ui_state 兜底（private_mode 重启兜回）
  const raw = G.persist ? G.persist.readJSON(KEY, null) : null;
  if (Array.isArray(raw)) {
    const kept = raw.filter((id) => BY_ID.has(id));
    // 配置整体失效（改名/清空）时回落默认，避免轨道空掉没入口
    if (kept.length) return restoreAttachments(trimRetired(kept));
  }
  return restoreAttachments(DEFAULT_IDS.slice());
}

/* 一次性迁移：老配置里的「知识图谱」按钮删掉（入口已搬到顶栏 tab）。
   后端 ui_state 兜回来的旧配置也会过这一道。 */
function trimRetired(list) {
  if (!G.persist) return list;
  if (G.persist.readStr(TRIM_KEY) === '1') return list;
  const next = list.filter((id) => RETIRED.indexOf(id) < 0);
  const kept = next.length ? next : DEFAULT_IDS.slice();
  G.persist.set(KEY, kept);
  G.persist.set(TRIM_KEY, '1');
  return kept;
}

/* 一次性回迁：附件总览 10-30 被摘掉轨道按钮，老配置里已经没有它，
   光改 FEATURES 加不回来。插在「树」后面——那是它被摘走前的位置。
   标记先落盘再判断，保证只跑一次：之后用户在功能区里去掉，不会再粘回来。 */
function restoreAttachments(list) {
  if (!G.persist) return list;
  const done = G.persist.readStr(BACK_KEY) === '1';
  if (!done) G.persist.set(BACK_KEY, '1');
  if (done || list.indexOf('attachments') >= 0) return list;
  const at = list.indexOf('tree');
  const next = list.slice();
  next.splice(at < 0 ? 0 : at + 1, 0, 'attachments');
  G.persist.set(KEY, next);
  return next;
}

function save() {
  if (G.persist) G.persist.set(KEY, ids.slice());
}

/* persist.load() 完成后由 app.js 调：后端兜底值可能改变轨道组成，重读重渲染 */
function refresh(host) {
  const next = load();
  if (JSON.stringify(next) === JSON.stringify(ids)) return false;
  ids = next;
  render(host);
  return true;
}

function all() {
  return FEATURES.slice();
}

/* 已添加的，按用户排好的顺序 */
function enabled() {
  return ids.slice();
}

function isOn(id) {
  return ids.indexOf(id) >= 0;
}

function get(id) {
  return BY_ID.get(id) || null;
}

function add(id) {
  if (!BY_ID.has(id) || isOn(id)) return false;
  ids.push(id);
  save();
  return true;
}

function remove(id) {
  const i = ids.indexOf(id);
  if (i < 0) return false;
  ids.splice(i, 1);
  save();
  return true;
}

function toggle(id) {
  return isOn(id) ? remove(id) : add(id);
}

/* delta = -1 上移 / 1 下移 */
function move(id, delta) {
  const i = ids.indexOf(id);
  const j = i + delta;
  if (i < 0 || j < 0 || j >= ids.length) return false;
  ids.splice(i, 1);
  ids.splice(j, 0, id);
  save();
  return true;
}

/* 拖拽落位：把 id 移到最终数组下标 toIndex（移除自身后再插入的口径） */
function reorder(id, toIndex) {
  const i = ids.indexOf(id);
  if (i < 0) return false;
  const j = Math.max(0, Math.min(toIndex, ids.length - 1));
  if (i === j) return false;
  ids.splice(i, 1);
  ids.splice(j, 0, id);
  save();
  return true;
}

function reset() {
  ids = DEFAULT_IDS.slice();
  save();
}

/* ---------------- 左侧轨道渲染 ---------------- */
/* 分组线：只在「相邻两条 kind 不同」的位置插一条，不按 kind 强制归并。
   用户在设置 → 功能区里拖过的次序是用户数据，强制把 view 全挪到上面会打乱它；
   而相邻插线既能把「切左栏」和「执行一次」分开，又完全保留原顺序。 */
function railSep() {
  const sep = document.createElement('div');
  sep.className = 'rail-sep';
  sep.setAttribute('aria-hidden', 'true');
  return sep;
}

function render(host) {
  if (!host) return;
  host.textContent = '';
  let prevKind = null;
  for (const id of ids) {
    const f = BY_ID.get(id);
    if (!f) continue;
    if (prevKind && prevKind !== f.kind) host.appendChild(railSep());
    const btn = document.createElement('button');
    btn.className = `rbtn${f.kind === 'view' && f.id === activeId ? ' active' : ''}`;
    btn.dataset.feature = f.id;
    /* kind 落成属性，明度与左侧指示条由 css/sidebar.css 按它分档 */
    btn.dataset.kind = f.kind;
    btn.title = f.tip;
    G.icons.fill(btn, f.icon, 20);
    host.appendChild(btn);
    prevKind = f.kind;
  }
}

function setActive(id) {
  const f = BY_ID.get(id);
  if (!f || f.kind === 'command') return;
  activeId = id;
}

/* 轨道点击：只在 host 上绑一次，重渲染后依然有效。
   命令类只执行、不改 activeId，否则会把左栏视图的高亮抢走 */
function wire(host, onAct) {
  if (wired === host) return;
  wired = host;
  host.addEventListener('click', (event) => {
    const btn = event.target.closest('.rbtn[data-feature]');
    if (!btn) return;
    const f = BY_ID.get(btn.dataset.feature);
    if (f && f.kind === 'view') {
      activeId = f.id;
      for (const other of host.querySelectorAll('.rbtn[data-feature]')) {
        other.classList.toggle('active', other === btn);
      }
    }
    onAct(btn.dataset.feature, f);
  });
}

G.features = { all, enabled, isOn, get, add, remove, toggle, move, reorder, reset, render, wire, setActive, refresh };
})(window.Garden);
