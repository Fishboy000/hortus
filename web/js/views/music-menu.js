window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐卡的三点小面板：播放模式 + 播放来源。
   播放来源不再平铺所有歌单：触发条只显示当前来源，点开才展开可搜索的浮层清单，
   歌单再多也不会把面板撑长。 */

const { call } = G.api;
const P = () => G.musicPlayer;
const SVG_ORDER = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h13l-3-3M20 17H7l3 3"/></svg>';
const SVG_SHUFFLE = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17 4h3v3M4 19l5-5M17 20h3v-3M4 5l16 15M14 9l6-5M4 15l5 5"/></svg>';
const SVG_LOOP = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4M21 13v2a3 3 0 0 1-3 3H3"/></svg>';
const SVG_CHECK = '<svg viewBox="0 0 12 12" width="9" height="9" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M2 6.4 4.7 9 10 3.2"/></svg>';
const SVG_CHEVRON = '<svg class="mcard-caret" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>';
const MODES = [
  { key: 'order', label: '顺序', svg: SVG_ORDER },
  { key: 'shuffle', label: '随机', svg: SVG_SHUFFLE },
  { key: 'loop', label: '循环', svg: SVG_LOOP }
];

let panel = null;
let onOutside = null;
let onKey = null;
let unsubPlayer = null;

function close() {
  if (!panel) return;
  if (unsubPlayer) { unsubPlayer(); unsubPlayer = null; }
  const p = panel;
  panel = null;
  if (onOutside) document.removeEventListener('pointerdown', onOutside, true);
  if (onKey) document.removeEventListener('keydown', onKey, true);
  onOutside = onKey = null;
  if (p.parentNode) p.parentNode.removeChild(p);
}

/* 一体化分段：三个模式平分一条轨道，选中块由滑块跟随，不再各自铺灰底。 */
function modeRow() {
  let html = '<div class="mcard-panel-label">播放模式</div>'
    + '<div class="mcard-seg" role="group" aria-label="播放模式">'
    + '<span class="mcard-seg-thumb" aria-hidden="true"></span>';
  for (const m of MODES) {
    html += '<button type="button" class="mcard-seg-item" data-mode="' + m.key + '"'
      + ' aria-pressed="false" title="' + m.label + '播放">' + m.svg + '<span>' + m.label + '</span></button>';
  }
  return html + '</div>';
}

function paintModes() {
  if (!panel || !P()) return;
  const on = P().mode();
  let idx = 0;
  panel.querySelectorAll('.mcard-seg-item').forEach(function (btn, i) {
    const active = btn.dataset.mode === on;
    if (active) idx = i;
    btn.classList.toggle('on', active);
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
  const seg = panel.querySelector('.mcard-seg');
  if (seg) seg.style.setProperty('--seg-i', idx);
}

function sourceBtn(name, id) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'mcard-source';
  btn.dataset.src = id;
  btn.innerHTML = '<span class="mcard-src-dot" aria-hidden="true">' + SVG_CHECK + '</span>'
    + '<span class="mcard-src-name"></span>';
  btn.querySelector('.mcard-src-name').textContent = name;
  return btn;
}

function paintSources(playlists, onPick) {
  if (!panel) return;
  const box = panel.querySelector('.mcard-sources');
  if (!box) return;
  const list = playlists || [];
  const search = panel.querySelector('.mcard-src-search');
  if (search) search.hidden = list.length <= 5;

  /* 来源多时按关键词过滤；「整个曲库」常驻第一行，搜索只管歌单。
     currentId 每次重画都现取：桌宠在面板开着时换来源，也要跟着高亮。 */
  function render(query) {
    box.innerHTML = '';
    box.appendChild(sourceBtn('整个曲库', ''));
    const q = String(query || '').trim().toLowerCase();
    let hit = 0;
    for (const p of list) {
      if (q && String(p.name || '').toLowerCase().indexOf(q) < 0) continue;
      box.appendChild(sourceBtn(p.name, p.id));
      hit++;
    }
    if (q && !hit) {
      const empty = document.createElement('div');
      empty.className = 'mcard-src-empty';
      empty.textContent = '没有匹配的歌单';
      box.appendChild(empty);
    }
    markCurrent(box, search, !q, q);
  }

  render('');
  if (search) {
    search.value = '';
    search.oninput = function () { render(search.value); };
  }
  box.onclick = function (e) {
    const btn = e.target.closest('.mcard-source');
    if (!btn) return;
    box.querySelectorAll('.mcard-source').forEach(function (b) { b.classList.remove('on'); });
    btn.classList.add('on');
    close();
    onPick(btn.dataset.src, btn.querySelector('.mcard-src-name').textContent);
  };
  panel._repaintSources = function (query) { render(query); };
  panel._markCurrent = function () { markCurrent(box, search, false); };
}

/* 播放器每秒会推好几次快照（timeupdate）。这里只改选中态，不重建按钮：
   重建会把用户正按着的节点换掉，mousedown/up 跨过一次 timeupdate 就
   永远等不到 click（「曲库点不了」就是这么来的）。 */
function markCurrent(box, search, scroll, query) {
  const currentId = (P() && P().source) ? P().source().id : '';
  const q = String(query === undefined ? (search ? search.value : '') : query).trim().toLowerCase();
  let on = null;
  box.querySelectorAll('.mcard-source').forEach(function (b) {
    const hit = b.dataset.src === currentId;
    b.classList.toggle('on', hit);
    if (hit) on = b;
  });
  if (!on && !q) {
    const first = box.querySelector('.mcard-source');
    if (first) first.classList.add('on');   // 来源被删时回落到整个曲库
  }
  if (on && scroll) on.scrollIntoView({ block: 'nearest' });
}

function bind(onPick) {
  const trigger = panel.querySelector('.mcard-src-trigger');
  const pop = panel.querySelector('.mcard-src-pop');

  function closePop() {
    if (!pop || pop.hidden) return;
    pop.hidden = true;
    trigger.setAttribute('aria-expanded', 'false');
    trigger.classList.remove('open');
  }

  panel.querySelector('.mcard-seg').onclick = function (e) {
    const btn = e.target.closest('.mcard-seg-item');
    if (!btn || !P()) return;
    P().setMode(btn.dataset.mode);
    paintModes();
  };
  trigger.onclick = function () {
    const show = pop.hidden;
    pop.hidden = !show;
    trigger.setAttribute('aria-expanded', show ? 'true' : 'false');
    trigger.classList.toggle('open', show);
    /* 展开时把当前来源滚进视野，歌单很多时不用自己找。 */
    const on = show && pop.querySelector('.mcard-source.on');
    if (on) on.scrollIntoView({ block: 'nearest' });
  };
  /* 点面板内其他位置先收起来源浮层，不用连带关掉整个面板。 */
  panel.addEventListener('pointerdown', function (e) {
    if (pop.hidden || pop.contains(e.target) || trigger.contains(e.target)) return;
    closePop();
  });
  bindDismiss(close, closePop, pop);
  loadSources(onPick);
}

/* 收面板的两条外路：点外面空白处、按 Esc（面板里正在选来源时 Esc 先收浮层）。
   三点按钮自己 toggle，这里放过它，否则会「关掉又立刻打开」。 */
function bindDismiss(close, closePop, pop) {
  onOutside = function (e) {
    if (!panel || panel.contains(e.target)) return;
    if (e.target.closest && e.target.closest('.mcard-more')) return;
    close();
  };
  onKey = function (e) {
    if (e.isComposing || e.keyCode === 229) return;   // 输入法选字时的 Esc 不算关闭
    if (e.key !== 'Escape') return;
    e.stopPropagation();
    if (!pop.hidden) closePop();
    else close();
  };
  document.addEventListener('pointerdown', onOutside, true);
  document.addEventListener('keydown', onKey, true);
}

/* 歌单列表是异步来的：先挂面板、后填来源，读失败只在面板里写一句，不弹错。 */
function loadSources(onPick) {
  call('music_playlists', {}).then(function (data) {
    paintSources((data && data.playlists) || [], onPick);
  }).catch(function () {
    if (panel) panel.querySelector('.mcard-sources').textContent = '歌单读取失败';
  });
}

function open(anchor, onPick) {
  close();
  if (G.musicCardMenu) G.musicCardMenu.closeQueue();   // 与「当前播放列表」同一块位置，别叠着
  const box = document.createElement('div');
  box.className = 'mcard-panel';
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-label', '音乐管理');
  box.innerHTML = '<div class="mcard-panel-h">音乐管理</div>'
    + modeRow()
    + '<div class="mcard-panel-label">播放来源</div>'
    + '<div class="mcard-src-pick">'
      + '<button type="button" class="mcard-src-trigger" aria-haspopup="listbox" aria-expanded="false">'
        + '<span class="mcard-src-dot" aria-hidden="true">' + SVG_CHECK + '</span>'
        + '<span class="mcard-src-name"></span>' + SVG_CHEVRON
      + '</button>'
      + '<div class="mcard-src-pop" hidden>'
        + '<input type="text" class="mcard-src-search" placeholder="搜索歌单" aria-label="搜索歌单" hidden>'
        + '<div class="mcard-sources" role="listbox"><span class="mcard-loading">读取中…</span></div>'
      + '</div>'
    + '</div>';
  anchor.appendChild(box);
  panel = box;
  box.querySelector('.mcard-src-trigger .mcard-src-name').textContent =
    (P() && P().source) ? P().source().name : '整个曲库';
  paintModes();
  bind(onPick);
  unsubPlayer = watchPlayer(box);
}

/* 播放器是状态的唯一出口：桌宠改模式 / 换来源时也得重画面板。
   但 timeupdate 每秒会推好几次快照，只有模式或来源真的变了才重画；
   来源切换只改选中态，不重建按钮（否则正按着的节点会被换掉）。 */
function watchPlayer(box) {
  if (!P() || !P().subscribe) return null;
  let lastMode = P().mode ? P().mode() : '';
  const firstSource = P().source ? P().source() : { id: '', name: '整个曲库' };
  let lastSourceId = firstSource.id;
  let lastSourceName = firstSource.name;
  return P().subscribe(function () {
    if (!panel) return;
    const mode = (P() && P().mode) ? P().mode() : '';
    if (mode !== lastMode) {
      lastMode = mode;
      paintModes();
    }
    const source = (P() && P().source) ? P().source() : { id: '', name: '整个曲库' };
    if (source.id !== lastSourceId) {
      lastSourceId = source.id;
      if (panel._markCurrent) panel._markCurrent();
    }
    if (source.name !== lastSourceName) {
      lastSourceName = source.name;
      const label = box.querySelector('.mcard-src-trigger .mcard-src-name');
      if (label) label.textContent = source.name;
    }
  });
}

G.musicMenu = { open: open, close: close, isOpen: function () { return !!panel; } };
})(window.Garden);
