/* 桌宠 · 凑过来看看你 —— 待机掷骰 move 桶里追鼠标之外的第二条互动（12-21）
   用户反馈：互动有点单调，好像只剩追鼠标。追鼠标要「活的」移动中的鼠标并扑上去求摸；
   这里接的是「静的」鼠标：她走过来、在光标旁边错开站定，东张西望 / 悠闲哼歌 + 说一句。

   与其它链路的关系：
     · 跑位复用 pet-summon.toWander(dest, null, after) 的走位 + 收脚，不复制位移逻辑；
     · 状态用 curState='visit'：掷骰链三处自带 curState!=='idle' 会自动停手，不用另加锁；
     · 不占 eventLock：单击 / 拖拽 / 右键菜单 / 工作态随时接管；
     · 只由掷骰链 move 桶调用（pet-react::rollNext），鼠标还在动时让给追鼠标。
   常量在 pet-timing::VISIT（间距 / 台词池 / 收尾兜底）。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function V() { return G.pet.timing.VISIT; }
function rnd(a) { return a[Math.floor(Math.random() * a.length)]; }

let lastKey = '';
let lastLine = '';

function size() {
  const s = G.pet.scaleOf ? G.pet.scaleOf() : 1;
  return { w: G.pet.PET_W * s, h: G.pet.PET_H * s, s: s };
}

/* 落点：站到光标旁边、横向留 sideGap，不压住光标本身；朝窗口中间那一侧站，
   贴边时交给 clampX / clampY 收进可站区域（与追鼠标 target 同口径）。 */
function destFor(m) {
  const sz = size();
  const app = G.pet.appSize();
  const gap = V().sideGap * sz.s;
  const left = m.left <= app.w / 2 ? m.left + gap : m.left - gap - sz.w;
  return { left: G.pet.clampX(left), top: G.pet.clampY(m.top - sz.h / 2) };
}

/* 掷骰 move 桶入口：鼠标还在动 → 让给追鼠标；没鼠标 / 太近 → 本轮不跑（调用方落回游荡）。 */
function tryVisit() {
  const ch = G.pet.chase;
  if (!ch || !ch.mouseAt) return false;
  const m = ch.mouseAt();
  if (!m || (ch.fresh && ch.fresh())) return false;
  const dest = destFor(m);
  const p = G.pet.pos();
  const dist = Math.round(Math.hypot(dest.left - p.left, dest.top - p.top));
  if (dist < V().minDist) return false;
  const ok = G.pet.summon.toWander(dest, null, arrive);
  if (ok) G.pet.log('👀 凑过来看看你：' + dist + 'px → 光标旁');
  return ok;
}

function pickLine() {
  const rest = V().lines.filter((s) => s !== lastLine);
  const line = rnd(rest.length ? rest : V().lines);
  lastLine = line;
  return line;
}

/* 走到位、收脚站定之后：转向光标 → 说一句 → 播一段（东张西望 / 悠闲哼歌）→ 回待机。
   收尾兜底走 G.pet.later（进 S.timers），任何接管（点击/拖拽/菜单）都会把它一起清掉。 */
function arrive() {
  if (S().curState !== 'wander') return;
  S().curState = 'visit';
  G.pet.setPhase('none');
  G.pet.clearTimers();
  const m = G.pet.chase && G.pet.chase.mouseAt();
  const sz = size();
  const p = G.pet.pos();
  if (m) M().setFace(M().faceOf(m.left - (p.left + sz.w / 2)));
  const v = V();
  const rest = v.pool.filter((k) => k !== lastKey);
  const key = rnd(rest.length ? rest : v.pool);
  const line = pickLine();
  lastKey = key;
  G.pet.log('👀 站定 → ' + key + '（' + line + '）');
  G.pet.say(line, v.sayMs);
  G.pet.later(function () {
    if (S().curState !== 'visit') return;
    G.pet.log('👀 看看你收尾兜底：回调没来，强制回待机');
    G.pet.react.toIdle(true);
  }, v.watchMs);
  M().playRange(key, 0, Math.round(M().DUR * M().FPS) - 1, 1, function () {
    if (S().curState !== 'visit') return;
    G.pet.react.toIdle(true);
  });
}

G.pet.visit = {
  tryVisit, destFor,
  state: () => ({ lastKey, lastLine }),
};

})(window.Garden);