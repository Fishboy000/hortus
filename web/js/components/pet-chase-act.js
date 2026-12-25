/* 桌宠 · 追到之后的互动（求摸摸 / 傲娇生气 / 原谅）
   用户 11-22 定：
     情况一 追到后要求摸摸；摸了 → 开心跃动（雀跃庆祝后半段）
     情况二 晾一分钟不理 → 傲娇生气：两种生气**随机**（12-23 加）——
            ① 侧脸鼓气（clickPout）：先播到侧脸鼓气卡住，再循环鼓气；被摸 → 转回正面＝原谅。
            ② 摆尾巴（tail）：循环摆尾巴，被摸 → 原谅 → 接尾段（余下摇尾→拍地→收势）。
            两种生气循环期都会隔二三十秒自言自语抱怨一句；**只有被摸**才收场
     情况三 当场把她丢一边（拖动 / 甩出）→ 静止后直接生气（跳过那一分钟）

   为什么单独成文件：pet-chase 只管「追」这一件事（rAF 位移 + 目标重算），
   追到之后是一套 等待 → 生气 → 原谅 的状态机 + 三个计时器，塞进去必然撑破 400 行。

   接口（11-22 23:26 改）：原来「摸」用**单击**顶替 —— 在本文件 document 捕获阶段吞掉 click。
   现在真正的抚摸语义在 `pet-stroke.js`（鼠标在她身上来回滑动，悬停不按键），
   本文件只通过 `G.pet.stroke.setHook({ active, onPet })` 接它的「摸着了吗」信号：
     · active() 为真时，stroke 收起自己的哼歌段，只当输入判定器；
     · onPet() 回来一次 = 被摸了一次 → 按阶段播雀跃 / 原谅。
   好处：点击不再兼职「摸」，戳一下只是 Q 弹（`toReact` 有 eventLock 闸，不会把鼓气换成挥手比心），
   拖拽仍然由 onDown/onUp 判（那是情况三），两条输入语义不再互相污染。

   状态放在本文件（不用新 curState 值）：curState 一直占着 'chase'，
   其他模块看到不是 idle 就不会来抢；被 AI 工作态抢走 phase 时静默退出（见 scheduleTalk）。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function C() { return G.pet.timing.CHASE_ACT; }
function T() { return G.pet.timing; }
function rnd(a) { return a[Math.floor(Math.random() * a.length)]; }

let mode = 'none';          // none / beg / pout
let poutKind = null;        // 本次生气形态：'pout'（clickPout 侧脸鼓气） / 'tail'（摆尾巴拍地）
let poutStage = 'intro';    // intro（起势） / loop（鼓气或摆尾循环） / back（原谅 / 收尾）
let begTimer = 0, talkTimer = 0, landTimer = 0;
let downOnPet = false;

/* ---------------- 抚摸挂钩（pet-stroke → 本状态机） ---------------- */
/* stroke 只负责判定，不懂「现在是在求摸还是在生气」；反过来本文件不该去碰鼠标轨迹。
   中间就靠这个 hook：active() 决定「现在该不该由我接管抚摸」，onPet() 是「摸着了一下」。
   每次进链装一次（幂等）—— pet-stroke 在 index.html 里排在本文件**后面**，
   所以不能在模块初始化时挂（那时 G.pet.stroke 还不存在）。 */
function installHook() {
  const st = G.pet.stroke;
  if (!st || !st.setHook) return;      // 老版本没有 hook 出口：不挂，退化成「只能等它自己晾完」
  st.setHook({
    active: function () {
      return mode === 'beg' || (mode === 'pout' && poutStage !== 'back');
    },
    onPet: function () {
      if (mode === 'beg') { praise(); return; }
      /* 起势段（0~introTo，还没鼓好脸）先不原谅：让她把这段气鼓完整，
         摸一下就顶掉半段起势会显得「根本没生气」。鼓气循环起来之后，一摸就软。 */
      if (mode === 'pout' && poutStage === 'loop') forgive();
    },
  });
}

function clearBeg() { if (begTimer) { clearTimeout(begTimer); begTimer = 0; } }
function clearTalk() { if (talkTimer) { clearTimeout(talkTimer); talkTimer = 0; } }
function clearLand() { if (landTimer) { clearInterval(landTimer); landTimer = 0; } }
function clearAll() { clearBeg(); clearTalk(); clearLand(); }

/* ---------------- 进入：追到 → 要摸摸 ---------------- */
/* 用户 11-22 改：求摸这段**不再循环某一段**——之前拿 idle 的 209~240（站桩呼吸）
   单独循环，接缝和原片的呼吸节奏对不上，观感像「卡在半截抖」。这里就是普通待机：
   idle 整段 0~241 循环，跟她在角落站着时一模一样，只是现在站在鼠标旁边等你摸。 */
function beg() {
  if (mode !== 'none') return false;
  const c = C();
  mode = 'beg';
  S().curState = 'chase';              // 仍占着「非待机」：掷骰链看到不是 idle 就不会插队
  S().eventLock = 'chaseAct';          // 整条事件链上锁（见 pet-mount::S.eventLock）
  G.pet.setPhase('beg');
  G.pet.clearTimers();                 // 收掉追捕期残余回调（含追捕 rAF 之外的定时）
  M().play(T().IDLE_BASE, { loop: true, rate: 1 });
  G.pet.assets.ensureBlob(c.joy.key);  // 预转 blob：等会儿摸到要立刻起播，不能现 fetch
  installHook();                       // 从现在起「她身上来回划」= 摸
  G.pet.say(rnd(c.begSay), 1600);
  G.pet.log('✿ 追到了 → 求摸摸（' + Math.round(c.begMs / 1000) + 's 没人理就生气）');
  begTimer = setTimeout(function () {
    begTimer = 0;
    /* 画面已经被别人抢走（AI 忙起来 / 被拖走 / 被唤出）：不再按「晾够一分钟」生气，
       直接安静退场，别把工作态顶回鼓气。 */
    if (mode !== 'beg') return;
    if (S().phase !== 'beg') { end(); return; }
    if (begAway()) return;
    pout();
  }, c.begMs);
  return true;
}

/* 窗口不在前台（人切去做别的事）：不把「晾满一分钟」算成生气 —— 气给谁看。
   静静退回待机，回来再追、再求摸都重新开始。 */
function begAway() {
  if (document.hasFocus() && !document.hidden) return false;
  G.pet.log('✿ 窗口不在前台 → 求摸摸静默收尾');
  end();
  G.pet.react.toIdle(true);
  return true;
}

/* ---------------- 情况一：被摸了 → 开心跃动 ---------------- */
function praise() {
  const j = C().joy;
  clearAll();
  mode = 'none';                       // 下面的回调只认 phase，不再认 mode
  S().eventLock = 'chaseAct';          // 雀跃还在播：随机链照样不许起（她刚摸完就被塞个吃冰淇淋很怪）
  G.pet.setPhase('praise');
  G.pet.say(rnd(j.say), 1400);
  G.pet.log('✿ 被摸了 → 开心跃动（' + j.key + ' f' + j.from + '~' + j.to + '，' + j.rate + '×）');
  G.pet.assets.ensureBlob(j.key).then(function () {
    if (S().phase !== 'praise') return;
    M().playRange(j.key, j.from, j.to, j.rate, function () {
      if (S().phase !== 'praise') return;
      M().setFace(M().NATIVE_FACE);    // 雀跃段是正面，回待机复位原生朝向
      G.pet.react.toIdle(true);
    });
  });
}

/* ---------------- 情况二/三：生气（两种形态随机） ---------------- */
function pickKind(kind) {
  const ks = C().poutKinds;
  if (kind && ks.indexOf(kind) >= 0) return kind;   // 传参只给探针 / 调试直调用
  return rnd(ks);
}

function pout(kind) {
  const p = C().pout;
  clearAll();
  mode = 'pout';
  poutKind = pickKind(kind);
  S().curState = 'chase';
  S().eventLock = 'chaseAct';
  /* 必须掐掉待机掷骰链：pout 只把 curState 占成 'chase'，掷骰链的 idle / acts 分支
     照样会 playIdle / playRandomClip 抢画面（playIdle 还会把 curState 改回 idle，
     于是下一次 move 桶又能起追、追到后 beg 顶掉生气）。11-22 实测复现过。 */
  G.pet.clearTimers();
  G.pet.setPhase('pout');
  installHook();                       // 气头上也认抚摸（循环起来后一摸就软）
  G.pet.say(rnd(p.say), 1500);
  if (poutKind === 'tail') {
    const t = C().tailPout;
    poutStage = 'loop';                // 摆尾没有起势段：直接进无缝循环
    G.pet.log('✿ 生气了（摆尾）→ 循环 尾巴拍地-生气循环 f' + t.loopFrom + '~' + t.loopTo + '（摸了才收尾）');
    G.pet.assets.ensureBlob(t.loopKey);
    G.pet.assets.ensureBlob(t.endKey); // 预转 blob：被摸的那一圈要立刻起播收尾段
    loopTail();
    return;
  }
  poutStage = 'intro';
  G.pet.log('✿ 生气了（鼓气）→ 起势 f0~' + p.introTo + '，之后循环侧脸鼓气 f' + p.loopFrom + '~' + p.loopTo);
  M().playRange(p.key, 0, p.introTo, 1, function () {
    if (mode !== 'pout' || poutKind !== 'pout' || poutStage !== 'intro') return;
    loopPout();
  });
}

/* 摆尾巴循环：每圈走到边界由 tailCycle 接手 —— 还在气头上就再起一圈；
   已被摸（poutStage='back'）就接 `tailPoutEnd` 收尾段（循环末帧→收尾首帧本就是原片相邻帧，
   不在半圈硬切，衔接是帧接帧的）。 */
function loopTail() {
  const t = C().tailPout;
  M().playRange(t.loopKey, t.loopFrom, t.loopTo, 1, tailCycle);
  scheduleTalk();
}

function tailCycle() {
  if (mode !== 'pout' || poutKind !== 'tail') return;
  if (poutStage === 'back') { playTailEnd(); return; }
  if (poutStage !== 'loop') return;
  const t = C().tailPout;
  M().playRange(t.loopKey, t.loopFrom, t.loopTo, 1, tailCycle);
}

/* 摆尾巴收尾段：从循环末帧的下一帧一路播到起身收势，播完回待机。 */
function playTailEnd() {
  const t = C().tailPout;
  G.pet.log('✿ 摆尾生气 → 原谅，接收尾段 f' + t.endFrom + '~' + t.endTo + ' → 待机');
  G.pet.assets.ensureBlob(t.endKey).then(function () {
    if (mode !== 'pout' || poutKind !== 'tail' || poutStage !== 'back') return;
    M().playRange(t.endKey, t.endFrom, t.endTo, 1, function () {
      if (mode !== 'pout' || poutKind !== 'tail' || poutStage !== 'back') return;
      end();
      G.pet.react.toIdle(true);
    });
  });
}

/* 鼓气循环：playRange 不传 onEnd 就会在段末自己回跳（见 pet-motion::playRange）。
   这一段是「卡在侧脸鼓气」——只要没人摸，她能一直这么倔着。 */
function loopPout() {
  const p = C().pout;
  poutStage = 'loop';
  M().playRange(p.key, p.loopFrom, p.loopTo, 1);
  scheduleTalk();
}

/* 循环期的小抱怨：区间随机，多句预设。被工作态抢了画面就不再自言自语。 */
function scheduleTalk() {
  const p = C().pout;
  clearTalk();
  const span = p.complainMs;
  talkTimer = setTimeout(function () {
    talkTimer = 0;
    if (mode !== 'pout' || poutStage !== 'loop') return;
    if (S().phase !== 'pout') { end(); return; }   // AI 忙起来了，画面已归它，静默退场
    G.pet.say(rnd(p.complainSay), 2400);
    G.pet.log('✿ 还在生气 · 抱怨一句');
    scheduleTalk();
  }, span[0] + Math.random() * (span[1] - span[0]));
}

/* 第二段：只有被摸才播 —— 从卡住处继续，转回正面＝原谅。
   摆尾形态：这里只把阶段切到 back + 说原谅台词，让当前这一圈摆完由 tailCycle 自然接进收尾段。 */
function forgive() {
  const p = C().pout;
  clearTalk();
  if (poutKind === 'tail') {
    if (poutStage !== 'loop') return;
    poutStage = 'back';
    G.pet.say(rnd(p.forgiveSay), 1800);
    G.pet.log('✿ 被摸了 → 原谅（摆尾这一圈走完接收尾段）');
    return;
  }
  poutStage = 'back';
  G.pet.say(rnd(p.forgiveSay), 1800);
  G.pet.log('✿ 被摸了 → 原谅（f' + p.backFrom + '~' + p.backTo + '）→ 待机');
  M().playRange(p.key, p.backFrom, p.backTo, 1, function () {
    if (poutStage !== 'back') return;
    end();
    G.pet.react.toIdle(true);
  });
}

function end() {
  mode = 'none';
  poutKind = null;
  poutStage = 'intro';
  clearAll();
  downOnPet = false;
  /* 只在这里放锁，收口的两条路（forgive 播完 / 被打断后静默退场）都会经过。
     另外 pet-react.toIdle 里也兜底清一次 —— 外部接管把她拽回待机时这个函数跑不到。 */
  if (S().eventLock === 'chaseAct') S().eventLock = null;
}

/* ---------------- 被丢一边：落地后直接生气 ---------------- */
/* 松手之后有两路落地：快甩走 pet-throw 抛物线、慢放走素材回落段，
   两条最终都会把 curState 交回 idle。所以这里只认 idle ——
   别把 'chase' 也当「停稳」：她生气时 curState 本来就是 'chase'，
   那样会在她还在飞的时候就再骂一遍（11-22 实测重复进 pout 两次）。

   ★ 超时口径（用户 11-22 报「力度大弹几轮之后不生气」）：
   原来一律 5s（100 轮 × 50ms）就放弃。可抛物线弹跳是按 RESTITUTION 0.68 收敛的，
   狠甩一记要飞 8~11s（pet-throw::MAX_FLIGHT_SEC 兜底 12s）—— 5s 时她还在半空，
   判超时直接静默收工，落地后自然没人接手。现在改成：**还在飞就死等，不计超时**；
   飞行由 throw 自己收（12s 硬顶 + 落地回调必给一个 idle），不会挂死。
   非飞行期仍留 5s 兜底，防「被别的链路接管、永远等不到 idle」。 */
function afterDrag() {
  clearAll();
  if (mode === 'none') return;         // 正常拖着玩（不在求摸/生气里）不触发
  const wasPout = mode === 'pout';
  const TH = G.pet.throw;
  let wait = 0;
  landTimer = setInterval(function () {
    if (TH && TH.isFlying()) { wait = 0; return; }   // 弹射中：多弹几轮也等，落地才算数
    if (S().curState !== 'idle') {
      if (++wait > 100) clearLand();    // 不在飞却 5s 没交回 idle → 放弃，别一直轮询
      return;
    }
    clearLand();
    if (mode === 'none') return;
    G.pet.log('✿ 被丢到一边' + (wasPout ? '（还在气头上）' : '') + ' → 直接生气');
    pout();
  }, 50);
}

/* ---------------- 事件 ---------------- */
/* 本文件只判**拖拽**（情况三）。「摸」在 pet-stroke 的 pointermove 里，
   单击**不再**兼职抚摸（用户 11-22 23:26）：戳一下就是戳一下 —— Q 弹与音效由 pet-react
   自己放，`toReact` 那条 `if (S().eventLock) return false;` 保证不会把鼓气换成挥手比心，
   所以这里既不吞 click 也不补手感。 */
function onDown(e) {
  if (mode === 'none') return;
  const t = e.target;
  if (t && t.closest && t.closest('.pet')) downOnPet = true;
}

function onUp() {
  if (!downOnPet) return;
  downOnPet = false;
  /* 捕获阶段先于 pet-mount 的 pointerup：拖拽中此刻 curState 还是 'drag'，
     松手后才会变 thrown / idle —— 这一眼就能分辨「拖走」还是「只是戳了一下」。 */
  if (S().curState === 'drag' || S().curState === 'thrown') afterDrag();
}

document.addEventListener('pointerdown', onDown, true);
document.addEventListener('pointerup', onUp, true);
document.addEventListener('pointercancel', function () { downOnPet = false; }, true);

G.pet.chaseAct = {
  beg: beg, praise: praise, pout: pout, forgive: forgive, end: end,
  state: function () {
    return { mode: mode, kind: poutKind, stage: poutStage, begTimer: !!begTimer,
             talkTimer: !!talkTimer, landTimer: !!landTimer };
  },
};

})(window.Garden);
