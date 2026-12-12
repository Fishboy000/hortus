/* 桌宠 · 被摇烦了 —— 拖拽里连续折返够多，放下后播 clickPout（原单击池的扭头鼓气）并抱怨一句。
   与普通拖动的区别不是「有没有左右移动」，而是 1.2s 内横向折返 ≥3 次、
   单次幅度 ≥12px、总跨度 ≥48px；正常挪位置最多一两次修正，够不到。
   只认慢放回落（放下）；快甩仍走 pet-throw / 眩晕，不抢抛物飞行。
   状态：curState='annoyed'，播完回 idle；30s 冷却。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

/* 本模块自己的语义常量：只被「摇多了放下」使用，不塞进 pet-timing 的公用表——
   那边已经贴 400 行红线，且这些数字没有别的消费者。 */
const K = {
  key: 'clickPout',
  from: 0,
  to: 226,
  rate: 1.5,
  sayMs: 2200,
  cooldownMs: 30000,
  windowMs: 1200,
  minRev: 3,
  minAmp: 12,
  minSpan: 48,
  say: ['别摇啦…头都晕了', '放我下来…晃得难受', '再摇我可要生气了', '哼，你晃什么呀…'],
};
let lastAt = -1e9;

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function pick(pool) { return pool[Math.floor(Math.random() * pool.length)]; }

/* 只算横向折返：拖拽时左右摇是主手势，上下抖不参与，避免把「提起来放正」误判成摇。 */
function detect(trail) {
  const raw = Array.isArray(trail) ? trail : [];
  if (raw.length < 6) return null;
  const since = performance.now() / 1000 - K.windowMs / 1000;
  const pts = raw.filter((p) => p && p[0] >= since);
  if (pts.length < 6) return null;

  let dir = 0, anchor = pts[0][1], rev = 0;
  let minX = anchor, maxX = anchor;
  for (let i = 1; i < pts.length; i++) {
    const x = pts[i][1];
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    const dx = x - anchor;
    if (Math.abs(dx) < K.minAmp) continue;
    const next = dx > 0 ? 1 : -1;
    if (dir === 0) {
      dir = next;
    } else if (next !== dir) {
      rev++;
      dir = next;
    }
    anchor = x;
  }

  const span = maxX - minX;
  if (rev < K.minRev || span < K.minSpan) return null;
  return { rev: rev, span: span };
}

/* 由 pet-react.onDragEnd 在「慢放回落」播完后调用；返回 false 表示让位给正常回待机。 */
function play() {
  const s = S();
  if (!s || s.curState !== 'drag' || s.eventLock) return false;
  if (s.phase === 'work' || s.phase === 'error') return false;
  const now = Date.now();
  if (now - lastAt < K.cooldownMs) return false;
  lastAt = now;

  s.curState = 'annoyed';
  G.pet.setPhase('none');
  G.pet.video().onended = null;
  G.pet.log('💢 摇多了 → 放下后鼓气 + 抱怨');
  G.pet.say(pick(K.say), K.sayMs);
  M().playRange(K.key, K.from, K.to, K.rate, function () {
    if (S().curState === 'annoyed') G.pet.react.toIdle(true);
  });
  return true;
}

G.pet.shake = {
  K, detect, play,
  state: function () {
    return { lastAt: lastAt, cooldownMs: K.cooldownMs };
  },
  _reset: function () { lastAt = -1e9; },
};

})(window.Garden);
