/* 桌宠 · 工作态 —— AI 任务进行中 / 整轮失败
   行为手册：项目记录/2026-11-21_桌宠交互_取证与实现手册.md §1 #1~#3

   信号从 G.gardener.onBusy(busy, reason) 来，由 gardener-job.js::setBusy 广播。
   用「园丁命名空间上的回调」而不是去读 st.busy：桌宠不该知道 job / poll 这回事，
   只认「忙了 / 闲了 / 挂了」三个字。方向上仍是桌宠依赖园丁（和 G.gardener.open 一致）。

   手势口径与样机 `pet-demo/fish-demo/index.html` 的「已定语义」逐条对齐（18:05 同步）：
   #1 工作态：忙碌点按 / 写代码 **随机二选一（各 50%）**，整个 job 周期循环同一段、不中途换，
              不区分「工具调用期 / 最终生成期」
   #1b 三段式（2026-11-22 用户定，切点由 tools/_frame_player_work.html 肉眼标定，见 timing.WORK_CUTS）：
              起手 0→a 只播一次 → 中段 a→b 无限循环（她"一直在忙"）→ 收到结束信号播收尾 b→c。
              解决了旧口径「整段 loop，起手/收尾跟着每轮重播」的观感问题。
   #2 完成  ：先保证最短展示 `CFG.minShow`（600ms，生成太快也不闪一下），再播收尾段 b→c
              （`CFG.doneRate` 2×，tap 约 1.17s / coding 约 1.13s）播完才切待机；
              **回复文字仍由园丁延后 `CFG.doneMs`（300ms）落地** —— 字先出、她后收完手，
              这是用户 11-22 明确的取舍（不改文字口径，所以探针 G 段不动）。
              无切点的素材（error 等）退回旧「当前帧 + 300ms 窗口」收口（oldCollapse）。
   #3 出错  ：垂头叹气冒汗，**单次播放**（4.92s）整轮播完，整轮失败才触发；不受最短展示约束
   用户 17:36：「待机位保持工作状态同步」—— 不只在停靠态，站在待机位时 AI 忙也要进工作态。

   ★ 只改 phase、不动 curState：curState 表示「她在哪条链路」（idle / summon / react），
     工作态是「这条链路上正在播哪段」。这样关窗、双击、敲击的判定全不用改，
     收工后按进入前的相位回到对应姿态。

   两个与样机有意不同的地方（用户已定，别照抄样机）：
   · 样机 toWork/toDone 都会 resetPetPos() 瞬移回右下角；正式版**留在原地**（待机位同步）
   · 样机出错后回待机；正式版回到进入前的姿态（站在抽屉边就站回去） */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const W = { on: false, key: null, prevPhase: null, t0: 0, pending: null, waitMs: 0, stage: '' };

/* 进入工作态时她若在这几个相位上，说明人已经在停靠链路里 —— 收工要站回去而不是回角落 */
const DOCK_PHASES = ['stand', 'hold', 'squat', 'charge', 'spring', 'collect'];

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function T() { return G.pet.timing; }

function enter() {
  if (W.on) return;                       // 同一 job 周期内不重开、不换段（手册 §1 #1）
  /* 设置 → 桌宠里可关（「AI 忙时变工作态」开关）。关掉时忙/闲信号照收，
     只是画面不动 —— 收工的 leave(reason) 照常走，等 again 开了再生效。 */
  const prefs = G.pet.prefs;
  if (prefs && prefs.get() && !prefs.get().work) return;
  const key = T().WORK_POOL[Math.floor(Math.random() * T().WORK_POOL.length)];
  W.on = true;
  W.key = key;
  W.prevPhase = S().phase;
  W.t0 = Date.now();                      // 最短展示从这一刻起算（语义 #2）
  W.pending = null;                       // 上一轮「等最短展示」作废
  W.waitMs = 0;                           // 上一轮的文字延迟作废（园丁下一轮会重问）
  G.pet.clearTimers();                    // 顺带掐掉那轮挂着的定时器
  G.pet.setPhase('work');
  /* coding 是带文字的段，镜像过来就是反字（手册 §9.2 遗留 ③）。
     停靠态她朝右（面朝抽屉），不扭回来就是对着窗写反字。 */
  if (T().NOMIRROR[key]) M().setFace(M().NATIVE_FACE);
  const cut = T().WORK_CUTS[key];
  if (cut) startIntro(key, cut);
  else M().play(key, { loop: true, rate: M().CFG.workRate });  // 没有切点的素材：退回整段循环
  G.pet.log('▶ AI 工作中：' + key + (cut ? '（起手→中段循环→收尾三段）' : '（整轮循环同一段，不换）'));
}

/* 三段式的第一段：起手 0→a，播一次就接循环段，不再回到 0 重播起手。
   onEnd 里要复查 W.on —— 起手还在播时就收到结束信号的话，leave 已经把收尾排上了，
   这里再切循环段会把收尾顶掉（收工那轮起手没播完是常态，见 collapse）。 */
function startIntro(key, cut) {
  W.stage = 'intro';
  M().playRange(key, 0, cut.a, M().CFG.workRate, () => {
    if (!W.on || W.key !== key || W.stage !== 'intro') return;
    startLoop(key, cut);
  });
}

/* 第二段：中段 a→b 无限循环（不传 onEnd，playRange 到 b 会自己跳回 a）。
   她"一直在忙"的观感全靠这一段 —— 起手和收尾各只出现一次。 */
function startLoop(key, cut) {
  W.stage = 'loop';
  M().playRange(key, cut.a, cut.b, M().CFG.workRate);
}

/* 只清标记、不播任何动画：敲窗 / 外部关窗要自己接管画面。
   W.pending 也要清 —— 清完若还留着那个定时器，它会在敲击播到一半时把画面抢走。 */
function reset() {
  W.on = false;
  W.key = null;
  W.prevPhase = null;
  W.pending = null;
  W.waitMs = 0;
  W.stage = '';
}

/* 收工回哪儿：进入前在停靠链路 → 站回去；否则回待机（原地） */
function back(prev) {
  G.pet.setPhase('none');
  if (DOCK_PHASES.indexOf(prev) >= 0) {
    if (prev === 'hold' || prev === 'squat') { G.pet.summon.riseFromSquat(); return; }
    G.pet.summon.toStand();
    return;
  }
  G.pet.react.toIdle(true);
}

/* 整轮失败：垂头叹气冒汗，单次播完全段（4.92s）再回。语义 #3 */
function playError(prev) {
  G.pet.setPhase('error');
  G.pet.log('✗ 整轮失败：垂头叹气冒汗（单次播完回原姿态）');
  M().playRange('error', 0, T().WORK_END.error, 1, () => back(prev));
}

/* 趴着时出错的起身过场（修交付单 §11.6 遗留 2）：error 段是站姿，
   从 hold/squat 直接切是一下硬跳。先播 squat 的蓄力→弹起（164→208，约 +0.9s）
   站直了再进 error。不复用 summon.riseFromSquat —— 那个回调写死了 toIdle，
   这里要在起身完成后接 error；另写一段只为接不同的下一步，避免改那个签名牵动敲窗链路。 */
function riseThenError(prev) {
  S().curState = 'react';                 // 过渡态：可被拖拽/戳打断（和 riseFromSquat 同口径）
  G.pet.setPhase('stand');
  M().setFace(M().NATIVE_FACE);
  const rate = M().CFG.riseRate;
  G.pet.log('⤒ 出错前起身过场：squat 第 ' + M().SQ_CHARGE.from + '→' + M().SQ_SPRING.to + ' 帧');
  M().playRange('squat', M().SQ_CHARGE.from, M().SQ_SPRING.to, rate, () => {
    if (S().phase !== 'stand') return;    // 途中被接管：让新链路决定去哪，别硬插 error
    playError(prev);
  });
}

/* 第三段：收尾 b→c（语义 #2 的后半段，2026-11-22 三段式改造）。
   不再是「从当前帧走 300ms 窗口」——那会把起手/收尾反复循环播。现在：
   · 收尾固定从切点 b 起播，无论结束信号来时正在起手还是中段 —— 收手动作只演一次、演完整；
   · 倍速仍用 doneRate（2×），所以 tap 收尾 56 帧≈1.17s、coding 54 帧≈1.13s；
   · 文字仍按旧口径延后 doneMs（300ms）—— 字先出、她后收完手（用户 11-22 定的取舍）。
   无切点的素材（error 等）走退路：仍按 old 的「当前帧+窗口」收口，保证不回归。 */
function collapse(prev, key) {
  const cut = T().WORK_CUTS[key];
  if (!cut) { oldCollapse(prev, key); return; }
  W.stage = 'outro';
  M().playRange(key, cut.b, cut.c, M().CFG.doneRate, () => back(prev));
}

/* 旧收口：无切点素材的退路。保留原「当前帧 + 300ms 窗口」逻辑，一行没删。 */
function oldCollapse(prev, key) {
  const v = G.pet.video();
  const cfg = M().CFG;
  const curF = Math.min(Math.round(v.currentTime * M().FPS), M().DUR * M().FPS - 1);
  const full = T().WORK_END[key] !== undefined ? T().WORK_END[key] : 240;
  const cap = Math.max(2, Math.round((cfg.doneMs || 0) / 1000 * M().FPS * cfg.doneRate));
  const endF = Math.min(full, curF + cap);
  if (endF <= curF + 1) { back(prev); return; }
  M().playRange(key, curF, endF, cfg.doneRate, () => back(prev), true);
}

/* 语义 #2 的前半段：最短展示。`wait = max(0, minShow − 已播)`，wait 期间工作段继续循环，
   到点才收口。★ 文字不跟着 wait 走（它只等 doneMs 那 300ms），所以生成极快（<600ms）时
   收口会比文字晚最多约 0.5s —— 已知残留，见交付单 §十三 遗留 1。 */
function armCollapse(prev, key, wait) {
  const tok = {};
  W.pending = tok;
  G.pet.log('⏳ 收口等最短展示：已播不足 ' + M().CFG.minShow + 'ms，再等 ' + wait + 'ms');
  G.pet.later(() => {
    if (W.pending !== tok) return;        // 期间又忙起来 / 被收窗 reset → 这一轮作废
    W.pending = null;
    collapse(prev, key);
  }, wait);
}

function leave(reason) {
  if (!W.on) return;
  const prev = W.prevPhase, key = W.key, held = Date.now() - W.t0;
  W.on = false;                           // 标记先清，画面还得接着播到收口
  W.key = null;
  W.prevPhase = null;
  if (reason === 'error') {
    W.waitMs = 0;
    W.stage = '';
    if (prev === 'hold' || prev === 'squat') riseThenError(prev);
    else playError(prev);
    return;
  }

  W.stage = 'outro';                      // 起手段的 onEnd 凭这个识别「已被收工接管」
  const wait = Math.max(0, (M().CFG.minShow || 0) - held);
  W.waitMs = wait;                        // 园丁随后问 replyDelay 时读它，文字与收口同步
  if (wait > 0) { armCollapse(prev, key, wait); return; }
  collapse(prev, key);
}

function bind() {
  if (!G.gardener) { G.pet.log('园丁组件未加载，工作态信号挂不上'); return; }
  G.gardener.onBusy = (busy, reason) => { if (busy) enter(); else leave(reason); };
  /* 回复文字要晚多久落地 = 本轮「剩余最短展示 + 收口窗口」，让文字和收口同步落地。
     园丁在 finishJob 里问一句（在 setBusy(false)→leave() 之后问，此时 W.pending 已就位），
     没人挂就 0（不延迟）。同 onBusy 的模式：只往园丁命名空间上挂函数。
     ★ 修「生成 <600ms 时收口比文字晚 ~0.5s」：原来写死 doneMs（300ms），漏了 minShow
       的等待（最多 600ms）—— 文字 300ms 就出来，她却要等满最短展示才收口。
       现在把 W.waitMs（leave 里算出的等待）一起算进去，字出现时她刚好收完手。 */
  G.gardener.replyDelay = () => (W.waitMs || 0) + (M().CFG.doneMs || 0);
}

G.pet.work = {
  bind, enter, leave, reset,
  state: () => ({ on: W.on, key: W.key, prev: W.prevPhase, held: W.on ? Date.now() - W.t0 : 0,
                  pending: !!W.pending, stage: W.stage }),
};

})(window.Garden);
