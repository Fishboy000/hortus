/* 白板缩放吸附（纯几何，无 DOM）：`geo.resizeBox` 的口径。
 *
 * 目标：拖边框缩放时，正在拖的那条边也要像移动一样吸附到别的卡片边线，
 * 对边必须钉住不动（否则「缩放」就变成「整体位移」了）。
 */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failed = 0;
function ok(name, cond, extra) {
  if (cond) console.log('ok   ' + name);
  else { failed += 1; console.log('FAIL ' + name + (extra ? '  → ' + extra : '')); }
}

const root = path.join(__dirname, '..');
const ctx = { window: { Garden: {} } };
vm.runInNewContext(fs.readFileSync(path.join(root, 'web/js/views/wb-model.js'), 'utf8'),
  ctx, { filename: 'wb-model.js' });
const geo = ctx.window.Garden.whiteboard.geo;
const box = () => ({ x: 100, y: 100, w: 200, h: 100 });   // right 300 / bottom 200

// 1. 拖右边：靠近但没到 LOCK（d=5）→ 有牵引（渐变）但按既有口径不画线
{
  const r = geo.resizeBox(box(), ['e'], { dx: 95 }, { x: [{ v: 400, ref: {} }], y: [] });
  ok('牵引阶段比指针目标更靠线', r.x + r.w > 395 && r.x + r.w < 400, r.x + r.w);
  ok('牵引阶段不画线（与移动同口径）', r.guides.length === 0);
  ok('拖右边时左边不动', r.x === 100, r.x);
}

// 2. 落进 LOCK（d<=3）→ 硬吸附到线上并画线
{
  const r = geo.resizeBox(box(), ['e'], { dx: 97 }, { x: [{ v: 400, ref: {} }], y: [] });
  ok('LOCK 内硬吸到线', r.x + r.w === 400, r.x + r.w);
  ok('硬吸时画参考线', r.guides.length === 1 && r.guides[0].axis === 'x'
    && r.guides[0].v === 400, JSON.stringify(r.guides));
  ok('硬吸时宽度随之定死', r.w === 300, r.w);
}

// 3. 离得远（> SNAP）→ 不吸、不画线
{
  const r = geo.resizeBox(box(), ['e'], { dx: 200 }, { x: [{ v: 560, ref: {} }], y: [] });
  ok('远处不吸附', r.x + r.w === 500, r.x + r.w);
  ok('远处没有参考线', r.guides.length === 0);
}

// 4. 拖左边（向左拖）：右边界必须钉住，左边硬吸到线
{
  const r = geo.resizeBox(box(), ['w'], { dx: -82 }, { x: [{ v: 15, ref: {} }], y: [] });
  ok('拖左边时右边钉住', r.x + r.w === 300, r.x + r.w);
  ok('左边吸到线', r.x === 15, r.x);
  ok('左边参考线', r.guides.length === 1 && r.guides[0].v === 15);
}

// 5. 拖下边靠近（渐变）/ 上边硬吸
{
  const s = geo.resizeBox(box(), ['s'], { dx: 0, dy: 123 }, { x: [], y: [{ v: 336, ref: {} }] });
  ok('下边牵引更靠线', s.y + s.h > 323 && s.y + s.h < 336, s.y + s.h);
  ok('下边不动上边', s.y === 100);
  const n = geo.resizeBox(box(), ['n'], { dx: 0, dy: 30 }, { x: [], y: [{ v: 130, ref: {} }] });
  ok('上边吸到线且下边钉住', n.y === 130 && n.y + n.h === 200, [n.y, n.y + n.h]);
  ok('上边参考线', n.guides.length === 1 && n.guides[0].axis === 'y');
}

// 6. 四角：两轴各一条线
{
  const r = geo.resizeBox(box(), ['s', 'e'], { dx: 97, dy: 133 },
    { x: [{ v: 400, ref: {} }], y: [{ v: 336, ref: {} }] });
  ok('四角两轴都吸', r.x + r.w === 400 && r.y + r.h === 336, [r.x + r.w, r.y + r.h]);
  ok('四角两条参考线', r.guides.length === 2, JSON.stringify(r.guides));
}

// 7. 最小尺寸兜底：吸到的位置比最小还小 → 停在最小，且不该画那条线
{
  const r = geo.resizeBox(box(), ['e'], { dx: -150 }, { x: [{ v: 60, ref: {} }], y: [] });
  ok('压到最小宽度', r.w === geo.MIN_W, r.w);
  ok('被夹住时不画误导性参考线', r.guides.length === 0);
}

// 8. 没有候选线：纯几何、不炸
{
  const r = geo.resizeBox(box(), ['e'], { dx: 50 }, { x: [], y: [] });
  ok('无候选线时按指针走', r.w === 250 && r.guides.length === 0, r.w);
  const e = geo.resizeBox(box(), ['se'], { dx: 0, dy: 0 }, {});
  ok('缺 lines 不炸', e.w === 200 && e.h === 100 && e.guides.length === 0);
}

// 9. 对边钉住的边界：拖左超过最小宽度
{
  const r = geo.resizeBox(box(), ['w'], { dx: 500 }, { x: [], y: [] });
  ok('拖左过头停在最小宽度', r.w === geo.MIN_W && r.x + r.w === 300, r.w);
}

console.log(failed ? ('\n结果：FAIL —— ' + failed + ' 项') : '\n结果：PASS');
process.exit(failed ? 1 : 0);
