/* 桌宠 · 挂载与几何层 —— 建 DOM、算坐标、拖拽、resize、状态广播
   行为手册：项目记录/2026-11-21_桌宠交互_取证与实现手册.md
   搬入说明：项目记录/2026-11-22_桌宠搬入正式版_交办单.md

   与样机的三处结构差异（都为了接进真界面）：
   1. 舞台从「样机的 .stage」换成真实的 .app（100vh、overflow:hidden、position:relative）；
   2. 落点基准从「.stage 宽」换成「园丁抽屉左缘」。抽屉是 fixed;right:0;width:404 的覆盖层，
      关着时靠 translateX(104%) 移出屏幕 —— 量尺寸要用 offsetWidth，不能用 getBoundingClientRect
      （rect 在关闭态跑到屏幕外，量出来是 0 或负数）；
   3. 多了一层「抽屉被别人关掉」的兜底：用户点 × 或遮罩时 gardener 自己关，桌宠得知道，
      否则会一直趴着等一个永远不会来的焦点。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const PET_W = 52;          // 角色实际占位（宽），见 css/pet.css 的盒子说明
const PET_H = 66;
const HOME_RIGHT = 26;     // 待机位离右窗口边：留出窗口圆角（rx22/ry14）与右栏，别贴死
const TOP_GAP = 6;         // 桌宠顶部至少让开顶栏这么多

/* 显示尺寸（设置 → 桌宠 → 桌宠尺寸，百分比 50–150）。
   用 CSS transform:translate3d 写位移、同一串里 scale 缩放，origin 在左上角（见 pet.css），
   所以「视觉左上角」与 pos() 坐标同坐标 —— place/pos/拖拽一律不用改，
   只有贴边与落点要把占位尺寸换成 effW()/effH()。逐帧位移走合成层，不再改写 left/top 触发布局。 */
let scale = 1;
function effW() { return PET_W * scale; }
function effH() { return PET_H * scale; }

/* 运行时状态。全部集中在一个对象里，探针读 G.pet.state 就能断言。 */
const S = {
  curState: 'idle',   // idle | work | done | error | react | summon | wander | free | annoyed
                      // wander = 待机掷骰 move 分支的随机游荡（跑/收脚两相位，不压缩不开窗）
                      // annoyed = 拖拽里被摇多了，放下后播「一脸嫌弃」
  phase: 'none',      // none | run | collect | squat | hold | charge | spring | stand | knock | work | error
  face: -1,           // -1 朝左（素材原生）/ +1 朝右（镜像）
  home: { left: 0, top: 0 },
  timers: [],
  dragging: false,
  justDragged: false,
  inputWanted: false,     // 用户真的动过输入框（pointerdown / keydown），自动 focus 不算
  closingByPet: false,    // 停靠链路自己在关窗，别被 MutationObserver 误判成「外部关闭」
  lastClickAt: 0,
  lastClickKey: null,
  /* 「事件链占用」闸门（11-22 用户：整个事件链要暂停其他事件刷新）。
     取值 null / 'chaseAct'（追到求摸 → 生气 → 原谅这一整条）。
     为什么光靠 curState 不够：curState 是「她在哪条链路」的粗口径，被拖拽 / 唤出 /
     单击都会改写，写回 idle 的瞬间随机掷骰链就活了；而这条事件链是**跨子状态**的
     （beg 站定 / praise 雀跃 / pout 鼓气 / forgive 原谅），需要一个不随画面变化的标志。
     pet-react.toIdle 里兜底清空，任何外部接管都不会把它留成死锁。 */
  eventLock: null,
  ready: false,
};

let pet = null, video = null, kcanvas = null, bubble = null, sfx = null;
let gdWatch = null;
let geom = null;                 // 舞台尺寸缓存：rAF 移动时不能每帧读 clientWidth/offsetHeight 触发强制重排
let at = { left: 0, top: 0 };    // 桌宠当前落点：CSS 用 translate3d 写 transform，不再逐帧改 left/top

/* ---------------- 小工具 ---------------- */
function appEl() { return document.querySelector('.app'); }

function measureGeom() {
  const a = appEl(), t = document.querySelector('.topbar');
  geom = { w: a ? a.clientWidth : window.innerWidth, h: a ? a.clientHeight : window.innerHeight,
    top: t ? t.offsetHeight : 48 };
  return geom;
}

function appSize() {
  const g = geom || measureGeom();
  return { w: g.w, h: g.h };
}

function topbarH() {
  return (geom || measureGeom()).top;
}

function clampX(x) { return Math.max(0, Math.min(x, appSize().w - effW())); }
function clampY(y) {
  const g = geom || measureGeom();
  const min = g.top + TOP_GAP;
  return Math.max(min, Math.min(y, g.h - effH() - TOP_GAP));
}

/* 位移与显示尺寸合成同一条 transform（origin 在左上角，缩放不改变落点坐标） */
function applyPos() {
  if (!pet) return;
  const sc = scale === 1 ? '' : ' scale(' + scale + ')';
  pet.style.transform = 'translate3d(' + at.left + 'px, ' + at.top + 'px, 0)' + sc;
}

function place(x, y) {
  if (!pet) return;
  at = { left: clampX(x), top: clampY(y) };
  applyPos();
}

function pos() {
  return { left: at.left, top: at.top };
}

/* ---------------- 园丁抽屉几何 ----------------
   抽屉宽 = 404px，但窄窗下走 max-width:94vw。关着时 rect 在屏幕外，
   所以优先读 offsetWidth（布局宽，不受 transform 影响），没有元素时按同一公式兜底。 */
function panelWidth() {
  const gd = document.getElementById('gd');
  if (gd && gd.offsetWidth) return gd.offsetWidth;
  return Math.min(404, Math.round(window.innerWidth * 0.94));
}

function panelLeft() { return window.innerWidth - panelWidth(); }

/* 停靠落点：角色右沿压在抽屉左缘外 5px（骑在边框上，不压正文第一行）。
   角色右沿相对盒子左沿 = 50.6px（bbox 49.6~100.2），取 51。 */
function dockDest() {
  /* 角色右沿相对盒子左沿 = 50.6px（bbox 49.6~100.2），取 51；缩放后按比例 */
  return { left: clampX(panelLeft() - Math.round(51 * scale) - 5), top: clampY(58) };
}

/* 待机位（用户 15:20 定）：贴着右窗口边，**纵向与停靠位同一水平线**。
   原来是右下角，唤出时要斜着往左上爬 400×670，观感像「飞过去」；
   现在 dy=0，唤出就是一条纯水平向左的跑位，而且来回都用同一段螃蟹走路。 */
function homeDest() {
  const s = appSize();
  return { left: clampX(s.w - effW() - HOME_RIGHT), top: dockDest().top };
}

/* ---------------- 状态与日志 ---------------- */
const PHASE_LABEL = {
  none: '待机', run: '跑位中', collect: '收脚站定', squat: '下蹲压缩',
  hold: '压扁待命', charge: '蓄力', spring: '弹起', stand: '站立待命', knock: '敲击边框',
  tele: '施法传送', planDone: '收好啦等夸',
};

function setPhase(p) {
  S.phase = p;
  if (pet) pet.dataset.phase = p;
}

function log(msg) {
  // 正式界面没有样机那个日志面板：写环形缓冲给探针读，控制台留一份。
  (window.__petLog = window.__petLog || []).push({ t: Date.now(), msg: String(msg) });
  if (window.__petLog.length > 200) window.__petLog.shift();
  if (window.__petDebug) console.debug('[pet]', msg);
}

/* 说话：文案投递的细则（短句直贴 / 长文案按句轮播）在 pet-say.js，
   这里只转一手 —— bubble 元素是挂载时建的，抽出去的模块不该管 DOM 生命周期。
   这样拆是为了守住本文件 400 行红线（见 pet-say.js 头注释）。
   第三个参数是气泡的额外类名（如 'run' = 追鼠标途中放大一档，见 pet.css .bubble.run）：
   每次说话都整体重置，所以下一句「普通台词」会自动把放大摘掉，不会残留。 */
function say(text, ms, cls) {
  if (!bubble) return;
  bubble.classList.toggle('run', cls === 'run');
  G.pet.sayRoll(bubble, text, ms);
  G.pet.fitBubble(bubble, pet);
}

function clearTimers() {
  S.timers.forEach(clearTimeout);
  S.timers = [];
  if (G.pet.motion) G.pet.motion.cancelAll();
}

function later(fn, ms) {
  const t = setTimeout(fn, ms);
  S.timers.push(t);
  return t;
}

/* ---------------- 建 DOM ---------------- */
function build() {
  const app = appEl();
  if (!app) { log('没有 .app，桌宠不挂载'); return false; }
  if (pet) return true;

  pet = document.createElement('div');
  pet.className = 'pet';
  pet.id = 'pet';
  pet.dataset.phase = 'none';
  pet.dataset.face = 'left';
  /* 不加 title、也不建悬停提示（用户 17:41：鼠标停上去跳出来的那行「双击唤出/收起 · 单击互动」
     要去掉）。桌宠是常驻装饰，站在那儿就该安静；操作提示留给第一次的引导。 */

  video = document.createElement('video');
  video.id = 'petV';
  video.muted = true;          // 桌面宠不需要声音，也避开自动播放策略
  video.playsInline = true;
  video.preload = 'auto';

  kcanvas = document.createElement('canvas');
  kcanvas.id = 'petK';
  kcanvas.width = 320;         // 帧序列贴图单格尺寸，见 pet-motion.js::KS
  kcanvas.height = 180;

  bubble = document.createElement('div');
  bubble.className = 'bubble';

  pet.append(video, kcanvas, bubble);
  app.appendChild(pet);

  sfx = document.createElement('audio');
  sfx.id = 'petSfx';
  sfx.src = 'assets/pet/click.wav';
  sfx.preload = 'auto';
  app.appendChild(sfx);

  S.ready = true;
  return true;
}

/* ---------------- 拖拽（口径照搬原版 pet_pet_sprite.on_press/on_move） ----------------
   on_press：冻结抓取偏移（光标 − 元素位置），整次拖拽不再重算；
   on_move ：新位置 = 起始位置 + 光标位移 = 光标 − 冻结偏移。
   样机早期版本把「视口坐标 / 舞台内坐标」混算、每帧再累加一次，实测光标 +120,+60 时
   桌宠反而跑了 -401px —— 所以这里只用一套坐标：.app 左上为原点。 */
const DRAG_THRESHOLD = 5;      // 原版 pet_catalog.DRAG_THRESHOLD：没过它算点击
let sx = 0, sy = 0, ox = 0, oy = 0, isDown = false;
/* 甩出测速用的轨迹：[t秒, x, y]。记的是**桌宠自己的实际位置**（place 已 clamp 过），
   不是光标位置——拖到边缘卡住时光标还在动，记光标会误判成「还在甩」。
   保留 1.6s：末速只取最后 0.15s，长窗口是给 pet-shake 判「连续折返」用的。 */
let trail = [];
function sampleTrail() {
  const p = pos();
  trail.push([performance.now() / 1000, p.left, p.top]);
  const cutoff = trail[trail.length - 1][0] - 1.6;
  while (trail.length > 2 && trail[0][0] < cutoff) trail.shift();
}

function bindDrag() {
  pet.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    isDown = true;
    S.dragging = false;
    trail = [];                    // 新一次按下：旧轨迹作废
    /* 飞行途中被再次抓住：立刻停飞、把位置控制权交回拖拽（原版 thrown → drag 同款）。 */
    if (G.pet.throw && G.pet.throw.isFlying()) G.pet.throw.cancel();
    const r = appEl().getBoundingClientRect();
    sx = e.clientX - r.left;
    sy = e.clientY - r.top;
    const p = pos();
    ox = p.left; oy = p.top;
    /* 合成事件 / pointer 竞态失效时没有 active pointer，setPointerCapture 会抛错；
       捕获不到就用 window 上的 pointerup 兜底（下面已绑），别让异常中断本次按下。 */
    try { pet.setPointerCapture(e.pointerId); } catch (err) { /* 无 active pointer，走 window 兜底 */ }
    // 跑位途中被抓：中断跑位就地停下，否则 rAF 每帧还在写 transform，会和拖拽抢。
    // 唤出（summon）与随机游荡（wander）两条跑位链都要能被拖拽打断；
    // 传送（phase='tele'）也同理 —— 她正在化光，抓住就该停在当前这半程。
    const running = (S.curState === 'summon' || S.curState === 'wander')
      && (S.phase === 'run' || S.phase === 'collect' || S.phase === 'tele');
    if (running) {
      S.curState = 'free';
      G.pet.motion.stop();
      setPhase('none');
      log('拖拽打断跑位 → 停在当前位置');
    }
  });

  pet.addEventListener('pointermove', (e) => {
    if (!isDown) return;
    if (e.buttons === 0) { endDrag(); return; }   // 兜底：松开了但没收到 pointerup
    const r = appEl().getBoundingClientRect();
    const cx = e.clientX - r.left, cy = e.clientY - r.top;
    if (!S.dragging && Math.abs(cx - sx) + Math.abs(cy - sy) > DRAG_THRESHOLD) {
      S.dragging = true;
      pet.classList.add('dragging');
      /* 过阈值才算「真的在拖」（纯点击不切动画）：交给 react 层切到悬空并掐掉其它链路。 */
      if (G.pet.react && G.pet.react.onDragStart) G.pet.react.onDragStart();
    }
    if (!S.dragging) return;
    place(ox + (cx - sx), oy + (cy - sy));
    sampleTrail();                 // 记 clamp 后的真实落点，供松手测速
  });

  window.addEventListener('pointerup', endDrag);
  window.addEventListener('pointercancel', endDrag);
  window.addEventListener('blur', endDrag);
}

function endDrag() {
  if (!pet) return;
  const wasDragging = S.dragging;
  if (wasDragging) {
    S.justDragged = true;
    setTimeout(() => { S.justDragged = false; }, 120);   // 拖完那一下不算点击
  }
  isDown = false;
  S.dragging = false;
  pet.classList.remove('dragging');
  /* 真的拖过 → react 层判末速：够快甩出、否则原地回落后待机（都留在拖到的位置）。
     只按下没拖动、之前又打断了跑位（curState='free'）→ 沿用原来的就地回待机。
     pointerdown 抓住飞行中的她但未拖：onDragStart 没触发，curState 还停在 'thrown'，
     此时飞行已被 cancel，必须显式收尾回待机，否则状态机永远卡在 thrown。 */
  if (wasDragging && G.pet.react && G.pet.react.onDragEnd) G.pet.react.onDragEnd(trail);
  else if (S.curState === 'free' || S.curState === 'thrown') G.pet.react.toIdle(true);
}

/* ---------------- 抽屉被外部关闭的兜底 ----------------
   #gd 由 gardener-dom 的 ensure() 惰性创建，所以只能在 open 之后挂观察器。
   我们自己去关窗（敲击链路）时置 closingByPet，避免这里抢着回待机把收手动画掐断。
   去哪由 react 层的 afterPanelClosedOutside() 决定（用户 17:17：留原地，别瞬移回右边）——
   这个文件只管「知道窗被关了」，不掺语义。 */
function watchDrawer() {
  const gd = document.getElementById('gd');
  if (!gd || gdWatch) return;
  gdWatch = new MutationObserver(() => {
    const open = gd.classList.contains('open');
    if (open) return;
    if (S.closingByPet) return;
    if (S.curState !== 'summon') return;
    log('抽屉被外部关闭（× / 遮罩）→ 桌宠留在原地收手');
    if (G.pet.react.afterPanelClosedOutside) G.pet.react.afterPanelClosedOutside();
    else G.pet.react.toIdle(true);
  });
  gdWatch.observe(gd, { attributes: true, attributeFilter: ['class'] });
}

/* ---------------- resize ----------------
   窗口缩放、右栏折叠（0↔152）、抽屉在窄窗下走 94vw —— 都会让「贴抽屉左缘」的位置失效。
   停在停靠链路里（跑完之后）就重新贴一次；其余情况只做边界 clap，不搬动用户拖好的位置。 */
const STUCK = ['hold', 'charge', 'spring', 'stand', 'planDone'];

function onResize() {
  if (!pet) return;
  measureGeom();
  if (S.curState === 'summon' && STUCK.indexOf(S.phase) >= 0) {
    const d = dockDest();
    place(d.left, d.top);
    return;
  }
  const p = pos();
  const h = homeDest();
  /* 就站在待机位上（没被拖过）→ 跟着窗口贴新的右边。
     只做 clamp 的话，窗口一缩她就被挤到「贴边 0 间隙」，再放大也不会回来。 */
  const wasHome = Math.abs(p.left - S.home.left) <= 2 && Math.abs(p.top - S.home.top) <= 2;
  S.home = h;
  if (wasHome) { place(h.left, h.top); return; }
  place(p.left, p.top);      // clamp 一下，别让窗口缩小后桌宠留在屏幕外
}

function bindResize() {
  window.addEventListener('resize', onResize);
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(onResize);
    const app = appEl();
    const top = document.querySelector('.topbar');
    if (app) ro.observe(app);       // 右栏折叠 / 窗口缩放都会改舞台尺寸
    if (top) ro.observe(top);       // 顶栏高度变化也要刷新 clamp 下限
  }
}

/* ---------------- 显示尺寸（设置 → 桌宠 → 桌宠尺寸） ----------------
   pct 是百分比 50–150。CSS transform 作用在 #pet 上（origin 左上角），
   place/pos/拖拽坐标系不变；这里只需重算挂载与落点：
   · 站在待机位（没拖过）→ 重贴新的右边；
   · 正在停靠链路里 → 重新贴抽屉左缘；
   · 其余（用户拖到别处）→ 原位 clamp，不搬动。 */
function setScale(pct) {
  const next = Math.max(50, Math.min(150, Math.round(Number(pct) || 100)));
  if (next === Math.round(scale * 100) && pet) return;
  scale = next / 100;
  if (pet) {
    applyPos();
    onResize();   // 复用摊位重算：STUCK 重贴 / home 重贴 / 其余 clamp（内部会按新尺寸重写 transform）
    /* 花朵菜单对 .pet 的缩放做了一层 1/s 抵消（见 pet-menu-geom.js），
       比例只在 open() 时算一次 —— 菜单开着改尺寸必须让它重算，不然花盘被二次缩放。 */
    if (G.pet.menu && G.pet.menu.refit) G.pet.menu.refit();
    /* 管理面板同样解耦了桌宠尺寸（--pm-inv=1/s），开着改尺寸要重算落位与抵消比例。 */
    if (G.pet.manage && G.pet.manage.refit) G.pet.manage.refit();
  }
  log('桌宠尺寸 → ' + next + '%');
}

/* ---------------- 对外 ---------------- */
G.pet = {
  S, PET_W, PET_H,
  boot() {
    if (!build()) return false;
    bindDrag();
    bindResize();
    const h = homeDest();
    S.home = h;
    place(h.left, h.top);
    return true;
  },
  el: () => pet,
  video: () => video,
  canvas: () => kcanvas,
  audio: () => sfx,
  place, pos, clampX, clampY,
  scaleOf: () => scale,            // 花朵菜单夹取花盘用：几何要按缩放后的实际尺寸算
  appSize, topbarH,
  panelWidth, panelLeft, dockDest, homeDest,
  setPhase, say, log, later, clearTimers,
  watchDrawer, setScale,
  isChatInput: (el) => !!el && el.id === 'gdInput',
};

})(window.Garden);
