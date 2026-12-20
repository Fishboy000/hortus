window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 播放器的「记」：localStorage 与后端 ui_state 的读写都收在这里。
   本文件不碰 audio、不建引擎，music-player.js 因此只需管主从与命令分发。

   在线试听是临时来源：它照实写进 STATE_KEY（当次队列是什么就记什么），
   但 SOURCE_KEY 只认用户自己选的本地来源。两者混成一个值的话，一次在线
   试听就会把「我的歌单」顶掉，重启后来源看起来就「变回默认」了。

   12-16 起另有三把键（歌单面板 + 重启续播）：
     SESSION_KEY —— 当次在线会话快照（来源 + 精简队列 + 下标 + 进度 + 播放意图）。
       私有模式下重启 localStorage 是空的，靠它把在线歌单 / 在线搜索原样装回（暂停在原处）；
     SEARCH_KEY  —— 最后一次在线搜索的结果队列（搜索结果没法按 id 重放，切回「在线搜索」标签用）；
     RECENT_KEY  —— 最近歌单（标签条；浏览器标签语义：默认 4 条，点旧标签只高亮不挪位）。 */

const Engine = G.MusicEngine;
if (!Engine) return;

const QUEUE_KEY = 'dg-music-shared-queue-v1';
const STATE_KEY = 'dg-music-shared-state-v1';
const MODE_KEY = 'dg-music-mode', SOURCE_KEY = 'dg-music-source', VOLUME_KEY = 'dg-music-volume';
const PLAYBACK_KEY = 'dg-music-playback';
const SESSION_KEY = 'dg-music-online-session-v1';
const SEARCH_KEY = 'dg-music-online-search-v1';
const ONLINE_CACHE_KEY = 'dg-music-online-cache-v1';
const ONLINE_CACHE_LIMIT = 8;
const ONLINE_CACHE_TRACKS = 2000;
const ONLINE_CACHE_CHARS = 2 * 1024 * 1024;
const RECENT_KEY = 'dg-music-recent-v1';
const RECENT_LIMIT = 4;
const SAVE_EVERY_MS = 15000;
const MODES = Engine.MODES;
const BACKEND_KEYS = [MODE_KEY, SOURCE_KEY, VOLUME_KEY, PLAYBACK_KEY, SESSION_KEY, SEARCH_KEY, RECENT_KEY];

let savedAt = 0, backendTimer = 0, backendPatch = {};
/* 本地来源 = 用户选的、重启后还能照着重拉的来源（整个曲库 / 本地歌单）。 */
let lastLocalSource = { id: '', name: '整个曲库' };

function lsGet(key) {
  try { return localStorage.getItem(key); } catch (err) { return null; }
}
function lsSet(key, value) {
  try { localStorage.setItem(key, value); } catch (err) { /* 隐私模式照常跑 */ }
}
function readJSON(key, fallback) {
  const raw = lsGet(key);
  if (raw !== null) {
    try { return JSON.parse(raw); } catch (err) { return fallback; }
  }
  if (G.persist && G.persist.readJSON) {
    try { return G.persist.readJSON(key, fallback); } catch (err) { return fallback; }
  }
  return fallback;
}
function writeJSON(key, value) { lsSet(key, JSON.stringify(value)); }
function flushBackend() {
  if (!Object.keys(backendPatch).length) return;
  const patch = backendPatch;
  backendPatch = {};
  fetch('/api/ui_state_set', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ patch: patch }) }).catch(() => {});
}
function persistSet(key, value) {
  lsSet(key, typeof value === 'string' ? value : JSON.stringify(value));
  if (G.persist && G.persist.set) G.persist.set(key, value);
  else {
    backendPatch[key] = value;
    if (!backendTimer) backendTimer = setTimeout(() => { backendTimer = 0; flushBackend(); }, 800);
  }
}

function isTemp(source) { return !!(source && source.temp); }
function localSource() { return lastLocalSource; }

/* 后端偏好只在「本地没有」时补：私有模式下 localStorage 每次启动都是空的。 */
async function loadBackendPrefs() {
  try {
    const res = await fetch('/api/ui_state_get', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}'
    });
    const payload = await res.json();
    const data = payload && payload.ok ? payload.data : null;
    if (!data) return;
    BACKEND_KEYS.forEach((key) => {
      if (lsGet(key) === null && data[key] !== undefined) lsSet(key, typeof data[key] === 'string' ? data[key] : JSON.stringify(data[key]));
    });
  } catch (err) { /* 后端未就绪时只用本地状态 */ }
}

/* 读一份完整存档 → 播放器缓存（队列 / 来源 / 模式 / 音量 / 上次那首）。 */
function readShared() {
  const q = readJSON(QUEUE_KEY, null);
  const s = readJSON(STATE_KEY, null) || readJSON(PLAYBACK_KEY, null) || {};
  const queue = q && Array.isArray(q.queue) ? q.queue : [];
  let index = q && Number.isInteger(q.index) ? q.index : -1;
  if (s.trackId) {
    const savedIndex = queue.findIndex((t) => String(t.id) === String(s.trackId));
    if (savedIndex >= 0) index = savedIndex;
  }
  const savedLocal = readJSON(SOURCE_KEY, null);
  const local = savedLocal && typeof savedLocal === 'object' && !isTemp(savedLocal) ? savedLocal : null;
  lastLocalSource = local
    ? { id: local.id || '', name: local.name || '整个曲库' }
    : { id: '', name: '整个曲库' };
  const source = s.source || local || { id: '', name: '整个曲库' };
  const savedMode = readJSON(MODE_KEY, 'order');
  const mode = MODES.indexOf(s.mode) >= 0 ? s.mode : (MODES.indexOf(savedMode) >= 0 ? savedMode : 'order');
  const volume = Number(s.volume);
  return {
    queue: queue,
    index: index,
    source: source && typeof source === 'object' ? source : { id: '', name: '整个曲库' },
    mode: mode,
    volume: isFinite(volume) ? Math.max(0, Math.min(1, volume)) : 0.64,
    intent: s.intent !== undefined ? !!s.intent : !!s.playing,
    /* 队列丢了（重启后 localStorage 是空的）还能定位「上次放的是哪首」。 */
    archived: s.trackId ? s : null,
    snapshot: {
      track: queue[index] || null, playing: false,
      time: Number(s.position) || 0, duration: (queue[index] && queue[index].duration) || 0,
      mode: mode, volume: isFinite(volume) ? volume : 0.64,
      position: index + 1, count: queue.length
    }
  };
}

function saveQueue(engine) {
  if (!engine) return;
  writeJSON(QUEUE_KEY, { queue: engine.list(), index: engine.index });
}

/* 在线会话快照只留播放要用的字段：封面 / 相对路径那些重字段不进 ui_state。 */
function slimTrack(t) {
  const o = { id: t.id, title: t.title || '', artist: t.artist || '', duration: Number(t.duration) || 0 };
  if (t.album) o.album = t.album;
  if (t.online) o.online = true;
  return o;
}
function buildSession(engine, position) {
  return {
    source: { id: engine.source.id || '', name: engine.source.name || '在线试听', temp: true },
    queue: engine.list().map(slimTrack), index: engine.index,
    position: Math.round(position || 0), intent: !!engine.intent, at: Date.now()
  };
}
/* 读快照：校验来源仍是临时来源、队列非空，坏数据当没有。 */
function readSession() {
  const s = readJSON(SESSION_KEY, null);
  if (!s || typeof s !== 'object' || !isTemp(s.source) || !Array.isArray(s.queue)) return null;
  const queue = s.queue.filter((t) => t && t.id);
  if (!queue.length) return null;
  return {
    source: s.source, queue: queue,
    index: Math.max(0, Math.min(Number(s.index) || 0, queue.length - 1)),
    position: Math.max(0, Number(s.position) || 0), intent: !!s.intent
  };
}

/* 最近歌单：{id, name, temp}；id 为 '' 表示整个曲库，'online' 表示在线搜索。
   online:<id> 既可能是临时试听也可能是已固定歌单（默认来源），所以 temp 只认存档标记；
   仅「在线搜索」这个 id 永远是临时来源。 */
function cleanRecent(list) {
  const out = [];
  (Array.isArray(list) ? list : []).forEach((e) => {
    if (!e || typeof e !== 'object' || typeof e.id !== 'string') return;
    if (out.some((x) => x.id === e.id)) return;
    const temp = e.temp === true || e.id === 'online';
    out.push({ id: e.id, name: e.name || (e.id ? '歌单' : '整个曲库'), temp: temp });
  });
  return out.slice(-RECENT_LIMIT);
}
function recents() { return cleanRecent(readJSON(RECENT_KEY, [])); }
/* 浏览器标签语义：已在列表里的只更新名字、不挪位；新来源追加到末尾，满了挤掉最旧。 */
function touchRecent(src) {
  if (!src || typeof src !== 'object') return;
  const id = String(src.id === undefined ? '' : src.id);
  const name = src.name || (id ? '歌单' : '整个曲库');
  const list = recents();
  const at = list.findIndex((e) => e.id === id);
  if (at >= 0) {
    if (list[at].name === name && list[at].temp === !!src.temp) return;
    list[at] = { id: id, name: name, temp: !!src.temp };
  } else list.push({ id: id, name: name, temp: !!src.temp });
  persistSet(RECENT_KEY, list.slice(-RECENT_LIMIT));
}
function removeRecent(id) {
  const sid = String(id === undefined ? '' : id);
  persistSet(RECENT_KEY, recents().filter((e) => e.id !== sid));
}

/* 最后一次在线搜索队列：搜索结果没法按 id 重放，切回「在线搜索」标签靠这份。 */
function rememberSearch(queue) {
  const list = (Array.isArray(queue) ? queue : [])
    .map((t) => (t && typeof t === 'object' ? slimTrack(t) : null))
    .filter((t) => t && t.id);
  if (!list.length) return;
  persistSet(SEARCH_KEY, { name: '在线搜索', queue: list, at: Date.now() });
}
function readSearch() {
  const s = readJSON(SEARCH_KEY, null);
  if (!s || typeof s !== 'object' || !Array.isArray(s.queue)) return [];
  return s.queue.filter((t) => t && t.id);
}

/* 在线歌单详情本地快照：临时在线歌单的「本地优先」缓存，切标签秒开，后台再刷新。
   每张歌单只留播放字段，最多 8 张；写入失败（配额满 / 隐私模式）静默当没有。 */
function cacheTrack(t) {
  if (!t || typeof t !== 'object') return null;
  const id = String(t.id || t.online_id || '');
  if (!id) return null;
  const o = { id: id, title: t.title || '', artist: t.artist || '', duration: Number(t.duration) || 0, online: true };
  if (t.album) o.album = t.album;
  return o;
}
function readOnlineCache(ident) {
  const sid = String(ident || '');
  if (sid.indexOf('online:') !== 0) return null;
  const all = readJSON(ONLINE_CACHE_KEY, null);
  const e = all && typeof all === 'object' && !Array.isArray(all) ? all[sid] : null;
  if (e && typeof e === 'object' && Array.isArray(e.tracks)) {
    const tracks = e.tracks.map(cacheTrack).filter(Boolean).slice(0, ONLINE_CACHE_TRACKS);
    if (tracks.length) return { id: sid, name: e.name || '在线歌单', tracks: tracks, at: Number(e.at) || 0 };
  }
  /* 老版本存档只有当次在线会话、还没有新缓存键：同来源且队列非空时先拿它秒开，
     at 记 0 表示需要后台校验更新，下次刷新后就会写进正式缓存。 */
  const session = readSession();
  if (!session || session.source.id !== sid) return null;
  const tracks = session.queue.map(cacheTrack).filter(Boolean).slice(0, ONLINE_CACHE_TRACKS);
  if (!tracks.length) return null;
  return { id: sid, name: session.source.name || '在线歌单', tracks: tracks, at: 0 };
}
/* LRU 再叠一道字符预算：8 张 2000 首的完整条目可能挤爆 localStorage，
   超预算时从最旧的删，刚写入的那张不删（即便它自己就超预算）。 */
function trimOnlineCache(all, keepId) {
  const keys = Object.keys(all).sort((a, b) =>
    (Number(all[b] && all[b].at) || 0) - (Number(all[a] && all[a].at) || 0));
  while (keys.length > ONLINE_CACHE_LIMIT) delete all[keys.pop()];
  let text = '';
  try { text = JSON.stringify(all); } catch (err) { return; }
  while (keys.length > 1 && text.length > ONLINE_CACHE_CHARS) {
    const drop = keys.slice().reverse().find((k) => k !== keepId);
    if (!drop) break;
    delete all[drop];
    keys.splice(keys.indexOf(drop), 1);
    try { text = JSON.stringify(all); } catch (err) { return; }
  }
}
function saveOnlineCache(ident, name, tracks) {
  const sid = String(ident || '');
  if (sid.indexOf('online:') !== 0) return;
  const list = (Array.isArray(tracks) ? tracks : []).map(cacheTrack).filter(Boolean).slice(0, ONLINE_CACHE_TRACKS);
  if (!list.length) return;
  const raw = readJSON(ONLINE_CACHE_KEY, null);
  const all = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  const old = all[sid] && typeof all[sid] === 'object' ? all[sid] : {};
  /* 同毫秒连续写入时也保证刚保存的这条排最新，LRU 不会反而把它挤掉。 */
  let at = Date.now();
  Object.keys(all).forEach((k) => {
    if (k !== sid && all[k] && Number(all[k].at) >= at) at = Number(all[k].at) + 1;
  });
  all[sid] = { name: name || old.name || '在线歌单', tracks: list, at: at };
  trimOnlineCache(all, sid);
  writeJSON(ONLINE_CACHE_KEY, all);
}

function saveShared(engine, force) {
  if (!engine) return;
  const now = Date.now();
  if (!force && now - savedAt < SAVE_EVERY_MS) return;
  savedAt = now;
  const snap = engine.snapshot();
  const track = snap.track;
  const state = {
    source: engine.source, trackId: track ? track.id : '', position: snap.time,
    intent: engine.intent, mode: engine.mode, volume: snap.volume
  };
  /* 在线试听只写进播放存档（trackId / position），不顶替「用户选的来源」：
     下次重启先照 SOURCE_KEY 回到本地来源，而不是记住一个搜出来的临时队列。
     空队列（显式 clear 后的中性来源）不更新默认来源，免得把用户原本选的来源冲掉。 */
  if (track && !isTemp(engine.source)) {
    lastLocalSource = { id: engine.source.id || '', name: engine.source.name || '整个曲库' };
  }
  /* 空队列不写播放存档：启动还没装曲就退出（关窗 / 让位）时写一笔空会把上次的记录冲掉。 */
  if (track) {
    writeJSON(STATE_KEY, state);
    persistSet(PLAYBACK_KEY, state);
    /* 临时来源：写在线会话快照（重启续播）；本地来源：清掉快照，别让旧在线队列再冒出来。 */
    persistSet(SESSION_KEY, isTemp(engine.source) ? buildSession(engine, snap.time) : null);
    touchRecent(engine.source);
  }
  persistSet(SOURCE_KEY, localSource());
  persistSet(MODE_KEY, engine.mode);
  persistSet(VOLUME_KEY, String(snap.volume));
}

/* 显式关闭正在播放的歌单标签：队列 / 播放状态 / 在线会话一起清掉，下次打开卡片或重启
   不会又把这个来源装回来（saveShared 的「空队列不写存档」只防启动时把旧记录冲掉）。
   被关的是本地默认来源时顺手把默认来源回落整个曲库；临时在线来源不动本地默认来源。 */
function clearPlayback(source) {
  writeJSON(QUEUE_KEY, { queue: [], index: -1 });
  writeJSON(STATE_KEY, null);
  persistSet(PLAYBACK_KEY, null);
  persistSet(SESSION_KEY, null);
  const src = source || {};
  if (!src.temp && String(src.id || '') === String(lastLocalSource.id || '')) {
    lastLocalSource = { id: '', name: '整个曲库' };
    persistSet(SOURCE_KEY, lastLocalSource);
  }
}

G.musicPrefs = {
  QUEUE_KEY: QUEUE_KEY, STATE_KEY: STATE_KEY, MODE_KEY: MODE_KEY,
  SESSION_KEY: SESSION_KEY, SEARCH_KEY: SEARCH_KEY, RECENT_KEY: RECENT_KEY, RECENT_LIMIT: RECENT_LIMIT,
  readShared: readShared, saveQueue: saveQueue, saveShared: saveShared,
  clearPlayback: clearPlayback,
  loadBackendPrefs: loadBackendPrefs, localSource: localSource, isTemp: isTemp,
  readJSON: readJSON, readSession: readSession, readSearch: readSearch,
  rememberSearch: rememberSearch, recents: recents, removeRecent: removeRecent,
  readOnlineCache: readOnlineCache, saveOnlineCache: saveOnlineCache
};
})(window.Garden);