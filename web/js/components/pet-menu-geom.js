/* 桌宠花朵菜单 · 几何层 —— 花盘该挂在哪、朝哪弹、要不要夹进窗口
   从 pet-menu.js 抽出来单独一文件：那边已贴 400 行红线，而几何与「菜单怎么弹、怎么收、
   点花瓣交给谁」是两件事，各自独立更好改。

   坐标口径（推导见 css/pet-menu.css 开头）：全部相对 `.pet` 盒子，且**屏幕 px**——
   花盘尺寸恒定 178，不随「桌宠尺寸」缩放（.pet 的 scale(s) 由 .pf 的 scale(1/s) 抵消）。
   所以这里的夹取/需求全部按屏幕 px 算，只有脚底（PET_H*s）要乘缩放。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const PF_SIZE = 178;            // 花盘全展开直径（花瓣 66 + 半径 56）
const PF_UP = -9;               // 朝上：花盘底沿相对盒顶（负 = 在盒顶上方，固定视觉间隙）
const PET_H = 66;               // .pet 盒子高（未缩放，与 css/pet.css 同步）
const UP_NEED = PF_SIZE - PF_UP;   // 朝上要多少上方空间 = 187
const DOWN_NEED = PF_SIZE + 4;     // 朝下要多少下方空间

/* 花瓣是 66×66 方块旋转 45°，外接半径不是 PF_SIZE/2=89，而是 56+66/√2≈102.7。
   用 bloom 盒子的 89 做夹取会漏掉花瓣尖角 —— 边缘位置切掉的那 2.6px 就是它。 */
const PF_EXT = 56 + 66 / Math.SQRT2;
const PF_MARGIN = 6;            // 花盘离窗口边至少留这么多

function petScale() { return typeof G.pet.scaleOf === 'function' ? G.pet.scaleOf() : 1; }

/* 弹射方向：朝下时整条位移取反（她 → 脚下 = 往下），缩放原点也换到顶边中点 */
function dir(down) { return down ? -1 : 1; }

/* 弹射/收起的 transform 字符串。base 是花盘底沿（朝上）或顶沿（朝下）相对盒顶的偏移。 */
function at(down, shift, dy, sc) {
  const base = (down ? PET_H * petScale() + 4 : PF_UP) + shift;
  return 'translate(-50%, ' + (base + dy) + 'px) scale(' + sc + ')';
}

/* 朝哪边弹。用户要的是「头顶」，所以朝上优先；但她的待机位贴着窗口右上方
   （dockDest 的 top = 58，顶栏底 48），上方只剩 10px —— 178px 的花盘放不下，
   .app 是 overflow:hidden 会被裁成一条。退而求其次挂到脚下，两边都算清楚再决定。 */
function needDown() {
  const s = petScale();
  const p = G.pet.pos();
  const up = p.top - (G.pet.topbarH() + 4);              // 上方可用（屏幕 px）
  const down = G.pet.appSize().h - (p.top + PET_H * s);  // 下方可用（脚底随桌宠缩放）
  if (up >= UP_NEED) return false;                       // 花盘尺寸固定，需求不再乘 s
  if (down >= DOWN_NEED) return true;
  return up < down;                                      // 都放不下就选空间大的那边
}

/* 花盘水平锚点（相对 .pet 盒子左边，未缩放 px）。
   她贴着右边缘时中心离右边只有 ~26px，一多半花盘会跑到窗口外 → 要把锚点夹进来。
   关键：花瓣外接半径是 PF_EXT（≈103）而不是 bloom 盒子半宽 89，且整个 .pet 会被
   「桌宠尺寸」缩放 sc —— 两者都算进去才不会在边缘 / 150% 时切掉花瓣。 */
function anchorX() {
  const s = petScale();
  const p = G.pet.pos();
  /* 花盘不随桌宠缩放：外接半径固定 PF_EXT。锚点仍在角色水平中心 = 盒内 25.3px，
     经 pet 的 scale(s) 后屏幕 x = p.left + 25.3*s。夹取边界换算回盒内局部坐标要 /s。 */
  const guard = PF_EXT + PF_MARGIN;
  const lo = (guard - p.left) / s;
  const hi = (G.pet.appSize().w - guard - p.left) / s;
  return Math.round(Math.max(lo, Math.min(25.3, hi)));
}

/* 垂直夹取：窗口太矮 / 她贴底时，朝下弹出的花盘底边会超出 .app（overflow:hidden 裁掉）。
   算出需要把花盘整体上移/下移多少（px，已含缩放），由调用方叠加进 at()。
   顶边不进顶栏、底边不出窗口；空间够时返回 0（不改变现有弹出观感）。 */
function fitShift(down) {
  const s = petScale();
  const p = G.pet.pos();
  /* 花盘中心相对盒顶的屏幕偏移（朝下基准 = 缩放后脚底）。r/shift 都是屏幕 px，不再乘/除 s */
  const centerLocal = down ? PET_H * s + 4 + PF_SIZE / 2 : PF_UP - PF_SIZE / 2;
  const r = PF_EXT;
  const topLimit = G.pet.topbarH() + PF_MARGIN;
  const botLimit = G.pet.appSize().h - PF_MARGIN;
  let cy = p.top + centerLocal, sh = 0;
  if (cy + r > botLimit) { const d = cy + r - botLimit; sh -= d; cy -= d; }
  if (cy - r < topLimit) { sh += topLimit - (cy - r); }
  return sh;
}

G.pet = G.pet || {};
G.pet.menuGeom = {
  PF_SIZE: PF_SIZE, PF_UP: PF_UP, PET_H: PET_H,
  UP_NEED: UP_NEED, DOWN_NEED: DOWN_NEED,
  PF_EXT: PF_EXT, PF_MARGIN: PF_MARGIN,
  petScale: petScale, dir: dir, at: at,
  needDown: needDown, anchorX: anchorX, fitShift: fitShift,
};
})(window.Garden);
