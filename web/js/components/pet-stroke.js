/* 桌宠 · 抚摸（鼠标在她身上来回移动）
   用户 11-22 23:26 定：
     · 方案 A —— **悬停不按键**才算摸（按下移动就是拖走她，两条交互不能混）；
     · 加感应外圈（盒子只有 52×66，贴着来回摸太费劲）；
     · 不要任何「抚摸中」的 HUD 提示，但**允许她说话**（台词气泡走 G.pet.say）。
     · 23:49 用户去掉「跟着手转头」：抚摸不改朝向/镜像，纯粹是「被摸」这一件事。
     · 11-23 用户报「判定延迟很长」后改为**实时优先**：不再等随机段播完（覆盖 23:50 的
       「不打断动作」约定）。摸到了直接切段；随机段的回调带 curState 判断，自己会作废。
     · 11-23 用户报「进抚摸后鼠标一扫而过也算摸」：出圈立即退场，圈内也必须**新的折返**
       才续期（判中即清样本），单向扫过不再把抚摸状态续下去。

   为什么单独成文件：这是一条**纯输⼊语义**的链路，不产生位移、不接管点击、不占 eventLock，
   跟 pet-chase（追位移）/ pet-chase-act（点击接管 + 事件链锁）都不是一回事；
   塞进 pet-react（352 行）只会让它更快撞 400 红线。

   状态：curState = 'stroke'。**不写 eventLock** —— 掷骰链的每一处回调都带
   `curState !== 'idle'` 判断（playIdle / playRandomClip / rollTimer 三处），
   改掉 curState 就足够把随机刷新挡住，不需要再上一层锁。反过来，任何外部接管
   （单击 → react、拖拽 → drag、唤出 → summon）把我们踢出 'stroke' 后，
   下一帧 onMove 会发现并静默退场，不跟别人抢画面。

   判据是**可测量几何量**，不猜语义（22:23 重定，详见 pet-timing::STROKE 注释）：
     停顿断流（相邻点隔 > gapMs 才清空）内，按位移主轴折返 ≥ minRev 次
     （单步 > minStep 才计方向，滤手抖），二维累计行程 ≥ minLen × 盒宽（按 scale 折算），
     且整个手势持续 ≥ minMs（12-10 用户报「太松、容易误触发」后加：快速抖两下不算）。
   这些数都写在 pet-timing::STROKE，改手感只动那张表。判定成立即清样本：
   进入后想继续被摸，必须再来一次新的折返，旧轨迹不许拿来续期。

   ★ 11-25 动画收尾（用户「触发的动画完整播完，不要只在抚摸时播、突然中断观感很差」）：
   停手 / 出圈**不再立刻 toIdle** —— 先撤抚摸状态（不再判定、不再续期），但让当前段
   继续播到自然结束：first 播完就不再进 next 循环，hum 则把当轮播完；播完回调里
   `finish()` 才 toIdle。被单击 / 拖拽 / 唤出抢走画面则**立刻**收工（别人接管，不能等）。
   靠 `finishing` 标志 + 播放令牌保证迟到的回调不复活段序。

   粒子是纯渲染链路，已拆到 `pet-stroke-fx.js`（`G.pet.strokeFx`）：只在判中时 touch，
   短窗内跟手冒单颗；求摸摸 hook 接走判定时照常 touch/move，粒子不跟着断。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function C() { return G.pet.timing.STROKE; }
function rnd(a) { return a[Math.floor(Math.random() * a.length)]; }

let samples = [];        // 当前连续手势的鼠标轨迹（[{x, y, t}]），停顿/出圈/按下即清空
let gestureT0 = 0;       // 当前手势起点；samples 会被 maxSamples 截断，时长不能只看首样本
let active = false;      // 「还在被摸」：只管判定与续期，动画可能已经进入收尾
let finishing = false;   // 已停手但动画还在播完最后一段：不再判定，等段末回调收工
let stage = 0;           // 0 = first（一次） / 1 = next（循环）
let token = 0;           // 播放令牌：换段 / 退场都自增，作废迟到的回调
let stopTimer = 0, longTimer = 0;
let lastExit = 0;        // 冷却起点，防「一松手又判成摸」
let saidLong = false;
/* 事件链（pet-chase-act：追到求摸 / 傲娇生气）把抚摸**接走**时挂的钩子。
   它一来，本文件只当「输入判定器」用 —— 判定仍然是同一套几何量（折返次数 + 行程），
   但演出交给链那边（求摸→雀跃、生气→原谅），这里不许起自己的哼歌段。 */
let hook = null;

/* 视觉矩形：.pet 的 transform-origin 是 0 0，所以 left/top 就是视觉左上角，
   缩放后的尺寸 = 出厂尺寸 × scale（与 pet-chase::size 同口径，别另算一套）。 */
function box() {
  const s = G.pet.scaleOf();
  const p = G.pet.pos();
  return { left: p.left, top: p.top, w: G.pet.PET_W * s, h: G.pet.PET_H * s };
}

/* .app 是常驻根节点，pointermove 每帧都查一次 querySelector 纯浪费。 */
let appEl = null;
function appBox() {
  if (!appEl) appEl = document.querySelector('.app');
  return appEl ? appEl.getBoundingClientRect() : { left: 0, top: 0 };
}

/* 鼠标（client 坐标）是否落在「矩形外扩 ring」以内。ring 不随缩放缩水：
   外圈本来就是给小尺寸补偿手感的，越小越摸不着。 */
function inside(cx, cy) {
  const b = box();
  const x = cx - appBox().left, y = cy - appBox().top;
  const dx = Math.max(b.left - x, 0, x - (b.left + b.w));
  const dy = Math.max(b.top - y, 0, y - (b.top + b.h));
  return Math.hypot(dx, dy) <= C().ring;
}

/* client → .app 局部：粒子 canvas 挂在 .app 里，坐标系必须和 box() 同一套。 */
function localX(e) { return e.clientX - appBox().left; }
function localY(e) { return e.clientY - appBox().top; }

function push(x, y) {
  const c = C(), now = performance.now();
  /* 停顿断流：相邻两点隔太久才清空 —— 手一直慢慢摸就能持续攒折返。
     旧版用固定 winMs 滑动窗，慢速摸 3 个来回要 2.9s，窗口只留得下 1 次折返。 */
  if (samples.length && now - samples[samples.length - 1].t > c.gapMs) samples.length = 0;
  if (!samples.length) gestureT0 = now;
  samples.push({ x: x, y: y, t: now });
  if (samples.length > c.maxSamples) samples.shift();
}

/* 折返判定：水平 / 垂直主轴各自独立计数，跨主轴的方向切换不算折返。
   旧版用 `(abs(dx)>=abs(dy)?dx:dy)>0?1:-1` 把水平向右和垂直向下都归为 +1，
   从水平向右（+1）变成垂直向上（-1）会被误判成折返——这根本不是来回滑动。
   11-25 拆成 revH / revV 两条独立计数器，只在同一主轴内算方向反转，
   取两者较大值作为 rev，避免主轴切换制造虚假折返。斜向往返两条轴同时加，
   取 max 后仍然能正确识别。 */
function detect(entry) {
  const c = C();
  if (samples.length < 4) return false;
  const last = samples[samples.length - 1];
  /* minMs 只卡「第一次进入」：已经在摸时，用户继续折返就该续期，
     不能每续一次都重新攒 900ms（慢摸会被 idleMs 提前收尾）。 */
  if (entry && last.t - gestureT0 < c.minMs) return false;
  let len = 0, revH = 0, revV = 0, dirH = 0, dirV = 0;
  for (let i = 1; i < samples.length; i++) {
    const dx = samples[i].x - samples[i - 1].x;
    const dy = samples[i].y - samples[i - 1].y;
    len += Math.hypot(dx, dy);
    if (Math.abs(dx) >= c.minStep) {
      const d = dx > 0 ? 1 : -1;
      if (dirH && d !== dirH) revH++;
      dirH = d;
    }
    if (Math.abs(dy) >= c.minStep) {
      const d = dy > 0 ? 1 : -1;
      if (dirV && d !== dirV) revV++;
      dirV = d;
    }
  }
  const rev = Math.max(revH, revV);
  const w = Math.max(26, G.pet.PET_W * G.pet.scaleOf());
  return rev >= c.minRev && len >= c.minLen * w;
}

/* ---------------- 抚摸粒子 ----------------
   渲染逻辑在 pet-stroke-fx.js（G.pet.strokeFx），本文件只按事件时机招呼它。
   本文件没有 lastPetAt —— 短窗时钟归 fx 模块；这样 hook 接走判定时也能照常开窗冒粒子。 */

/* 只从「干净的待机」进：正在单击 / 拖拽 / 唤出 / 工作态 / 事件链里，碰巧划过她身上不该算摸。
   ★ 11-23 不再看播放器在不在播随机段：那道门让持续摸要等 10s 以上（探针 N 等 8s 都没进）。
   随机段挂在 curState='idle' 底下播，抚摸直接切段后，它的 onEnd 回调自带 curState 判断，
   会自行作废，不会在抚摸结束后又插进来。 */
function canEnter() {
  if (active) return false;
  if (performance.now() - lastExit < C().coolMs) return false;
  return S().curState === 'idle' && S().phase === 'none' && !S().eventLock;
}

/* ---------------- 进入 / 段序 ---------------- */

function enter(px, py) {
  const c = C();
  active = true;
  stage = 0;
  saidLong = false;
  samples.length = 0;               // 判中那段不许拿来续期：想继续被摸必须再来一次新折返
  G.pet.clearTimers();              // 掐掉在跑的掷骰 / gap（与 pet-chase::toChase 同口径）
  S().curState = 'stroke';
  G.pet.setPhase('none');
  /* 判定成立那一瞬的一簇，是「摸到了」最明确的信号；顺手把短窗/限频起点也设在这。 */
  G.pet.strokeFx.enter(px, py);
  G.pet.log('✋ 抚摸开始');
  G.pet.say(rnd(c.say.enter), 1500);
  armLong();
  /* 进入就起停手计时：手停住不动（或直接去点她）时不会有下一次 pointermove，
     只在 onMove 里续期的话「摸完手一停」就永远不退场。探针 G3 钉着这一条。 */
  touch();
  playStage();
}

function armLong() {
  const c = C();
  if (longTimer) clearTimeout(longTimer);
  longTimer = setTimeout(function () {
    longTimer = 0;
    /* 不能在进入时就算「摸久了」：中途被点击打断 / 已经退场的话，这句话不该冒出来。 */
    if (!active || S().curState !== 'stroke' || saidLong) return;
    saidLong = true;
    G.pet.say(rnd(c.say.long), 1600);
    G.pet.log('✋ 摸了好一会儿');
  }, c.longMs);
}

function playStage() {
  const c = C();
  const key = stage === 0 ? c.first : c.next;
  const tok = ++token;
  G.pet.assets.ensureBlob(key).then(function () {
    if (tok !== token || (!active && !finishing) || S().curState !== 'stroke') return;
    if (stage > 0) {
      /* 第二段「一直在哼」：onEnd 回调里看状态——还在被摸就再起一轮，
         已停手（finishing）就把这一轮放完、由 endStage 收工回待机。 */
      G.pet.log('✋ 抚摸 → ' + key + (finishing ? '（收尾，这轮播完回待机）' : '（循环，她还在被摸）'));
      M().playRange(key, 0, Math.round(M().DUR * M().FPS) - 1, 1, endStage);
      return;
    }
    G.pet.log('✋ 抚摸 → ' + key + '（一次）');
    M().playRange(key, 0, M().clickEnd(key), 1, endStage);
  });

  /* 段播完：收尾中 → 回待机；还在被摸 → 进下一段（first 播完进 hum，hum 播完再循环一轮）。 */
  function endStage() {
    if (tok !== token || S().curState !== 'stroke') return;
    if (finishing) { finish(); return; }
    if (!active) return;
    stage = 1;
    playStage();
  }
}

/* ---------------- 收尾 ---------------- */

function touch() {
  if (stopTimer) clearTimeout(stopTimer);
  stopTimer = setTimeout(function () {
    stopTimer = 0;
    exit('停手', true);              // 温和：放完当前段再回待机
  }, C().idleMs);
}

/* 动画播完才回待机：画面若已被别人接管就不反手 toIdle。 */
function finish() {
  finishing = false;
  stage = 0;
  token++;
  if (S().curState === 'stroke') {
    G.pet.log('✋ 抚摸动画播完 → 回待机');
    G.pet.react.toIdle(true);
  }
}

/* 温和结束：`graceful=true` 时先撤判定，但让动画播完当前段再回待机
   （first 播完不再进 hum；hum 把当轮放完）。外部接管走强制分支，立刻让出画面。 */
function exit(reason, graceful) {
  if (!active && !finishing) return;
  const owned = S().curState === 'stroke';
  const wasActive = active;
  active = false;
  samples.length = 0;
  if (stopTimer) { clearTimeout(stopTimer); stopTimer = 0; }
  if (longTimer) { clearTimeout(longTimer); longTimer = 0; }
  if (graceful && owned && wasActive) {
    if (!finishing) {
      finishing = true;
      lastExit = performance.now();
      G.pet.strokeFx.clear();       // 关粒子短窗，已冒出的让它们自然飘完
      G.pet.log('✋ 抚摸结束（' + reason + '）· 动画收尾中');
    }
    return;
  }
  finishing = false;
  stage = 0;
  token++;
  G.pet.strokeFx.clear();
  lastExit = performance.now();
  G.pet.log('✋ 抚摸结束（' + reason + '）');
  if (owned) G.pet.react.toIdle(true);
}

/* ---------------- 事件 ---------------- */

/* 事件链接管的输入判定（求摸 / 生气）：只报告「摸着了吗」，画面归链那边。
   这里**不能**走 canEnter —— 那条链故意把 curState 占成 'chase'、eventLock='chaseAct'，
   正常入口永远进不来（这正是我们要的：它自己管画面）。
   ★ 11-25：钩子期间不切动画（curState 不是 stroke，进不了 enter），但粒子照常刷新。 */
function onHookedMove(h, lx, ly) {
  push(lx, ly);
  if (detect(true)) {
    samples.length = 0;             // 判中即清样本，防一串 move 连报多次
    G.pet.strokeFx.touch(lx, ly);
    h.onPet();
  }
  if (G.pet.strokeFx.inWindow()) G.pet.strokeFx.move(lx, ly);
}

/* 已在抚摸中：只有**新的折返**才续停手计时，单向扫过不续；
   粒子跟「轨迹 + 判中短窗」，两件事解耦。收尾中（active=false）只等段末，不判定。 */
function onStrokingMove(lx, ly) {
  if (!active) return;
  push(lx, ly);
  if (detect(false)) {
    samples.length = 0;
    G.pet.strokeFx.touch(lx, ly);
    touch();
  }
  if (G.pet.strokeFx.inWindow()) G.pet.strokeFx.move(lx, ly);
}

function onMove(e) {
  const lx = localX(e), ly = localY(e);
  /* 按着（含拖拽）一律不算摸：pointerdown 之后移动超阈值就是拖走她，
     这里连样本都不收，免得「拖到一半松手」被判成一次抚摸。 */
  if (e.buttons !== 0) {
    samples.length = 0;
    if (active || finishing) exit('按下拖拽');
    return;
  }
  if (!inside(e.clientX, e.clientY)) {
    samples.length = 0;
    /* 11-23 出圈退判定；11-25 改温和收尾：不再掐断动画，放完当前段再回待机。
       收尾期间鼠标还在圈外动是常态（她刚被摸完、手已经挪开），绝不能因此掐断。 */
    if (active) exit('滑出感应圈', true);
    return;
  }
  if ((active || finishing) && S().curState !== 'stroke') { exit('画面被接管'); return; }
  if (hook && hook.active()) { onHookedMove(hook, lx, ly); return; }
  if (active || finishing) { onStrokingMove(lx, ly); return; }
  push(lx, ly);
  if (canEnter() && detect(true)) enter(lx, ly);
}

document.addEventListener('pointermove', onMove, { passive: true });
/* pointermove 只在有移动时来；她正被摸时用户切走窗口 / 页面隐藏，就没有下一次移动了，
   必须靠这两个兜底收尾（否则状态卡在「抚摸中」，随机链永远不恢复）。 */
window.addEventListener('blur', function () { if (active || finishing) exit('窗口失焦'); });
document.addEventListener('visibilitychange', function () {
  if (document.hidden && (active || finishing)) exit('页面隐藏');
});

G.pet.stroke = {
  state: function () {
    return { active: active, finishing: finishing, stage: stage, samples: samples.length,
             saidLong: saidLong, stopTimer: !!stopTimer, hooked: !!hook };
  },
  /* 事件链挂钩：{ active():bool, onPet():void }，传 null 摘钩。
     `active()` 为假时本文件完全按原样走（正常待机抚摸一条线都不受影响）。 */
  setHook: function (h) {
    hook = h && typeof h.active === 'function' && typeof h.onPet === 'function' ? h : null;
    samples.length = 0;                 // 换钩子时清样本，别拿上一段轨迹误判
  },
  /* 只给探针用：伪造 clientX 序列时直接问一句「这算不算摸」，不用等真实鼠标。
     默认按「第一次进入」的严格口径（含 minMs），续期口径不对外暴露。 */
  _detect: function () { return detect(true); },
  _inside: inside,
  /* 给 pet-event.js 用：悬停害羞要问同一套「在不在她身上（含外圈）」，
     两处各写一份几何必然算出两个答案。 */
  inside: inside,
};

})(window.Garden);
