window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐卡的右键菜单，自上而下三组：
   ① 卡片自己的两项（最上）：当前播放列表（贴在卡上的小窗，条目多了用滑轨滚）、
      打开音乐库（与拓展工具同一套 launch 链路，不新造通道）；
   ② 单曲操作（中间）—— 与音乐库「歌单里的歌曲」那套右键菜单完全同口径（收藏 /
      移动到歌单 / 重命名同步磁盘 / 在文件管理器中打开），只是从卡片里经 G.api.call
      打同一批 music_* 接口；在线曲目（online=true）多一项「下载到本地」（逻辑在
      views/music-card-online.js），收藏照常走收藏接口（后端支持在线 id），
      依赖本地文件的几项置灰并写明原因；
   ③ 删除（最底，danger）—— 同步删磁盘、不可逆，单独隔一行放最后。
   接口契约见 ext/music/music.js 与 app/api/calls/music.py，本文件不新增后端方法。 */

const { call } = G.api;
const { el, toast } = G.ui;
const P = () => G.musicPlayer;
const LIB_ENTRY = '/ext/music/';

let queueBox = null;        // 当前播放列表小窗
let queueOff = null;
let queueKey = null;
let queueFeed = null;       // 播放器订阅：跟着切歌换高亮
let queuePos = -1;

function track() {
  return P() ? P().track() : null;
}

function mmss(value) {
  const sec = Math.max(0, Math.round(value || 0));
  return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
}

/* ---------------- 当前播放列表 ---------------- */

function closeQueue() {
  if (!queueBox) return;
  const box = queueBox;
  queueBox = null;
  if (queueOff) document.removeEventListener('pointerdown', queueOff, true);
  if (queueKey) document.removeEventListener('keydown', queueKey, true);
  if (queueFeed) {
    try { queueFeed(); } catch (err) { /* 退订失败不影响关窗 */ }
    queueFeed = null;
  }
  queueOff = queueKey = null;
  queuePos = -1;
  if (box.parentNode) box.parentNode.removeChild(box);
}

/* 只滚列表本身：拿 offsetTop 手算，不用 scrollIntoView —— 后者会连页面
   一起滚，点开小窗时整页往上跳一截。 */
function scrollToCurrent(host) {
  const on = host.querySelector('.mcard-q-row.on');
  if (!on) return;
  const top = on.offsetTop;
  if (top < host.scrollTop) { host.scrollTop = top; return; }
  if (top + on.offsetHeight > host.scrollTop + host.clientHeight) {
    host.scrollTop = top + on.offsetHeight - host.clientHeight;
  }
}

function queueRow(t, i, curId) {
  const row = el('button', 'mcard-q-row' + (String(t.id) === curId ? ' on' : ''));
  row.type = 'button';
  row.dataset.i = String(i);
  row.appendChild(el('span', 'mcard-q-no', String(i + 1)));
  const main = el('span', 'mcard-q-main');
  main.appendChild(el('span', 'mcard-q-title', t.title || '未知曲目'));
  const sub = [t.artist, t.album].filter(Boolean).join(' · ');
  if (sub) main.appendChild(el('span', 'mcard-q-sub', sub));
  row.appendChild(main);
  if (t.duration) row.appendChild(el('span', 'mcard-q-dur', mmss(t.duration)));
  return row;
}

function paintQueue() {
  if (!queueBox || !P() || !P().list) return;
  const list = P().list();
  const cur = track();
  const curId = cur ? String(cur.id) : '';
  const host = queueBox.querySelector('.mcard-q-list');
  queueBox.querySelector('.mcard-q-count').textContent = list.length ? list.length + ' 首' : '';
  host.textContent = '';
  if (!list.length) {
    host.appendChild(el('div', 'mcard-q-empty', '播放列表是空的'));
    return;
  }
  list.forEach(function (t, i) { host.appendChild(queueRow(t, i, curId)); });
  scrollToCurrent(host);
}

function bindQueue(box) {
  box.querySelector('.mcard-q-list').onclick = function (e) {
    const row = e.target.closest('.mcard-q-row');
    if (!row || !P()) return;
    P().playAt(Number(row.dataset.i));
    paintQueue();
  };
  queueOff = function (e) {
    if (box.contains(e.target)) return;
    if (e.target.closest && e.target.closest('.mcard-more')) return;   // 三点 = 歌单面板入口，自己 toggle
    closeQueue();
  };
  queueKey = function (e) {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key !== 'Escape') return;
    if (G.ctxmenu && G.ctxmenu.isOpen && G.ctxmenu.isOpen()) return;   // 菜单在上层
    e.stopPropagation();
    closeQueue();
  };
  document.addEventListener('pointerdown', queueOff, true);
  document.addEventListener('keydown', queueKey, true);
  queuePos = P() ? P().snapshot().position : -1;
  /* timeupdate 每秒来好几次，位置没变就不重画，不然几百首的列表会被反复铺 */
  queueFeed = P().subscribe(function (snap) {
    if (!queueBox || snap.position === queuePos) return;
    queuePos = snap.position;
    paintQueue();
  });
}

function openQueue(card) {
  const wasOpen = !!queueBox;
  closeQueue();
  if (wasOpen || !card) return;             // 再点一次 = 收起
  if (G.musicSwitch) G.musicSwitch.close();   // 与歌单面板同一块位置，别叠在一起
  const box = el('div', 'mcard-panel mcard-queue');
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-label', '当前播放列表');
  box.innerHTML = '<div class="mcard-panel-h"><span>当前播放列表</span>'
    + '<span class="mcard-q-count"></span></div>'
    + '<div class="mcard-q-list" role="listbox" aria-label="曲目"></div>';
  card.appendChild(box);
  queueBox = box;
  paintQueue();
  bindQueue(box);
}

/* ---------------- 单曲操作（与音乐库同口径） ---------------- */

/* 菜单是「对着某一首」开的快照：label 和动作必须指向同一首。
   所以这里用传进来的 t，不在执行时改取当前曲 —— 菜单挂着时播完自动切了歌，
   label 写的仍是旧曲的收藏状态，若动作改指新曲，就会出现「点了取消收藏、结果
   给另一首加收藏」这种错位。快照语义至少保证「看到什么就动什么」。 */
const ONLINE_WHY = '在线歌曲还没下载到本地，先「下载到本地」';

function isOnline(t) {
  return !!(G.musicCardOnline && G.musicCardOnline.isOnline && G.musicCardOnline.isOnline(t));
}

function isBusy(t) {
  return !!(G.musicCardOnline && G.musicCardOnline.isBusy && G.musicCardOnline.isBusy(t));
}

function toggleFav(t) {
  if (!t || !G.musicCard || !G.musicCard.setFavorite) return;
  const next = !G.musicCard.isFavorite(t.id);
  G.musicCard.setFavorite(t.id, next);
  toast(next ? '已收藏到「收藏」歌单' : '已取消收藏');
}

/* 下载到本地：逻辑在 views/music-card-online.js（复用音乐库的 music_online_import），
   这里只挂入口；下载中置灰，避免重复点。 */
function downloadItem(t) {
  const busy = isBusy(t);
  return { icon: 'download', label: busy ? '正在下载到本地…' : '下载到本地', disabled: busy,
    why: '正在下载中，请稍候', run: function () {
      if (G.musicCardOnline) G.musicCardOnline.download(t);
    } };
}

function stemOf(t) {
  return String(t.title || t.rel || '').split(/[\\/]/).pop().replace(/\.[^.]+$/, '');
}

function rename(t) {
  if (!t) return;
  const input = el('input', 'mcard-dlg-input');
  input.type = 'text';
  input.value = t.title || stemOf(t);
  input.maxLength = 200;
  const wrap = el('div', 'ctxdlg-text');
  wrap.appendChild(input);
  const ui = G.ctxmenuDialog.open({
    title: '重命名歌曲',
    hint: '磁盘文件同步改名',
    okText: '保存',
    body: wrap,
    onOk: function (close) {
      const name = input.value.trim();
      if (!name) return;
      if (name === t.title) { close(); return; }
      call('music_track_rename', { id: t.id, name: name }).then(function () {
        close();
        if (P().updateTrack) P().updateTrack(t.id, { title: name });
        toast('已改名：文件与歌单引用同步完成');
      }).catch(function () { /* call() 已经提示失败原因 */ });
    }
  });
  /* 弹层默认把输入框里的 Esc 让给输入框（撤销这次编辑），这里没有「撤销」，
     所以自己接：Esc 关层，Enter 等同点保存。 */
  input.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); ui.close(); }
    else if (e.key === 'Enter') { e.preventDefault(); ui.okBtn.click(); }
  });
  input.focus();
  input.select();
}

function drop(t) {
  if (!t) return;
  const name = t.title || t.rel || '这首歌';
  const ui = G.ctxmenuDialog.open({
    title: '删除歌曲',
    okText: '删除',
    body: el('div', 'ctxdlg-text', '将删除《' + name + '》，本地文件一并删除，无法恢复。'),
    onOk: function (close) {
      call('music_track_delete', { id: t.id }).then(function () {
        close();
        if (P().dropTrack) P().dropTrack(t.id);
        toast('已删除：本地文件与歌单引用同步清理');
      }).catch(function () { /* call() 已经提示失败原因 */ });
    }
  });
  ui.okBtn.classList.remove('primary');
  ui.okBtn.classList.add('danger');
}

/* 定位文件：与音乐库右键同一接口（music_track_reveal），路径校验全在后端。
   成功不弹提示：文件管理器自己会浮出来，页面上再弹一条是多余噪音。 */
function reveal(t) {
  if (!t) return;
  call('music_track_reveal', { id: t.id })
    .catch(function () { /* call() 已经提示失败原因 */ });
}

/* ---------------- 移动到歌单 ---------------- */

function pickRow(icon, label, tag, cls) {
  const row = el('div', 'pick' + (cls ? ' ' + cls : ''));
  const pi = el('span', 'pi');
  G.icons.fill(pi, icon, 14);
  row.appendChild(pi);
  row.appendChild(el('span', 'pn', label));
  if (tag) row.appendChild(el('span', 'pm', tag));
  return row;
}

function submitMove(t, fromId, toId, close) {
  call('music_playlist_add', { id: toId, track_id: t.id }).then(function () {
    if (!fromId) return null;
    return call('music_playlist_remove', { id: fromId, track_id: t.id });
  }).then(function () {
    close();
    toast(fromId ? '已移动到歌单' : '已加入歌单');
  }).catch(function () { /* call() 已经提示失败原因 */ });
}

/* 曲库语境 = 加入；歌单语境 = 先加目标再摘来源（任一步失败都不会把歌弄丢）。
   收藏是自动归集：在收藏里进菜单时只做加入，不显示「从当前歌单移除」。 */
async function picker(t) {
  if (!t) return;
  let lists = [];
  try {
    const data = await call('music_playlists', {});
    lists = (data && data.playlists) || [];
  } catch (err) { return; }
  const src = P().source ? P().source() : { id: '' };
  let fromId = src.id || null;
  const home = fromId ? lists.filter(function (p) { return p.id === fromId; })[0] : null;
  if (home && home.fav) fromId = null;
  const box = el('div', 'mcard-pick');
  const ui = G.ctxmenuDialog.open({
    title: fromId ? '移动歌曲' : '加入歌单',
    hint: t.title || '',
    body: box
  });
  ui.okBtn.hidden = true;                 // 点行即生效，没有「确定」这一步
  if (fromId) {
    const remove = pickRow('minus', '从当前歌单移除', '', 'danger');
    remove.onclick = function () {
      call('music_playlist_remove', { id: fromId, track_id: t.id }).then(function () {
        ui.close();
        toast('已从歌单移除');
      }).catch(function () { /* call() 已经提示失败原因 */ });
    };
    box.appendChild(remove);
  }
  let shown = 0;
  lists.forEach(function (p) {
    if (p.id === fromId) return;
    if (fromId && p.fav) return;          // 移动语境不把收藏当目标
    const joined = (p.tracks || []).indexOf(t.id) >= 0;
    shown += 1;
    const row = pickRow(p.fav ? 'star' : 'list', p.name,
      joined ? '已在歌单' : (fromId ? '移动到此' : '加入'), joined ? 'off' : '');
    if (!joined) row.onclick = function () { submitMove(t, fromId, p.id, ui.close); };
    box.appendChild(row);
  });
  if (!shown) box.appendChild(el('div', 'ctxdlg-empty', '还没有歌单'));
}

/* ---------------- 打开音乐库 ---------------- */

/* 入口以 web/ext/index.json 为准，读不到才退回固定路径：
   换目录只改清单，不用回来改这里。launch 与拓展工具面板共用。 */
function openLibrary() {
  const go = function (entry) {
    if (G.toolbox && G.toolbox.launch) {
      G.toolbox.launch({ id: 'music', name: '音乐管理', entry: entry });
      return;
    }
    window.open(location.origin + entry, '_blank', 'noopener');
  };
  /* 扩展可能被整块摘掉：先探测入口再跳，别给用户开一个 404 标签页。 */
  const probe = function (entry) {
    fetch(entry, { method: 'HEAD', cache: 'no-store' }).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      go(entry);
    }).catch(function () { toast('音乐库没有安装'); });
  };
  fetch('/ext/index.json', { cache: 'no-store' }).then(function (res) {
    if (!res.ok) throw new Error('HTTP ' + res.status);
    return res.json();
  }).then(function (data) {
    const hit = ((data && data.tools) || []).filter(function (x) { return x && x.id === 'music'; })[0];
    probe((hit && hit.entry) || LIB_ENTRY);
  }).catch(function () { probe(LIB_ENTRY); });
}

/* ---------------- 菜单 ---------------- */

let staleFeed = null;       // 播放器订阅：菜单是「对着某一首」的快照，切歌即过期
let staleId = '';

/* 菜单挂着时播完自动切下一首，里面的 label / 动作都还指着旧曲。
   与其在执行时偷换目标（那会让 label 与动作指向不同的歌），不如让过期菜单自己消失，
   用户重新右键就是一份新快照。只在 id 真的变了才动手，timeupdate 4Hz 不会误关。 */
function watchStale() {
  if (staleFeed || !P() || !P().subscribe) return;
  staleId = track() ? String(track().id) : '';
  staleFeed = P().subscribe(function (snap) {
    const now = snap && snap.track ? String(snap.track.id) : '';
    if (now === staleId) return;
    staleId = now;
    if (G.ctxmenu && G.ctxmenu.isOpen()) G.ctxmenu.close();
  });
}

function menuItems(card) {
  const t = track();
  const why = '还没有在放的歌';
  const on = isOnline(t);
  const liked = !!(t && G.musicCard && G.musicCard.isFavorite(t.id));
  const localWhy = on ? ONLINE_WHY : why;
  /* 卡片自己的两项压在最上面：它们是「去哪儿」，跟下面「对这首歌做什么」不是一类；
     图标/行高/悬停与下面的单曲操作完全同构，不给额外强调色。 */
  const items = [
    { icon: 'list', label: '当前播放列表', run: function () { openQueue(card); } },
    { icon: 'mic', label: '打开音乐库', run: openLibrary },
    { sep: true }
  ];
  if (on) items.push(downloadItem(t));
  items.push(
    { icon: 'heart', label: liked ? '取消收藏歌曲' : '收藏歌曲', disabled: !t, why: why,
      run: function () { toggleFav(t); } },
    { icon: 'swap', label: '移动到歌单…', disabled: !t || on, why: localWhy,
      run: function () { picker(t); } },
    { icon: 'pencil', label: '重命名（同步本地文件）', disabled: !t || on, why: localWhy,
      run: function () { rename(t); } },
    { icon: 'folder', label: '在文件管理器中打开', disabled: !t || on, why: localWhy,
      run: function () { reveal(t); } },
    { sep: true },
    /* 删除不可逆，永远压在最底：跟单曲操作隔一道线，不会被顺手点到。 */
    { icon: 'trash', label: '删除歌曲（同步删除本地文件）', danger: true, disabled: !t || on, why: localWhy,
      run: function () { drop(t); } }
  );
  return items;
}

function bind(card) {
  if (!card || !G.ctxmenu) return;
  watchStale();
  G.ctxmenu.bind(card, function () { return { items: menuItems(card) }; });
}

G.musicCardMenu = { bind: bind, openQueue: openQueue, closeQueue: closeQueue };
})(window.Garden);
