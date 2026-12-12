/* 白板菜单层：卡片工具条 + 卡片右键 + 空白右键，数据驱动，动作交给 B.actions。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};

const ICON = {
  del: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/></svg>',
  color: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><circle cx="9" cy="9" r="1"/><circle cx="15" cy="9" r="1"/><circle cx="9" cy="15" r="1"/></svg>',
  focus: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M8 3H3v5M16 3h5v5M8 21H3v-5M16 21h5v-5"/></svg>',
  edit: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 20h4L20 8l-4-4L4 16z"/></svg>',
  external: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
  noArrow: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 12h16"/></svg>',
  oneArrow: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 12h15m-5-5 5 5-5 5"/></svg>',
  bothArrow: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M5 12h14m-5-5 5 5-5 5M10 7l-5 5 5 5"/></svg>',
};

/* 卡片右键按类型给项，不再是一张固定表：
   - 引用笔记：跳转到笔记（离开白板、回正文区打开；双击只做只读查看）
   - 引用附件：打开附件（和双击同一套入口：图片进灯箱、其余交 attopen）
   - 裸卡（文本/分组）/网页卡：编辑
   顺序把这条主操作放最前——它是引用卡上唯一「能去别处」的动作。 */
function cardItems(node) {
  const items = [];
  if (node && node.ref && node.type !== 'web') {
    const note = !!(B.geo && B.geo.fileKind(node.ref) === 'note');
    items.push({ id: note ? 'jump' : 'open',
      label: note ? '跳转到笔记' : '打开附件', icon: ICON.external });
  } else {
    items.push({ id: 'edit', label: '编辑', icon: ICON.edit });
  }
  items.push({ id: 'focus', label: '聚焦当前卡片', icon: ICON.focus });
  items.push({ sep: true });
  items.push({ id: 'delete', label: '移除', icon: ICON.del, danger: true });
  return items;
}

function blankItems(state) {
  return [
    { id: 'add-text', label: '添加文本', icon: 'doc' },
    // 引用类走 add-node / add-attachment → actions.addRef()，由选择窗挑真实目标；
    // 别用 add-note / add-media，那两个是「造一张占位卡」，会绕过引用链路。
    { id: 'add-node', label: '添加笔记引用', icon: 'link' },
    { id: 'add-attachment', label: '添加附件引用', icon: 'image' },
    { id: 'add-web', label: '添加网页', icon: 'link' },
    { id: 'add-group', label: '创建分组', icon: 'folder' },
    { sep: true },
    { id: 'undo', label: '撤销', icon: '↶' },
    { sep: true },
    { id: 'paste', label: '粘贴', icon: 'clipboard' },
    { sep: true },
    { id: 'grid', label: '对齐网格', icon: 'grid', check: state.grid },
    { id: 'snap', label: '对齐物体', icon: 'mirror', check: state.snap },
    { id: 'readonly', label: '只读', icon: 'lock', check: state.readonly },
  ];
}

let menuEl = null;

function close() {
  if (menuEl) { menuEl.remove(); menuEl = null; }
  // 方向子菜单收起时把工具条按钮的高亮一起清掉，别留下「还在选方向」的假象
  document.querySelectorAll('.wb-tools button.on').forEach((b) => b.classList.remove('on'));
}

function show(items, x, y, onPick) {
  close();
  const m = document.createElement('div');
  m.className = 'wb-menu';
  for (const item of items) {
    if (item.sep) { const s = document.createElement('div'); s.className = 'wb-menu-sep'; m.appendChild(s); continue; }
    const row = document.createElement('div');
    row.className = 'wb-menu-item' + (item.danger ? ' danger' : '');
    const ico = document.createElement('span');
    ico.className = 'wb-menu-ico';
    if (item.icon && item.icon.charAt(0) === '<') ico.innerHTML = item.icon;
    else if (G.icons) G.icons.fill(ico, item.icon || '', 15);
    const label = document.createElement('span');
    label.className = 'wb-menu-label';
    label.textContent = item.label;
    const check = document.createElement('span');
    check.className = 'wb-menu-check';
    check.textContent = item.check ? '✓' : '';
    row.append(ico, label, check);
    row.addEventListener('click', () => { close(); onPick(item.id); });
    m.appendChild(row);
  }
  document.body.appendChild(m);
  const box = m.getBoundingClientRect();
  m.style.left = Math.max(4, Math.min(x, window.innerWidth - box.width - 4)) + 'px';
  m.style.top = Math.max(4, Math.min(y, window.innerHeight - box.height - 4)) + 'px';
  menuEl = m;
  return m;
}

/* ★ 图标键与动作名不是一回事：删除的图标叫 `del`（`del` 是保留字味的短名），
   早先这里按动作名取 `ICON[act]`，`ICON['delete']` 是 undefined，
   `btn.innerHTML = undefined` 直接把字面量 "undefined" 写进了按钮里。
   所以这张表必须显式带 icon 字段，别再按 act 反查。 */
const TOOLS = [
  { act: 'delete', icon: 'del', title: '删除' },
  { act: 'color', icon: 'color', title: '改变颜色' },
  { act: 'focus', icon: 'focus', title: '聚焦卡片' },
  { act: 'edit', icon: 'edit', title: '编辑文本' },
];

function cardTools(container, onPick) {
  let bar = document.getElementById('wbCardTools');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'wbCardTools';
    bar.className = 'wb-tools';
    for (const it of TOOLS) {
      const btn = document.createElement('button');
      btn.dataset.act = it.act;
      btn.title = it.title;
      btn.innerHTML = ICON[it.icon];
      btn.addEventListener('click', () => onPick(it.act));
      bar.appendChild(btn);
    }
    container.appendChild(bar);
  }
  return bar;
}

/* 连线工具条：删 / 改色 / 方向 / 文字，顺序照 Obsidian 的线菜单（聚焦对连线没意义，略）。
   按钮只建一次；切图标靠子节点常驻，别在按下→松开之间重写 innerHTML 吞掉 click。 */
const EDGE_TOOLS = [
  { act: 'edge-delete', icon: 'del', title: '删除连线' },
  { act: 'edge-color', icon: 'color', title: '更改连线颜色' },
  { act: 'edge-direction', icon: 'bothArrow', title: '直线方向' },
  { act: 'edge-label', icon: 'edit', title: '添加文字' },
];

function edgeTools(container, onPick) {
  let bar = document.getElementById('wbEdgeTools');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'wbEdgeTools';
    bar.className = 'wb-tools wb-edge-tools';
    for (const it of EDGE_TOOLS) {
      const btn = document.createElement('button');
      btn.dataset.act = it.act;
      btn.title = it.title;
      btn.innerHTML = ICON[it.icon];
      btn.addEventListener('click', () => onPick(it.act));
      bar.appendChild(btn);
    }
    container.appendChild(bar);
  }
  return bar;
}

function edgeItems(edge) {
  return [
    { id: 'edge-delete', label: '删除连线', icon: ICON.del, danger: true },
    { id: 'edge-color', label: '更改颜色', icon: ICON.color },
    { id: 'edge-direction', label: '直线方向', icon: ICON.bothArrow },
    { id: 'edge-label', label: edge && edge.label ? '编辑文字' : '添加文字', icon: ICON.edit },
  ];
}

/* current 用内部口径 none / forward / both，不是 JSON Canvas 的 fromEnd/toEnd 组合。 */
function directions(x, y, current, onPick) {
  return show([
    { id: 'none', label: '无方向', icon: ICON.noArrow, check: current === 'none' },
    { id: 'forward', label: '单向', icon: ICON.oneArrow, check: current === 'forward' },
    { id: 'both', label: '双向', icon: ICON.bothArrow, check: current === 'both' },
  ], x, y, onPick);
}

const COLORS = ['', '#7f77dd', '#5f9ea0', '#1d9e75', '#ba7517', '#d9534f', '#9d9aa8'];

/* 底部新建条：左→右 = 空白卡 / 笔记引用 / 附件引用。
   三个图标共用同一个页面轮廓，只在内部加标记区分类型，和卡片正文的区分口径一致。 */
const DOCK_ITEMS = [
  { kind: 'text', title: '新建空白卡片' },
  { kind: 'node', title: '引用笔记' },
  { kind: 'attachment', title: '引用附件' },
];

const PAGE = '<rect x="5" y="3.5" width="14" height="17" rx="2.5"/>';
const DOCK_ICON = {
  text: PAGE,
  node: PAGE + '<path d="M8.5 9h7M8.5 12.5h7M8.5 16h4.5"/>',
  attachment: PAGE + '<circle cx="9.6" cy="9.4" r="1.3"/><path d="M7.6 16.8 11 13.4l3.2 2.7"/>',
};

function dockSvg(kind) {
  return '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"'
    + ' stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
    + DOCK_ICON[kind] + '</svg>';
}

function newDock(container, onPick) {
  const bar = document.createElement('div');
  bar.className = 'wb-dock';
  for (const it of DOCK_ITEMS) {
    const btn = document.createElement('button');
    btn.dataset.kind = it.kind;
    btn.title = it.title;
    btn.innerHTML = dockSvg(it.kind);
    // 双击的第二下（detail=2）丢掉：不去重会一次双击建出两张卡
    btn.addEventListener('click', (ev) => { if (ev.detail > 1) return; onPick(it.kind); });
    bar.appendChild(btn);
  }
  container.appendChild(bar);
  return bar;
}

function colors(x, y, onPick) {
  close();
  const wrap = document.createElement('div');
  wrap.className = 'wb-menu wb-colors';
  for (const c of COLORS) {
    const b = document.createElement('button');
    b.className = 'wb-swatch';
    b.style.background = c || 'transparent';
    b.title = c || '默认';
    b.addEventListener('click', () => { close(); onPick(c); });
    wrap.appendChild(b);
  }
  document.body.appendChild(wrap);
  wrap.style.left = Math.max(4, Math.min(x, window.innerWidth - wrap.offsetWidth - 4)) + 'px';
  wrap.style.top = Math.max(4, Math.min(y, window.innerHeight - wrap.offsetHeight - 4)) + 'px';
  menuEl = wrap;
}

document.addEventListener('pointerdown', (ev) => {
  if (!ev.target.closest('.wb-menu, .wb-tools')) close();
}, true);

B.menu = { show, close, cardTools, edgeTools, edgeItems, directions, newDock, colors, cardItems, blankItems };
})(window.Garden);
