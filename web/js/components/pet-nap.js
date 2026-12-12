/* 桌宠 · 偷懒被你抓（点子池 #3，用户 23:58 点单，C 层真状态机）
   —— 不是「随机播一段瞌睡」，而是：**她有自己的时间**，是你回来把她吵醒了。

   三态：
     yawn  打哈欠（一次，10s）—— 还在清醒边缘，这时候动鼠标她就不睡了（直接取消）
     sleep 原地小憩沉眠（循环）—— 真睡着了，能挂很久
     wake  打瞌睡被惊醒（一次，10s）→ 回待机

   触发：**5 分钟没有任何鼠标/键盘输入**（document 级别的 pointermove/down、keydown、wheel）。
   为什么用「输入」而不是「她自己的状态」：她本来就是装饰物，判断「人还在不在」只有输入这一个信号。

   门控（与 pet-stroke 同口径，且比它更严）：
     curState === 'idle' && phase === 'none' && 没有 eventLock
     没有被抚摸 / 菜单开着 / 正播一段随机动作
   —— 否则「AI 在忙的时候她睡过去」「你正在摸她突然睡着」都会很难看。

   退出：任何输入立刻醒（`wake()`）；工作态/唤出/点击把画面抢走时**静默退场**，
   绝不反手 toIdle 掐别人的链（`pet-stroke` 踩过这条，照抄）。
   curState 会占到 'nap'，所以掷骰链三处判定自动把她按住，不用另加锁。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function N() { return G.pet.timing.NAP; }

/* 「随机动作 / 小动作」关掉时，睡眠这条自主链也要停：
   它不是掷骰分支，原来自带 5 分钟计时，会绕过开关自己打哈欠。 */
function autoOn() {
  if (!G.pet.react || !G.pet.react.randomOn) return true;
  return G.pet.react.randomOn();
}

let lastInput = performance.now();
let asleep = false;
let stage = '';        // '' | 'yawn' | 'sleep' | 'wake'
let token = 0;
let watchTimer = 0;

/* 能不能开始睡：干净的待机才够格 */
function free() {
  if (!autoOn()) return false;
  if (S().curState !== 'idle' || S().phase !== 'none' || S().eventLock) return false;
  if (G.pet.stroke && G.pet.stroke.state().active) return false;   // 正被摸
  if (G.pet.menu && G.pet.menu.isOpen()) return false;             // 花盘开着
  /* 正在播一段随机动作：让她播完（播放器判据；抚摸侧 11-23 已删掉同源的门） */
  const v = G.pet.video();
  if (v && v.dataset.key && v.dataset.key !== G.pet.timing.IDLE_BASE && !v.paused && !v.ended) return false;
  return true;
}

/* 收尾兜底：播放回调没来（被别的段顶掉）也不能让 curState 卡在 'nap'，
   否则掷骰链永远不恢复 —— 「她不刷新动作了」这类 bug 十有八九是这么来的。 */
function guard(ms) {
  if (watchTimer) clearTimeout(watchTimer);
  watchTimer = setTimeout(function () {
    watchTimer = 0;
    if (S().curState !== 'nap') return;
    G.pet.log('😴 收尾兜底：回调没来，强制回待机');
    reset();
    G.pet.react.toIdle(true);
  }, ms);
}

function reset() {
  asleep = false;
  stage = '';
  token++;
  if (watchTimer) { clearTimeout(watchTimer); watchTimer = 0; }
}

/* 关开关时立即收掉睡眠态；只有这趟画面还归睡眠链才回待机，
   工作/唤出/点击已经把画面抢走时只清内部状态，别反手抢别人的链。 */
function cancel() {
  if (!asleep) return;
  const owned = S().curState === 'nap';
  G.pet.log('😴 随机动作已关，取消睡眠态');
  reset();
  if (owned) G.pet.react.toIdle(true);
}

/* ★ 这一趟「回来」由睡眠链回应（睡着 / 被叫醒），别再补一段东张西望
   （用户 18:24 报「睡完觉马上就东张西望」）。pet-event 那边也会在 onVisible 里让路，
   但它的重试定时器可能跨过一趟短睡，所以两边都要收：这里主动把它的待办清掉并记冷却。 */
function takeGaze() {
  if (G.pet.event && G.pet.event._consumeGaze) G.pet.event._consumeGaze();
}

function begin() {
  if (asleep || !free()) return;
  asleep = true;
  stage = 'yawn';
  takeGaze();
  const tok = ++token;
  S().curState = 'nap';
  G.pet.setPhase('none');
  G.pet.clearTimers();                       // 掐掉在跑的掷骰/gap（同 stroke/chase 口径）
  G.pet.log('😴 好几分钟没动静了，先打个哈欠');
  guard(N().watchMs);
  M().playRange(N().yawn, 0, Math.round(M().DUR * M().FPS) - 1, 1, function () {
    if (tok !== token || stage !== 'yawn') return;
    fallAsleep();
  });
}

function fallAsleep() {
  stage = 'sleep';
  const tok = ++token;                       // 作废 yawn 的迟到回调
  if (watchTimer) { clearTimeout(watchTimer); watchTimer = 0; }
  G.pet.log('😴 睡着（先坐下 f' + N().sitFrom + '~' + N().sitTo + '，再 f' +
            N().sleepFrom + '~' + N().sleepTo + ' 坐着睡循环，动一下鼠标就醒）');
  /* ① 先坐下：哈欠片全程站着，不补这一段就是「站姿直切坐姿」。
     ② 只循环「坐着睡」那一段：整段 loop 会把片尾的「起身 → 睁眼」也演一遍，
        看起来就是睡了起来、起来又睡（用户 07:22 报）。不传 onEnd = 到段末自己回跳。 */
  M().playRange(N().sleep, N().sitFrom, N().sitTo, 1, function () {
    if (tok !== token || stage !== 'sleep') return;
    M().playRange(N().sleep, N().sleepFrom, N().sleepTo, 1);
  });
}

function wake() {
  if (!asleep || stage === 'wake') return;
  takeGaze();
  /* 还在打哈欠 → 她其实没睡，直接取消，别硬演一段「惊醒」 */
  if (stage === 'yawn') {
    G.pet.log('😴 哈欠打到一半被叫住，不睡了');
    const owned = S().curState === 'nap';
    reset();
    if (owned) G.pet.react.toIdle(true);
    return;
  }
  asleep = false;
  stage = 'wake';
  const tok = ++token;
  G.pet.log('😮 被吵醒 → 先起身（f' + N().riseFrom + '~' + N().riseTo + '）再切 ' + N().wake);
  guard(N().watchMs);
  /* 坐着睡 → 站姿之间必须有一次起身：惊醒片从头就是站着的，直接切会「坐姿跳站姿」。
     起势段用的就是沉眠片里自带的那 10 帧（f172~f182，片内硬切成站姿），
     两段共用一个 token，任何一段的迟到回调都作废。 */
  M().playRange(N().sleep, N().riseFrom, N().riseTo, 1, function () {
    if (tok !== token || S().curState !== 'nap') return;
    M().playRange(N().wake, N().wakeFrom, N().wakeTo, 1, function () {
      if (tok !== token || S().curState !== 'nap') return;
      reset();
      G.pet.react.toIdle(true);
    });
  });
}

/* 任何输入都算「人还在」：醒着就只刷新时间戳，睡着就叫醒她。 */
function onInput() {
  lastInput = performance.now();
  if (asleep) wake();
}

/* 巡检：不靠「一次性 5 分钟定时器」——她要是在第 4 分钟开始播一段动作，
   定时器到点时 `free()` 不成立就白白错过一整天。15s 探一次总能等到空档。 */
function tick() {
  if (!autoOn()) {                           // 开关关着：不新睡，已经睡着的立即收
    if (asleep) cancel();
    return;
  }
  if (asleep) {
    if (S().curState !== 'nap') {             // 点击/拖拽/唤出抢走了画面
      G.pet.log('😴 画面被接管，取消睡眠态（不抢别人的链）');
      reset();
      return;
    }
    if (S().phase !== 'none') {               // 工作态接管（work 只改 phase 不动 curState）
      G.pet.log('😴 工作态接管，取消睡眠态');
      asleep = false;
      stage = '';
      token++;
      if (watchTimer) { clearTimeout(watchTimer); watchTimer = 0; }
      return;
    }
    return;
  }
  /* 孤儿态：没在睡但 curState 还是 'nap'（上面被接管后 work 又回待机失败等），兜一把 */
  if (S().curState === 'nap' && S().phase === 'none') {
    G.pet.log('😴 孤儿 nap 态，回待机');
    G.pet.react.toIdle(true);
    return;
  }
  if (performance.now() - lastInput < N().idleMs) return;
  begin();
}

document.addEventListener('pointermove', onInput, { passive: true });
document.addEventListener('pointerdown', onInput, { passive: true });
document.addEventListener('wheel', onInput, { passive: true });
document.addEventListener('keydown', onInput, { passive: true });

setInterval(tick, N().checkMs);

/* 开关一关就收掉当前睡眠；这里自己订阅，pet-react 不必知道睡眠链。
   其它设置变化也会触发，cancel 只在真睡着时动作。 */
if (G.pet.prefs && G.pet.prefs.onChange) {
  G.pet.prefs.onChange(function () { if (!autoOn()) cancel(); });
}

G.pet.nap = {
  state: function () {
    return { asleep: asleep, stage: stage, idleMs: Math.round(performance.now() - lastInput) };
  },
  cancel: cancel,
  /* 给探针/手动验证：立刻进入、立刻叫醒，不用真等 5 分钟 */
  _begin: begin,
  _sleep: fallAsleep,
  _wake: wake,
  _tick: tick,
  _reset: function () { reset(); lastInput = performance.now(); },
  _free: free,
  /* 她在「看见你」之后不该立刻睡：东张西望演完把沉默计时重新起算（不动睡眠态）。 */
  touch: function () { lastInput = performance.now(); },
};

})(window.Garden);
