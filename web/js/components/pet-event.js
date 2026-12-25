/* 桌宠 · 小额 B 层事件（点子池 #6 悬停害羞 / #8 回到页面，用户 23:58 点单）
   —— 两条都是「某个可观测输入发生的那一下 → 插一小段动作 → 回待机」，
   不产生位移、不占 eventLock、不碰随机池，所以合在一个文件里共用同一个执行器。

   #6 悬停两秒害羞：鼠标停在她身上（含 70px 外圈）**不动** 2s 才触发。
       划过不算 —— 划过频繁，那是抚摸（pet-stroke）的地盘；两件事必须分开，
       否则「想摸她」会先蹦一段害羞。
   #8 切走回来她找你：`visibilitychange` 回到页面 → 东张西望，好像刚在找你。
       切标签/切走窗口都算，但带 60s 冷却，免得来回切两次就播两遍。
       ★ 桌面端还要一条 `focus`：WebView2 最小化再还原不发 visibilitychange（07:22 用户实测）。

   共用门禁：只在干净待机时插一段；播放中/工作态/事件链/正被摸/花盘开着统统不插。
   执行器 `play()` 的收尾三件套和 pet-stroke 一致：令牌作废迟到回调、只在自己的
   curState 上才回待机、不反手掐别人的链。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function E() { return G.pet.timing.EVENT; }

/* 自主动作总开关（设置里的「随机动作」/ 管理里的「小动作」）：
   关掉后「切回来东张西望」不再自己发生；悬停害羞是主动互动，不归它管。 */
function autoOn() {
  if (!G.pet.react || !G.pet.react.randomOn) return true;
  return G.pet.react.randomOn();
}

let token = 0;
let watchTimer = 0;
let hoverTimer = 0;
let armed = false;
let lastPt = null;
/* 冷却起点用 -1e9 而不是 0：performance.now() 从页面加载起算，页面刚开时
   「now - 0」只有几十秒，会被 30s/60s 的冷却当成「刚刚播过」而一口吞掉第一次
   （探针 C2/D1 就是栽在这儿）。 */
let cool = { shy: -1e9, gaze: -1e9 };
let gazeRetry = 0, gazeTimer = 0;

/* 「正在播一段动作」的播放器判据（抚摸侧 11-23 已不再拿它挡进入；这里只服务本文件自己的门控） */
function busyAct() {
  const v = G.pet.video();
  if (!v || !v.dataset.key) return false;
  if (v.dataset.key === G.pet.timing.IDLE_BASE) return false;
  return !v.paused && !v.ended;
}

function canOnce() {
  if (S().curState !== 'idle' || S().phase !== 'none' || S().eventLock) return false;
  if (G.pet.stroke && G.pet.stroke.state().active) return false;
  if (G.pet.menu && G.pet.menu.isOpen()) return false;
  return !busyAct();
}

function guard(ms) {
  if (watchTimer) clearTimeout(watchTimer);
  watchTimer = setTimeout(function () {
    watchTimer = 0;
    if (S().curState !== 'shy' && S().curState !== 'gaze') return;
    G.pet.log('✨ 小额事件收尾兜底：回调没来，强制回待机');
    token++;
    G.pet.react.toIdle(true);
  }, ms);
}

/* tag 同时当 curState 用：'shy' / 'gaze'。
   不借用 'react' —— 那条判定会让点击在播放期间静默失效（`toReact` 里 `curState==='react'` 早退），
   而「害羞的时候戳她」应该是能戳动的。 */
function play(key, endFrame, tag) {
  const tok = ++token;
  S().curState = tag;
  G.pet.setPhase('none');
  G.pet.clearTimers();
  G.pet.log('✨ ' + tag + ' → ' + key);
  guard(E().watchMs);
  M().playRange(key, 0, endFrame, 1, function () {
    if (tok !== token || S().curState !== tag) return;
    if (watchTimer) { clearTimeout(watchTimer); watchTimer = 0; }
    G.pet.react.toIdle(true);
  });
}

/* 通用一次性片段出口（12-22，音乐扩展的听歌动作）：只在干净待机时可用，
   整段播完自己回待机；被点击 / 拖拽 / 菜单 / 工作态接管时按 curState 判据自然作废。 */
function playOnce(key, tag) {
  if (!canOnce()) return false;
  play(key, Math.round(M().DUR * M().FPS) - 1, tag || 'clip');
  return true;
}

/* ---------------- #6 悬停两秒害羞 ---------------- */

function clearHover() {
  if (hoverTimer) { clearTimeout(hoverTimer); hoverTimer = 0; }
  armed = false;
}

/* 取消还没跑的「回来」重试；关随机动作时也要把冷却记上，
   免得开了又关、旧 retry 正好在空档里补一段张望。 */
function cancelGaze() {
  if (gazeTimer) { clearTimeout(gazeTimer); gazeTimer = 0; }
  gazeRetry = 0;
  cool.gaze = performance.now();
}

function fireShy() {
  hoverTimer = 0;
  armed = false;
  /* 停住那一刻的位置还要不要认：鼠标可能已经滑走（滑走会有新的 pointermove 清掉我们，
     这里再查一次是兜「最后一次移动就停在圈边上」的情况）。 */
  if (!lastPt || !G.pet.stroke || !G.pet.stroke.inside(lastPt.x, lastPt.y)) return;
  if (performance.now() - cool.shy < E().hoverCoolMs) return;
  if (!canOnce()) return;
  cool.shy = performance.now();
  play('clickShy', M().clickEnd('clickShy'), 'shy');
}

function onHoverMove(e) {
  /* 按着（拖拽）不算停住；正被摸也不算 —— 摸是持续动作，不是「停着」 */
  if (e.buttons !== 0 || (G.pet.stroke && G.pet.stroke.state().active)) { clearHover(); return; }
  if (!G.pet.stroke || !G.pet.stroke.inside(e.clientX, e.clientY)) { clearHover(); return; }
  /* 12-10 修：以前只 arm 一次、之后移动不重置，连续摸 2s 会先蹦「悬停害羞」，
     把抚摸入口挡掉。现在按真实位移重置计时：移动就重新等 2s，停住才计时。 */
  const p = { x: e.clientX, y: e.clientY };
  const moved = !lastPt || Math.hypot(p.x - lastPt.x, p.y - lastPt.y) > 2;
  lastPt = p;
  if (!moved && hoverTimer) return;     // 原地小抖：让已有计时走完
  if (hoverTimer) { clearTimeout(hoverTimer); hoverTimer = 0; }
  armed = true;
  hoverTimer = setTimeout(fireShy, E().hoverMs);
}

/* ---------------- #8 切走回来她找你 ---------------- */

/* ★ 睡觉优先（用户 18:24 报的叠加）：切后台几分钟再回来时，「离开够久 → 睡觉」和
   「回来 → 东张西望」是同一个真实事件的两半，两条链会各抢一次。
   语义上人走了那么久，回来看到她在睡、一动鼠标就被叫醒 —— 这**已经是**对「你回来」的
   回应了，再补一段张望就是「睡完觉立刻东张西望」。判据与 pet-nap 同源（读它的 state），
   不另立一套阈值：只要已经睡着 / 已经在 nap 里 / 沉默计时已够入睡，就让路。 */
function gazeTaken() {
  if (S().curState === 'nap') return true;
  const nap = G.pet.nap;
  if (!nap) return false;
  const st = nap.state();
  return st.asleep || st.idleMs >= G.pet.timing.NAP.idleMs;
}

function onVisible() {
  if (document.hidden) { clearHover(); return; }   // 切走的瞬间顺手收掉悬停计时
  /* 「随机动作 / 小动作」关着：回来时不再自己补一段东张西望；
     点击 / 悬停害羞这些主动互动仍照常。 */
  if (!autoOn()) {
    cancelGaze();
    return;
  }
  if (performance.now() - cool.gaze < E().gazeCoolMs) return;
  /* 这一趟回来归睡眠链管：清掉可能还挂着的重试，并记一次「已回应」——
     不记冷却的话，她惊醒回待机那一瞬 retry 正好命中，还是会补上张望。 */
  if (gazeTaken()) {
    if (gazeTimer) { clearTimeout(gazeTimer); gazeTimer = 0; }
    gazeRetry = 0;
    cool.gaze = performance.now();
    return;
  }
  /* 回来时她正好在播一段动作 / 正被摸 / 花盘开着：这一下「你在找她」不能白丢，
     等她空下来补一次（最多 4 次 ≈ 5s，再久就不该演「刚发现你回来」了）。 */
  if (!canOnce()) {
    if (gazeRetry < 4) { gazeRetry++; gazeTimer = setTimeout(onVisible, 1200); }
    return;
  }
  if (gazeTimer) { clearTimeout(gazeTimer); gazeTimer = 0; }
  gazeRetry = 0;
  cool.gaze = performance.now();
  /* 她东张西望 = 看见你回来了 = 你在场，那接下来就不该「刚张望完就打哈欠睡」：
     把沉默计时重新起算（只刷时间戳，不动睡眠态、不叫醒）。 */
  if (G.pet.nap && G.pet.nap.touch) G.pet.nap.touch();
  play('东张西望', Math.round(M().DUR * M().FPS) - 1, 'gaze');
}

document.addEventListener('pointermove', onHoverMove, { passive: true });
document.addEventListener('pointerdown', clearHover, { passive: true });
document.addEventListener('visibilitychange', onVisible);
/* ★ 只有 visibilitychange 不够：WebView2 里「最小化再还原」不会把页面切成 hidden
   （页面始终算 visible），所以收窗再打开时一条事件都没有 —— 用户 07:22 实测「东张西望
   根本没触发」就是这个。补一条 focus：还原窗口、从别的程序点回来都会触发，冷却照旧 60s。
   延 150ms 是为了让「点回来那一下的单击/双击」先落地：否则 focus 抢在 click 前面
   起一段东张西望，紧接着又被点击回应顶掉，看着像闪了一下。
   blur 顺手把悬停计时收掉（窗口都不是激活态了，"停在她身上"这件事不成立）。 */
window.addEventListener('focus', function () { setTimeout(onVisible, 150); });
window.addEventListener('blur', clearHover);

/* 开关关掉时把还没跑的重试清掉，别等 1.2s 后再补一段张望。
   这里自己订阅，pet-react 不必知道事件链。 */
if (G.pet.prefs && G.pet.prefs.onChange) {
  G.pet.prefs.onChange(function () { if (!autoOn()) cancelGaze(); });
}

G.pet.event = {
  state: function () {
    return { armed: armed, cooling: Math.round(performance.now() - cool.shy), token: token };
  },
  playOnce: playOnce,
  cancelGaze: cancelGaze,
  /* 给探针：不用真等 2 秒 / 真切标签 */
  _shy: function () { fireShy(); },
  _gaze: function () { onVisible(); },
  /* 给 pet-nap：这趟「回来」已经由睡眠链回应（睡着 / 被叫醒），别再补张望。
     必须在 nap 侧调用 —— 只靠 onVisible 自己的判定挡不住「retry 跨过一趟短睡」。 */
  _consumeGaze: function () {
    if (gazeTimer) { clearTimeout(gazeTimer); gazeTimer = 0; }
    gazeRetry = 0;
    cool.gaze = performance.now();
  },
  _hoverAt: function (x, y) { onHoverMove({ clientX: x, clientY: y, buttons: 0 }); },
  _canOnce: canOnce,
};

})(window.Garden);
