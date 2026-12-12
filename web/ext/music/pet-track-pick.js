window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 桌宠点单曲时决定「装哪条队列」。独立文件：pet-bridge.js 已贴 400 行红线，
   这里只做一件事——别再把用户选的歌单悄悄换成「整个曲库」。

   分级（12-08 定）：
   ① 当前队列里就有这首 → 原地 playAt，来源一个字都不动；
   ② 有歌单收着这首 → 装那个歌单（先认当前来源，再挑最短的普通歌单）；
   ③ 都没收着 → 才退回整个曲库。
   以前一律先装全库再定位，等于点一首歌就把「纯音乐」换成全库，
   之后每次启动都按全库重拉，看起来像歌单选择被忘了。 */

const cap = G.petcaps && G.petcaps.music;
const P = () => G.musicPlayer;

function done(text) { return { ok: true, text: text }; }
function nope(text) { return { ok: false, text: text }; }
function titleOf(t) { return (t && (t.title || t.rel)) || ''; }

function queueIndex(id) {
  const list = (P() && P().list) ? P().list() : [];
  return list.findIndex(function (t) { return String(t.id) === String(id); });
}

/* 收着这首歌的歌单：当前来源优先（正在放的那张本身收着，换了等于白换）；
   其次最短的普通歌单——收藏通常只有一两首，不该为了它把队列缩成一两首。 */
function homeOf(playlists, id) {
  const has = (playlists || []).filter(function (p) {
    return (p.tracks || []).indexOf(id) >= 0;
  });
  const src = (P() && P().source) ? P().source() : {};
  const cur = has.filter(function (p) { return p.id === src.id; })[0];
  if (cur) return cur;
  const real = has.filter(function (p) { return !p.fav; });
  const pool = real.length ? real : has;
  pool.sort(function (a, b) { return (a.tracks || []).length - (b.tracks || []).length; });
  return pool[0] || null;
}

/* 装一条队列，然后在里面定位到这首。队列刚换、别的窗口还没广播回来时，
   P().list() 可能还是旧的——这时用歌单自己的顺序兜底（接口按歌单顺序返回）。 */
function loadAndPlay(home, id, row) {
  const load = home ? P().loadSource(home.id, home.name) : P().loadSource('', '整个曲库');
  return Promise.resolve(load).then(function (n) {
    if (!n) return nope('这首歌暂时放不了');
    const at = queueIndex(id);
    const guess = home ? (home.tracks || []).indexOf(id) : -1;
    const idx = at >= 0 ? at : guess;
    if (idx < 0) return nope('这首歌暂时放不了');
    P().playAt(idx);
    return done('放「' + titleOf(row) + '」啦');
  });
}

function playTrack(name) {
  if (!P() || !P().loadSource || !P().playAt) return Promise.resolve(nope('音乐还没就绪'));
  const inQueue = ((P().list && P().list()) || []).filter(function (t) {
    return titleOf(t) === name;
  })[0];
  if (inQueue) {
    P().playAt(queueIndex(inQueue.id));
    return Promise.resolve(done('放「' + titleOf(inQueue) + '」啦'));
  }
  /* 曲库缓存走 bridge 的 warm（60s TTL），别再拉一份 779 首的全表。 */
  return Promise.resolve(cap && cap.warm ? cap.warm() : null).then(function (cache) {
    const tracks = (cache && cache.tracks) || [];
    const row = tracks.filter(function (t) {
      return titleOf(t) === name || String(t.id) === String(name);
    })[0];
    if (!row) return nope('曲库里没找到「' + name + '」');
    const id = String(row.id);
    const at = queueIndex(id);
    if (at >= 0) { P().playAt(at); return done('放「' + titleOf(row) + '」啦'); }
    return loadAndPlay(homeOf((cache && cache.playlists) || [], id), id, row);
  }).catch(function () { return nope('曲目读取失败'); });
}

/* 覆盖 bridge 的 'music.playTrack'：本脚本缺席时那边仍是旧的「全库」行为。 */
if (cap && cap.EXEC) {
  cap.EXEC = Object.assign({}, cap.EXEC, {
    'music.playTrack': function (name) { return playTrack(String(name || '')); }
  });
}
/* 暴露一个口子：测试与其它桥接想复用「当前队列优先」的判定，不必自己再写一份。 */
G.petTrackPicker = { play: playTrack, homeOf: homeOf };
})(window.Garden);
