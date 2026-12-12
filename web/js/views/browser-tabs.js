window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 浏览器标签条：只画宿主推来的状态，自己不存标签。
   真正的网页在宿主进程里，一个标签一块 WebView2；这里的点击只是把意图交回去
   （window.hostTabs），宿主改完再推一份新状态过来重画。地址栏也在这份状态里，
   所以切标签时地址跟着换，前端不用记谁是谁。

   每次全量重建而不是增量改：标签最多 12 个（宿主 MAX_TABS），重建比维护一套
   diff 便宜，也不会留下「标题改了但选中态没跟」的半截状态。重建前记下横向滚动
   位置、重建后让选中项露出来——否则每来一次标题更新都把列表拽回最左边。

   宿主不在（Edge 应用窗口 / 普通浏览器）时整条藏掉：没有 WebView2 就没有标签，
   摆一排点不动的假标签只会让人以为坏了。降级说明在 browser.js::hint。 */

let els = null;
let started = false;
let lastActive = 0;
let noteTimer = 0;
let suppressClick = false;

const hostLive = () => typeof window.hostTabs === 'function';

function send(action, id, at) {
  if (!hostLive()) return;
  /* 拖动调序要多带一个落点；其余动作仍走老的两参签名。 */
  if (at === undefined) window.hostTabs(action, id || 0);
  else window.hostTabs(action, id || 0, at);
}

function tabNode(tab, active, loading) {
  const node = G.ui.el('div', 'btab' + (active ? ' active' : '') + (loading ? ' loading' : ''));
  node.dataset.id = tab.id;
  node.setAttribute('role', 'tab');
  node.setAttribute('aria-selected', active ? 'true' : 'false');
  node.tabIndex = active ? 0 : -1;
  node.title = tab.url ? `${tab.name}\n${tab.url}` : tab.name;
  const close = G.ui.el('button', 'btab-close');
  close.type = 'button';
  close.dataset.close = tab.id;
  close.title = '关闭标签页';
  close.setAttribute('aria-label', `关闭 ${tab.name}`);
  close.innerHTML = G.icons.html('close', 11);
  const parts = [];
  if (loading) {
    const spin = G.ui.el('span', 'btab-spin');
    spin.setAttribute('aria-hidden', 'true');
    parts.push(spin);
  }
  parts.push(G.ui.el('span', 'btab-name', tab.name), close);
  node.append(...parts);
  return node;
}

function paint(tabs, active, loading) {
  const scroll = els.list.scrollLeft;
  G.ui.clear(els.list);
  let selected = null;
  tabs.forEach((tab) => {
    const node = tabNode(tab, tab.id === active, loading.has(tab.id));
    if (tab.id === active) selected = node;
    els.list.appendChild(node);
  });
  els.list.scrollLeft = scroll;
  if (selected) selected.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

/* 宿主每轮 pump 都可能推一份状态过来（地址、标题随时在变）。
   地址栏交给 browser.js::onUrl：切标签时强制写，平时不抢用户正在输入的内容。 */
/* 宿主推来的 notice（如「标签页已满」）必须落在标签条上：
   toast 被原生 WebView2 盖着，用户看不到，表现成「点 ＋ 没反应」。
   toast 仍保留作副声道——应用页在前台时还是它显眼。 */
function showNote(text) {
  if (!els || !els.note || !text) return;
  els.note.textContent = text;
  els.note.hidden = false;
  if (noteTimer) clearTimeout(noteTimer);
  noteTimer = setTimeout(() => {
    els.note.hidden = true;
    noteTimer = 0;
  }, 2600);
}

function render(state) {
  if (!els || !els.list) return;
  const tabs = (state && state.tabs) || [];
  const active = Number(state && state.active) || 0;
  const loading = new Set((state && state.loading) || []);
  paint(tabs, active, loading);
  const full = !!(state && state.full);
  els.add.disabled = full;
  /* 灰掉不等于说明原因：禁用按钮连 click 都不派发，用户点上去毫无反馈。
     把理由挂在 title 上，悬停就能看到为什么要先关一个。 */
  els.add.title = full ? '标签页已满，关掉一个再开' : '新建标签页';
  const cur = tabs.filter((t) => t.id === active)[0];
  const curUrl = cur ? cur.url : '';
  /* 收藏星要跟着「当前页」走：切标签、页面内跳转、重定向都走这里。
     browser-fav 只查本地缓存、不发请求，所以每次状态推送都调它是安全的。 */
  if (active !== lastActive && G.browserfav && G.browserfav.onTabSwitch) {
    G.browserfav.onTabSwitch();       // 面板留在旧标签的网页里，别让 dlg 挡着新标签的星
  }
  if (G.browserfav) G.browserfav.onUrl(curUrl);
  if (G.browsertab) G.browsertab.onUrl(curUrl, active !== lastActive);
  /* 显示区的加载页只跟「当前标签还在加载」走：切到别的标签立刻收起，
     标签条上那圈只转对应标签自己。 */
  if (G.browserloading) G.browserloading.set(loading.has(active), curUrl);
  /* 历史只在这一处收状态：标签加载完成、地址与标题齐了才往下记（驻留判定在
     components/browser-history.js，这里只把事实交出去）。 */
  if (G.browserhistory) {
    G.browserhistory.observe({ tabs: tabs, loading: Array.from(loading) });
  }
  lastActive = active;
  if (state && state.notice) {
    showNote(state.notice);
    G.ui.toast(state.notice);
  }
}

function onClick(e) {
  /* 拖完浏览器补发的那次 click 不能变成「顺手切到被拖的标签」。 */
  if (suppressClick) return;
  const close = e.target.closest('.btab-close');
  if (close) {
    send('close', close.dataset.close);
    return;
  }
  const node = e.target.closest('.btab');
  if (node) send('pick', node.dataset.id);
}

/* 中键关标签，和浏览器一致；只认标签本体，点在关闭按钮上交给 click 那条。 */
function onAuxClick(e) {
  if (e.button !== 1) return;
  const node = e.target.closest('.btab');
  if (node && !e.target.closest('.btab-close')) {
    e.preventDefault();
    send('close', node.dataset.id);
  }
}

function onKey(e) {
  if (e.key !== 'Enter' && e.key !== ' ') return;
  const node = e.target.closest('.btab');
  if (node && e.target === node) {
    e.preventDefault();
    send('pick', node.dataset.id);
  }
}

/* ＋ 是列表外的兄弟按钮，不会随 .btab 的 transform 让位。拖起末尾标签、或把标签
   拖到末尾之后时，最后一格没人占着（源行隐身 / 尾行左移），＋ 得左移一格贴住
   当前最右的可见标签；一旦有行让进最后一格就回位。只认横向，竖列表不接。 */
function followAdd(info) {
  if (!info || info.axis !== 'x') return;
  const last = info.count - 1;
  const emptyTail = info.to >= info.count || (info.from === last && info.to === last);
  els.add.style.transform = emptyTail ? `translateX(${-info.step}px)` : '';
}

/* 横向拖拽调序直接挂通用手势模块；render 全量重建只换子节点，容器上的委托不丢。 */
function bindSort() {
  if (!G.petQuickSort || !els.list) return;
  G.petQuickSort.attach({
    list: els.list, rowSel: '.btab', axis: 'x',
    onReorder: (id, to) => send('move', id, to),
    onShift: followAdd,
    onDragged: (active) => {
      suppressClick = active;
      if (!active) els.add.style.transform = '';
    }
  });
}

function wire() {
  els.add.addEventListener('click', () => send('new'));
  els.list.addEventListener('click', onClick);
  els.list.addEventListener('auxclick', onAuxClick);
  els.list.addEventListener('keydown', onKey);
  bindSort();
}

function init() {
  if (started) return;
  started = true;
  els = {
    wrap: document.getElementById('browserTabs'),
    list: document.getElementById('bTabList'),
    add: document.getElementById('bNew'),
    note: document.getElementById('bTabsNote'),
  };
  if (!els.wrap || !els.list || !els.add) return;
  if (!hostLive()) {
    els.wrap.hidden = true;
    return;
  }
  els.list.setAttribute('role', 'tablist');
  els.list.setAttribute('aria-label', '浏览器标签页');
  wire();
}

/* 自装配：与 browser.js 同一路数，不依赖 app.js 调 init。 */
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}

G.browsertabs = { init, render };
})(window.Garden);