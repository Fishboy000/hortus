/* 桌宠 · 停靠链路 —— 唤出跑位 → 收脚 → 压缩 → 压扁待命 → 蓄力 → 弹起 → 站立呼吸
   行为手册：项目记录/2026-11-21_桌宠交互_取证与实现手册.md §1 #5~#7 / §4.3

   这一段是整个桌宠里最长的一条链（六段相位串成一条），原本挤在 pet-react.js 里，
   和「待机 / 单击 / 双击 / 敲窗」混在一起撞了 400 行红线，所以单独成文件。

   谁在调它：pet-react 的 toggleWindow / bindInput / afterPanelClosedOutside。
   它反过来要 react 的 openPanel（压扁待命时把抽屉开出来），走 G.pet.react.openPanel()
   ——运行时解析，不构成加载顺序依赖。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const RUN_KEY = 'runCrab';      // 三段跑位里只有螃蟹走路有可用的收脚段（左转奔跑 117 后摔倒）
const WANDER_MIN = 100;         // 随机游荡的最小跑动距离（px）：太短像原地抽搐，不如不跑

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
const T = G.pet.timing;

/* 唤出 / 收窗跑位上下文：起点 / 终点 / 步态曲线 / 时长计划一次算齐。
   12-23 起 toWander / toSummon / summonToClose 的实际跑位改走 pet-pace-run 自然配比档；
   本函数与 runTick 保留作旧退路，且 summonCtx() 仍给 toSummon 提供 dockDest / dist 与
   传送分支（≥520px 用 c.dest/c.start/c.dist）。
   ★ 旧退路里长距离（≥ JIZA.minDist）只换动画：速度仍是 CFG.moveSpeed，
     动画倍速按 JIZA.rate 反推帧数；短距离仍走 runCrab 的起步/收脚曲线。 */
function summonCtx(dest, pace) {
  const to = dest || G.pet.dockDest();
  const start = G.pet.pos();
  const dist = Math.round(Math.hypot(to.left - start.left, to.top - start.top));
  const p = pace || {};
  const speed = p.speed || M().CFG.moveSpeed;
  const long = dist >= T.JIZA.minDist;
  const key = long ? T.JIZA.key : RUN_KEY;
  let st = null, endF, fullProg;

  if (long) {
    // 距离长 → 急躁跑：倍速按「脚底接触速度」定，帧数只取这段路刚好用到的那一截
    const rate = T.JIZA.rate * speed / M().CFG.moveSpeed;
    endF = Math.min(T.JIZA.maxFrame, Math.max(1, Math.round((dist / speed) * M().FPS * rate)));
    fullProg = endF / 240;
  } else {
    st = M().stride(RUN_KEY);
    endF = M().travelEnd(RUN_KEY);
    fullProg = st ? (st.curve[endF] || 1) : endF / 240;
  }

  const plan = M().planRun(dist, st, endF, p.speed, p.maxRate);
  return { dest: to, start, key, st, endF, fullProg, dist, plan, long };
}

/* ---------------- 随机游荡（移动桶：原版掷骰 20% 的 move 分支） ----------------
   与唤出的区别：目的不是停靠待命，而是「在窗口里随便溜达一下」。所以跑完收脚
   直接回 idle（keepPos=保留新位置），不走压缩/压扁/开窗那半条链。
   状态用独立的 curState='wander'：现有「戳她 / 双击 / 拖拽 / 右键菜单」的打断
   检查都认 summon，wander 不在其中 → 任意交互都能自然接管（runTick 里认
   curState 不是 wander 就停 rAF）。hold 态（curState=summon）根本不会走到
   掷骰链，所以「AI 窗待命禁跑动」天然成立，无需额外闸门。 */
function wanderDest() {
  const sz = G.pet.appSize();
  const top = G.pet.topbarH() + 6;
  const marginX = 12;
  const minX = marginX, maxX = sz.w - marginX;
  const minY = top, maxY = sz.h - 16;
  const here = G.pet.pos();
  /* 工作让位（pet-perch）：人在写正文 / 操作画布时，游荡落点锁在左栏；
     已经在旁边就本轮不跑（短距离跑像原地抽搐），掷骰链自然降级回 base。 */
  if (G.pet.perch && G.pet.perch.active()) {
    const d = G.pet.perch.dest();
    if (d && Math.hypot(d.left - here.left, d.top - here.top) >= 60) return d;
    return null;
  }
  let best = null, bestD = -1;
  /* 最多试 12 次：挑一个离当前位置足够远、且横向有位移的落点。
     「横向有位移」是为了让 setFace 有明确朝向（纯纵向跑会原地翻脸）。 */
  for (let i = 0; i < 12; i++) {
    const x = minX + Math.random() * Math.max(1, maxX - minX);
    const y = minY + Math.random() * Math.max(1, maxY - minY);
    const d = Math.hypot(x - here.left, y - here.top);
    if (Math.abs(x - here.left) < 24) continue;
    if (d > bestD) { bestD = d; best = { left: x, top: y }; }
    if (d >= WANDER_MIN) break;
  }
  if (!best || bestD < WANDER_MIN) return null;   // 窗口太小/没找到够远的点 → 本轮不跑
  return { left: G.pet.clampX(best.left), top: G.pet.clampY(best.top) };
}

/* dest 可覆盖：工作让位传 pet-perch.dest()，走同一条跑位链但不随机选点。
   工作期的随机游荡（wanderDest 锁左栏那一支）也自动沿用工作档 PACE。
   after 可覆盖：到位收脚后默认回待机；pet-visit 传「站定后看她一眼」的收尾。
   12-23 自然配比档：不改旧 summonCtx / runTick，实际执行交 pet-pace-run::go
   （步态循环按 rate 播 + 按 speed 匀速平移，普通跑/紧张跑各自取 pace 与 pace.jiza）。 */
function toWander(dest, pace, after) {
  if (S().curState !== 'idle' || S().phase !== 'none') return false;
  if (S().eventLock) return false;      // 事件链占用中（求摸/生气）：别把她拽去溜达
  const to = dest || wanderDest();
  if (!to) { G.pet.log('🚶 游荡跳过：窗口里找不到够远（≥' + WANDER_MIN + 'px）的落点'); return false; }
  const slow = G.pet.perch && G.pet.perch.active() ? G.pet.perch.PACE : null;
  if (!G.pet.paceRun || !G.pet.paceRun.go) { G.pet.log('🚶 游荡跳过：pet-pace-run 未加载'); return false; }
  return G.pet.paceRun.go(to, pace || slow || T.WANDER_PACE, after);
}

/* 压缩：跳过前面纯静止的站立，从 SQ_START 压到 SQ_END（播完由 enterHold 接循环） */
function squatDown() {
  G.pet.log('④ 压缩：squat 第 ' + M().SQ_START + '→' + M().SQ_END + ' 帧（跳过前面纯静止的站立）');
  M().play('squat', {
    loop: false, rate: M().CFG.squatRate,
    from: M().SQ_START / M().FPS, toFrame: M().SQ_END,
  });
}

/* 收脚站定：坐标锁死，把动画里「收腿站定」这段补回来，消除从迈步到站立硬切。
   站定这一刻把脸转向抽屉 —— 跑过来的方向可能正好背对窗。

   `next` 是「站定之后干什么」：唤出链路默认压缩待命（squatDown → 循环 → 等点输入框）；
   收起链路（summonToClose）传自己的收尾，到位就去敲一下边框，不压缩也不开窗。
   两条链路除了这一步以外完全一样，所以不另写一份跑位。 */
function collectFeet(next, opts) {
  const o = opts || {};
  const owner = o.owner || 'summon';         // 唤出=summon，游荡=wander
  const go = typeof next === 'function'
    ? next
    : () => { G.pet.setPhase('squat'); squatDown(); };
  if (!o.skipFacePanel) M().faceToPanel();
  const collectEnd = M().COLLECT_END[RUN_KEY];
  if (!collectEnd) { go(); return; }
  G.pet.setPhase('collect');
  const v = G.pet.video();
  /* 12-23 自然配比走位：步态段是循环播的，到点可能停在第 22~169 任意一帧；收脚统一
     先切回 runCrab 165 的低姿再走 165→200（与从急躁跑收脚同一条路，o.fromGait 指示）。 */
  const fromJiza = v.dataset.key === T.JIZA.key;
  const fromGait = fromJiza || !!o.fromGait;
  if (fromGait) {
    // 步态循环 / 急躁跑都没有现成的收脚段：先硬切回螃蟹 165 的低姿，再走 165→200 收脚
    M().play(RUN_KEY, { loop: false, rate: M().CFG.collectRate, from: T.JIZA.collectFrom / M().FPS });
    G.pet.log('③ 收脚：' + (fromJiza ? '急躁跑' : '步态循环') + ' → 螃蟹第 '
      + T.JIZA.collectFrom + '→' + collectEnd + ' 帧（坐标锁死）');
  } else {
    v.playbackRate = M().CFG.collectRate;
    G.pet.log('③ 收脚：第 ' + Math.floor(v.currentTime * M().FPS) + '→' + collectEnd + ' 帧（坐标锁死）');
  }

  /* 急躁跑/步态循环末帧本来就可能已经超过 165/200：play() 的 seek 是异步的，不能拿残留的
     currentTime 判收脚完成。等真的落到 collectFrom 附近再开始计时，避免「刚切过去就站定」。 */
  let started = !fromGait;
  const wait = () => {
    if (S().curState !== owner || S().phase !== 'collect' || v.dataset.key !== RUN_KEY) return;
    if (!started) {
      if (Math.abs(v.currentTime - T.JIZA.collectFrom / M().FPS) <= 0.25) started = true;
      else { requestAnimationFrame(wait); return; }
    }
    if (v.currentTime * M().FPS >= collectEnd || v.ended) { go(); return; }
    requestAnimationFrame(wait);
  };
  requestAnimationFrame(wait);
}

/* 逐帧读视频进度 → 查 curve → 算位移。这就是原版「动画自带移动逻辑」的口径。
   owner 默认 summon（唤出链路）；游荡传 'wander'，任意交互改了 curState 就自然停 rAF。 */
function runTick(c, onArrive, owner) {
  const who = owner || 'summon';
  const v = G.pet.video();
  const step = () => {
    if (S().curState !== who || S().phase !== 'run' || v.dataset.key !== c.key) return;
    const frame = Math.min(Math.floor(v.currentTime * M().FPS), (c.st ? c.st.curve.length : 241) - 1);
    const rawProg = c.st ? c.st.curve[frame] : frame / 240;
    // 归一化到「步态结束帧」：截掉收脚段，保证位移全程都是迈步姿态
    const prog = Math.min(1, c.fullProg > 0 ? rawProg / c.fullProg : 1);
    const left = c.start.left + (c.dest.left - c.start.left) * prog;
    const top = c.start.top + (c.dest.top - c.start.top) * prog;
    G.pet.place(left, top);

    // 到位前减速：让「高速平移撞停」变成「减速刹停」
    const want = +(c.plan.rate * M().brakeFactor(prog)).toFixed(2);
    if (Math.abs(v.playbackRate - want) > 0.04) v.playbackRate = want;

    // 跑位轨迹只留最近 300 帧：原先挂在 window 上无界 push，游荡/让位久了会一直吃内存。
    const trace = window.__petTrace || (window.__petTrace = []);
    trace.push({
      frame: frame, prog: +prog.toFixed(4), rate: want,
      left: +left.toFixed(2), top: +top.toFixed(2),
    });
    if (trace.length > 300) trace.splice(0, trace.length - 300);

    if (prog >= 1 || v.ended) {
      G.pet.place(c.dest.left, c.dest.top);
      G.pet.log('② 到位：第 ' + frame + ' 帧（步态结束帧 ' + c.endF + '），倍速收到 ' + want + '×');
      onArrive();
      return;
    }
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function toSummon() {
  G.pet.clearTimers();
  if (G.pet.menu) G.pet.menu.close();
  S().curState = 'summon';
  S().inputWanted = false;        // 新一轮唤出重新起算「用户动过输入框没有」
  const c = summonCtx();

  // 跑位朝向只看位移水平分量；整条链路（跑位/收脚/压缩/待命/弹起/站立）保持同一朝向
  M().setFace(M().faceOf(c.dest.left - c.start.left));
  G.pet.log('① 朝向：' + (c.dest.left > c.start.left ? '右移' : c.dest.left < c.start.left ? '左移' : '原地')
    + ' → ' + (S().face > 0 ? '朝右（镜像素材）' : '朝左（原生素材）'));

  // 起点=终点的退化情况：没有位移可驱动，别去播一段原地跑的动画
  if (c.dist < 8) {
    G.pet.log('① 跑位跳过：已在目标点（' + c.dist + 'px < 8px）→ 直接压缩');
    M().faceToPanel();
    G.pet.setPhase('squat');
    squatDown();
    return;
  }

  /* 远距离（≥ TELEPORT.minDist）：跑过去要三四秒，改成施法瞬移（12-10 用户定）。
     落地不走 collectFeet —— 传送没有「迈步→站定」，B 段本来就是站姿，直接进压缩。 */
  if (G.pet.teleport && c.dist >= G.pet.teleport.minDist) {
    G.pet.teleport.run(c, () => {
      M().faceToPanel();
      G.pet.setPhase('squat');
      squatDown();
    });
    return;
  }

  if (G.pet.paceRun && G.pet.paceRun.go) {
    /* 12-23 自然配比档：唤出/停靠也走 pet-pace-run（工作普通跑 265/2.95、紧张跑 270/2.60），
       收脚后 after 为空 → collectFeet 默认接「压缩→压扁待命」 */
    const pace = G.pet.perch ? G.pet.perch.PACE : T.WANDER_PACE;
    G.pet.paceRun.go(c.dest, pace, null, { owner: 'summon' });
    return;
  }

  M().play(c.key, { loop: false, rate: c.plan.rate });
  G.pet.log('① 跑位：' + c.dist + 'px ÷ ' + c.plan.v + 'px/s = ' + Math.round(c.plan.sec * 1000)
    + 'ms → ' + c.plan.rate + '×' + (c.long ? '（急躁跑，阈值 ' + T.JIZA.minDist + 'px）' : '（螃蟹走）')
    + (c.plan.clamped ? '（原始 ' + c.plan.rawRate.toFixed(1) + '× 被夹取）' : ''));
  G.pet.setPhase('run');
  runTick(c, collectFeet);
}

/* ---------------- 压扁待命：蹲到底不弹起，循环 66~163 ---------------- */
function enterHold() {
  if (S().curState !== 'summon' || S().phase === 'hold') return;
  G.pet.setPhase('hold');
  M().faceToPanel();               // 兜底：原地唤出/异常跳步时也别背对窗（已朝对就是空操作）

  const v = G.pet.video();
  const from = M().SQ_HOLD_FROM;
  // 已经在压扁段里就接着播，别 seek 回去重播那一小段
  const keepPos = v.dataset.key === 'squat'
    && v.currentTime * M().FPS >= from - 2
    && v.currentTime * M().FPS <= M().SQ_SQUASH_END;
  M().playRange('squat', from, M().SQ_SQUASH_END, M().CFG.squatRate, null, keepPos);
  G.pet.log('⑤ 压扁待命：循环 squat 第 ' + from + '~' + M().SQ_SQUASH_END + ' 帧，等用户点输入框');

  G.pet.react.openPanel();
  G.pet.say('我先趴这儿…');

  /* 抽屉 open() 里 240ms 后会自己 focus 输入框 —— 那是程序行为，不代表用户想用 AI。
     所以只认「用户在输入框里真的动过」（pet-react 的 pointerdown/keydown 捕获），
     不认 activeElement。用户如果已经动过，进待命就补一次弹起。 */
  if (S().inputWanted) G.pet.later(springUp, 60);
}

/* ---------------- 蓄力 → 弹起 → 站立待命 ---------------- */
function springUp() {
  if (S().phase !== 'hold') return false;
  G.pet.setPhase('charge');
  const cc = M().CFG.chargeRate, sp = M().CFG.springRate;
  G.pet.log('⑥ 蓄力：squat 第 ' + M().SQ_CHARGE.from + '→' + M().SQ_CHARGE.to + ' 帧，' + cc + '×');
  /* 蓄力和弹起串在同一条 playRange 链上：同一部 <video>，190→191 只差一帧，接缝看不出来。 */
  M().playRange('squat', M().SQ_CHARGE.from, M().SQ_CHARGE.to, cc, () => {
    if (S().phase !== 'charge') return;      // 蓄力途中被拖走/关窗 → 别再弹
    G.pet.setPhase('spring');
    G.pet.log('⑥ 蓄力完 → 弹起：squat 第 ' + M().SQ_SPRING.from + '→' + M().SQ_SPRING.to + ' 帧，' + sp + '×');
    M().playRange('squat', M().SQ_SPRING.from, M().SQ_SPRING.to, sp, toStand);
  });
  return true;
}

/* 站好之后进「呼吸待命」。
   squat 209~241 是素材里的站桩段：逐帧相邻差异 2685，只有 idle 待机段（11217）的 1/4，
   与「已知静止站立」基线（2117）同量级 —— 播完就是一张静图，用户 17:19 判为「静态帧」。
   所以弹起 208 站直后不再播它，直接切 idle 段循环。姿态跳变量 37230 ≈ idle 自己 1 秒内的
   动作幅度（31069），接得上；比现在 241→idle 的 38029 还略小一点。
   **固定播 idle，不走 IDLE_POOL 随机**：用户 17:19 明确「这个时候不用随机动作池刷新小动作」——
   她要的是待命呼吸，不是 stretch / hum 那套小动作。 */
function toStand() {
  if (S().curState !== 'summon') return;
  G.pet.setPhase('stand');
  const br = M().CFG.breatheRate;
  M().play('idle', { loop: true, rate: br });
  G.pet.log('⑦ 站立待命：idle 呼吸循环（固定段，不走随机池），' + br + '×');
}

/* 从压扁待命起身站定（用户 17:24「做一下过场吧」）：接着 squat 的 164→208（准备起身+弹起）走完，
   再进待机。起点取 164 不取当前帧——163/164 本来连续，66~163 是压扁循环（逐帧近乎一致）；
   终点停在 208 不播 209~241——那段是站桩静图（相邻帧差只有 idle 段的 1/4），17:19 起 toStand 也不播了。
   不复用 springUp()：那是「要打字了」的仪式（全套 1.88s），关窗只是站好，用 CFG.riseRate（2× ≈ 0.92s）。 */
function riseFromSquat() {
  G.pet.clearTimers();
  S().curState = 'react';        // 过渡动作态：不占 summon，戳她仍然能立刻打断
  G.pet.setPhase('stand');
  M().setFace(M().NATIVE_FACE);
  const rate = M().CFG.riseRate;
  G.pet.log('⤒ 起身过场：squat 第 ' + M().SQ_CHARGE.from + '→' + M().SQ_SPRING.to
    + ' 帧，' + rate + '×');
  M().playRange('squat', M().SQ_CHARGE.from, M().SQ_SPRING.to, rate, () => {
    if (S().phase !== 'stand') return;   // 途中被戳/被拖走：让接管的人决定去哪
    G.pet.react.toIdle(true);
  });
}

/* 收窗用的跑位（用户 18:21）：抽屉不是她开的、她也不在开关窗的定位上 ——
   这时双击桌宠收窗，先复用唤出链路的「跑位 + 收脚」跑到定位，再去敲一下边框。
   和 toSummon 只差最后一步：到位后**不压缩、不开窗**，把画面交给敲击
   （G.pet.react.knockClose）。运行时取 react 上的方法，和 toSummon 里调
   openPanel 是同一个方向，不构成加载顺序依赖。 */
function summonToClose() {
  if (S().curState === 'summon') return;   // 已在链路上：react 层会直接敲，别把状态重开一遍
  G.pet.clearTimers();
  if (G.pet.menu) G.pet.menu.close();
  if (G.pet.work) G.pet.work.reset();      // 跑位期间 AI 收工，别让收口动画把画面抢走
  S().curState = 'summon';
  S().inputWanted = false;
  /* 窗不是她开的 → watchDrawer 还没挂（它本来只在 enterHold→openPanel 里挂）。
     不补挂的话，跑位途中窗被别人关她根本不知道，会一路跑到底才发现在位已关。
     watchDrawer 幂等；之后我们自己的敲击走 closingByPet，不会被这个观察器误判。 */
  G.pet.watchDrawer();
  const c = summonCtx();

  // 跑位朝向只看位移水平分量（同 toSummon）；到位后 faceToPanel 再校正成朝向抽屉
  M().setFace(M().faceOf(c.dest.left - c.start.left));

  const arrive = () => {
    if (S().curState !== 'summon') return;     // 半路被拖走 / 窗被外部关掉：接管方自己收尾
    /* 相位先离开 collect 再调 knockClose —— knockClose 会放过 run/collect
       （连点防重入用），不改相位它会误判成「还在跑」而什么都不做。 */
    G.pet.setPhase('stand');
    if (!G.pet.react.panelOpen()) {            // 跑的路上窗被别人关了
      G.pet.log('✕ 到位时抽屉已关 → 不敲，站好回待机');
      G.pet.react.toIdle(true);
      return;
    }
    G.pet.react.knockClose();
  };

  if (c.dist < 8) {
    G.pet.log('✕ 已在开关窗的定位（' + c.dist + 'px）→ 不跑，直接敲');
    M().faceToPanel();
    arrive();
    return;
  }
  if (G.pet.paceRun && G.pet.paceRun.go) {
    const pace = G.pet.perch ? G.pet.perch.PACE : T.WANDER_PACE;
    G.pet.paceRun.go(c.dest, pace, arrive, { owner: 'summon' });
    return;
  }
  G.pet.log('✕ 收起：先跑到位（' + c.dist + 'px，' + Math.round(c.plan.sec * 1000)
    + 'ms，' + c.plan.rate + '×）→ 到位再敲');
  M().play(c.key, { loop: false, rate: c.plan.rate });
  G.pet.setPhase('run');
  runTick(c, () => collectFeet(arrive));
}

G.pet.summon = {
  RUN_KEY, WANDER_MIN, summonCtx, squatDown, collectFeet, runTick,
  wanderDest, toWander,
  toSummon, summonToClose, enterHold, springUp, toStand, riseFromSquat,
};

})(window.Garden);
