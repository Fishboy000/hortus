/* 桌宠 · 计划落地庆祝 —— 「收好啦等夸」
   语义（12-10 用户定）：不是任意任务完成，而是「AI 提交的计划被用户同意，
   并且相关改动真正落地」之后播一次。触发点唯一：园丁 `execPlan` 在
   `await afterDataChange(res.plan)` 之后调 `G.gardener.onPlanApplied`，
   且只在全部勾选项都成功（`res.executed > 0 && !res.errors.length`）时发。
   丢弃计划 / 撤销计划 / AI 普通回复完成都不走这里。

   ★ 不动 curState：停靠态（summon）仍是 summon，待机态仍是 idle，
     只把 phase 临时改成 planDone，收尾按所在链路回站立待命 / 待机。
     这样抽屉的关窗、双击、敲击判定一行都不用改。
   ★ 趴着（hold/squat）时先走 squat 164→208 的起身段，再进庆祝；
     否则站姿片从躺姿硬切会跳。起身段被拖拽 / 关窗打断就静默让位。
   ★ 「等夸」是站姿演出，播完回站立待命（不回压扁）：她刚被夸，
     不该立刻趴回去；抽屉关掉时 `afterPanelClosedOutside` 会正常收回待机。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const C = {
  key: 'planDone',          // A 表映射到 assets/pet/收好啦等夸.webm（4.04s / 97 帧）
  end: 96,
  cooldownMs: 6000,         // 同一份计划反复点执行 / 连续两份计划，别叠着播
};

function S() { return G.pet.S; }
function M() { return G.pet.motion; }

let last = -1e9;
let token = 0;

/* 能否接手：只从「空闲待机」或「停靠链路里已经站/趴稳」进入。
   工作态、敲窗、传送、追鼠标、睡觉、拖拽都不抢。 */
function canPlay() {
  if (!S() || !S().ready || S().dragging || S().eventLock) return false;
  if (performance.now() - last < C.cooldownMs) return false;
  if (S().curState === 'idle' && S().phase === 'none') return true;
  if (S().curState !== 'summon') return false;
  return S().phase === 'hold' || S().phase === 'squat' || S().phase === 'stand';
}

/* 庆祝片本体。整段从 0 播到 96，不需要片内 seek；A 表启动时已转 blob，
   万一还没转好，http 源也能从第 0 帧整段播完（只是不能中途跳帧）。 */
function startClip(tok) {
  if (tok !== token || S().phase !== 'planDone') return;
  M().playRange(C.key, 0, C.end, 1, () => {
    if (tok !== token || S().phase !== 'planDone') return;
    G.pet.setPhase('none');
    if (S().curState === 'summon') { G.pet.summon.toStand(); return; }
    G.pet.react.toIdle(true);
  });
}

function play() {
  if (!canPlay()) return false;
  const prev = S().phase;
  const tok = ++token;
  last = performance.now();
  G.pet.clearTimers();                    // 掐掉待机掷骰 / 停靠链上挂着的定时器
  G.pet.setPhase('planDone');
  G.pet.log('🎉 计划落地：' + C.key + '（进入前 ' + prev + '）');

  if (prev === 'hold' || prev === 'squat') {
    M().setFace(M().NATIVE_FACE);
    M().playRange('squat', M().SQ_CHARGE.from, M().SQ_SPRING.to, M().CFG.riseRate, () => {
      if (tok === token && S().phase === 'planDone') startClip(tok);
    });
    return true;
  }
  startClip(tok);
  return true;
}

function bind() {
  if (!G.gardener) { G.pet.log('园丁组件未加载，计划落地信号挂不上'); return; }
  G.gardener.onPlanApplied = () => { play(); };
}

G.pet.planDone = {
  bind, play,
  state: () => ({ phase: S().phase, last, cooling: performance.now() - last < C.cooldownMs }),
};

bind();

})(window.Garden);
