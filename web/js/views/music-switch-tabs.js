window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐卡歌单面板的标签条（12-16 从 music-switch.js 拆出，那边已贴 400 行红线）：
   · render(box, opts)：重绘最近歌单标签（固定 128×28、保持横向滚动位置、高亮标签
     被挤出视野时挪回可见区），同步末尾「＋」与右侧计数；每个标签都带 ×，包括正在播放的那个；
   · remove(entry, hooks)：关标签。正在播放的来源被关掉时先让播放器 clear（停播、清队列、
     清播放存档与会话快照），此后不自动续播，等用户点别的歌单 / 曲目再播；
     只是预览或没在播的标签只移出最近列表。 */

const P = () => G.musicPlayer;
const Prefs = () => G.musicPrefs;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function idOf(obj) { return String(obj && obj.id !== undefined ? obj.id : ''); }
function toast(text) { if (G.ui && G.ui.toast) G.ui.toast(text); }

/* 正在播的来源 = 播放器当前来源与标签同 id，且队列里有在放的曲目（清空后不算）。 */
function isLiveEntry(entry) {
  const p = P();
  if (!p || !entry) return false;
  const src = p.source ? p.source() : null;
  if (!src || idOf(src) !== idOf(entry)) return false;
  return !!(p.track && p.track());
}

function tabEl(entry, active, live) {
  const btn = el('button', 'sw-tab' + (active ? ' is-active' : ''));
  btn.type = 'button'; btn.setAttribute('role', 'tab'); btn.setAttribute('aria-selected', active ? 'true' : 'false');
  btn.dataset.id = entry.id; btn.title = entry.name;
  btn.appendChild(el('span', 'sw-tab-name', entry.name));
  if (entry.temp || entry.id.indexOf('online:') === 0) btn.appendChild(el('span', 'sw-tag', entry.id === 'online' ? '搜索' : '在线'));
  const x = el('span', 'sw-x', '×');
  x.setAttribute('role', 'button');
  x.title = live ? '关闭标签并停止播放' : '从最近列表移除';
  x.setAttribute('aria-label', x.title + '：' + entry.name);
  x.dataset.remove = entry.id; btn.appendChild(x);
  return btn;
}

/* 重绘后标签条不跳动：保持原滚动位置；高亮标签被挤出视野时只把它挪回可见区。 */
function render(box, opts) {
  const wrap = box.querySelector('.sw-tablist'), entries = opts.entries || [], keep = wrap.scrollLeft;
  wrap.textContent = '';
  entries.forEach(function (entry) { wrap.appendChild(tabEl(entry, entry.id === opts.activeId, isLiveEntry(entry))); });
  wrap.scrollLeft = keep;
  const cur = wrap.querySelector('.sw-tab.is-active');
  if (cur) {
    const tl = wrap.getBoundingClientRect(), tr = cur.getBoundingClientRect();
    if (tr.left < tl.left) wrap.scrollLeft -= (tl.left - tr.left);
    else if (tr.right > tl.right) wrap.scrollLeft += (tr.right - tl.right);
  }
  const add = box.querySelector('.sw-new'), sub = box.querySelector('.sw-sub');
  add.classList.toggle('is-active', !!opts.viewAll);
  add.setAttribute('aria-expanded', opts.viewAll ? 'true' : 'false');
  if (sub) sub.textContent = entries.length + ' / ' + opts.limit;
}

/* 关一个标签：播放中的来源被关掉 → 停播并清空队列 / 存档，等用户点别的再播。 */
async function remove(entry, hooks) {
  if (!entry) return;
  const p = P(), prefs = Prefs(), live = isLiveEntry(entry);
  if (live) {
    if (!p || !p.clear) { toast('播放器不支持停止播放，标签先留着'); return; }
    const src = p.source() || {};
    try { await p.clear({ id: idOf(src), temp: !!src.temp }); }
    catch (err) { toast('播放器未响应，标签先留着'); return; }
  }
  if (prefs && prefs.removeRecent) prefs.removeRecent(entry.id);
  if (hooks && hooks.onRemoved) hooks.onRemoved(entry.id);
  toast(live ? '已关闭标签并停止播放' : '已从最近列表移除（不影响正在播放）');
}

G.musicSwitchTabs = { render: render, remove: remove, tabEl: tabEl };
})(window.Garden);