/* 桌宠 · 对话回应动画 —— 她对你说话时的舞台反应，**全部**在这个文件里

   用户 11-22 09:44 定：「桌宠聊天的动作动画回应都放一个新文件，不要各一半放不同文件」。
   所以原先的 `pet-think.js`（思考冒泡）和 `pet-sad.js`（失败垂头）合到这里，以后
   「按话挑一段动作」（方案 v2 的 12 条词表）也加在这个文件，别再各开一个。

   三块职责：
   §1 思考态  begin / end / cancel —— 等模型时播「工作状态-思考冒泡」，回执到了先演收势段
   §2 失败表情 play / cancel        —— 没办成时垂头叹气冒汗（用户 09:40 定的默认段）
   §3 导出    G.pet.think / G.pet.sad（沿用旧名字，调用方与探针都不用改）

   为什么这些不放 `pet-react.js`：它已 397/400，而这两块各有自己的起收时序，
   塞进去会顶破红线。调用点只有 `pet-order.js`（回执与轮询都在那儿），职责边界清楚：
   本文件只管「怎么起、怎么收、什么时候不该抢」，气泡文案与轮询不在这里。

   ==========================================================================
   §1 思考态的时序口径（用户 11-22 09:12 定）
   「真正思考结束时是直接发消息，而这时候后端才收到结束指令播结束动画，而结束动画也有
     一点时长，所以需要压一下思考结束后的回复时间，做到思考动画结束、文字出来同步。」
   所以：轮询看到 job done → 播收势段 → **收势段播完那一帧才 showReply**。

   为什么收势段取 203~240（`pet-timing.js` CFG.thinkTailFrom / To）：
   `tools/_pet_think_scan.py` 逐帧差分实测：0~10 静止 / 11~26、54~66、107~128、146~152
   断续冒泡 / 185~227 气泡炸开+收手 / 228~240 静止（13 帧）。203 是整段峰值，往后的
   212~227 是第二段手部动作，到 228 才站定 —— 这 37 帧≈1.54s 正好是「想完了」的完整收势。
   嫌文字等太久把 tailFrom 往后挪（224→240 只剩最后一跳+站定，≈0.67s）。
   ★ 11-22 17:25 三段式（切点由 tools/_frame_player_work.html 肉眼标定，见 timing.THINK_CUTS）：
     起手 0→117 播一次（气泡冒出）→ 117→169 无限循环（她"一直在想"，模型多久都不僵末帧）
     → 回执到了播抽帧收尾短片 think_tail.webm（原 170→240 每 2 帧取 1，36 帧/1.5s，
     气泡消散+收手+站定全保留，比旧的 71 帧≈3s 不拖沓），短片末帧才 showReply。
     「整段首尾闭合差大不能 loop」这条对**整段**仍成立，所以循环只用中段 a→b，不碰首尾。
   ========================================================================== */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function T() { return G.pet.timing; }

/* ============================ §1 思考态 ============================ */

let token = 0;              // 代次号：新一句 / 取消 / 被别的链路接管都会 ++
let t0 = 0;                 // 本轮思考起播时刻，用来算最短展示
let running = false;
let delayTimer = 0;         // 起播延迟（见 begin 里的说明）
let stage = '';             // 三段进度：intro（起手）/ loop（循环）/ tail（收尾短片）

/* 能接管的姿态：待机（原地 / 刚播完随机段）或本来就在思考。
   趴着（summon）、AI 生成中（phase=work）、出错（error）、被拖走 / 飞出去 —— 一律不接，
   否则「趴着突然站起来发呆」比不播更糟。 */
function thinkable() {
  const st = S();
  return (st.curState === 'idle' && st.phase === 'none') || st.curState === 'think';
}

function begin() {
  token++;
  t0 = Date.now();
  stage = '';
  clearTimeout(delayTimer);
  delayTimer = 0;
  if (!thinkable()) {
    running = false;
    G.pet.log('… 思考态跳过（curState=' + S().curState + ' / phase=' + S().phase + '）');
    return false;
  }
  running = true;
  /* 起播延后 `thinkDelay`：本地就能算出来的指令（切深色 / 漫游 / 开设置）是瞬回的，
     立刻起播等于为了 100ms 的「思考」换一次素材源（还要顺手拉 2MB blob），
     而且两次换源有闪帧风险。延后这一下，瞬回的轮次根本不会起播。 */
  if (T().CFG.thinkDelay > 0) {
    delayTimer = setTimeout(() => { delayTimer = 0; thinkStart(); }, T().CFG.thinkDelay);
  } else {
    thinkStart();
  }
  return true;
}

/* 真正把画面切进思考段。延迟窗口里若已被占用（拖走 / 停靠 / 工作态），就放弃这一次。 */
function thinkStart() {
  if (!running) return;
  if (S().curState !== 'idle' || S().phase !== 'none') {
    running = false;
    G.pet.log('… 思考态起播时已被占用（curState=' + S().curState + ' / phase=' + S().phase + '）');
    return;
  }
  /* clearTimers 顺带 cancelAll 掉在播的随机段/片段循环 —— 不掐掉的话掷骰链的
     收尾回调会在 3s 后把 idle 顶回来，思考动画播一半被换掉。 */
  G.pet.clearTimers();
  S().curState = 'think';
  G.pet.setPhase('none');
  G.pet.log('… 思考：' + T().CFG.thinkKey + '（起手→中段循环→抽帧收尾三段）');
  /* 三段式（用户 11-22 17:25 定，切点见 timing.THINK_CUTS）：
     起手 0→a 只播一次（气泡冒出来）→ a→b 无限循环（她"一直在想"）→ 回执播收尾短片。
     旧口径是整段单次播到末帧、模型慢就僵住；现在中段能一直想，不再卡末帧。 */
  startIntro(token);
  /* 思考段要 seek 到 a/b 切点、收尾短片随时要播，两者都提前转 blob。
     http 源没有索引（seekable [0,0]，seek 被静默丢弃），不转就跳不到切点。失败也不影响。 */
  G.pet.assets.ensureBlob(T().CFG.thinkKey);
  G.pet.assets.ensureBlob(T().THINK_TAIL_KEY);
}

/* 第一段：起手 0→a，播一次就接中段循环。onEnd 复查代次与状态 ——
   起手还在播时回执就到了的话，end() 已经切去收尾短片，这里再接循环会把它顶掉。 */
function startIntro(my) {
  stage = 'intro';
  M().playRange(T().CFG.thinkKey, 0, T().THINK_CUTS.a, 1, () => {
    if (my !== token || !running || S().curState !== 'think' || stage !== 'intro') return;
    startLoop();
  });
}

/* 第二段：中段 a→b 无限循环（不传 onEnd，playRange 到 b 自己跳回 a）。
   「她一直在想」全靠这段 —— 起手与收尾各只出现一次。 */
function startLoop() {
  stage = 'loop';
  M().playRange(T().CFG.thinkKey, T().THINK_CUTS.a, T().THINK_CUTS.b, 1);
}

/* 立刻收掉、不留收势段：新一句、关框、出错、被别的链路接管时用 */
function thinkCancel() {
  token++;
  const was = running;
  running = false;
  stage = '';
  clearTimeout(delayTimer);
  delayTimer = 0;
  if (was && S().curState === 'think') G.pet.react.toIdle(true);
}

/* 回执到了：演完收势段再放行 `cb`（文字在这一刻才出现）。
   `elapsed` 极短（本地能算的指令是瞬回）时当「没思考过」处理 —— 否则「切个深色」
   这种本来零延迟的吩咐，反而要等 1.5s 收势，比原来更慢。 */
function end(cb) {
  const my = token;
  clearTimeout(delayTimer);      // 还没来得及起播（延迟窗口内就回来了）：别让它随后再切一次画面
  delayTimer = 0;
  if (!running || S().curState !== 'think') {
    running = false;
    cb && cb();
    return;
  }
  const elapsed = Date.now() - t0;
  if (elapsed < T().CFG.thinkInstant) {
    running = false;
    G.pet.react.toIdle(true);
    cb && cb();
    return;
  }

  let fired = false;
  const pass = () => {
    if (fired || my !== token) return;    // 被新一句顶掉了：这段回执作废
    fired = true;
    running = false;
    stage = '';                           // 收尾播完回 idle：状态机归零，别让 state() 报着 tail
    if (S().curState === 'think') G.pet.react.toIdle(true);
    if (cb) cb();
  };

  const tailMs = T().THINK_TAIL_FRAMES / T().FPS * 1000;   // 抽帧短片 36 帧 / 1.5s
  /* 兜底：素材转 blob 失败时 playRange 的 armed 判断永远不会成立（currentTime 跳不过去），
     靠这条把文字放出来，别让回执卡死在「想想」。 */
  setTimeout(() => { if (!fired) { G.pet.log('… 收尾短片没走完，兜底放行回执'); pass(); } }, tailMs + 1200);

  const wait = Math.max(0, T().CFG.thinkMin - elapsed);
  /* 这里刻意用裸 setTimeout 而不是 G.pet.later：later 注册的定时器会被 clearTimers
     一起清掉（拖拽、toIdle 都会调），而这个回调是「回执文字唯一出口」——
     被清掉就等于用户永远看不到她的答复。代次号 token 已经够防串了。 */
  setTimeout(() => {
    if (my !== token) return;
    if (S().curState !== 'think') { pass(); return; }     // 期间被拖走/被接管：只放文字，不抢动画
    stage = 'tail';
    G.pet.assets.ensureBlob(T().THINK_TAIL_KEY).then(() => {
      if (my !== token) return;
      if (S().curState !== 'think') { pass(); return; }
      /* 收尾抽帧短片整段播（0→末帧），播完才 pass = 文字出来。
         key 独立（thinkTail），探针按 dataset.key 识别收尾段，不会跟思考段混。 */
      M().playRange(T().THINK_TAIL_KEY, 0, T().THINK_TAIL_FRAMES, 1, pass);
    }).catch(pass);
  }, wait);
}

/* ========================== §2 失败表情 ==========================
   用户 11-22 09:40 定：任务失败（没找到节点 / 办不到 / 执行出错 / 超时没反应）先统一用
   「工作状态-垂头叹气冒汗」，后续他再找别的动作往池子里加。

   为什么选这一段（`tools/_pet_sad_scan.py` 逐帧差分，09:35）：
   · 4.88s / 117 帧，是 106 段里**唯一**「短片 + 已标定末帧」的 —— 其余候选（气急败坏 /
     偷吃被抓 / 鲸鱼尾拍地 / 被落叶淹没 / 惊醒 / 哈欠）都是 10.04s 且**零静止尾**，
     想短只能整段拖 10 秒或手工定切点，都不划算；
   · 姿态本身就是「办砸了」：眼半闭、头顶一滴汗，第 99 帧低头抬手抹眼；
   · 素材自带一个灰色 ✗ 记号，和吩咐框失败回执那行「✗ 没找到…」正好是一套语言。

   ★ 复用 curState='react' 而不是新造状态：单击互动的门控（R27）已经写了「react 播放中
     再点只给 Q 弹、不换段」，借这个状态就自动拿到「演的时候戳她不会被打断」。

   ★ 和别的链路互斥：只在「站在待机位、没有相位占用」时接管。趴着（hold/squat）、
     停靠跑位、敲窗（phase=knock）、AI 生成 / 出错（phase=work/error）、甩出、拖拽、
     思考、菜单 —— 全都不抢，否则轻则姿态硬跳，重则把别人的收尾回调顶掉。 */

const SAD = { on: false, token: 0 };

function sadPlayable() {
  const st = S();
  return (st.curState === 'idle' || st.curState === 'free') && st.phase === 'none';
}

/* 正在演（标记 + 状态双重确认：被别的链路接管后标记可能还没清） */
function sadPlaying() {
  return SAD.on && S().curState === 'react' && S().phase === 'none';
}

function sadPlay() {
  /* 连着两次没办成（比如连点两下没找到的节点）：重头再来一遍是「抽搐」，
     让她把这一口气叹完。第二次的字照出，只是不重演。 */
  if (sadPlaying()) return false;
  if (!sadPlayable()) {
    SAD.on = false;             // 上次被接管，标记兜底清一下
    G.pet.log('✗ 失败表情跳过（curState=' + S().curState + ' / phase=' + S().phase + '）');
    return false;
  }
  const key = T().CFG.sadKey;
  const rate = T().CFG.sadRate || 1;
  /* 换素材时 CFG 只改 sadKey：末帧优先查 WORK_END，查不到就退到素材末帧，
     这样以后往池子里塞 10.04s 的段也能直接跑。 */
  const end = T().WORK_END[key] !== undefined ? T().WORK_END[key] : Math.round(T().DUR * T().FPS) - 1;
  const secs = (end + 1) / T().FPS / rate;
  const my = ++SAD.token;

  SAD.on = true;
  S().curState = 'react';
  G.pet.setPhase('none');
  G.pet.log('✗ 失败表情：' + key + '（' + secs.toFixed(1) + 's）');
  M().playRange(key, 0, end, rate, () => {
    if (my !== SAD.token) return;
    SAD.on = false;
    if (S().curState !== 'react' || S().phase !== 'none') return;   // 期间被接管，交给新链路
    G.pet.react.toIdle(true);
  });
  /* 兜底：素材 seek / 解码出岔子时 onEnd 不会来，别让她永远停在 react（那样点她都没动画）。
     正常情况这个定时器会先被 toIdle 的 clearTimers 清掉。 */
  G.pet.later(() => {
    if (my !== SAD.token || !SAD.on) return;
    SAD.on = false;
    if (S().curState === 'react') G.pet.react.toIdle(true);
  }, Math.round(secs * 1000) + 1200);
  return true;
}

function sadCancel() {
  SAD.token++;
  SAD.on = false;
}

/* ============================ §3 导出 ============================ */

G.pet.think = {
  begin, end, cancel: thinkCancel,
  state: () => ({ on: running, stage, elapsed: running ? Date.now() - t0 : 0, key: T().CFG.thinkKey }),
};

G.pet.sad = {
  play: sadPlay,
  cancel: sadCancel,
  state: () => ({ on: SAD.on, token: SAD.token, key: T().CFG.sadKey }),
};

})(window.Garden);
