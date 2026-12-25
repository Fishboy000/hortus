/* 桌宠 · 位置偏好（工作让位）—— 她只在「人真的在写 / 在操作」时去旁边
   （用户 11-27 拍板：判定要窄。打开节点/白板本身不算，光标在正文里敲字、在画布上
   点卡片拖拽才算；停手几秒就恢复自由游荡。）

   为什么不用「打开视图就跑一次」：那会把「点开看一眼」也算成工作，
   她像被反复使唤；而真正挡路的是工作期间待机掷骰那 20% 的随机游荡
   （pet-summon::wanderDest 取全窗口最远点），所以本模块管两件事：
     ① 空闲 → 工作那一瞬间，若她闲着就跑一次到左栏（只跑一次，不反复）；
     ② 工作期间，掷骰链里的游荡落点也锁在左栏（她"乖乖待在旁边"）。

   信号只认捕获阶段的 DOM 事件，不进入任何业务模块：正文编辑器 / 标题输入 /
   白板画布内的键盘、输入、按下与按住拖动。桌宠自己的吩咐框（#gdInput）在
   抽屉里，不会误判。设置 → 桌宠的「工作时让位」开关可关（默认开）。

   让位途中说一句短台词（用户 11-27 加），时机就是「进入工作 → 她跑向旁边」
   这一段：气泡挂在 .pet 上跟着她走，跑完自然消失，不另起定时器。
   工作期间掷骰链也不再发起追鼠标，免得她跑回来蹭光标。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const WORK_MS = 3500;      // 最后一次工作信号之后多久算「离开工作」
const SAFE_BOTTOM = 76;    // 左栏底部「＋新建 / 回收站」那一排的留白
const EDGE_X = 12;         // 侧栏折叠时的左边缘退路
const MIN_MOVE = 60;       // 已经在旁边就不重复跑（短距离跑像原地抽搐）

/* 工作状态走位自然配比档（12-23 用户用位移调参显示器定值，后又反馈平时整体偏快，
   四档按 ≈0.9 再压一档）：
   普通跑（螃蟹走 runCrab，短距 <420px）：265px/s · 2.95×；
   紧张跑（侧身急躁跑 jiza，远距 ≥420px）：270px/s · 2.60×。
   由 pet-pace-run.js 执行（步态循环按 rate 播 + 按 speed 匀速平移）；用于工作让位 /
   工作期游荡、唤出/收窗跑位（toSummon/summonToClose）；非工作游荡走
   pet-timing::WANDER_PACE（195/2.20、200/1.28）。 */
const PACE = {
  speed: 265, rate: 2.95,
  jiza: { speed: 270, rate: 2.60 },
};

/* 让位台词：只说「我在给你腾地方」这一类，不评价用户写什么。
   气泡 3.2s 覆盖放慢后的跑位全程，跑完正好收；不连着说同一句。 */
const YIELD_LINES = [
  '我先靠边啦', '你写你的，我在这儿', '躲旁边，免得碍你事',
  '乖乖去一边等你', '你忙，我不吵你', '我挪一挪就好',
];
const SAY_MS = 3200;

let until = 0;             // Date.now() 时间轴上的工作有效期
let yields = 0;            // 让位次数（探针读）
let boardDown = false;     // 白板内按住：pointermove 续期用
let lastLine = '';         // 上一句让位台词，避免连着重复

function S() { return G.pet.S; }

function active() { return Date.now() < until; }

/* 判定事件目标是不是「正在写 / 正在操作」的区域。
   .wb-stage 含工具条与右侧竖条，点它们也算在白板上操作；
   #body 内的 textarea / contenteditable / input 覆盖正文与白板文本卡。 */
function isWorkTarget(el) {
  if (!el || typeof el.closest !== 'function') return false;
  if (el.closest('.wb-stage')) return true;
  if (el.closest('#body .editor')) return true;
  if (el.closest('#body [contenteditable="true"], #body input, #body textarea')) return true;
  return false;
}

/* 左栏安全落点：贴侧栏右缘（角色右沿比盒子左沿多 51px，留 12px 不压树行），
   纵向贴底但留出 SAFE_BOTTOM。侧栏折叠（offsetWidth 归零）时退到窗口左缘，
   绝不把 left/top 算成 0,0 顶到角落压住顶栏。 */
function dest() {
  const app = document.querySelector('.app');
  const side = document.getElementById('sidebar');
  const ar = app ? app.getBoundingClientRect() : { left: 0, top: 0 };
  const scale = G.pet.scaleOf ? G.pet.scaleOf() : 1;
  const w = G.pet.PET_W * scale, h = G.pet.PET_H * scale;
  const sz = G.pet.appSize();
  const top = G.pet.topbarH() + 6;
  let left = EDGE_X;
  let yMax = sz.h - h - SAFE_BOTTOM;
  if (side && side.offsetWidth > 120) {
    const r = side.getBoundingClientRect();
    left = r.right - ar.left - w - 12;
    yMax = Math.min(yMax, r.bottom - ar.top - h - SAFE_BOTTOM);
  }
  return { left: G.pet.clampX(left), top: G.pet.clampY(Math.max(top, yMax)) };
}

/* 每次工作信号都试一次，但四道闸门保证只跑一次：工作期、开关、她正闲着、
   离左栏够远。她正被别人接管（互动 / 停靠 / 追鼠标 / 工作态 / 拖拽）时不抢
   画面；等那条链自然收尾、下一个工作信号到来时再补让位，不硬掐别人的链。 */
function tryYield() {
  if (!active()) return;
  const P = G.pet.prefs;
  if (P && P.get && P.get().perch === false) return;
  const s = S();
  if (!s || s.curState !== 'idle' || s.phase !== 'none' || s.eventLock) return;
  if (!G.pet.summon || !G.pet.summon.toWander) return;
  const here = G.pet.pos(), d = dest();
  if (Math.hypot(d.left - here.left, d.top - here.top) < MIN_MOVE) return;
  if (G.pet.summon.toWander(d, PACE)) {
    yields++;
    G.pet.say(pickLine(), SAY_MS);   // 气泡挂在 .pet 上，跟着她一路跑到旁边
    G.pet.log('工作让位 → 左栏 (' + Math.round(d.left) + ',' + Math.round(d.top) + ')');
  }
}

function pickLine() {
  const rest = YIELD_LINES.filter((s) => s !== lastLine);
  const line = rest[Math.floor(Math.random() * rest.length)];
  lastLine = line;
  return line;
}

function note() {
  until = Date.now() + WORK_MS;
  tryYield();
}

function onKey(e) { if (isWorkTarget(e.target)) note(); }
function onDown(e) {
  boardDown = isWorkTarget(e.target);
  if (boardDown) note();
}
function onMove(e) { if (boardDown && e.buttons > 0) note(); }
function onUp() { boardDown = false; }

/* 捕获阶段旁听：业务侧 stopPropagation 也挡不到；这里不 preventDefault，
   不改写任何事件语义，纯粹记账。 */
function bind() {
  document.addEventListener('keydown', onKey, true);
  document.addEventListener('input', onKey, true);
  document.addEventListener('pointerdown', onDown, true);
  document.addEventListener('pointermove', onMove, true);
  window.addEventListener('pointerup', onUp, true);
  window.addEventListener('pointercancel', onUp, true);
}

G.pet.perch = {
  bind, active, dest, note, WORK_MS, PACE,
  state: () => ({ active: active(), until, yields }),
};

})(window.Garden);
