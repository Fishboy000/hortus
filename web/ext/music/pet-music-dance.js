window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐扩展 → 桌宠的「听歌反应」（12-22 用户定）：
     · 摇摆舞 / 小提琴 / 吹笛子 / 唱歌(悠闲哼歌) 四段，音乐真正开始播放时**必随机播一个**；
     · 播放期间，待机随机动作给这四段**加权**（pet-context::addBoost）。

   ★「真正开始放」的判据（用户强调）：不是音乐卡挂着 / 挂起态（pet-bridge::suspended 只是
     卡片逻辑上没关），也不能只看 snapshot().playing —— 它只是 !audio.paused，play() 刚调用、
     数据还没到时就会变 true。这里订阅 G.musicPlayer.subscribe，只有看到 time 真的往前走
     （timeupdate 推进）才认为在播；暂停后留 1.2s 防抖，吸收切歌时 load()→play() 的瞬时 paused，
     避免每切一首就强制跳一次。
   四段与倍率住在这里（音乐域自己的台词/动作表）；核心 pet-context 只留通用的 addBoost 口子。 */

const P = () => G.musicPlayer;
const ACTS = ['轻快摇摆舞', '小提琴演奏', '吹笛子', '悠闲哼歌'];
const BOOST = 8;            // 听歌期间四段的权重倍率（约从 1/79 提到 ~1/4 的选段占比）
const OFF_MS = 1200;        // 暂停判定防抖：切歌瞬时 paused 不视为「停了」
const RETRY_MS = 800;       // 桌宠正忙时等空档再播（最多约 16 秒，兜住一段 10s 随机动作）
const RETRY_MAX = 20;

let armed = false;          // 已看到一次 playing=true 的快照，等 time 推进
let lastTime = -1;
let lastTrack = '';
let realPlaying = false;    // 真在出声（time 在推进）
let sessionOn = false;      // 一轮连续播放会话（停超过 OFF_MS 才结束）
let offTimer = 0;
let retryTimer = 0;
let retries = 0;
let pendingKey = '';
let lastKey = '';
let subscribed = false;
let boosted = false;

function log(msg) { if (G.pet && G.pet.log) G.pet.log(msg); }

function pick() {
  const rest = ACTS.filter(function (k) { return k !== lastKey; });
  const arr = rest.length ? rest : ACTS;
  return arr[Math.floor(Math.random() * arr.length)];
}

function cancelPending() {
  if (retryTimer) { clearTimeout(retryTimer); retryTimer = 0; }
  pendingKey = '';
  retries = 0;
}

function attempt() {
  retryTimer = 0;
  if (!realPlaying || !pendingKey) return;
  const ev = G.pet && G.pet.event;
  if (ev && typeof ev.playOnce === 'function' && ev.playOnce(pendingKey, 'dance')) {
    lastKey = pendingKey;
    log('🎵 音乐开始播放 → ' + pendingKey);
    pendingKey = '';
    return;
  }
  if (++retries <= RETRY_MAX) {
    retryTimer = setTimeout(attempt, RETRY_MS);
    return;
  }
  log('🎵 音乐开始播放：桌宠忙着别的事，跳过这次必播动作');
  pendingKey = '';
}

function startMandatory() {
  if (retryTimer || pendingKey) return;
  pendingKey = pick();
  retries = 0;
  attempt();
}

/* 订阅回调：snap.playing 为真只代表 audio 没暂停；必须看到 time 推进才算真在播。 */
function onSnap(snap) {
  const track = snap && snap.track;
  const on = !!(snap && snap.playing && track);
  const tid = track ? String(track.id || track.title || '') : '';
  const t = Number(snap && snap.time) || 0;

  if (!on) {
    armed = false;
    lastTime = -1;
    lastTrack = '';
    if (realPlaying) { realPlaying = false; cancelPending(); }
    if (sessionOn && !offTimer) {
      offTimer = setTimeout(function () {
        offTimer = 0;
        if (!armed) {
          sessionOn = false;
          log('🎵 音乐停了 → 取消听歌加权');
        }
      }, OFF_MS);
    }
    return;
  }

  if (offTimer) { clearTimeout(offTimer); offTimer = 0; }
  if (tid !== lastTrack) {                    // 换曲 / 刚开始：先记基线，等下一拍推进
    lastTrack = tid;
    lastTime = t;
    armed = true;
    return;
  }
  if (!armed) { armed = true; lastTime = t; return; }
  if (t < lastTime - 0.5) lastTime = t;       // 往回拖进度条：重设基线
  if (t > lastTime + 0.03) {
    lastTime = t;
    realPlaying = true;
    if (!sessionOn) {
      sessionOn = true;
      log('🎵 音乐真正开始播放（time 推进中）');
      startMandatory();
    }
  }
}

/* 听歌加权：只认真在播；音乐卡挂着但暂停 / 还在缓冲都不算。 */
function boostOf(key) {
  return (realPlaying && ACTS.indexOf(key) >= 0) ? BOOST : 1;
}

function bind() {
  if (subscribed) return true;
  const p = P();
  if (!p || typeof p.subscribe !== 'function') return false;
  subscribed = true;
  p.subscribe(onSnap);
  return true;
}

function hookBoost() {
  if (boosted) return true;
  if (!G.pet || !G.pet.context || typeof G.pet.context.addBoost !== 'function') return false;
  G.pet.context.addBoost(boostOf);
  boosted = true;
  return true;
}

/* 核心模块（pet-context / musicPlayer）可能比本脚本晚到：哪个没就绪就一起等。 */
if (!(bind() && hookBoost())) {
  let tries = 0;
  const timer = setInterval(function () {
    const ok = bind() && hookBoost();
    if (ok || ++tries > 50) clearInterval(timer);
  }, 200);
}

G.petMusicDance = {
  ACTS, BOOST, OFF_MS, RETRY_MS,
  boostOf,
  state: function () {
    return { realPlaying: realPlaying, sessionOn: sessionOn, armed: armed,
             lastKey: lastKey, pending: !!pendingKey };
  },
  _onSnap: onSnap,
};
})(window.Garden);