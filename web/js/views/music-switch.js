window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐卡歌单面板：点卡片右上角 ⋮ 弹出。
   · 标签条「最近歌单」仿浏览器标签页：固定宽、点旧标签原地高亮不挪位；最近 4 条，新来源追加、满了挤掉最旧；
   · 末尾小「＋」打开固定歌单清单（整个曲库 + 本地歌单 + 固定在线歌单，可搜索过滤）；
   · 标签下是面板正在查看的歌单曲目；切标签 / 点固定清单只换查看对象，不改播放队列、不打断当前播放，
     只有点曲目行或「播放全部」才用所看歌单起播；读歌单在 music-switch-source.js，本文件只管画与交互。 */
const { call } = G.api;
const P = () => G.musicPlayer;
const Prefs = () => G.musicPrefs;
const loadingId = () => (G.musicSwitchSource ? G.musicSwitchSource.loading() : null);
let box = null;           // 面板节点（挂进 .mcard）
let view = 'tabs';        // tabs = 最近歌单；all = 固定歌单清单
let allQuery = '', allPlaylists = null, allOnline = [], allLoading = false, allError = '', allItems = [], allSeq = 0;
let unsub = null, lastKey = '', lastBodyKey = null, preview = null, onOutside = null, onKey = null;
let find = null, trackQuery = '';
// preview = 面板正在查看但还没点播放的歌单 {id,name,temp,tracks}，find / trackQuery 为曲目搜索态；null = 跟随当前播放来源
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function mmss(value) {
  const sec = Math.max(0, Math.floor(value || 0));
  return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
}
function glyphOf(name) { return String(name || '?').replace(/[《》「」『』\s]/g, '')[0] || '♪'; }
function idOf(obj) { return String(obj && obj.id !== undefined ? obj.id : ''); }
function srcIdOf() { return idOf((P() && P().source()) || {}); }
function sameSource(a, b) { return idOf(a) === idOf(b) && !!a.temp === !!b.temp; }
/* 面板展示对象：有 preview 就看它（与播放解耦），否则跟随播放器当前来源。 */
function viewState() {
  const p = P(), live = p.source() || {}, snap = p.snapshot() || {};
  if (!preview) return { src: live, list: p.list() || [], activeIndex: snap.position - 1, playingHere: true };
  const same = sameSource(preview, live);
  return { src: { id: preview.id, name: preview.name, temp: !!preview.temp }, list: preview.tracks || [],
    activeIndex: same ? snap.position - 1 : -1, playingHere: same };
}
function activeId() { return preview ? preview.id : srcIdOf(); }
/* 标签条：最近列表 + 当前来源 + 正在查看的临时预览（都缺了补到末尾保可见）。 */
function recentsView() {
  const p = Prefs(), limit = (p && p.RECENT_LIMIT) || 4;
  const list = (p && p.recents ? p.recents() : []).slice();
  // 队列清空后（关掉正在播放的标签）来源回到空态，不再把「当前来源」补成标签
  const src = (P() && P().track && P().track() && P().source()) || null;
  if (src) {
    const id = idOf(src);
    if (!list.some((e) => e.id === id)) list.push({ id: id, name: src.name || (id ? '歌单' : '整个曲库'), temp: !!src.temp });
  }
  if (preview && !list.some((e) => e.id === preview.id)) list.push({ id: preview.id, name: preview.name, temp: !!preview.temp });
  return list.slice(-limit);
}
function close() {
  if (!box) return;
  const card = box.parentNode;
  if (unsub) { try { unsub(); } catch (err) { /* 退订失败不影响关窗 */ } unsub = null; }
  if (onOutside) document.removeEventListener('pointerdown', onOutside, true);
  if (onKey) document.removeEventListener('keydown', onKey, true);
  onOutside = onKey = null;
  if (box.parentNode) box.parentNode.removeChild(box);
  box = null; preview = null; find = null; trackQuery = '';
  const more = card && card.querySelector ? card.querySelector('.mcard-more') : null;
  if (more) { more.classList.remove('is-open'); more.setAttribute('aria-expanded', 'false'); }
}
/* 卡片上的 ⋮：临时来源时右上角亮小圆点，title 写清当前在放什么来源。 */
function syncMore(card) {
  if (!card || !card.querySelector || !P()) return;
  const more = card.querySelector('.mcard-more');
  if (!more) return;
  const src = P().source() || {};
  more.classList.toggle('is-temp', !!src.temp);
  more.title = '歌单（播放列表）· 当前：' + (src.name || '整个曲库') + (src.temp ? '（临时来源）' : '');
  more.setAttribute('aria-label', '歌单（播放列表）'); more.setAttribute('aria-haspopup', 'dialog');
  if (!more.hasAttribute('aria-expanded')) more.setAttribute('aria-expanded', 'false');
}
function shell() {
  const node = document.createElement('div');
  node.className = 'mcard-switch'; node.setAttribute('role', 'dialog'); node.setAttribute('aria-label', '歌单');
  node.innerHTML =
    '<div class="sw-head"><span class="sw-title">歌单</span><span class="sw-sub" aria-live="polite"></span></div>'
    + '<div class="sw-tabbar"><div class="sw-tablist" role="tablist" aria-label="最近歌单"></div>'
    + '<button type="button" class="sw-new" title="全部歌单" aria-label="全部歌单" aria-expanded="false">＋</button></div>'
    + '<div class="sw-body"></div>';
  return node;
}
function onFindChange(q) {
  trackQuery = q;
  if (!box || view !== 'tabs' || loadingId()) return;
  renderBody();
  const rows = box.querySelector('.sw-list');
  if (rows) rows.scrollTop = 0;
}
function wire() {
  box.querySelector('.sw-tablist').addEventListener('click', onTabClick);
  box.querySelector('.sw-new').addEventListener('click', function () {
    view = view === 'all' ? 'tabs' : 'all';
    if (view === 'all') reloadFixed();
    render();
  });
  box.querySelector('.sw-body').addEventListener('click', onBodyClick);
  find = G.musicTrackSearch ? G.musicTrackSearch.mount(box, {
    isTabs: function () { return view === 'tabs'; },
    onChange: onFindChange
  }) : null;
  box.addEventListener('input', function (e) {
    if (!e.target || !e.target.classList || !e.target.classList.contains('sw-search')) return;
    allQuery = e.target.value; fillFixed();
  });
  onOutside = function (e) {
    if (!box || box.contains(e.target)) return;
    if (e.target.closest && e.target.closest('.mcard-more')) return;   // ⋮ 自己 toggle
    close();
  };
  onKey = function (e) {
    if (e.isComposing || e.keyCode === 229) return;   // 输入法选字时的 Esc / 快捷键不算
    const key = String(e.key || '').toLowerCase();
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && key === 'f') {
      if (view === 'all') {
        const si = box.querySelector('.sw-search');
        if (!si) return;
        e.preventDefault(); e.stopPropagation(); si.focus(); si.select();
        return;
      }
      if (!find) return;
      e.preventDefault(); e.stopPropagation(); find.open();
      return;
    }
    if (e.key !== 'Escape') return;
    if (view === 'tabs' && find && find.isOpen()) { e.preventDefault(); e.stopPropagation(); find.close(); return; }
    e.stopPropagation(); close();
  };
  document.addEventListener('pointerdown', onOutside, true);
  document.addEventListener('keydown', onKey, true);
}
function open(card) {
  if (!card || !P()) return;
  if (box && box.parentNode === card) return;
  close();
  if (G.musicCardMenu && G.musicCardMenu.closeQueue) G.musicCardMenu.closeQueue();   // 与队列小窗同位
  box = shell();
  card.appendChild(box);
  view = 'tabs'; allQuery = ''; allPlaylists = null; allOnline = []; allLoading = false; allError = '';
  allItems = []; lastKey = ''; lastBodyKey = null; preview = null; find = null; trackQuery = '';
  const more = card.querySelector('.mcard-more');
  if (more) { more.classList.add('is-open'); more.setAttribute('aria-expanded', 'true'); }
  wire(); render();
  unsub = P().subscribe(function () { watch(); });
}
function toggle(card) {
  if (box && (!card || box.parentNode === card)) close();
  else open(card);
}
/* ---------------- 标签条（DOM 渲染与关闭逻辑在 views/music-switch-tabs.js） ---------------- */
function renderTabs() {
  if (!G.musicSwitchTabs) return;
  G.musicSwitchTabs.render(box, { entries: recentsView(), activeId: activeId(),
    viewAll: view === 'all', limit: (Prefs() && Prefs().RECENT_LIMIT) || 4 });
}
async function beginSwitch(entry) {
  if (!G.musicSwitchSource || loadingId() || !entry) return;
  if (entry.id === srcIdOf()) { preview = null; view = 'tabs'; render(); return; }
  if (find) find.reset();
  trackQuery = '';
  let result = null;
  try { result = await G.musicSwitchSource.switchTo(entry, function () { if (box) render(); }); } catch (err) { result = null; }
  if (!box) return;
  if (result) {
    preview = { id: idOf(result), name: result.name || entry.name, temp: !!result.temp, tracks: result.tracks || [] };
    view = 'tabs';
  }
  render();
}
function onTabClick(e) {
  const rm = e.target.closest('.sw-x');
  if (rm) {
    e.stopPropagation();
    const entry = recentsView().filter((x) => x.id === rm.dataset.remove)[0] || { id: rm.dataset.remove, name: '' };
    if (G.musicSwitchTabs) G.musicSwitchTabs.remove(entry, { onRemoved: function (id) {
      if (preview && preview.id === id) preview = null;
      render();
    } });
    return;
  }
  const tab = e.target.closest('.sw-tab');
  if (!tab || tab.classList.contains('is-active') || loadingId()) return;
  const entry = recentsView().filter((x) => x.id === tab.dataset.id)[0];
  if (!entry) return;
  view = 'tabs'; beginSwitch(entry);
}
/* ---------------- 面板主体 ---------------- */
function trackRow(t, i, active) {
  const row = el('button', 'sw-track' + (active ? ' is-active' : ''));
  row.type = 'button'; row.setAttribute('role', 'option'); row.setAttribute('aria-selected', active ? 'true' : 'false');
  row.dataset.i = String(i);
  const idx = el('span', 'sw-track-idx');
  if (active) idx.innerHTML = '<span class="eq"><i></i><i></i><i></i></span>';
  else idx.textContent = String(i + 1);
  const main = el('span', 'sw-track-main');
  main.appendChild(el('span', 'sw-track-title', t.title || '未知曲目'));
  main.appendChild(el('span', 'sw-track-artist', [t.artist, t.album].filter(Boolean).join(' · ') || '未知歌手'));
  row.appendChild(idx); row.appendChild(main);
  if (t.duration) row.appendChild(el('span', 'sw-track-dur', mmss(t.duration)));
  return row;
}
function renderLoading() {
  const body = box.querySelector('.sw-body');
  body.textContent = '';
  const wrap = el('div', 'sw-loading');
  wrap.appendChild(el('span', 'sw-spin')); wrap.appendChild(el('span', '', '正在读取歌单…'));
  body.appendChild(wrap);
}
function renderBody() {
  const body = box.querySelector('.sw-body'), state = viewState(), src = state.src || {}, list = state.list || [];
  const filtered = G.musicTrackFilter ? G.musicTrackFilter.filterTracks(list, trackQuery)
    : { items: list.map((track, index) => ({ track, index })), matched: list.length, total: list.length };
  if (find) find.setCount(filtered.matched, filtered.total);
  const bodyKey = idOf(src) + '|' + (preview ? 'preview' : 'live') + '|' + trackQuery;
  const keep = box.querySelector('.sw-list'), keepTop = keep && bodyKey === lastBodyKey ? keep.scrollTop : -1;
  body.textContent = '';
  const head = el('div', 'sw-headline'), meta = el('div', 'sw-plmeta'), cover = el('span', 'sw-cover');
  cover.setAttribute('aria-hidden', 'true'); cover.appendChild(el('span', '', glyphOf(src.name)));
  const nm = el('span', 'sw-plname');
  nm.appendChild(el('b', '', src.name || (src.id ? '歌单' : '整个曲库')));
  const isOnline = String(src.id || '').indexOf('online:') === 0;
  const sub = src.temp ? ' · 临时队列，不存为默认来源' : (isOnline ? ' · 在线歌单' : ' · 本地歌单');
  const counting = trackQuery.trim() && filtered.matched !== filtered.total;
  nm.appendChild(el('span', 'sw-plsub', (counting ? filtered.matched + ' / ' + filtered.total : list.length) + ' 首' + sub));
  meta.appendChild(cover); meta.appendChild(nm);
  const all = el('button', 'sw-playall', '▶ 播放全部');
  all.type = 'button'; all.setAttribute('aria-label', '播放全部');
  head.appendChild(meta); head.appendChild(all);
  const rows = el('div', 'sw-list');
  rows.setAttribute('role', 'listbox');
  if (!filtered.items.length) rows.appendChild(el('div', 'sw-empty', trackQuery.trim() ? '没有匹配的曲目' : '播放列表是空的'));
  filtered.items.forEach(function (entry) {
    rows.appendChild(trackRow(entry.track, entry.index, state.playingHere && entry.index === state.activeIndex));
  });
  body.appendChild(rows);
  /* 页脚在列表下方：顶部标签条、中间曲目、底部歌单名 + 播放全部，上下对重 */
  body.appendChild(head);
  lastBodyKey = bodyKey;
  if (keepTop >= 0) rows.scrollTop = keepTop;
  else scrollToActive(rows);
}
/* 只滚列表自己：拿 offsetTop 手算，不用 scrollIntoView（后者会把整页也带着滚）。 */
function scrollToActive(rows) {
  const on = rows.querySelector('.sw-track.is-active');
  if (!on) return;
  const top = on.offsetTop;
  if (top < rows.scrollTop) { rows.scrollTop = top; return; }
  if (top + on.offsetHeight > rows.scrollTop + rows.clientHeight) rows.scrollTop = top + on.offsetHeight - rows.clientHeight;
}
/* 用户显式点某首曲目 / 播放全部：才把所看歌单装进播放队列并起播。 */
function playView(index) {
  const p = P();
  if (!p) return;
  const state = viewState(), list = state.list || [];
  if (!list.length) return;
  if (!preview) { p.playAt(index); return; }
  const src = { id: state.src.id || '', name: state.src.name || '整个曲库' };
  if (state.src.temp) src.temp = true;
  preview = null;
  p.playList(list, index, src);
  render();
}
function onBodyClick(e) {
  if (!P()) return;
  if (e.target.closest('.sw-playall')) { playView(0); return; }
  const row = e.target.closest('.sw-track');
  if (row) { playView(Number(row.dataset.i)); return; }
  const fixed = e.target.closest('.sw-fixed');
  if (!fixed) return;
  const entry = allItems.filter((x) => x.id === fixed.dataset.id)[0];
  if (!entry) return;
  view = 'tabs'; beginSwitch(entry);
}
/* ---------------- 固定歌单清单（＋） ---------------- */
function loadAll(background) {
  const seq = ++allSeq;
  if (!background || allPlaylists === null) allLoading = true;
  allError = '';
  call('music_playlists', {}).then(function (data) {
    if (seq !== allSeq) return;
    allLoading = false;
    allPlaylists = (data && data.playlists) || [];
    allOnline = (data && data.online_playlists) || [];
  }).catch(function () {
    if (seq !== allSeq) return;
    allLoading = false;
    if (allPlaylists === null) allError = '歌单读取失败';
  }).then(function () { if (seq === allSeq && box && view === 'all') fillFixed(); });
}
function fixedRow(it, curId, recentIds) {
  const current = it.id === curId, selected = !current && preview && preview.id === it.id;
  const row = el('button', 'sw-fixed' + (current ? ' is-current' : (selected ? ' is-selected' : '')));
  row.type = 'button'; row.dataset.id = it.id;
  const cover = el('span', 'sw-cover');
  cover.setAttribute('aria-hidden', 'true'); cover.appendChild(el('span', '', glyphOf(it.name)));
  const main = el('span', 'sw-fixed-main');
  main.appendChild(el('span', 'sw-fixed-name', it.name));
  const recent = recentIds.indexOf(it.id) >= 0;
  main.appendChild(el('span', 'sw-fixed-sub', it.sub + (recent && !current ? ' · 最近播过' : '')));
  row.appendChild(cover); row.appendChild(main);
  row.appendChild(el('span', 'sw-fixed-badge', current ? '正在播放' : (selected ? '查看中' : '切换')));
  return row;
}
function fillFixed() {
  if (!box) return;
  const wrap = box.querySelector('.sw-fixed-list');
  if (!wrap) return;
  wrap.textContent = ''; allItems = [];
  if (allLoading && allPlaylists === null) {
    const load = el('div', 'sw-loading');
    load.appendChild(el('span', 'sw-spin')); load.appendChild(el('span', '', '读取中…'));
    wrap.appendChild(load); return;
  }
  if (allError) { wrap.appendChild(el('div', 'sw-empty', allError)); return; }
  const q = allQuery.trim().toLowerCase(), curId = srcIdOf();
  const recentIds = (Prefs().recents ? Prefs().recents() : []).map((e) => e.id);
  const onlineItems = (allOnline || []).map(function (p) {
    return { id: String(p.id), name: p.name || '在线歌单', sub: '在线歌单 · ' + (Number(p.track_count) || 0) + ' 首' };
  });
  /* 固定在线歌单排在本地歌单前面：本地歌单多时也不会被挤出固定清单首屏。 */
  const items = [{ id: '', name: '整个曲库', sub: '本地曲库全部曲目' }].concat(onlineItems,
    (allPlaylists || []).map(function (p) {
      const n = Array.isArray(p.tracks) ? p.tracks.length : 0;
      return { id: String(p.id), name: p.name || '未命名歌单', sub: n + ' 首' };
    }));
  items.forEach(function (it) {
    if (q && it.name.toLowerCase().indexOf(q) < 0) return;
    allItems.push({ id: it.id, name: it.name, temp: false });
    wrap.appendChild(fixedRow(it, curId, recentIds));
  });
  if (!allItems.length) wrap.appendChild(el('div', 'sw-empty', '没有匹配的固定歌单'));
  else if (!q && !allOnline.length) wrap.appendChild(el('div', 'sw-fixed-tip', '在在线页固定歌单后，会显示在这里'));
}
function reloadFixed() {
  if (allPlaylists === null) { if (!allLoading && !allError) loadAll(false); return; }
  loadAll(true);   // 已有一份清单时静默刷新，避免切歌单页后固定状态陈旧
}
function renderAll() {
  const body = box.querySelector('.sw-body');
  body.textContent = '';
  const input = document.createElement('input');
  input.className = 'sw-search'; input.type = 'text'; input.placeholder = '搜索固定歌单…';
  input.value = allQuery; input.setAttribute('aria-label', '搜索固定歌单');
  const listBox = el('div', 'sw-fixed-list');
  body.appendChild(input); body.appendChild(listBox);
  if (allPlaylists === null && !allLoading && !allError) loadAll(false);
  fillFixed();
}
function render() {
  if (!box || !box.parentNode || !P()) return;
  lastKey = currentKey();
  renderTabs();
  if (find) find.syncView();
  if (view === 'all') { renderAll(); return; }
  if (loadingId()) { renderLoading(); return; }
  renderBody();
}
/* 播放器每秒推好几次快照（timeupdate）；只有来源 / 曲目 / 播放态 / 队列长度真的变了才重画。 */
function currentKey() {
  const p = P();
  if (!p) return '';
  const snap = p.snapshot() || {}, src = p.source() || {}, list = p.list ? p.list() : [], t = snap.track || null;
  return [src.id, src.name, !!src.temp, snap.count, list.length, snap.position, snap.playing ? 1 : 0,
    t ? t.title : '', t ? t.artist : ''].join('|');
}
function watch() {
  if (!box) return;
  if (currentKey() !== lastKey) render();
}
G.musicSwitch = {
  open: open, close: close, toggle: toggle, syncMore: syncMore,
  isOpen: function () { return !!box; }
};
})(window.Garden);