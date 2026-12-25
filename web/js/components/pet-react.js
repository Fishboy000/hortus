/* 桌宠 · 语义层 —— 待机/单击/双击开关窗/敲窗/拖拽分流/抽屉接线，只留分发判定。
   长链路各自独立成文件：pet-summon.js（停靠）、pet-work.js（工作态）、pet-throw.js（甩出），
   挂在 G.pet.summon/work/throw，对外仍从 G.pet.react 转发取。手册 §1/§4.3~4.8。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const RUN_KEY = 'runCrab';          // 三段跑位里只有螃蟹走路有可用的收脚段（左转奔跑 117 后摔倒）
const DOUBLE_MS = 320;              // 只决定「第二下多快算双击」，不影响单击响应速度
const SAY_REACT = ['干嘛呀？', '嗯？', '嘿嘿…', '别戳我啦…', '在呢在呢'];

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
const T = G.pet.timing;

function pick(pool) { return pool[Math.floor(Math.random() * pool.length)]; }
/* 原版 _pick 委托 pick_from_pool(pool, exclude)：先滤掉上一条再采样，
   作用是「同一段不连着播两遍」—— 连点两下看到两个不同反应。 */
function pickExclude(pool, last) {
  const rest = pool.filter((k) => k !== last);
  return pick(rest.length ? rest : pool);
}

/* ---------------- 待机 / 随机动作掷骰链 ----------------
   抄原版 sprite_behavior._roll_next：base 待机播完掷一次骰，
   30% 留待机 / 10% 转向 / 40% 动作池 / 20% 移动（pet_catalog 累计阈值）。
   web 侧 turn=东张西望、acts=原版 random 大池 78 段；move 链用户定后续单独做，
   暂降级回 base。动作桶按 rotate_sec 降频（默认 40s ≈25%，比原版 40% 稀一档）。
   token 是代次号：打断 / 改设置都会 ++，让在飞的一次性播放回调作废。 */
let rollTimer = 0;
let actToken = 0;
let lastDizzyAt = 0;      // 上次眩晕起始时刻，ms（Date.now 口径）

function cancelRoll() {
  if (rollTimer) { clearTimeout(rollTimer); rollTimer = 0; }
  actToken++;
}

function randomOn() {
  return !!(G.pet.prefs && G.pet.prefs.get().idle_rotate);
}

function toIdle(keepPos) {
  cancelRoll();
  G.pet.clearTimers();
  S().eventLock = null;      // 回待机 = 事件链已交还，别再锁住随机刷新（防残留死锁）
  S().curState = 'idle';
  G.pet.setPhase('none');
  if (!keepPos) {
    const h = G.pet.homeDest();
    S().home = h;
    G.pet.place(h.left, h.top);
    M().setFace(M().NATIVE_FACE);   // 回原位是瞬移，顺势复位成素材原生朝向
  }
  G.pet.log('→ 待机：' + T.IDLE_BASE + (randomOn() ? '（随机动作开）' : ''));
  playIdle();
}

/* 关掉开关时走 v.loop，跟老行为一模一样（base 一段循环到底）；
   开着才用一次性 playRange：播完回调里掷骰，这是原版「待机长驻 + 偶尔刷新」的落点。 */
function playIdle() {
  if (!randomOn()) { M().play(T.IDLE_BASE, { loop: true, rate: 1 }); return; }
  const token = ++actToken;
  M().playRange(T.IDLE_BASE, 0, Math.round(T.DUR * T.FPS) - 1, 1, () => {
    if (token !== actToken || S().curState !== 'idle' || S().phase !== 'none') return;
    rollNext();
  });
}

/* ---------------- 落地眩晕：够狠的一摔才播 ----------------
   触发条件在 pet-throw 落地 info 里结算：硬碰撞次数 / 单次峰值 / 飞行时长，
   三者任一达标才播，且 15s 冷却、一次抛掷最多一次（见 pet-timing::DIZZY）。
   链接口冲突：生气/求摸链（eventLock / chaseAct 非 none）优先，不插眩晕；
   AI 工作态/失败态占用时也不插，免得把工作动画顶掉。
   动画只播 0~188 帧（189 起是站定尾，和 idle 同姿势），播完留在落点回待机。 */
function shouldDizzy(info) {
  const D = T.DIZZY;
  if (!info || S().eventLock) return false;
  if (G.pet.chaseAct && G.pet.chaseAct.state().mode !== 'none') return false;
  if (S().phase === 'work' || S().phase === 'error') return false;
  if (Date.now() - lastDizzyAt < D.cooldownMs) return false;
  return info.hits >= D.hardHits || info.peak >= D.peakImpact || info.sec >= D.minFlightSec;
}

function playDizzy(info) {
  const D = T.DIZZY;
  lastDizzyAt = Date.now();
  cancelRoll();
  G.pet.clearTimers();
  S().curState = 'dizzy';
  G.pet.setPhase('none');
  G.pet.video().onended = null;
  M().setFace(M().NATIVE_FACE);
  G.pet.log('💫 落地眩晕：' + info.hits + ' 次硬碰撞 / 峰值 ' + info.peak + 'px/s / 飞行 ' + info.sec + 's');
  M().playRange(D.key, D.from, D.to, D.rate, () => {
    if (S().curState === 'dizzy') toIdle(true);
  });
  G.pet.say('晕……', 1400);
}

/* 播一段随机 clip（转向 / 动作），播完静默 gap 再回掷骰链。
   原版 animation_gap_seconds：别动作接动作地刷。新段首次要 fetch 转 blob，
   所以用 ensureBlob 的 Promise 起播；期间被打断（token 变了）就不播。 */
function playRandomClip(key, lastKey) {
  const token = ++actToken;
  if (lastKey) S().lastActKey = key;
  G.pet.assets.ensureBlob(key).then(() => {
    if (token !== actToken || S().curState !== 'idle' || S().phase !== 'none') return;
    G.pet.log('✧ 随机段：' + key);
    M().playRange(key, 0, Math.round(T.DUR * T.FPS) - 1, 1, () => {
      if (token !== actToken || S().curState !== 'idle' || S().phase !== 'none') return;
      rollTimer = setTimeout(() => {
        rollTimer = 0;
        if (token !== actToken || S().curState !== 'idle' || S().phase !== 'none') return;
        playIdle();
      }, T.ACTION_GAP_SEC * 1000);
    });
  });
}

/* 掷骰分支：turn / move 与 actions 同按 rotate_sec 缩放（见 pet-timing::ROLL）；rollIn 仅测试用。 */
function pickBranch(sec, rollIn) {
  const R = T.ROLL;
  const pActs = Math.min(R.P_ACTS - R.P_TURN, T.DUR / Math.max(1, sec));
  const pTurn = Math.min(R.P_TURN - R.P_IDLE, pActs * R.TURN_K);
  const pMove = Math.min(1 - R.P_ACTS, pActs * R.MOVE_K);
  const roll = rollIn === undefined ? Math.random() : rollIn;
  let branch = 'idle';                                   // 降频腾出的份额 → 回落长驻待机
  if (roll < R.P_IDLE) branch = 'idle';
  else if (roll < R.P_IDLE + pTurn) branch = 'turn';
  else if (roll < R.P_IDLE + pTurn + pActs) branch = 'acts';
  else if (roll < R.P_IDLE + pTurn + pActs + pMove) branch = 'move';
  return { branch, roll, pActs, pTurn, pMove };
}

function rollNext() {
  /* 事件链占用中（追到求摸 → 生气 → 原谅）：一次掷骰都不许发 —— 链内部会自己切画面，
     随机段插进来等于把她的情绪打断重来（用户 11-22 报的「生气过程中刷其他动作」）。
     toIdle 回落瞬间 curState 已是 idle 但链还没收完，所以不能只靠 curState 判。 */
  if (S().eventLock) {
    G.pet.log('⟳ 掷骰跳过：' + S().eventLock + ' 事件链占用中');
    return;
  }
  /* 余额事件：低频概率事件（像追鼠标一样掷骰决定），先于普通分支判定。
     它自己会占 curState='balance'，查询与播段期间掷骰链/随机段自然停手。 */
  if (G.pet.balance && G.pet.balance.tryStart()) return;
  const sec = G.pet.prefs.get().rotate_sec || 40;
  const b = pickBranch(sec);
  /* 工作期间不刷新追鼠标：人在写正文 / 操作画布，她该在旁边待着，
     不是跑来蹭光标。已在途的追不硬掐，让它自然收尾（掐断会破那条链）。 */
  const working = G.pet.perch && G.pet.perch.active();
  G.pet.log('⟳ 掷骰 ' + b.roll.toFixed(2) + ' → ' + b.branch
    + '（动作 ' + Math.round(b.pActs * 100) + '% · 移动 ' + Math.round(b.pMove * 100) + '% · ' + sec + 's）');
  if (b.branch === 'turn') { playRandomClip(pick(T.TURN_POOL), false); return; }
  if (b.branch === 'acts') {
    /* 选段走语境加权（pet-context.js）：节令/饭点/深夜该播什么，概率先乘一遍。
       没有那个文件时退回原来的均分抽样，行为不变。 */
    const sw = G.pet.swing, pool = sw ? sw.pool(T.ACTS_POOL) : T.ACTS_POOL;
    const key = G.pet.context ? G.pet.context.pickAct(pool, S().lastActKey) : pickExclude(pool, S().lastActKey);
    if (G.pet.context) G.pet.log('📅 加权选段：' + G.pet.context.describe());
    if (sw && sw.take(key)) return;
    playRandomClip(key, true);   // 与原版 _pick 同口径：不连播同一段
    return;
  }
  /* move 桶三路：先追鼠标（活的），鼠标停着就凑过去看看你（pet-visit），都不接再随机游荡；工作期都不发起 */
  if (b.branch === 'move' && !working && G.pet.chase && G.pet.chase.tryChase()) return;
  if (b.branch === 'move' && !working && G.pet.visit && G.pet.visit.tryVisit()) return;
  if (b.branch === 'move' && G.pet.summon.toWander()) return;
  playIdle();   // idle / 游荡落点太近时降级回 base
}

/* ---------------- 单击互动 ---------------- */
function toReact() {
  /* 原版 _on_click 在做任何判定之前就先 Q 弹 + 音效：这两下是「被戳一下」的物理反馈，
     跟动画切换是两条独立的线，任何状态点下去都该有。所以放在状态门控之前。 */
  M().pulseSquash();
  M().playClickSfx();
  if (G.pet.menu) G.pet.menu.close();          // 头顶开着花时戳她 → 先把花收掉

  /* 停靠链路里不插点击动画（趴着时突然站起来挥手会打架）；
     AI 正在生成 / 刚出错也拦一下 —— 那段时间她在敲键盘或垂头，切交互动画会把这一段掐断。
     Q 弹与音效在上面已经放过了，所以「戳一下有反应」仍然成立。 */
  if (S().curState === 'summon' || S().curState === 'think' || S().phase === 'work' || S().phase === 'error') return false;
  /* 事件链占用中（追到求摸 / 生气）：点击由 pet-chase-act 在 document 捕获阶段接走，
     正常走不到这里；这是二道闸 —— 万一那边 swallow 标志丢了，也不能把鼓气换成挥手比心。 */
  if (S().eventLock) return false;
  /* 单击动画正在播：再点只给 Q 弹 + 音效、不换段（连点会一直重播像抽搐；双击先在 bindPet 分流） */
  if (S().curState === 'react') return false;
  /* 眩晕中：Q 弹与音效照给，但不打断扶额（连点不会把眩晕切成挥手；双击仍会开窗，走 toggleWindow） */
  if (S().curState === 'dizzy') { G.pet.say('还没缓过来呢…', 1200); return false; }
  cancelRoll();                     // 掐掉在跑的掷骰链 / gap，别等下又自己换动作
  G.pet.clearTimers();
  S().curState = 'react';
  G.pet.setPhase('none');

  const key = pickExclude(M().CLICK_POOL, S().lastClickKey);
  S().lastClickKey = key;
  const end = M().clickEnd(key);          // 收尾帧：出厂标定 × 用户选的时长档位（pet-prefs）
  G.pet.log('✦ 单击 → ' + key + '（0~' + end + ' 帧，' + M().CFG.reactRate + '×）');
  G.pet.video().onended = null;                 // 掐掉上一段可能挂着的回调
  M().playRange(key, 0, end, M().CFG.reactRate, () => {
    if (S().curState === 'react') toIdle(true);  // 播到动作收尾帧即回待机，保持原位
  });
  G.pet.say(pick(SAY_REACT), 1300);
  return true;
}

/* ---------------- 拖拽：按下即悬空 → 松手甩出或回落 → 回待机 ----------------
   mount 过阈值调 onDragStart、pointerup 调 onDragEnd(trail)。素材 f0 已是悬空到位姿态，
   从 f0 起播即悬空、循环到 f160。松手按末速分流：快→pet-throw 抛物飞行、慢→f160~200
   素材回落。动画归语义层：拖拽要一刀切掐掉掷骰/单击/停靠/工作态的回调，防抢状态。 */
function onDragStart() {
  cancelRoll();                          // 掐掉待机掷骰链 / gap
  G.pet.clearTimers();                   // 所有定时回调作废（含 motion.cancelAll）
  S().curState = 'drag';
  G.pet.setPhase('none');
  G.pet.video().onended = null;          // 掐掉上一段可能挂着的回调
  G.pet.log('✥ 拖拽 → 立即悬空（循环 f' + T.DRAG_HOVER.from + '~' + T.DRAG_HOVER.to + '）');
  M().playRange(T.DRAG_KEY, T.DRAG_HOVER.from, T.DRAG_HOVER.to, 1, null);
}

function onDragEnd(trail) {
  /* mount 层 pointerup / pointercancel / blur 都会调；没真正拖动过（点击）不处理，
     交给 click 那条路。只有 curState 确实进了 drag 才收这一段。 */
  if (S().curState !== 'drag') return;
  const TH = G.pet.throw;
  const v = TH ? TH.estimateReleaseVelocity(trail || [], performance.now() / 1000) : [0, 0];
  const speed = Math.hypot(v[0], v[1]);
  /* 先记下这一趟有没有被摇烦：只在慢放落到地面后结算，快甩仍走抛掷/眩晕。 */
  const shaken = G.pet.shake ? G.pet.shake.detect(trail) : null;
  if (TH && speed >= TH.K.DEAD_ZONE_SPEED) {
    /* 快甩 → 抛物飞行。按原版语义：飞行期保持悬空 clip（onDragStart 已在播），
       落地停稳直接回待机——不播 f160~200 的缓降段（那是「轻轻放下」的姿态，
       抛物落地是砸下来的，接缓降会像二次落地）。飞行中再被抓住由 mount 取消。 */
    S().curState = 'thrown';
    G.pet.log('✥ 松手 → 甩出（' + Math.round(speed) + 'px/s）→ 抛物飞行 → 落地待机');
    TH.launch(v[0], v[1], (info) => {
      if (S().curState !== 'thrown') return;   // 飞行途中被切走，别抢状态
      M().setFace(M().NATIVE_FACE);
      /* 落地结算：硬碰撞/峰值/时长够狠 → 先眩晕，否则直接回待机。
         眩晕里位置全程锁在落点（playRange 不碰 left/top），不会滑步。 */
      if (shouldDizzy(info)) { playDizzy(info); return; }
      toIdle(true);                            // 留在落点（不瞬移回 home）
    });
    return;
  }
  /* 慢放（含停顿后松手）→ 沿原来的素材回落段轻轻落地。 */
  G.pet.log('✥ 松手 → 自然回落（f' + T.DRAG_FALL.from + '~' + T.DRAG_FALL.to + '）→ 待机');
  M().playRange(T.DRAG_KEY, T.DRAG_FALL.from, T.DRAG_FALL.to, 1, () => {
    if (S().curState !== 'drag') return;   // 落地这段里又被拖走/切走，别抢状态
    M().setFace(M().NATIVE_FACE);          // 落地复位成素材原生朝向
    /* 摇多了才在落地后抱怨；普通拖动（shaken 为空）仍按原路径回待机。 */
    if (shaken && G.pet.shake && G.pet.shake.play()) return;
    toIdle(true);                          // 留在拖到的位置（不瞬移回 home）
  });
}

/* ---------------- 双击：开 / 收 抽屉 ---------------- */
function panelOpen() {
  return !!(G.gardener && G.gardener.isOpen());
}

function toggleWindow() {
  if (panelOpen() || S().curState === 'summon') closePanel();
  else G.pet.summon.toSummon();
}

function openPanel() {
  if (!G.gardener) { G.pet.log('园丁组件未加载，跳过开窗'); return; }
  if (G.gardener.isOpen()) return;
  G.gardener.open();
  G.pet.watchDrawer();      // #gd 是 open() 里惰性创建的，这里刚好能拿到
}

/* 别人开抽屉时她让位：她站待机位（右上角）会压住抽屉首行（交付单 §15.2 遗留 3）。
   gardener.open() 末尾无条件调本钩子；两道门控 —— curState!=='idle'（她已在某链路，
   尤其她自己开窗走 summon→openPanel→open，跳过以杜绝循环）、位置不在 home（被拖走、
   本就不压首行，不动）。通过则走唤出链路跑位让开（水平向左到停靠位）。 */
function onDrawerOpened() {
  if (S().curState !== 'idle') return;
  const p = G.pet.pos();
  const home = S().home;
  if (Math.abs(p.left - home.left) > 2 || Math.abs(p.top - home.top) > 2) return;
  G.pet.log('抽屉被外部打开 → 她从待机位让开（跑去停靠位，不压首行）');
  G.pet.summon.toSummon();   // toSummon 定义在 pet-summon.js，不在本文件作用域
}

/* 收起：敲一下边框，播到「手落到底」那一帧才真的关窗（用户 14:30 定），
   视觉上是「她敲一下 → 窗跟着收」，而不是「窗先没了、她敲空气」。
   敲击本体在 pet-knock.js（唯一走 canvas 离散帧序列的那条链，拆出去守 400 行红线）。 */
function closePanel() {
  if (S().curState !== 'summon') {
    /* 抽屉不是她开的、她也不在定位上（用户 18:21）：先跑到位再敲 ——
       复用唤出链路的跑位 + 收脚（G.pet.summon.summonToClose），到位后它回调 knockClose。
       她本来就站在定位上时 summonToClose 内部不跑，直接敲。窗已经关了就无事可做。 */
    if (!panelOpen()) return;
    G.pet.summon.summonToClose();
    return;
  }
  G.pet.knock.knockClose();
}

/* 抽屉被别人关掉（点遮罩 / 点 × 关窗）时她该去哪。
   用户 17:17 报的 bug：「收起时点空白处，AI 窗收起会把桌宠拉到最右边」——
   原来这条路径走 toIdle(false)，里面 place(homeDest())，人就瞬移回贴右边缘的待机位
   （实测 x 950 → 1332，跳 382px）。

   现在与敲击收窗同一口径（15:20 定「窗推走了就站原地收手」）：**留在原地**，
   只把头转回素材原生朝左 —— 窗都没了还朝着右边缘站着，像还在等谁。

   姿态收尾分两种（用户 17:24 要过场）：
   · 还趴着（hold / squat）→ G.pet.summon.riseFromSquat() 走 squat 起身段站好，再进待机；
   · 本来就站着（charge / spring / stand）→ 直接进待机，别多播一段起身。
   不需要考虑「还在跑位」：抽屉是 enterHold() 里才 openPanel() 的，
   她没跑到位就没有遮罩可点，外部关窗时相位必定在上面这几个里。 */
function afterPanelClosedOutside() {
  if (S().curState !== 'summon') return;
  if (G.pet.work) G.pet.work.reset();     // 工作态从这儿退，后面的姿态判断才生效
  const down = S().phase === 'hold' || S().phase === 'squat' || S().phase === 'none';
  if (down) { G.pet.summon.riseFromSquat(); return; }
  M().setFace(M().NATIVE_FACE);
  toIdle(true);
}

/* ---------------- 事件 ---------------- */
function bindPet() {
  G.pet.el().addEventListener('click', (e) => {
    if (S().dragging || S().justDragged) return;      // 拖完那一下不算点击（原版 DRAG_THRESHOLD 同理）
    if (S().curState === 'thrown') return;            // 飞行中不接点击（原版非 normal 态拒绝互动）
    if (e.target.closest('.pf')) return;              // 花是独立的交互层，点花瓣不算戳她
    const now = performance.now();
    if (now - S().lastClickAt < DOUBLE_MS) {          // 第二下 → 双击：开/关窗
      S().lastClickAt = 0;
      toggleWindow();
      return;
    }
    S().lastClickAt = now;
    toReact();                                        // 第一下立刻反应，不为了等双击判定而延迟
  });
}

/* 弹起的触发源：用户真的点了输入框 / 在里面敲了字。
   不用 focus —— 抽屉 open() 里有个「240ms 后自动 focus」，用 focus 会让桌宠一开窗
   就自己弹起来，压扁待命永远看不到（2026-11-21 定的口径）。
   捕获阶段监听，因为 #gdInput 是抽屉惰性创建的，绑到元素上要等它出现。 */
function bindInput() {
  const hit = (e) => {
    if (!G.pet.isChatInput(e.target)) return;
    S().inputWanted = true;
    if (S().phase === 'hold') G.pet.summon.springUp();
  };
  document.addEventListener('pointerdown', hit, true);
  document.addEventListener('keydown', hit, true);
}

function boot() {
  if (!G.pet.boot()) { G.pet.log('桌宠未挂载（没有 .app）'); return; }
  if (!M().boot()) { G.pet.log('桌宠播放内核初始化失败'); return; }
  if (G.pet.menu) G.pet.menu.mount();     // 花朵菜单：建 DOM + 绑右键，不占状态机
  bindPet();
  bindInput();
  if (G.pet.work) G.pet.work.bind();      // AI 忙/闲/出错 → 工作态（G.gardener.onBusy）
  if (G.pet.perch) G.pet.perch.bind();    // 工作让位：写正文 / 操作画布时去左栏
  if (G.pet.prefs) {
    G.pet.prefs.load();                     // 设置 → 桌宠：读库并覆盖运行时（enabled/音量立即可见）
    /* 在待机位上改设置（开关随机动作 / 改平均间隔）也要立刻生效：
       重新起链，cancelRoll 先把旧闹钟和在飞的回调作废，不会叠。 */
    G.pet.prefs.onChange(() => {
      if (S().curState === 'idle' && !S().eventLock
        && S().phase !== 'work' && S().phase !== 'knock') {
        cancelRoll();
        playIdle();
      }
    });
  }
  if (G.gardener) G.gardener.onOpened = onDrawerOpened;   // 别人开抽屉她让位；门控见该函数
  toIdle();
  G.pet.log('桌宠就绪（双击开关 AI 助手 · 单击互动 · 可拖动）');
}

/* 花瓣动作已全部移到 G.pet.petals 注册表：核心四瓣在 pet-prefs.js 注册，
   扩展花瓣自己注册；菜单只按 id 调 run()，本文件不再按动作名分支。 */

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', boot);
} else {
  boot();
}

/* 三条链路各自独立成文件，这里整体转发一份给探针与外部：
   pet-summon.js（跑位/压缩/弹起/站起）、pet-knock.js（敲击收窗）。
   调用方一直从 G.pet.react.toSummon / .knockClose 取，别跟着文件拆分改。 */
G.pet.react = Object.assign({
  toIdle, toReact, toggleWindow, openPanel, closePanel, panelOpen,
  afterPanelClosedOutside, onDragStart, onDragEnd, shouldDizzy, playDizzy,
  randomOn, pickBranch,
}, G.pet.summon, G.pet.knock);

})(window.Garden);
