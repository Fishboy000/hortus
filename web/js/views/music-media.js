window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 系统媒体卡片：Windows SMTC / 媒体键 / 任务栏浮层。
   从 music-player.js 拆出来（那边已贴 400 行红线），这里只管「把快照翻译成系统事件」，
   不碰队列与锁。只有 leader 会调用：两个窗口各挂一份会让卡片来回跳。

   老 WebView 没有 navigator.mediaSession / MediaMetadata 时全部静默跳过，
   播放不受影响。 */
let lastMetaId = '';
let lastPositionAt = 0;
let snapshotOf = function () { return { time: 0 }; };

function supported() {
  return typeof navigator !== 'undefined' && !!navigator.mediaSession
    && typeof MediaMetadata !== 'undefined';
}

function coverUrl(id) {
  return '/music/' + encodeURIComponent(String(id)) + '/cover?w=320';
}

function syncMetadata(snap) {
  if (!supported()) return;
  const track = snap.track;
  try {
    if (!track) {
      lastMetaId = '';
      navigator.mediaSession.metadata = null;
      return;
    }
    const id = String(track.id || '');
    if (id === lastMetaId) return;
    lastMetaId = id;
    navigator.mediaSession.metadata = new MediaMetadata({
      title: track.title || track.rel || '',
      artist: track.artist || '',
      album: track.album || '',
      artwork: id ? [{ src: coverUrl(id), sizes: '320x320' }] : []
    });
  } catch (err) { /* 老 WebView 没有 MediaMetadata：静默跳过 */ }
}

function syncPlayback(snap, force) {
  if (!supported()) return;
  try {
    navigator.mediaSession.playbackState = snap.playing ? 'playing' : 'paused';
  } catch (err) { /* 忽略 */ }
  const now = Date.now();
  if (!force && now - lastPositionAt < 1000) return;
  lastPositionAt = now;
  const duration = Number(snap.duration) || 0;
  const position = Number(snap.time) || 0;
  if (typeof navigator.mediaSession.setPositionState !== 'function' || duration <= 0) return;
  try {
    navigator.mediaSession.setPositionState({
      duration: duration,
      position: Math.max(0, Math.min(position, duration)),
      playbackRate: 1
    });
  } catch (err) { /* 边界值（duration 变了）会抛，下一次 tick 再对齐 */ }
}

function bind(dispatch, snapshot) {
  if (snapshot) snapshotOf = snapshot;
  if (!supported() || !navigator.mediaSession.setActionHandler) return;
  const on = (name, fn) => {
    try { navigator.mediaSession.setActionHandler(name, fn); } catch (err) { /* 该动作不支持 */ }
  };
  const run = (command, payload) => { dispatch(command, payload).catch(() => {}); };
  const at = () => Number(snapshotOf().time) || 0;
  on('play', () => run('toggle', { on: true }));
  on('pause', () => run('toggle', { on: false }));
  on('previoustrack', () => run('prev'));
  on('nexttrack', () => run('next'));
  on('seekto', (detail) => {
    if (detail && detail.seekTime !== undefined) run('seek', { value: detail.seekTime });
  });
  on('seekbackward', (detail) => {
    run('seek', { value: Math.max(0, at() - ((detail && detail.seekOffset) || 10)) });
  });
  on('seekforward', (detail) => {
    run('seek', { value: at() + ((detail && detail.seekOffset) || 10) });
  });
}

function sync(snap, force) {
  syncMetadata(snap);
  syncPlayback(snap, !!force);
}

function clear() {
  lastMetaId = '';
  if (!supported()) return;
  try { navigator.mediaSession.metadata = null; } catch (err) { /* 忽略 */ }
}

G.MusicMedia = { bind: bind, sync: sync, clear: clear, supported: supported };
})(window.Garden);