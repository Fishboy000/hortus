/* 桌宠 · 交接给工作台 —— 她办不了的事（读 / 查 / 改数据）不拒绝，而是带着这句话
   跑到右侧 AI 助手的停靠位、趴下把抽屉召唤出来、新开一段对话把原话发过去，然后
   点一下输入框站起待命。

   设定上她和园丁是同一个人：她能在界面上随手拨两下（切主题 / 跳页 / 开面板），
   园丁那扇窗是工作台、能动数据。所以「她办不了」不是终点，是「换个地方接着干」。
   提示词里她会给 `handoff: true`，这句话就是交接的起点（见 pet_persona._handoff）。

   为什么单独成文件：pet-order.js（335 行）和 pet-react.js（397 行）都贴着 400 行红线，
   这条链又有自己的时序（跑位 → 趴下 → 建会话 → 发送 → 站起），塞进谁家都会撑破。
   依赖全部运行时取（G.pet.summon / G.gardenerKit），和现有拆法一致，不构成加载顺序依赖。

   复用而不新写：跑位趴下是 pet-summon 的 toSummon()（它自己在 enterHold 里开抽屉），
   站起是 react 的 springUp()（由 bindInput 的 pointerdown 触发）。用户 08:54 明确
   要求「站起不用新写逻辑，自动点一下输入框就行」，所以这里派真事件，不另铺动画。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const HOLD_POLL_MS = 120;      // 跑位到趴下是动画驱动的，只能轮询
const HOLD_WAIT_MS = 9000;     // 等不到趴下就放弃：被拖走 / 被打断 / 抽屉没开出来
const SESSION_WAIT_MS = 6000;  // 新开对话要打接口，给个上限，别一直挂着
const ORDER_LINGER_MS = 700;   // 到点后让那句话在吩咐框里再停一拍再收框
const STAND_POKE_MS = 1200;    // 派完 pointerdown 这么久还趴着，就直接喊 springUp 兜底
const STAND_WAIT_MS = 4200;    // 等站起的上限（一次弹起约 1.9s，留足余量）
const STAND_BEAT_MS = 260;     // 站定后停一拍卖才发送：工作态一接管就看不到「站起来」了

let runId = 0;                 // 连发两句时只让最后一句的交接生效

function S() { return G.pet.S; }
function log(msg) { G.pet.log('⇥ ' + msg); }

/* 入口：`text` 是用户原话（不是她改写的那句）。园丁拿到的必须是他刚才说的东西，
   转述一遍就等于让模型替他重讲一遍需求，改一个字都可能不是他要的。

   返回 false = 这条链压根没接上（组件缺失），调用方保持原样、只当她回了一句话。 */
function run(text) {
  const pet = G.pet;
  const K = G.gardenerKit;
  if (G.petroute && G.petroute.of(text)) {
    log('桌宠域 → 不交接');
    return false;
  }
  if (!pet || !pet.summon || !G.gardener || !K || !K.chat || !K.sessions || !K.st) {
    log('工作台组件不在 → 不交接');
    return false;
  }
  const id = ++runId;
  const alive = () => id === runId;
  log('交接：' + String(text).slice(0, 24) + ' → 工作台');

  /* 她可能已经趴在待命位（抽屉上一轮就没人关）——那就不用再跑一趟。
     其余情况交给 toSummon：跑位 → 收脚 → 压缩 → 压扁待命（内部会开抽屉）。 */
  if (!(S() && S().phase === 'hold')) pet.summon.toSummon();

  waitHold(alive, () => {
    /* 抽屉这时候已经出来了（enterHold 里 openPanel），吩咐框该收了 ——
       用户 08:54 定的时序：蹲下召唤出 AI 助手聊天框后，这时收起桌宠聊天框。 */
    setTimeout(() => {
      if (!alive()) return;
      if (pet.order) pet.order.close();
      void deliver(alive, text, K);
    }, ORDER_LINGER_MS);
  });
  return true;
}

function waitHold(alive, done) {
  const began = Date.now();
  const tick = () => {
    if (!alive()) return;
    const s = S();
    if (!s) return;
    if (s.phase === 'hold') { done(); return; }
    /* curState 退回 idle 说明她半路被戳/被拖走，链路已经不由我们做主了 */
    if (Date.now() - began > HOLD_WAIT_MS || s.curState === 'idle') {
      log('等不到趴下（curState=' + s.curState + ' / phase=' + s.phase + '）→ 放弃交接');
      G.pet.say('没能拉开工作台，你点右上角试试', 2400);
      return;
    }
    setTimeout(tick, HOLD_POLL_MS);
  };
  setTimeout(tick, HOLD_POLL_MS);
}

/* 新开一段对话：create() 内部忙时会 toast 拒绝、失败也自己吞，都不抛异常，
   所以只能看 sessionId 变没变来判成败（变了 = 真的新开了一段）。 */
function newSession(K) {
  return new Promise((resolve) => {
    const before = K.sessions.current();
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      resolve(K.sessions.current() !== before);
    };
    Promise.resolve(K.sessions.create()).then(finish, finish);
    setTimeout(finish, SESSION_WAIT_MS);
  });
}

async function deliver(alive, text, K) {
  const dom = K.st.dom;
  if (!dom || !dom.input) {
    log('抽屉 DOM 不在 → 放弃');
    G.pet.say('工作台没打开，你点右上角试试', 2400);
    return;
  }
  const fresh = await newSession(K);
  if (!alive()) return;
  log(fresh ? '已新开一段对话' : '没能新开（多半是上一段还在回复）');
  dom.input.value = text;
  const busy = !!K.st.busy;
  /* 先站起、再发送。反过来的话 AI 一忙她就切工作态，而工作态是站姿素材 ——
     从趴姿直接切是一下硬跳（pet-work.js::riseThenError 的注释记过同一条）。
     等她站定了再发，切过去是「站→站」，顺；用户要的「站起待命」也保住了。
     等待只有一次弹起（约 1.9s），发完他就能看到工作台开始干活。 */
  standUp(alive, () => {
    if (!alive()) return;
    if (busy) {
      /* 有活在跑：把话放进输入框、不替他按回车 —— 半路插话会把正在做的活挤掉 */
      log('工作台正忙 → 话留在输入框');
      G.pet.say('工作台还忙着，话我放框里了', 2600);
      return;
    }
    K.chat.send();
    const sent = !!K.st.busy;        // send() 里 setBusy(true) 是同步的，调用完就能读
    log(sent ? '原话已交给园丁' : '没能发出去');
    if (!sent) G.pet.say('没能替你发出去，你按一下回车', 2600);
  });
}

/* 站起：走现成的那条路。pet-react 的 bindInput 在 document 捕获阶段监听 pointerdown，
   落到 #gdInput 就置 inputWanted 并调 springUp() —— 和用户自己点输入框完全同一条。
   不新写起身逻辑（用户 08:54 要求）；站定（phase=stand）后回调，让调用方接着发消息。
   事件没落到（输入框被遮挡等）就直接喊一声 springUp 兜底，不让人卡在趴着。 */
function standUp(alive, done) {
  if (!alive()) return;
  const inp = document.getElementById('gdInput');
  if (inp) {
    const made = typeof window.PointerEvent === 'function'
      ? new window.PointerEvent('pointerdown', { bubbles: true, cancelable: true })
      : new Event('pointerdown', { bubbles: true });
    inp.dispatchEvent(made);
    if (inp.focus) inp.focus();     // 焦点留在输入框：他接着就能补一句
  }
  const began = Date.now();
  let poked = false, fired = false;
  const tick = () => {
    if (!alive() || fired) return;
    const s = S();
    if (!s) return;
    if (s.phase === 'stand' || (s.curState === 'idle' && s.phase === 'none')) {
      /* 站定后停一小拍再撒手：紧贴着发送的话工作态会立刻接管，用户根本看不到
         「站起来了」这一下（实测 stand 只存在几毫秒）。 */
      fired = true;
      setTimeout(() => { if (alive()) done(); }, STAND_BEAT_MS);
      return;
    }
    if (!poked && Date.now() - began > STAND_POKE_MS) {
      poked = true;
      if (s.phase === 'hold' && G.pet.summon) {
        log('pointerdown 没把她叫起来 → 直接 springUp');
        G.pet.summon.springUp();
      }
    }
    if (Date.now() - began > STAND_WAIT_MS) {
      fired = true;
      done();                                   // 别让交接永远挂着
      return;
    }
    setTimeout(tick, 100);
  };
  setTimeout(tick, 100);
}

G.pet.handoff = { run, isRunning: () => runId > 0 };
})(window.Garden);
