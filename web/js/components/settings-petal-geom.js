/* 设置 → 桌宠 → 花瓣盘 · 几何层
   只管「第 i 瓣在哪、指针指着第几瓣」，不碰 DOM 节点、不读全局状态：
   所有输入（花心屏幕坐标、当前瓣数）由调用方传入，便于单测与复用。

   角度口径与真实花盘 web/css/pet-menu.css 一致：
   `.pf-slot { rotate: calc((360deg / var(--n)) * var(--i)) }` —— 分母是**当前瓣数**，
   不是写死 6。四瓣 90° 一格、五瓣 72°、六瓣 60°，插一瓣整圈重排。
   花瓣在 slot 内 translate(0, -R)，所以第 i 瓣相对花心的位移是 (R·sinθ, -R·cosθ)，θ=0 在正上方。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const FIXED_N = 3;      // 固定三瓣（吩咐 / 管理 / 设置）
const SLOT_N = 3;       // 自定义瓣最多三个（与 pet-prefs.js 的 SLOT_COUNT 同口径）
const PS = 58;          // 花瓣边长（css 里 --pb-ps）
const R = 48;           // 花瓣中心到花心的距离（css 里 --pb-r）
const HIT_R = R + PS * 0.72;   // 「算落在花盘上」的半径，比轨道略宽，容得下边缘

function deg(i, n) { return 360 / Math.max(1, n) * i; }

/* 最短弧：跨 0° 时别让动画绕整圈 */
function norm(d) { return ((d + 180) % 360 + 360) % 360 - 180; }

/* 第 i 瓣的中心（屏幕坐标）。bud 是花心 {x,y}，n 是当前瓣数。 */
function slotCenter(bud, i, n) {
  const a = deg(i, n) * Math.PI / 180;
  return { x: bud.x + Math.sin(a) * R, y: bud.y - Math.cos(a) * R };
}

/* 指针 → 极角（0° 正上方，顺时针），用来判「离哪一瓣最近」 */
function pointerAngle(bud, x, y) {
  const a = Math.atan2(x - bud.x, -(y - bud.y)) * 180 / Math.PI;
  return (a + 360) % 360;
}

/* 离指针最近的自定义瓣：返回 0..(自定义瓣数-1)，一个自定义瓣都没有时返回 -1。
   固定三瓣不参与 —— 它们不可替换，命中固定瓣时由调用方决定退不退到最近的自定义瓣。 */
function nearestSlot(bud, x, y, n) {
  const a = pointerAngle(bud, x, y);
  let best = -1, bestD = Infinity;
  for (let i = FIXED_N; i < n; i++) {
    const d = Math.abs(norm(deg(i, n) - a));
    if (d < bestD) { bestD = d; best = i - FIXED_N; }
  }
  return best;
}

/* 指针是否落在花盘范围内（花心 + 一圈轨道），比 elementFromPoint 宽松：
   拖到花瓣之间的缝隙里也该算「在花上」，不然手感是「明明对准了却松手没反应」 */
function inFlower(bud, x, y) {
  return Math.hypot(x - bud.x, y - bud.y) <= HIT_R;
}

G.settingsPetalGeom = {
  FIXED_N, SLOT_N, PS, R, HIT_R,
  deg, norm, slotCenter, pointerAngle, nearestSlot, inFlower,
};
})(window.Garden);
