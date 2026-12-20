window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 图谱拖拽：按下钉住、移动只写被拖的那个节点和它两端的线、松手把回弹交给 graphreheat。
   从 components/graphrender.js 拆出来（那文件顶着 400 行 FAIL 线，再加手势就得破线），
   拆的边界是指针手势本身：这里不碰布局、不碰高亮、不碰 DOM 结构。

   手机端（M24）：手指滑过节点默认是拖动画布（由 d3.zoom 接管，不误拖节点）；
   节点必须长按约 480ms 且位移不超过 10px 才进入拖拽，拖动时拦住事件不让视图跟着平移。
   onStart 由调用方给：那边要去置「用户动过视图」的标记，并在布局还没收敛时先钉死，
   免得整图跟着重排。 */

const LONG_MS = 480;
const LONG_SLOP = 10;
const MENU_DRAG_PX = 10;   // 手机端拖动画布至少 10px 才收右键菜单，避免轻触抖动误关

let pending = null;        // 手机端长按等待中：{ timer, d, node, touchId, startX, startY, lastTouch }
let active = null;         // 手机端已进入节点拖拽：{ scene, d, node, svg, touchId, offX, offY }
let ctx = null;            // 本次 wire 的 { scene, onStart, rootG, svgEl }（只手机端有）
let suppressClickUntil = 0;

function mobileHost() {
  const root = document.documentElement;
  return !!(root && root.getAttribute && root.getAttribute('data-host') === 'mobile');
}

function touchOf(list, id) {
  if (!list) return null;
  for (let i = 0; i < list.length; i++) if (list[i].identifier === id) return list[i];
  return null;
}

function cancelPending() {
  if (!pending) return;
  clearTimeout(pending.timer);
  pending = null;
}

function setDragging(node, on) {
  if (node && node.classList) node.classList.toggle('gv-dragging', !!on);
}

function finishActive(reheat) {
  if (!active) return;
  const a = active;
  active = null;
  setDragging(a.node, false);
  if (a.svg && a.svg.classList) a.svg.classList.remove('gv-long-drag');
  a.d.fx = a.d.x;
  a.d.fy = a.d.y;
  if (reheat && G.graphreheat) G.graphreheat.run(a.scene, a.d);
}

function resetMobile() {
  cancelPending();
  if (active) {
    setDragging(active.node, false);
    if (active.svg && active.svg.classList) active.svg.classList.remove('gv-long-drag');
    active = null;
  }
  ctx = null;
}

function moveTo(scene, d, x, y) {
  d.x = d.fx = x;
  d.y = d.fy = y;
  G.graphdraw.moveOne(scene, d);
}

/* 长按拖动松手后 500ms 内浏览器可能合成一次节点 click：在 svg 捕获阶段拦掉，避免误触高亮。 */
function blockLongClick(svgEl) {
  if (!svgEl || svgEl.__gvLongClick) return;
  svgEl.__gvLongClick = true;
  svgEl.addEventListener('click', (event) => {
    if (Date.now() >= suppressClickUntil) return;
    const t = event.target;
    if (t && t.closest && t.closest('[data-node-id]')) {
      event.stopPropagation();
      event.preventDefault();
      suppressClickUntil = 0;
    }
  }, true);
}

/* 多指（捏合）：第二根手指不管落在哪都先撤掉长按等待 / 节点拖拽，避免长按计时误触发。 */
function cancelLongOnMulti(svgEl) {
  if (!svgEl || svgEl.__gvLongTouch) return;
  svgEl.__gvLongTouch = true;
  svgEl.addEventListener('touchstart', (event) => {
    if (event.touches && event.touches.length > 1) {
      cancelPending();
      finishActive(true);
    }
  }, true);
}

/* 手机端拖动画布时收起图谱右键菜单：只在单指位移超过 MENU_DRAG_PX 后才关，
   轻触/手指抖动不关；捕获阶段只观察不拦事件，d3.zoom 平移缩放照常。 */
function bindMenuDismiss(svgEl) {
  if (!svgEl || svgEl.__gvMenuDismiss) return;
  svgEl.__gvMenuDismiss = true;
  let track = null;
  const clear = () => { track = null; };
  svgEl.addEventListener('touchstart', (event) => {
    const list = event.touches;
    if (!list || list.length !== 1) { clear(); return; }
    track = { id: list[0].identifier, x: list[0].clientX, y: list[0].clientY };
  }, true);
  svgEl.addEventListener('touchmove', (event) => {
    if (!track) return;
    const t = touchOf(event.touches, track.id);
    if (!t) return;
    if (Math.hypot(t.clientX - track.x, t.clientY - track.y) < MENU_DRAG_PX) return;
    clear();
    if (G.ctxmenu && G.ctxmenu.isOpen && G.ctxmenu.isOpen() && G.ctxmenu.close) G.ctxmenu.close();
  }, { capture: true, passive: true });
  svgEl.addEventListener('touchend', (event) => {
    if (track && touchOf(event.changedTouches, track.id)) clear();
  }, true);
  svgEl.addEventListener('touchcancel', clear, true);
}

function activatePending(st) {
  if (pending !== st || !ctx) return;
  pending = null;
  const p = d3.pointer(st.lastTouch, ctx.rootG);
  G.graphreheat.stop();
  ctx.onStart();
  st.d.fx = st.d.x;
  st.d.fy = st.d.y;
  active = {
    scene: ctx.scene, d: st.d, node: st.node, svg: ctx.svgEl,
    touchId: st.touchId,
    offX: st.d.x - p[0], offY: st.d.y - p[1],
  };
  suppressClickUntil = Date.now() + 600;
  setDragging(st.node, true);
  if (ctx.svgEl && ctx.svgEl.classList) ctx.svgEl.classList.add('gv-long-drag');
}

function longStart(event, d) {
  if (event.touches && event.touches.length > 1) {
    cancelPending();
    finishActive(true);
    return;
  }
  const touch = event.changedTouches && event.changedTouches[0];
  if (!touch || !ctx) return;
  cancelPending();
  const st = {
    d, node: this, touchId: touch.identifier,
    startX: touch.clientX, startY: touch.clientY,
    lastTouch: touch, timer: 0,
  };
  st.timer = setTimeout(() => activatePending(st), LONG_MS);
  pending = st;
}

function longMove(event) {
  if (pending) {
    const t = touchOf(event.touches, pending.touchId) || touchOf(event.changedTouches, pending.touchId);
    if (t) {
      pending.lastTouch = t;
      const dx = t.clientX - pending.startX;
      const dy = t.clientY - pending.startY;
      if (Math.hypot(dx, dy) > LONG_SLOP) cancelPending();
    }
  }
  if (!active || !ctx) return;
  const t = touchOf(event.touches, active.touchId);
  if (!t) return;
  const p = d3.pointer(t, ctx.rootG);
  moveTo(ctx.scene, active.d, p[0] + active.offX, p[1] + active.offY);
  event.stopPropagation();
  if (event.cancelable) event.preventDefault();
}

function longEnd(event) {
  if (pending && touchOf(event.changedTouches, pending.touchId)) cancelPending();
  if (active && touchOf(event.changedTouches, active.touchId)) {
    finishActive(true);
    suppressClickUntil = Date.now() + 600;
  }
}

/* 手机端：长按节点才拖；普通滑动让 d3.zoom 正常平移/缩放。
   touchstart 不拦截（让 zoom 也能看到），长按触发后 touchmove 才 stopPropagation 拦住平移；
   touchend 放行，让 zoom 自己清掉这次手势记录，下一次平移/捏合不受影响。 */
function bindLongPress(scene, onStart) {
  const first = scene.node.node();
  const rootG = first && first.parentNode;
  const svgEl = rootG && (rootG.ownerSVGElement || rootG.parentNode);
  if (!rootG) return;
  ctx = { scene, onStart, rootG, svgEl };
  blockLongClick(svgEl);
  cancelLongOnMulti(svgEl);
  bindMenuDismiss(svgEl);
  scene.node
    .on('touchstart.mobilelong', longStart)
    .on('touchmove.mobilelong', longMove, { passive: false })
    .on('touchend.mobilelong touchcancel.mobilelong', longEnd);
}

function wire(scene, onStart) {
  resetMobile();
  const drag = d3.drag()
    .filter((event) => !(mobileHost() && event && event.type === 'touchstart'))
    .on('start', (event, d) => {
      G.graphreheat.stop();            // 上一段回弹没跑完就被抓住：先撤，别抢坐标
      onStart();
      d.fx = d.x;
      d.fy = d.y;
    })
    .on('drag', (event, d) => {
      moveTo(scene, d, event.x, event.y);
    })
    .on('end', (event, d) => {
      // 松手就钉在原地（不 null 掉 fx/fy）：布局是死的，用户摆哪儿就是哪儿
      moveTo(scene, d, event.x, event.y);
      G.graphreheat.run(scene, d);
    });
  scene.node.call(drag);
  if (mobileHost()) bindLongPress(scene, onStart);
}

G.graphdrag = { wire };
})(window.Garden);
