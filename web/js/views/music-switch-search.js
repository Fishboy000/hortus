window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 歌单面板内的曲目搜索（12-16）：默认隐藏，Ctrl+F 唤起。
   复用口径：① 音乐曲库搜索 MusicService.tracks 的匹配字段（歌名 / 歌手 / 专辑）；
   ② 软件总搜索 app/core/search_text 的归一化（NFKC、去零宽、压空白、小写）与多词 AND；
   严格命中为空时再走 3 字以上的按序近似（覆盖 ≥ 0.75），与主搜索同一套降级思路。
   节点搜索索引不收录曲目，所以这里是同一口径的本地实现，不复制节点搜索 UI。 */

const ZERO = /[\u200b\ufeff]/g;
const WS = /\s+/g;
const NOISE = /[\s\-_·•]+/g;

function norm(value) {
  const s = String(value === undefined || value === null ? '' : value);
  return (s.normalize ? s.normalize('NFKC') : s).replace(ZERO, '').replace(WS, ' ').trim().toLowerCase();
}

function compact(value) { return norm(value).replace(NOISE, ''); }

function inOrder(key, hay) {
  let pos = 0;
  for (let i = 0; i < key.length; i += 1) {
    const ch = key[i];
    if (hay.indexOf(ch) < 0) continue;
    const at = hay.indexOf(ch, pos);
    if (at < 0) return false;
    pos = at + 1;
  }
  return true;
}

function fuzzyHit(track, query) {
  const key = compact(query);
  if (key.length < 3) return false;
  const hay = compact([track && track.title, track && track.artist, track && track.album].filter(Boolean).join(' '));
  if (!inOrder(key, hay)) return false;
  let hit = 0;
  for (let i = 0; i < key.length; i += 1) if (hay.indexOf(key[i]) >= 0) hit += 1;
  return hit / key.length >= 0.75;
}

function strictHit(track, terms) {
  const hay = norm([track && track.title, track && track.artist, track && track.album].filter(Boolean).join(' '));
  const packed = compact(hay);
  return terms.every((term) => hay.indexOf(term) >= 0 || packed.indexOf(term) >= 0);
}

/* 返回 [{track, index}]，index 是原列表下标：过滤后点击 / 顺序播放仍对得上原始队列。 */
function filterTracks(list, query) {
  const arr = Array.isArray(list) ? list : [];
  const all = arr.map((track, index) => ({ track, index }));
  const q = norm(query);
  const terms = q.split(' ').filter(Boolean);
  if (!terms.length) return { items: all, matched: arr.length, total: arr.length };
  let hits = all.filter((entry) => strictHit(entry.track, terms));
  if (!hits.length) hits = all.filter((entry) => fuzzyHit(entry.track, q));
  return { items: hits, matched: hits.length, total: arr.length };
}

/* 曲目搜索条：插在标签条与 .sw-body 之间，默认 hidden。 */
function buildBar(box) {
  const wrap = document.createElement('div');
  wrap.className = 'sw-find'; wrap.hidden = true;
  const input = document.createElement('input');
  input.className = 'sw-find-input'; input.type = 'text';
  input.placeholder = '搜索当前歌单：歌名 / 歌手 / 专辑';
  input.setAttribute('aria-label', '搜索当前歌单');
  const count = document.createElement('span'); count.className = 'sw-find-count';
  const close = document.createElement('button');
  close.type = 'button'; close.className = 'sw-find-close'; close.textContent = '×'; close.title = '关闭搜索';
  close.setAttribute('aria-label', '关闭搜索');
  wrap.appendChild(input); wrap.appendChild(count); wrap.appendChild(close);
  box.insertBefore(wrap, box.querySelector('.sw-body'));
  return { wrap, input, count, close };
}

function mount(box, hooks) {
  const parts = buildBar(box), wrap = parts.wrap, input = parts.input, count = parts.count;
  let openState = false, query = '';
  input.addEventListener('input', () => { query = input.value; if (hooks.onChange) hooks.onChange(query); });
  const api = {
    open() { openState = true; wrap.hidden = !hooks.isTabs(); input.focus(); input.select(); },
    close() {
      openState = false; wrap.hidden = true;
      const had = !!query; query = ''; input.value = ''; count.textContent = '';
      if (had && hooks.onChange) hooks.onChange('');
    },
    reset() { openState = false; wrap.hidden = true; query = ''; input.value = ''; count.textContent = ''; },
    syncView() { wrap.hidden = !(openState && hooks.isTabs()); },
    isOpen() { return openState; },
    query() { return query; },
    setCount(matched, total) { count.textContent = query.trim() ? (matched + ' / ' + total) : ''; }
  };
  parts.close.addEventListener('click', () => api.close());
  return api;
}

G.musicTrackFilter = { norm, compact, filterTracks };
G.musicTrackSearch = { mount };
})(window.Garden);