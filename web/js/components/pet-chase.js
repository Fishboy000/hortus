/* 桌宠 · 追鼠标 —— 待机掷骰链 move 桶里的「调皮」分支
   用户 11-22 定：随机事件，追着鼠标跑一会，追到之后开心跳跃一下。

   为什么单独成文件：它和 pet-summon 的跑位是两种东西 ——
     · 唤出/游荡是「起点 → 固定终点」的定点跑位，位移由素材 curve 逐帧推（动画自带移动逻辑）；
     · 追鼠标的终点是**活的**，鼠标一动目标就变，固定曲线段表达不了，
       所以这里改成「rAF 按时间推进 + 每帧重算方向」，素材只负责「在跑」的画面。
   两者都挂在 curState 上，被单击/双击/拖拽/右键打断的口径完全一致
   （toReact、onDragStart、菜单 open 都会改 curState，本文件的 rAF 下一帧就自己停）。

   追到之后的「开心跳跃」用 `工作状态-雀跃庆祝`（帧差标定见 pet-timing::CHASE）。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function C() { return G.pet.timing.CHASE; }
function rnd(a) { return a[Math.floor(Math.random() * a.length)]; }

/* 鼠标最后位置（相对 .app 左上角）。只记录、不追 —— 追不追由掷骰决定。   捕获阶段挂 document：应用页任何角落动都算，不依赖鼠标是否压在桌宠上。 */
let mouse = null;
let bound = false;
let raf = 0;
let lastChaseAt = -1e9;      // 上次开始追的时刻（performance.now 口径）；初值远离 0 防开局被冷却吞掉

function bind() {
  if (bound) return;
  bound = true;
  document.addEventListener('pointermove', function (e) {
    const app = document.querySelector('.app');
    const r = app ? app.getBoundingClientRect() : { left: 0, top: 0 };
    mouse = { left: e.clientX - r.left, top: e.clientY - r.top, at: performance.now() };
  }, { passive: true });
  /* 失焦 / 指针离开窗口：这一次追作废。别把最后落点当活目标一路跑过去、
     也别留着旧坐标，等重新聚焦时又拿它起一轮（11-22 定的「追活的」前提没了）。 */
  window.addEventListener('blur', function () { abandon('窗口失焦'); });
  document.documentElement.addEventListener('mouseleave', function () { abandon('指针离开窗口'); });
}

/* 中途作废：清掉鼠标样本 + 追捕中就就地收手（位置停在半路，交给 giveUp 站定回待机）。 */
function abandon(why) {
  const last = mouse;
  mouse = null;
  if (S().curState !== 'chase' || S().phase !== 'run') return;
  const sz = size();
  const p = G.pet.pos();
  const t = last
    ? { left: G.pet.clampX(last.left - sz.w / 2), top: G.pet.clampY(last.top - sz.h / 2) }
    : p;
  giveUp(Math.hypot(t.left - p.left, t.top - p.top), why);
}

function size() {
  const s = G.pet.scaleOf ? G.pet.scaleOf() : 1;
  return { w: G.pet.PET_W * s, h: G.pet.PET_H * s };
}

/* 目标落位：让**角色中心**压住鼠标点（她跑到鼠标底下抬头看）。
   夹取交给 clampX/clampY —— 鼠标贴边/在顶栏上时，她会停在能站到的最远处，
   而不是一路顶到窗口外。 */
function target() {
  if (!mouse) return null;
  const sz = size();
  return {
    left: G.pet.clampX(mouse.left - sz.w / 2),
    top: G.pet.clampY(mouse.top - sz.h / 2),
  };
}

function fresh() {
  return !!(mouse && performance.now() - mouse.at <= C().idleMs);
}

/* 掷骰链的前置判断：没鼠标 / 鼠标没在动 / 已经站在鼠标边上，都不值得追。 */
function available() {
  bind();
  if (!fresh()) return false;
  const t = target();
  if (!t) return false;
  const p = G.pet.pos();
  return Math.hypot(t.left - p.left, t.top - p.top) > C().catchR * 1.6;
}

/* 掷骰 move 桶的入口：先按 CHASE.p 掷要不要追，再走可行性检查。
   不可行（鼠标没动 / 就在旁边）返回 false，让调用方退回随机游荡。 */
function tryChase() {
  if (performance.now() - lastChaseAt < C().coolMs) return false;
  if (Math.random() >= C().p) return false;
  return toChase();
}

function toChase() {
  if (S().curState !== 'idle' || S().phase !== 'none') return false;
  if (S().eventLock) return false;      // 追到/生气事件链占用中：别再起第二条活
  if (!available()) return false;
  lastChaseAt = performance.now();
  const c = C();
  const from = G.pet.pos();
  const t0 = target();

  G.pet.clearTimers();                 // 掐掉待机掷骰链，别两条链抢同一部 video
  S().curState = 'chase';
  G.pet.setPhase('run');
  M().setFace(M().faceOf(t0.left - from.left));
  /* 雀跃段不在 A 表（不在启动 prefetch 里），这里先预热：
     追到的那一刻要立刻起播，不能让她站在那儿等 488KB fetch。 */
  G.pet.assets.ensureBlob(c.key);
  /* 步态段循环：22~169 是「在跑」，0~21 是原地起步静帧、171 起是收脚，都不进循环
     （playRange 不传 onEnd 时到 toFrame 会自己回跳到 fromFrame）。 */
  M().playRange('runCrab', c.runFrom, c.runTo, c.runRate);
  G.pet.log('🐾 追鼠标：从 (' + Math.round(from.left) + ',' + Math.round(from.top) + ') 起跑');
  runLoop(t0);
  return true;
}

/* 追捕主循环：rAF 按时间推进位移，每帧重算方向（终点是活的，不能用定点跑位的曲线插值）。 */
function runLoop(fallback) {
  const startedAt = performance.now();
  let last = startedAt;
  /* 途中的嘟囔（用户 11-23）：追得久才有话说，追得短（1s 内就抓到）一句都不出，
     所以开场先安静 `sayFrom`，之后按 `sayEvery` 区间随机，整链封顶 `sayMax` 句。
     用绝对时间戳比 setTimeout 好 —— 它按 rAF 的真实帧时间走，被抢画面停下时自然不再开口。
     **说话不减速**（用户 23:45 定）：之前说过「说出口时降速 slowMs 好认字」，实际观感是
     一开口气势就散了，像被绊一下；他软件本来就 150% 尺寸，字够大，速度别动。 */
  const sc = C();
  let said = 0, nextSay = startedAt + sc.sayFrom, lastLine = '';
  /* 卡住判定：只看**她自己有没有位移**。距离不缩不能算卡 —— 鼠标一直逃、她一直追，
     距离本来就缩不下来，那是正常的追；真正够不着的情形是她顶着边界原地踏步
     （鼠标贴窗口边缘 / 目标被 clamp 到墙外）。 */
  let lastMoveAt = startedAt, lp = G.pet.pos();
  const step = (now) => {
    /* 被单击/双击/拖拽/右键菜单接管 → curState 变了，原地收手，别抢画面。
       工作态（AI 忙）只改 phase 不改 curState，所以要一起判 —— 画面被它抢走时也停。 */
    if (S().curState !== 'chase' || S().phase !== 'run') { raf = 0; return; }
    const dt = Math.min(0.06, (now - last) / 1000);   // 切标签页回来 dt 会很大，夹一下防瞬移
    last = now;
    const p = G.pet.pos();
    const t = target() || fallback;
    const dx = t.left - p.left, dy = t.top - p.top;
    const d = Math.hypot(dx, dy);
    if (d <= C().catchR) { caught(p); return; }
    if (now - startedAt > C().maxMs) { giveUp(d, '超 ' + C().maxMs + 'ms'); return; }
    const move = Math.min(d, C().speed * dt);
    G.pet.place(p.left + (dx / d) * move, p.top + (dy / d) * move);
    M().setFace(M().faceOf(dx));       // 横向分量为 0（纯上下追）时 faceOf 保持原朝向
    const np = G.pet.pos();
    if (Math.hypot(np.left - lp.left, np.top - lp.top) > 1) lastMoveAt = now;
    lp = np;
    if (now - lastMoveAt > sc.stuckMs) { giveUp(d, '顶着边界动不了 ' + sc.stuckMs + 'ms'); return; }
    if (said < sc.sayMax && now >= nextSay) {
      let line = rnd(sc.sayLines);
      if (line === lastLine) line = rnd(sc.sayLines);   // 同一句不连着说两遍
      lastLine = line;
      said += 1;
      G.pet.say(line, 1500, 'run');   // 'run' = 气泡放大一档（pet.css .bubble.run）
      G.pet.log('🐾 追途中嘟囔：' + line + '（第 ' + said + ' / ' + sc.sayMax + ' 句）');
      nextSay = now + sc.sayEvery[0] + Math.random() * (sc.sayEvery[1] - sc.sayEvery[0]);
    }
    raf = requestAnimationFrame(step);
  };
  raf = requestAnimationFrame(step);
}

/* 追到了：急停站定，然后交给「讨摸摸」那套互动（pet-chase-act）。
   用户 11-22 定：摸她 → 开心跃动；晾一分钟 → 傲娇生气；被丢一边 → 直接生气。
   这里不再自己播雀跃段 —— 那是「情况一」的奖励，不能追到就白给。 */
function caught(p) {
  raf = 0;
  S().curState = 'chase';             // beg 会接着占这个状态
  const sz = size();
  G.pet.log('✿ 追到了（中心距鼠标 ' + Math.round(Math.hypot(
    mouse.left - (p.left + sz.w / 2), mouse.top - (p.top + sz.h / 2))) + 'px）→ 求摸摸');
  if (G.pet.chaseAct && G.pet.chaseAct.beg()) return;
  G.pet.react.toIdle(true);           // 互动模块没挂上：退回待机，别把她钉在原地
}

/* 追不到（鼠标一直跑 / 目标被夹在够不着的地方）：站定回待机。
   不播收脚段 —— 那时视频多半还在中途，硬 seek 到 171 反而更跳。 */
function giveUp(d, why) {
  raf = 0;
  G.pet.log('🐾 追不到（' + Math.round(d) + 'px，' + (why || '') + '）→ 站定回待机');
  if (S().curState !== 'chase') return;
  M().setFace(M().NATIVE_FACE);
  G.pet.react.toIdle(true);
}

/* 被外部接管时（单击/拖拽）rAF 会自己停在下一帧，但位置停在中途 —— 这正是想要的：
   她追到一半被戳，就站在那儿做反应，不该又滑回起点。 */

bind();

G.pet.chase = {
  toChase, tryChase, available, target, fresh,
  mouseAt: () => mouse,
  state: () => ({ raf: !!raf, curState: S().curState, phase: S().phase,
                  cooling: Math.round(performance.now() - lastChaseAt) }),
};

})(window.Garden);
