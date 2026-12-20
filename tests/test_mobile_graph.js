/* 手机端图谱降载（M15）：窄屏/触摸设备不按桌面那套重绘。
   静态守卫 graphrender.js 的三个降载口 + mobile-panels.css 的样式覆盖；
   真机/模拟器实测另走 CDP 检查 dense 与 panning 行为。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const RENDER = fs.readFileSync(path.join(ROOT, 'web/js/components/graphrender.js'), 'utf8');
const DRAG = fs.readFileSync(path.join(ROOT, 'web/js/components/graphdrag.js'), 'utf8');
const CSS = fs.readFileSync(path.join(ROOT, 'web/css/mobile-panels.css'), 'utf8');

test('手机端图谱：密集模式阈值降到 200，桌面仍为 420', () => {
  assert.ok(RENDER.includes('const DENSE = 420;'));
  assert.ok(RENDER.includes('const DENSE_MOBILE = 200;'));
  assert.ok(RENDER.includes("classed('dense', denseAt(opts.visible.length))"));
  assert.ok(RENDER.includes('return denseAt(count);'));
});

test('手机端图谱：手势中不跑标签避让 cull，停手后由 markPan 补跑', () => {
  assert.ok(RENDER.includes("mobileHost() ? DENSE_MOBILE : DENSE"));
  assert.ok(RENDER.includes('!(panTimer && mobileHost())'));
  assert.ok(RENDER.includes('G.graphdraw.cull(svg.node(), svg.node().__gvTier'));
});

test('手机端图谱：不挂鼠标悬停监听，CSS 关掉描边/滤镜并禁止触摸滚动干扰', () => {
  assert.ok(RENDER.includes('function bindHover(scene) {'));
  assert.ok(RENDER.includes('if (mobileHost()) return;'));
  assert.ok(CSS.includes('html[data-host="mobile"] #graphCanvas svg { touch-action: none;'));
  assert.ok(CSS.includes('html[data-host="mobile"] #graphCanvas .gv-label { paint-order: normal; stroke: none; }'));
  assert.ok(CSS.includes('html[data-host="mobile"] #graphCanvas .gv-node { filter: none !important; }'));
});

test('手机端图谱：节点拖拽必须长按（480ms/10px）才触发，普通滑动让给视图平移缩放', () => {
  assert.ok(DRAG.includes('const LONG_MS = 480;'));
  assert.ok(DRAG.includes('const LONG_SLOP = 10;'));
  assert.ok(DRAG.includes("event.type === 'touchstart'"));
  assert.ok(DRAG.includes('if (mobileHost()) bindLongPress(scene, onStart);'));
  assert.ok(DRAG.includes("'touchstart.mobilelong'"));
  assert.ok(DRAG.includes("'touchmove.mobilelong'"));
  assert.ok(DRAG.includes("'touchend.mobilelong touchcancel.mobilelong'"));
  assert.ok(DRAG.includes('event.stopPropagation();'), '长按拖拽时拦住 touchmove，避免视图同时平移');
  assert.ok(DRAG.includes("classList.toggle('gv-dragging'"), '长按进入拖拽有视觉反馈类');
  assert.ok(DRAG.includes('event.touches.length > 1'), '多指捏合要撤销长按等待/拖拽');
  assert.ok(DRAG.includes('suppressClickUntil'), '长按拖动松手后要抑制误触单击');
  assert.ok(CSS.includes('html[data-host="mobile"] #graphCanvas .gv-node.gv-dragging { stroke: var(--accent); stroke-width: 3; }'));
});

test('手机端图谱：拖动画布超过 10px 才收起右键菜单（轻触抖动不误关）', () => {
  assert.ok(DRAG.includes('const MENU_DRAG_PX = 10;'));
  assert.ok(DRAG.includes('function bindMenuDismiss(svgEl)'));
  assert.ok(DRAG.includes('bindMenuDismiss(svgEl);'));
  assert.ok(DRAG.includes('list.length !== 1'), '只跟踪单指拖动，多指捏合不误判');
  assert.ok(DRAG.includes('Math.hypot(t.clientX - track.x, t.clientY - track.y) < MENU_DRAG_PX'));
  assert.ok(DRAG.includes('G.ctxmenu.isOpen() && G.ctxmenu.close'));
  assert.ok(DRAG.includes("{ capture: true, passive: true }"), '捕获阶段只观察，不拦 d3.zoom 事件');
});
