window.Garden = window.Garden || {};
(function (G) {
'use strict';

const Engine = G.MusicEngine;
const Prefs = G.musicPrefs;
if (!Engine || !Prefs) return;

const CHANNEL = 'dg-music-player-v1';
const LOCK = 'dg-music-player-lock-v1';
const STATE_KEY = Prefs.STATE_KEY;
const COMMAND_KEY = 'dg-music-player-command-v1';
const MODES = Engine.MODES, MODE_LABEL = Engine.MODE_LABEL;

let clientId = Math.random().toString(36).slice(2) + Date.now().toString(36);
let channel = null;
let engine = null;
let leader = false;
let initialized = false;
let releaseLock = null;
let pollTimer = 0;
let prefsP = null;          // 后端偏好读完的承诺：没读完不选主，见 becomeLeader
let pending = new Map();
let listeners = [];
let cache = {
  queue: [], index: -1, source: { id: '', name: '整个曲库' }, mode: 'order', volume: 0.64, intent: false,
  snapshot: { track: null, playing: false, time: 0, duration: 0, mode: 'order', volume: 0.64, position: 0, count: 0 }
};
function media() { return G.MusicMedia; }
function mediaSync(snap, force) { if (media()) media().sync(snap, force); }
function mediaBind() { if (media()) media().bind(dispatch, () => cache.snapshot); }
function mediaClear() { if (media()) media().clear(); }
function lsSet(key, value) {
  try { localStorage.setItem(key, value); } catch (err) { /* 隐私模式照常跑 */ }
}
function emit() {
  const snap = cache.snapshot;
  listeners.slice().forEach((fn) => { try { fn(snap); } catch (err) { /* 一个订阅者不影响其它 */ } });
}
function snapshot() { return cache.snapshot; }
function subscribe(fn) {
  listeners.push(fn);
  fn(snapshot());
  return function () {
    const i = listeners.indexOf(fn);
    if (i >= 0) listeners.splice(i, 1);
  };
}
function send(message) {
  if (channel) channel.postMessage(message);
  else lsSet(COMMAND_KEY, JSON.stringify(message));
}
function broadcast(includeQueue) {
  if (!leader || !engine) return;
  const snap = engine.snapshot();
  Object.assign(cache, {
    snapshot: snap, queue: engine.list(), index: engine.index,
    source: engine.source, mode: engine.mode, intent: engine.intent, volume: snap.volume
  });
  send({
    type: 'state', from: clientId, snapshot: snap,
    queue: includeQueue ? cache.queue : undefined,
    source: cache.source, mode: cache.mode, volume: cache.volume, intent: cache.intent
  });
  mediaSync(snap, includeQueue);
  emit();
}
function notice(message, id, relay) {
  /* 提示跟着广播走：leader 常在另一个窗口（桌面主窗口常驻），只派发给 leader 那个
     window 的话，用户眼前这一页既没提示、也不会把坏曲目标灰。 */
  if (relay) send({ type: 'notice', from: clientId, message: message, id: id || '' });
  if (G.ui && G.ui.toast) G.ui.toast(message);
  window.dispatchEvent(new CustomEvent('garden:music-notice', { detail: { message: message, id: id || '' } }));
}
function engineEvent(event) {
  if (event.type === 'notice') { notice(event.message, event.id, true); return; }
  if (event.type === 'queue') { Prefs.saveQueue(engine); Prefs.saveShared(engine, true); }
  if (event.type === 'save') Prefs.saveShared(engine, true);
  if (event.type === 'change') Prefs.saveShared(engine, false);
  broadcast(event.type === 'queue');
}

/* 私有模式重启：localStorage 是空的，队列只能靠后端 ui_state 里的在线会话快照装回来。
   装回后保持暂停（play 由 resume 决定），等用户点播放或桌宠唤出再从上次位置接着放。 */
function sessionCache(base) {
  const sess = Prefs.readSession ? Prefs.readSession() : null;
  if (!sess) return null;
  const track = sess.queue[sess.index];
  return Object.assign({}, base, {
    queue: sess.queue, index: sess.index, source: sess.source, intent: !!sess.intent,
    snapshot: { track: track, playing: false, time: sess.position, duration: (track && track.duration) || 0,
      mode: base.mode, volume: base.volume, position: sess.index + 1, count: sess.queue.length }
  });
}

async function becomeLeader(resume) {
  if (leader) return;
  /* 私有模式下 localStorage 每次启动都是空的，偏好只能从后端 ui_state 回来。
     等它到齐再建引擎：否则引擎按默认模式 / 音量建好，存档里的那套再也套不上。 */
  await prefsP;
  if (!cache.queue.length) {
    const base = Prefs.readShared();
    cache = base.queue.length ? base : (sessionCache(base) || base);
  }
  leader = true;
  const audio = document.createElement('audio');
  document.body.appendChild(audio);
  engine = new Engine(audio, engineEvent);
  engine.mode = cache.mode;
  engine.volume = cache.volume;
  audio.volume = cache.volume;
  if (cache.queue.length) {
    engine.load(cache.queue, cache.index, cache.source, {
      play: !!(resume && cache.intent), position: cache.snapshot.time, intent: cache.intent
    });
  } else engine.source = cache.source;   // 空队列不装曲也不存档，别把存档冲成空
  mediaBind();
  broadcast(true);
  pending.forEach((item, id) => {
    Promise.resolve(execute(item.command, item.payload)).then((result) => {
      item.resolve(result);
      pending.delete(id);
    }).catch((err) => { item.reject(err); pending.delete(id); });
  });
}
function loseLeader() {
  if (!leader) return;
  Prefs.saveShared(engine, true);
  leader = false;
  mediaClear();
  if (engine) engine.destroy();
  engine = null;
}

function acquire(resume) {
  if (leader || !navigator.locks || !navigator.locks.request) return;
  try {
    navigator.locks.request(LOCK, { ifAvailable: true }, (lock) => {
      if (!lock) return;
      becomeLeader(resume);
      return new Promise((resolve) => { releaseLock = resolve; });
    }).catch(() => {});
  } catch (err) { /* 无锁时不开音频，避免两个页面同时播放 */ }
}

function execute(command, payload) {
  if (!engine) return false;
  const p = payload || {};
  if (command === 'replaceQueue') {
    engine.load(p.queue, p.index, p.source, { play: !!p.play, position: p.position || 0, intent: !!p.play });
    return engine.list().length;
  }
  if (command === 'setQueue') { engine.setQueue(p.queue, p.source); return engine.list().length; }
  if (command === 'clear') {
    engine.clear();
    if (Prefs.clearPlayback) Prefs.clearPlayback(p.source || {});
    return true;
  }
  if (command === 'restore') {
    if (!engine.list().length) return false;
    engine.load(engine.list(), p.index, engine.source, {
      play: p.play === undefined ? engine.intent : !!p.play,
      position: p.position || 0,
      intent: p.play === undefined ? engine.intent : !!p.play
    });
    return true;
  }
  if (command === 'playAt') { engine.playAt(p.index); return true; }
  if (command === 'toggle') { engine.toggle(p.on); return true; }
  if (command === 'next') { engine.next(); return true; }
  if (command === 'prev') { engine.prev(); return true; }
  if (command === 'setMode') { engine.setMode(p.mode); return true; }
  if (command === 'cycleMode') { engine.cycleMode(); return true; }
  if (command === 'seek') { engine.seek(p.value); return true; }
  if (command === 'setVolume') { engine.setVolume(p.value); return true; }
  if (command === 'softPause') { engine.softPause(); return true; }
  if (command === 'updateTrack') return engine.updateTrack(p.id, p.patch);
  if (command === 'dropTrack') return engine.dropTrack(p.id);
  return false;
}

function dispatch(command, payload) {
  if (leader && engine) return Promise.resolve(execute(command, payload));
  acquire(true);
  return new Promise((resolve, reject) => {
    const id = clientId + ':' + Math.random().toString(36).slice(2);
    pending.set(id, { command: command, payload: payload, resolve: resolve, reject: reject });
    send({ type: 'command', from: clientId, requestId: id, command: command, payload: payload });
    setTimeout(() => {
      if (!pending.has(id)) return;
      pending.delete(id);
      if (leader && engine) {
        try { resolve(execute(command, payload)); } catch (err) { reject(err); }
      } else reject(new Error('播放器未响应'));
    }, 1600);
  });
}

function receive(raw) {
  const msg = raw && raw.data !== undefined ? raw.data : raw;
  if (!msg || msg.from === clientId) return;
  if (msg.type === 'notice') { notice(msg.message, msg.id); return; }
  if (msg.type === 'state') {
    if (leader) return;
    if (Array.isArray(msg.queue)) cache.queue = msg.queue;
    Object.assign(cache, {
      snapshot: msg.snapshot, source: msg.source || cache.source,
      mode: msg.mode || cache.mode, intent: !!msg.intent,
      volume: msg.volume === undefined ? cache.volume : msg.volume,
      index: msg.snapshot.position - 1
    });
    emit();
    return;
  }
  if (msg.type === 'ack') {
    const item = pending.get(msg.requestId);
    if (!item) return;
    pending.delete(msg.requestId);
    if (msg.ok) item.resolve(msg.result);
    else item.reject(new Error(msg.error || '播放器未响应'));
    return;
  }
  if (msg.type === 'command' && leader && engine) {
    Promise.resolve().then(() => execute(msg.command, msg.payload))
      .then((result) => send({ type: 'ack', from: clientId, requestId: msg.requestId, ok: true, result: result }))
      .catch((err) => send({ type: 'ack', from: clientId, requestId: msg.requestId, ok: false, error: err.message }));
  }
}

async function apiCall(name, params) {
  const res = await fetch('/api/' + name, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(params || {})
  });
  const payload = await res.json();
  if (!payload || payload.ok !== true) throw new Error((payload && payload.error && payload.error.message) || '接口失败');
  return payload.data;
}

async function loadSource(playlistId, name) {
  const data = playlistId
    ? await apiCall('music_playlist_detail', { id: playlistId })
    : await apiCall('music_tracks', { limit: 5000 });
  const source = { id: playlistId || '',
    name: (data.playlist && data.playlist.name) || name || (playlistId ? '歌单' : '整个曲库') };
  return dispatch('replaceQueue', { queue: data.tracks || [], index: 0, source: source, play: false });
}
function playList(list, index, source) {
  return dispatch('replaceQueue', { queue: list || [], index: index || 0, source: source || { id: '', name: '整个曲库' }, play: true });
}
async function restore(play) {
  const saved = Prefs.readShared(), trackId = saved.archived ? saved.archived.trackId : '';
  if (cache.queue.length) {
    const i = trackId ? cache.queue.findIndex((t) => String(t.id) === String(trackId)) : saved.index;
    return dispatch('restore', { index: i >= 0 ? i : Math.max(0, saved.index),
      position: saved.snapshot.time || 0, play: play === undefined ? saved.intent : !!play });
  }
  /* 重启后队列读不回来（私有模式清了 localStorage），只能按存档的来源重拉曲目；
     来源是「整个曲库」时 id 为空串，不能拿它当「没有存档」判掉。 */
  if (!saved.archived) return false;
  /* 存档停在在线会话、快照也还在（队列 + 进度 + 来源）：原样装回来，不退回本地来源。
     在线歌单 / 在线搜索都能接上——这是「关掉软件再打开接着播」的落点。 */
  const sess = Prefs.isTemp(saved.source) && Prefs.readSession ? Prefs.readSession() : null;
  if (sess) {
    const want = play === undefined ? sess.intent : !!play;
    await dispatch('replaceQueue', { queue: sess.queue, index: sess.index, source: sess.source,
      play: want, position: sess.position });
    return true;
  }
  /* 快照不在了（旧版本留档 / 被清）：按用户原本选的本地来源重拉，并说清楚为什么换了。 */
  const revived = Prefs.isTemp(saved.source);
  let src = revived ? Prefs.localSource() : saved.source, data;
  try {
    data = src.id ? await apiCall('music_playlist_detail', { id: src.id }) : await apiCall('music_tracks', { limit: 5000 });
  } catch (err) {
    /* 存档里的来源可能已被删（如早期的 online 临时来源）：退回整个曲库找那首，别打断恢复。 */
    if (!src.id || !/歌单不存在/.test(String(err && err.message))) throw err;
    src = { id: '', name: '整个曲库' };
    data = await apiCall('music_tracks', { limit: 5000 });
  }
  if (revived) notice('上次停在线试听，已回到「' + (src.name || '整个曲库') + '」', '', true);
  const tracks = data.tracks || [];
  const i = tracks.findIndex((t) => String(t.id) === String(trackId));
  if (!tracks.length) return false;
  await dispatch('replaceQueue', { queue: tracks, index: i >= 0 ? i : 0, source: src,
    play: play === undefined ? saved.intent : !!play, position: i >= 0 ? saved.snapshot.time || 0 : 0 });
  return true;
}

function init() {
  if (initialized) return;
  initialized = true;
  cache = Prefs.readShared();
  prefsP = Prefs.loadBackendPrefs();
  if ('BroadcastChannel' in window) {
    channel = new BroadcastChannel(CHANNEL);
    channel.onmessage = receive;
  }
  window.addEventListener('storage', (e) => {
    if (e.key !== COMMAND_KEY && e.key !== STATE_KEY) return;
    if (e.key === COMMAND_KEY && e.newValue) {
      try { receive(JSON.parse(e.newValue)); } catch (err) { /* 坏消息忽略 */ }
    } else if (e.key === STATE_KEY && !leader && !channel) cache = Prefs.readShared();
  });
  /* 关窗那一笔必须立刻递出去：persist 是 800ms 防抖，正常卸载来不及发。 */
  window.addEventListener('beforeunload', () => {
    if (!leader) return;
    Prefs.saveShared(engine, true);
    if (G.persist && G.persist.flushSync) G.persist.flushSync();
  });
  acquire(false);
  pollTimer = setInterval(() => { if (!leader) acquire(true); }, 1200);
}

G.musicPlayer = {
  init: init, subscribe: subscribe, snapshot: snapshot, loadSource: loadSource,
  playList: playList, setQueue: (list) => dispatch('setQueue', { queue: list }),
  restore: restore, playAt: (i) => dispatch('playAt', { index: i }),
  next: () => dispatch('next'), prev: () => dispatch('prev'), cycleMode: () => dispatch('cycleMode'),
  toggle: (on) => dispatch('toggle', { on: on }), softPause: () => dispatch('softPause'),
  wantsPlay: () => cache.intent, list: () => cache.queue.slice(), source: () => cache.source,
  updateTrack: (id, patch) => dispatch('updateTrack', { id: id, patch: patch }),
  dropTrack: (id) => dispatch('dropTrack', { id: id }), seek: (v) => dispatch('seek', { value: v }),
  clear: (source) => dispatch('clear', { source: source || {} }),
  mode: () => cache.mode, setMode: (mode) => dispatch('setMode', { mode: mode }),
  setVolume: (v) => dispatch('setVolume', { value: v }), track: () => cache.snapshot.track || null,
  MODES: MODES, MODE_LABEL: MODE_LABEL, isLeader: () => leader, clientId: () => clientId,
  destroy: () => {
    if (leader) Prefs.saveShared(engine, true);
    loseLeader();
    if (releaseLock) { releaseLock(); releaseLock = null; }
    clearInterval(pollTimer);
    if (channel) channel.close();
    channel = null;
    initialized = false;
  }
};
})(window.Garden);
