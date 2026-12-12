/* 桌宠 · 敲击收窗 —— 「她敲一下边框，窗才跟着收」
   用户 14:30 定：不能窗先没了她敲空气，必须手落到底那一帧窗才动。

   为什么单独成文件：这条链是**唯一**走 canvas 离散帧序列（KNOCK_SEQ 19 帧）的交互，
   身位还要跟着帧号做前倾曲线（不是位移曲线、也不是视频倍速），跟 pet-react 里
   其余全是「视频 + playRange」的链路不是一回事。留在一起会让 pet-react 顶破 400 行红线。

   两个坑（都实测过，别退回）：
   1. playSeq 必须**先画帧再判命中**，否则 close() 会比命中帧早一帧；
   2. 敲完要停一拍（CFG.knockRest）再翻面切待机 —— 13 帧收势刚走完就 setFace+idle，
      看着像被掐断（用户 11-22 报「推完立刻向左转」）。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }

/* 已经在停靠链路里（她站在抽屉边）：敲一下边框再关窗。 */
function knockClose() {
  /* 已经在敲就别重开一段：playKnock 会以「当前身位」为基准再倾一次，
     连点两下就会累积位移（她一路蹭到抽屉里面）。 */
  if (S().phase === 'knock') return;
  /* 正在跑位/收脚（双击第二下落在跑位途中）：别在半路敲，到位后 summonToClose
     的 arrive 自己会敲。 */
  if (S().phase === 'run' || S().phase === 'collect') return;
  /* 窗都要收了，她不该还在敲键盘：清标记、交给敲击动画接管画面。
     只清标记不播收口，否则会和敲击抢同一部 <video>。 */
  if (G.pet.work) G.pet.work.reset();
  S().closingByPet = true;
  playKnock({
    onHit: () => {
      if (G.pet.react.panelOpen()) G.gardener.close();
      G.pet.log('抽屉收起（卡在敲到边框那一帧）');
    },
    onDone: () => {
      S().closingByPet = false;
      if (S().curState !== 'summon') return;
      /* 留在原地收手（15:20 定，toIdle(false) 会瞬移回待机位）。 */
      G.pet.later(() => { M().setFace(M().NATIVE_FACE); G.pet.react.toIdle(true); },
        M().CFG.knockRest);
    },
  });
}

function playKnock(opts) {
  opts = opts || {};
  M().faceToPanel();                      // 敲击朝向必须指向抽屉
  G.pet.setPhase('knock');

  /* 身位对齐：素材是**前视角、双手在胸前向前敲**（手册 §2.10），不像侧身拍墙。
     站定位置离抽屉还有 5px 盒子间隙 + 手离身体右缘 ~13px，不倾过去就是「对着空气敲」。
     倾斜在命中帧走满 → 手落到边框上的同一瞬间窗才动，两个问题（时机 / 位置）一起解决。 */
  const base = G.pet.pos();
  const dir = G.pet.panelLeft() > base.left + G.pet.PET_W / 2 ? 1 : -1;
  const lean = dir * (M().CFG.knockLean || 0);

  const cfg = M().CFG;
  const hitMs = Math.round(M().KNOCK_HIT / (M().KS.fps * cfg.knockRate) * 1000);
  /* 只播到「命中 + knockTail」为止：抽屉 250ms 起滑、220ms 滑完，
     19 帧全播完要 792ms，尾巴那 300ms 是「窗都没了还在敲空气」。 */
  const seq = M().KNOCK_SEQ.slice(0, M().KNOCK_HIT + 1 + Math.max(0, cfg.knockTail || 0));
  G.pet.log('✕ 收起 → 敲一下边框：' + seq.length + '/' + M().KNOCK_SEQ.length + ' 帧，'
    + hitMs + 'ms 后关窗，倾 ' + lean + 'px');
  /* 身位曲线：0 → 命中帧走满 → 余下帧退回原位（推完收手）。
     命中之后再往前贴没有意义（窗已经开始滑走，人贴上去就成了「跟着窗跑」），
     退回来反而把「她推了一把、窗滑走、她收手」的因果讲清楚。 */
  const total = seq.length - 1;
  const onFrame = (i) => {
    let p;
    if (i <= M().KNOCK_HIT) p = i / Math.max(1, M().KNOCK_HIT);
    else p = Math.max(0, 1 - (i - M().KNOCK_HIT) / Math.max(1, total - M().KNOCK_HIT));
    G.pet.place(base.left + lean * p, base.top);
  };
  M().playSeq(seq, cfg.knockRate, () => {
    G.pet.place(base.left, base.top);     // 先把身位还回去，再交给 onDone 决定去哪
    if (opts.onDone) opts.onDone();
  }, { i: M().KNOCK_HIT, fn: opts.onHit }, onFrame);
}

G.pet.knock = { knockClose, playKnock };

})(window.Garden);
