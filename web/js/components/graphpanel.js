window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱左侧面板：详情 / 图例开关 / 附件。
// 正文编辑不在面板里做：统一走「打开笔记」回主编辑器，避免第二套保存链。
// 与 views/edit.js → views/attachview.js 同一个拆分理由（主文件会越过 300 行红线）：
// 这里只产出 DOM，动作一律回调给 views/graph.js，不反向持有 d3 选择集。

const { api } = G.api;
const { el } = G.ui;

let hooks = {};
let panel = null;
let shown = null;          // 当前详情展示的节点 id；null = 面板不在详情态
let stamp = '';            // 上次渲染时的字段指纹，用来判断树里的改动要不要重画

function init(next) {
  hooks = next || {};
}

function host() {
  if (!panel) panel = document.getElementById('graphDetail');
  return panel;
}

function hide() {
  const box = host();
  if (box) box.hidden = true;
  shown = null;
  stamp = '';
}

function reopen() {
  const box = host();
  if (!box) return null;
  box.textContent = '';
  box.hidden = false;
  return box;
}

/* 面板自己的 ×：只收面板，不动画布高亮（2026-12-09 单击不再自动开面板后补的出口） */
function closeBtn() {
  const b = el('button', 'gv-d-close', '×');
  b.type = 'button';
  b.title = '关闭（Esc）';
  b.addEventListener('click', (event) => {
    event.stopPropagation();
    hide();
  });
  return b;
}

/* ---------------- 详情 ---------------- */
function show(d) {
  const box = reopen();
  if (!box) return;
  shown = d.id;
  stamp = fingerprint(d);
  const head = el('div', 'gv-d-head');
  head.appendChild(el('div', 'gv-d-title', d.name));
  head.appendChild(closeBtn());
  box.appendChild(head);
  for (const pair of rows(d)) box.appendChild(row(pair[0], pair[1]));
  if ((d.tags || []).length) {
    const wrap = el('div');
    for (const tag of d.tags) wrap.appendChild(el('span', 'gv-tag', tag));
    box.appendChild(section('标签', wrap));
  }
  box.appendChild(actions(d));
}

/* 树里的名字/星标/标签改过后由外部调用：同一个节点且字段真的变了才重画，
   否则面板里已经展开的附件区块会被无谓地清掉。 */
function sync(d) {
  if (shown === null || String(d.id) !== String(shown)) return false;
  if (fingerprint(d) === stamp) return false;
  show(d);
  return true;
}

/* 树数据变了（改名 / 收藏 / 标签 / 回收站）就同步一次面板与画布文字。
   查节点走 G.graphview.nodeOf、查树走 G.store，刷画布走 G.graphrender——都是同层公开件，
   所以这段不必由 views/graph.js 注入回调，放在面板这边才顺（2026-12-03 从那边搬来）。 */
function syncStore() {
  const id = shown;
  if (id === null) return;
  const d = G.graphview.nodeOf(id);
  if (!d) { hide(); return; }
  if (d.type === 'board') return;         // 白板不在树里，名字/星标/标签都不是树字段
  const tree = G.store.nodeOf(d.id);
  if (!tree) return;                      // 幽灵节点没有树数据
  if (tree.name !== d.name) {
    d.name = tree.name;
    G.graphrender.setName(d.id, d.name);
  }
  if (!!tree.is_starred !== !!d.is_starred) {
    d.is_starred = !!tree.is_starred;
    G.graphrender.setStarred(d.id, d.is_starred);
  }
  d.tags = (tree.tags || []).slice();
  sync(d);
}

function fingerprint(d) {
  return [d.name, d.is_starred ? 1 : 0, (d.tags || []).join('\u001f')].join('\u001e');
}

function section(title, body) {
  const frag = document.createDocumentFragment();
  frag.appendChild(el('div', 'gv-d-sec', title));
  if (body) frag.appendChild(body);
  return frag;
}

function rows(d) {
  const label = typeLabel(d);
  if (d.type === 'board') {
    return [['类型', label], ['挂在', d.owner_name || `节点 ${d.owner}`],
      ['附件 id', d.att_id], ['连接', String(degree(d))]];
  }
  return [['类型', label], ['id', String(d.id)], ['层级', `level ${d.level} · 深度 ${d.depth}`],
    ['连接', String(degree(d))], ['附件', String(d.attachments || 0)],
    ['星标', d.is_starred ? '★' : '—'], ['加密', d.is_encrypted ? '是' : '—'],
    ['时间', `${d.created_at || '—'} / 最后 ${d.updated_at || '—'}`]];
}

/* folder 在库里兼作内容节点：有正文的按内容算，空壳才是结构 */
function typeLabel(d) {
  if (d.type === 'folder') return d.has_content ? '文件夹（有正文）' : '文件夹（结构）';
  return { note: '笔记', dangling: '断链幽灵', board: '白板（附件）' }[d.type] || d.type;
}

/* 连接数：d3 跑起来之后 link.source/target 会被换成节点对象，两端都得认 */
function degree(d) {
  const idOf = (one) => (one && typeof one === 'object' ? one.id : one);
  const all = hooks.links ? hooks.links() : [];
  return all.filter((l) => idOf(l.source) === d.id || idOf(l.target) === d.id).length;
}

function row(k, v) {
  const line = el('div', 'gv-d-row');
  line.appendChild(el('div', 'gv-d-k', k));
  line.appendChild(el('div', 'gv-d-v', String(v)));
  return line;
}

function actions(d) {
  const wrap = el('div', 'gv-actions');
  // 白板是附件本身：没有可打开的笔记，也不列它的附件（板里那张卡不算节点附件）
  if (d.type === 'board') {
    wrap.appendChild(button('打开白板', () => hooks.openBoard && hooks.openBoard(d)));
    wrap.appendChild(el('div', 'gv-form-msg', '白板以附件记录存放，这里只是它在图上的入口'));
    return wrap;
  }
  const list = [['打开笔记', () => hooks.open(d.id)], ['附件', (btn) => attachments(d, btn)]];
  if (String(d.id).indexOf('d:') === 0) {
    wrap.appendChild(el('div', 'gv-form-msg', '幽灵节点：没有对应笔记可打开'));
  } else {
    for (const pair of list) wrap.appendChild(button(pair[0], pair[1]));
  }
  return wrap;
}

function button(text, onClick) {
  const b = el('button', null, text);
  b.addEventListener('click', () => onClick(b));
  return b;
}

/* ---------------- 图例与开关 ---------------- */
/* 图例：一次把节点五态 + 三种线都列出来，色块直接吃 graph.css 的 --gv-* 变量，
   改了配色这里自动跟，不用两边各维护一份。 */
const SWATCHES = [
  ['note', '笔记（紫）'],
  ['folder', '文件夹（有正文）'],
  ['struct', '文件夹（结构）'],
  ['hollow', '空文件夹（虚线）'],
  ['board', '白板（附件）'],
  ['starred', '星标（金边）'],
  ['hit', '选中（亮环 + 紫光）'],
  ['near', '一跳邻居（青色）'],
  ['dim', '其余（变暗）'],
  ['line parent', '父子关系'],
  ['line reference', '引用关系（选中节点时显示）'],
  ['line canvas', '白板归属'],
  ['line dangling', '断链幽灵'],
];

function legend() {
  const box = reopen();
  if (!box) return;
  shown = null;            // 图例不是详情态：别再拿节点字段来同步它
  stamp = '';
  const head = el('div', 'gv-d-head');
  head.appendChild(el('div', 'gv-d-title', '图例与开关'));
  head.appendChild(closeBtn());
  box.appendChild(head);
  for (const pair of SWATCHES) {
    const line = el('div', 'gv-legend-item');
    line.appendChild(el('span', `gv-swatch ${pair[0]}`));
    line.appendChild(el('span', null, pair[1]));
    box.appendChild(line);
  }
  const state = (hooks.state && hooks.state()) || {};
  box.appendChild(depthSeg(state));
  box.appendChild(toggle('显示全部文件夹', state.folders, 'folders', () => hooks.redraw()));
  box.appendChild(toggle('显示断链幽灵', state.dangling, 'dangling', () => hooks.reload()));
  // 引用线默认只在选中节点时出现：它是横向乱线的主要来源，常显交给用户自己决定
  box.appendChild(toggle('始终显示引用线', state.refs, 'refs', (on) => hooks.refs(on)));
  // 密集模式只留父子骨架：在图例里也说一声，免得以为引用边没了
  if (state.dense) {
    box.appendChild(el('div', 'gv-form-msg', '密集模式：只显示父子骨架，点击节点查看它的全部连线'));
  }
}

function toggle(text, checked, key, after) {
  const line = el('label', 'gv-switch');
  line.appendChild(el('span', null, text));
  const box = document.createElement('input');
  box.type = 'checkbox';
  box.checked = !!checked;
  box.addEventListener('change', () => {
    hooks.set(key, box.checked);
    after(box.checked);
  });
  line.appendChild(box);
  return line;
}

/* 展开层级：分段控件（2026-12-01 用户定 A 形态，一刀切作用于所有节点）。
   这里只产 DOM，档位存在哪、改完怎么重绘都由 views/graph.js 的 hooks 决定。 */
const DEPTH_OPTIONS = [[1, '1'], [2, '2'], [3, '3'], [4, '4'], [Infinity, '全部']];

function depthSeg(state) {
  const wrap = el('div', 'gv-seg-wrap');
  wrap.appendChild(el('div', 'gv-seg-title', '展开层级'));
  const bar = el('div', 'gv-seg');
  for (const [cap, text] of DEPTH_OPTIONS) {
    const btn = el('button', `gv-seg-btn${cap === state.depth ? ' on' : ''}`, text);
    btn.type = 'button';
    btn.title = cap === Infinity ? '不按层级收，全部铺开' : `只画到第 ${cap} 层，更深的收进 +N`;
    btn.addEventListener('click', () => {
      for (const one of bar.children) one.classList.toggle('on', one === btn);
      if (hooks.setDepth) hooks.setDepth(cap);
      hooks.redraw();
    });
    bar.appendChild(btn);
  }
  wrap.appendChild(bar);
  return wrap;
}

/* ---------------- 附件（P3）---------------- */
/* 附加区块一次只开一个：再点同一个按钮就收起。
   直接 appendChild 会每点一次叠一块（2026-10-29 修过）。 */
function toggleSection(key, title) {
  const box = host();
  if (!box) return null;
  const old = box.querySelector(`[data-gv-sec="${key}"]`);
  if (old) {
    old.remove();
    return null;
  }
  const wrap = el('div', 'gv-sec');
  wrap.dataset.gvSec = key;
  wrap.appendChild(el('div', 'gv-d-sec', title));
  const body = el('div', 'gv-sec-body');
  wrap.appendChild(body);
  box.appendChild(wrap);
  return wrap;
}

async function attachments(d, btn) {
  const wrap = toggleSection('attachments', '附件');
  if (!wrap) return;
  const body = wrap.querySelector('.gv-sec-body');
  body.appendChild(el('div', 'gv-form-msg', '正在读取…'));
  btn.disabled = true;
  try {
    const res = await api.attachmentsOf(d.id).catch(() => null);
    if (!wrap.isConnected) return;          // 请求期间被收起：别往已移除的节点里写
    body.textContent = '';
    const tally = `节点字段 attachments = ${d.attachments || 0}`;
    if (!res) {                             // 没取到 ≠ 没有：写「没有附件」会把服务问题说成笔记干净
      body.appendChild(el('div', 'gv-form-msg', `附件没有取到（${tally}）`));
      return;
    }
    const items = res.items || [];
    body.appendChild(el('div', 'gv-form-msg',
      items.length ? `${items.length} 个附件（${tally}）` : `没有附件（${tally}）`));
    for (const item of items) body.appendChild(attRow(item));
  } finally {
    btn.disabled = false;
  }
}

function attRow(item) {
  const gone = item.exists === false;
  const b = el('button', `gv-att${gone ? ' miss' : ''}`,
    `${gone ? '[缺失] ' : ''}${item.name || item.ref || ''}`);
  b.addEventListener('click', () => api.attachmentsResolve(item.ref).catch(() => null));
  return b;
}

G.graphpanel = { init, show, sync, syncStore, legend, hide, shownId: () => shown };
})(window.Garden);
