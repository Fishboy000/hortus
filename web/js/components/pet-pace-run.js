/* 桌宠 · 走位执行器（自然配比档，12-23）
   toWander 原来走 pet-summon::summonCtx + runTick：速度与动画倍率由「整段步态压到任意
   距离」互相牵制，短距被 maxRate 夹、位移滑杆失灵。用户用位移调参显示器拖出四档自然
   配比后，定点跑位统一改走这里（owner='wander' 给 toWander；owner='summon' 给
   toSummon / summonToClose 唤出与收窗跑位，同样用工作档 PACE，≥520px 仍由 toSummon 传送）：
     · 普通跑（螃蟹走路 runCrab，短距 <420px）：循环 22~169 帧，按 rate 播，按 speed 匀速平移
     · 紧张跑（侧身急躁跑 jiza，≥420px）：循环 0~240 帧，同上
   到位切 runCrab 165~200 收脚（collectRate=3），再由 pet-summon::collectFeet 收尾回调；
   状态仍占 curState='wander'、phase='run'/'collect'，点击 / 拖拽 / 工作态随时可接管。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

let seq = 0;

function S() { return G.pet.S; }
function M() { return G.pet.motion; }

/* 选档：长距用 pace.jiza（紧张跑），短距用 pace 本身（普通跑）；兼底缺 rate 时按旧口径推 */
function ctxFor(to, pace) {
  const T = G.pet.timing;
  const start = G.pet.pos();
  const dx = to.left - start.left, dy = to.top - start.top;
  const dist = Math.round(Math.hypot(dx, dy));
  const long = dist >= T.JIZA.minDist;
  const p = pace || T.WANDER_PACE;
  const q = long && p.jiza ? p.jiza : p;
  const speed = Math.max(1, q.speed || M().CFG.moveSpeed);
  const rate = Math.max(0.05, q.rate || (long ? T.JIZA.rate * speed / M().CFG.moveSpeed : 1));
  return {
    start, dest: to, dx, dy, dist, speed, rate, long,
    key: long ? T.JIZA.key : G.pet.summon.RUN_KEY,
    from: long ? 0 : T.CHASE.runFrom,
    to: long ? T.JIZA.maxFrame : T.CHASE.runTo,
    dur: Math.max(20, dist / speed * 1000),
  };
}

function logStart(c, owner) {
  G.pet.log((owner === 'wander' ? '🚶 游荡' : '① 跑位') + '：' + c.dist + 'px → ('
    + Math.round(c.dest.left) + ',' + Math.round(c.dest.top)
    + ') @ ' + c.rate + '× · ' + c.speed + 'px/s' + (c.long ? '（紧张跑）' : '（普通跑）')
    + ' · 约 ' + Math.round(c.dur) + 'ms');
}

function tick(c, my, after, owner, t0) {
  const step = (now) => {
    if (my !== seq) return;
    if (S().curState !== owner || S().phase !== 'run') return;
    const f = Math.min(1, (now - t0) / c.dur);
    G.pet.place(c.start.left + c.dx * f, c.start.top + c.dy * f);
    if (f >= 1) {
      G.pet.place(c.dest.left, c.dest.top);
      if (M().cancelRange) M().cancelRange();      // 停掉步态循环，再交 collectFeet 收脚
      arrive(c, my, after, owner);
      return;
    }
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function arrive(c, my, after, owner) {
  if (my !== seq || S().curState !== owner) return;
  G.pet.log((owner === 'wander' ? '🚶 到位' : '② 到位') + '：' + c.dist + 'px / '
    + (c.dur / 1000).toFixed(2) + 's（' + c.speed + 'px/s，' + c.rate + '×）');
  const opts = { owner: owner, fromGait: true };
  let next = after || null;
  if (owner === 'wander') {
    opts.skipFacePanel = true;
    if (!next) next = () => G.pet.react.toIdle(true);
  }
  G.pet.summon.collectFeet(next, opts);
}

/* 走位执行：调用前调用方已过状态闸门并选好 dest。
   opts.owner 默认 'wander'（toWander）；toSummon / summonToClose 传 'summon'，
   after 为空时 summon 链路走 collectFeet 默认收尾（压缩待命）。 */
function go(to, pace, after, opts) {
  const owner = (opts && opts.owner) || 'wander';
  const c = ctxFor(to, pace);
  const my = ++seq;
  S().curState = owner;
  G.pet.setPhase('run');
  M().setFace(M().faceOf(c.dx));
  M().playRange(c.key, c.from, c.to, c.rate);
  logStart(c, owner);
  tick(c, my, after, owner, performance.now());
  return true;
}

G.pet.paceRun = { go, ctxFor, state: () => ({ seq }) };

})(window.Garden);