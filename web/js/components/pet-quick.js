/* 桌宠 · 快速跳转（11-23 接）：花朵菜单「快速跳转」瓣弹出的节点列表。
   存「常去的少数节点」：双击跳过去、拖拽调序、加号添加、行尾删除。

   存储：走 G.pet.prefs 的库存储（pet.quick_nodes，数组、保序、去重），
   不走 localStorage —— python/pythonw 两份 WebView2 profile 会分裂。
   节点失效（被删）不在写入时校验（后端 settings 层看不到树）：渲染时按
   store.nodeOf 判，失效项显示为「节点已删除」并可直接移除。

   弹层：复用 ctxmenu-dialogs.css 的 .ctxdlg 外壳（主题色 + 定高只写根类 +
   body 自带 flex:1 滚动 + Esc/遮罩/层级栈），配色天然随青紫金主题，不写死色值。
   加号复用移动节点选择器 G.ctxmenuMove.openTarget —— 不另造一棵树。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { el } = G.ui;
let ui = null;                 // 当前弹层 { mask, list, close }
let opened = false;

function prefs() { return G.pet.prefs; }
function ids() {
  const v = prefs() && prefs().get().quick_nodes;
  return Array.isArray(v) ? v.slice() : [];
}
function nodeOf(id) { return G.store && G.store.nodeOf ? G.store.nodeOf(id) : null; }
function maxIds() {
  const v = prefs() && prefs().QUICK_MAX;
  return Number.isInteger(v) && v > 0 ? v : 50;   // 与后端 PET_QUICK_MAX 同源（老版本没有导出）
}

/* ---------------- 数据写入（唯一出口：prefs.set 落库） ----------------
   prefs.set 失败时会 toast 再 throw；这里统一吞掉，免得按钮点击处不接 Promise
   造成 unhandledrejection（拖拽回调同样不接返回值）。 */
function write(next) {
  if (!prefs()) return Promise.resolve(null);
  return prefs().set({ quick_nodes: next });
}
function add(id) {
  const cur = ids();
  if (!Number.isInteger(id) || cur.indexOf(id) >= 0) return Promise.resolve(false);
  if (cur.length >= maxIds()) {
    if (G.ui && G.ui.toast) G.ui.toast('快速跳转最多 ' + maxIds() + ' 个节点');
    return Promise.resolve(false);
  }
  return write(cur.concat(id)).then(() => { paint(); return true; }, () => false);
}
function remove(id) {
  const cur = ids();
  const at = cur.indexOf(id);
  if (at < 0) return Promise.resolve(false);
  cur.splice(at, 1);
  return write(cur).then(() => { paint(); return true; }, () => false);
}
function reorder(id, toIndex) {
  const key = Number(id);                 // 拖拽层从 dataset.id 传来的是字符串，严格匹配会落空 → 不重画
  const cur = ids();
  const from = cur.indexOf(key);
  if (from < 0) return Promise.resolve(false);
  const to = Math.max(0, Math.min(toIndex, cur.length - 1));
  if (from === to) return Promise.resolve(false);
  cur.splice(from, 1);
  cur.splice(to, 0, key);
  return write(cur).then(() => { paint(); return true; }, () => false);
}

/* ---------------- 列表渲染 ---------------- */
function row(id, index) {
  const node = nodeOf(id);
  const r = el('div', 'qn-row');
  r.dataset.id = String(id);
  r.appendChild(el('span', 'qn-idx', String(index + 1)));
  r.appendChild(el('span', 'qn-grip', '⠿'));
  r.appendChild(el('span', 'qn-name' + (node ? '' : ' qn-dead'),
    node ? (node.name || '(未命名)') : '节点已删除'));
  const del = el('button', 'qn-del');
  del.type = 'button';
  del.title = '从快速跳转移除';
  del.textContent = '×';
  del.addEventListener('click', (e) => { e.stopPropagation(); remove(id); });
  r.appendChild(del);
  r.addEventListener('dblclick', (e) => {
    if (e.target.closest('button')) return;
    jump(id);
  });
  return r;
}

function paint() {
  if (!ui) return;
  const list = ui.list;
  list.textContent = '';
  const cur = ids();
  if (!cur.length) {
    list.appendChild(el('div', 'ctxdlg-empty', '当前还没有快速跳转节点'));
    return;
  }
  cur.forEach((id, i) => list.appendChild(row(id, i)));
}

/* 双击跳转：走应用唯一跳转入口 G.appnav.jumpToNode（与图谱 / 漫游 / 搜索结果同一条路）——
   切回笔记 tab、清层级过滤、把左树摆到该节点所在层并选中滚进视野。
   只调 shell.view.select 的话正文会切过去，左树却还停在原来那一层。
   节点已删就只提示，不改数据（让用户自己决定要不要移除失效项）。 */
function jump(id) {
  const node = nodeOf(id);
  if (!node) { G.ui.toast('这个节点已经不在了，可从列表移除'); return; }
  if (!G.appnav || !G.appnav.jumpToNode) {
    G.ui.toast('视图还没就绪，稍后再试');
    return;
  }
  close();                                     // 跳过去就收起弹层，别盖住正文
  const p = G.appnav.jumpToNode(id);
  if (p && typeof p.catch === 'function') p.catch(() => {});   // 失败已由 jumpToNode 自己提示
}

/* ---------------- 加号：复用移动节点选择器 ---------------- */
function pickNode() {
  if (!G.ctxmenuMove || !G.ctxmenuMove.openTarget) {
    G.ui.toast('节点选择器还没就绪');
    return;
  }
  const banned = new Set(ids());               // 已在列表里的不再重复添加
  G.ctxmenuMove.openTarget({
    title: '添加快速跳转节点',
    hint: '',
    okText: '添加',
    allowRoot: false,                          // 根节点不是「常去的笔记」，排除
    banned,
    onPick: (pickId, closePicker) => { add(pickId).then(() => closePicker(), () => closePicker()); },
  });
}

/* ---------------- 弹层：复用 .ctxdlg 外壳 ---------------- */
let keyHandler = null;          // 保存引用，close 时摘掉，不留全局监听

/* Esc 只归「最上面那一层」。DOM 里靠后的 .ctxdlg-mask 就是后来压上来的，
   所以不能用 ctxmenuDialog.isOpen() 一刀切（下层先开时那样会反过来挡住 quick）。
   挂在 window capture 而不是 document：比 ctxmenuDialog 的 document 监听先跑，
   quick 在最上面时它能先 stopPropagation，不让下层弹层跟着一起关。 */
function topMask() {
  const masks = document.querySelectorAll('.ctxdlg-mask');
  return masks.length ? masks[masks.length - 1] : null;
}
function onKey(e) {
  if (e.key !== 'Escape' || !ui) return;
  if (G.ctxmenu && G.ctxmenu.isOpen && G.ctxmenu.isOpen()) return;   // 右键菜单优先
  if (topMask() !== ui.mask) return;                                  // 上面压着别的弹层
  if (G.petQuickSort && G.petQuickSort.state() && G.petQuickSort.state().active) return;  // 拖拽自己会取消
  e.preventDefault(); e.stopPropagation(); dismiss();
}

/* 唯一的真正移除口。删掉 × 按钮后不能再靠 x.click() 关闭，跳转/遮罩/Esc/API 都走这里。 */
function dismiss() {
  if (!ui) return false;
  document.body.removeChild(ui.mask);
  if (keyHandler) window.removeEventListener('keydown', keyHandler, true);
  keyHandler = null; ui = null; opened = false;
  return true;
}

function open() {
  if (ui) return false;
  opened = true;
  const mask = el('div', 'ctxdlg-mask');
  mask.innerHTML = ''
    + '<div class="ctxdlg qn-dlg" role="dialog" aria-modal="true">'
    + '<div class="ctxdlg-head"><span>快速跳转</span></div>'
    + '<div class="ctxdlg-body"><div class="qn-list"></div></div>'
    + '<div class="ctxdlg-foot">'
    + '<button class="btn primary qn-add" data-add title="添加节点">+</button></div>'
    + '</div>';
  ui = { mask, root: mask.querySelector('.qn-dlg'), list: mask.querySelector('.qn-list') };

  mask.addEventListener('click', (e) => { if (e.target === mask) dismiss(); });
  mask.querySelector('[data-add]').addEventListener('click', pickNode);
  keyHandler = onKey;
  window.addEventListener('keydown', keyHandler, true);

  document.body.appendChild(mask);
  paint();
  if (G.petQuickSort) G.petQuickSort.attach({
    list: ui.list, rowSel: '.qn-row', onReorder: reorder,
  });
  G.pet.log('✿ 快速跳转弹层打开（' + ids().length + ' 个节点）');
  return true;
}

function close() { return dismiss(); }
function isOpen() { return opened; }
function state() { return { open: opened, ids: ids() }; }

G.pet.quick = { open, close, isOpen, state, add, remove, reorder, _paint: paint };
})(window.Garden);
