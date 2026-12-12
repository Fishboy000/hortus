/* 快速跳转列表 · 拖拽调序 —— 照 settings-features.js 的「抽出幽灵 + 其余行让位」
   同一套交互口径搬过来（那一套有截图取证与使用习惯，不另发明手感）。
   为什么不直接调设置页那份：它把 DOM/状态写死在 settings-features.js 的闭包里
   （.ft-row / G.features.reorder），抽公共层要动已上线的设置页，风险不值当。
   本文件只依赖传入的容器、行选择器与 onReorder 回调，可独立测试。

   交互三件套（与设置页一致）：
     · 按下 4px 内仍算点击（双击跳转不被拖拽吃掉）
     · 起拖：源行原位隐身占坑，克隆幽灵 fixed 跟随指针
     · 落位：幽灵滑到目标格，回调 onReorder(id, finalIndex)，重画列表
   取消：Esc / pointercancel / blur 都把幽灵弹回原位，不写数据。

   axis:'x' 走横向（内置浏览器标签条）：阈值、让位、落位计算全部照旧，
   只把「纵坐标 / translateY / 行高」换成「横坐标 / translateX / 行宽」。
   不另写一份手势——两套代码迟早在吞 click、取消回弹上漂开。
   onShift(info) 每次让位后回报 {from,to,step,count,axis}，宿主可让尾随按钮
   （标签条的 ＋）跟着末尾空槽移动；竖列表不接这个回调，行为不变。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

let drag = null;

/* opts: { list, rowSel, onReorder(id, toIndex), onDragged(active), onShift(info), axis }
   rowSel 下每行要有 dataset.id；只拖真正的行，不拖按钮（按钮在 onDown 里排除）。
   axis 省略 / 'y' 是竖列表，'x' 是横条（标签页）。 */
function attach(opts) {
  if (!opts || !opts.list) return;
  opts.list.addEventListener('pointerdown', (e) => onDown(e, opts));
}

/* 一套坐标函数吃掉横竖差异，下面只认 axis，不再散落 ? : 判断。 */
function at(e, axis) { return axis === 'x' ? e.clientX : e.clientY; }
function origin(box, axis) { return axis === 'x' ? box.left : box.top; }
function extent(box, axis) { return axis === 'x' ? box.w : box.h; }
function shiftCss(delta, axis) {
  return `translate${axis === 'x' ? 'X' : 'Y'}(${delta}px)`;
}

function onDown(e, opts) {
  if (e.button !== 0 || drag) return;
  const row = e.target.closest && e.target.closest(opts.rowSel);
  if (!row || e.target.closest('button')) return;
  drag = { opts, row, id: row.dataset.id, axis: opts.axis === 'x' ? 'x' : 'y',
    sx: e.clientX, sy: e.clientY,
    active: false, from: -1, to: -1, ghost: null, base: [], step: 0, gx: 0, gy: 0 };
  window.addEventListener('pointermove', onMove, true);
  window.addEventListener('pointerup', onUp, true);
  window.addEventListener('pointercancel', onCancel, true);
  window.addEventListener('keydown', onKey, true);
  window.addEventListener('blur', onCancel);
}

/* 拖拽结束后 drag 会被清空，settle 回调里不能再读全局 drag。
   传 list/sel 进来，回调阶段只认自己那一份上下文。 */
function rows(list, sel) {
  const l = list || (drag && drag.opts.list);
  const s = sel || (drag && drag.opts.rowSel);
  if (!l || !s) return [];
  return Array.prototype.slice.call(l.querySelectorAll(s));
}

function onMove(e) {
  if (!drag) return;
  if (!drag.active) {
    const ax = drag.axis;
    const dx = Math.abs((ax === 'x' ? e.clientX : e.clientY) - (ax === 'x' ? drag.sx : drag.sy));
    const dy = Math.abs((ax === 'x' ? e.clientY : e.clientX) - (ax === 'x' ? drag.sy : drag.sx));
    if (dx < 4 && dy < 4) return;
    start();
    if (!drag || !drag.active) return;   // 不足两行，start() 已收摊
  }
  e.preventDefault();
  drag.ghost.style.left = (e.clientX - drag.gx) + 'px';
  drag.ghost.style.top = (e.clientY - drag.gy) + 'px';
  const to = dropIndexAt(at(e, drag.axis));
  if (to !== drag.to) { drag.to = to; shift(); }
}

/* 起拖：量所有行基准位置（行已平移时不能再用实时 rect） */
function start() {
  const list = rows();
  if (list.length < 2) { abandon(); return; }
  drag.base = list.map((r) => {
    const b = r.getBoundingClientRect();
    return { top: b.top, left: b.left, w: b.width, h: b.height };
  });
  /* 步长取相邻两项的原点间距（含 gap），只量一项高度会在多行/多列拖动时越让越歪。 */
  drag.step = list.length > 1
    ? Math.abs(origin(drag.base[1], drag.axis) - origin(drag.base[0], drag.axis))
    : extent(drag.base[0], drag.axis);
  drag.from = list.indexOf(drag.row);
  drag.to = drag.from;
  drag.gx = drag.sx - drag.base[drag.from].left;
  drag.gy = drag.sy - drag.base[drag.from].top;
  drag.active = true;

  const g = drag.row.cloneNode(true);
  g.className = drag.opts.rowSel.replace('.', '') + ' qn-ghost';
  g.style.left = drag.base[drag.from].left + 'px';
  g.style.top = drag.base[drag.from].top + 'px';
  g.style.width = drag.base[drag.from].w + 'px';
  document.body.appendChild(g);
  drag.ghost = g;

  drag.row.classList.add('qn-lift');
  document.body.classList.add('qn-dragging');
  drag.opts.list.classList.add('qn-sorting');
  if (drag.opts.onDragged) drag.opts.onDragged(true);
  shift();
}

/* 插入位：指针落在哪行的前半区就插到它前面 */
function dropIndexAt(p) {
  const b = drag.base;
  for (let i = 0; i < b.length; i++) {
    if (p < origin(b[i], drag.axis) + extent(b[i], drag.axis) / 2) return i;
  }
  return b.length;
}

/* 源行原位隐身占坑，其余行平移把「洞」挪到插入位 */
function shift() {
  const list = rows();
  const from = drag.from, to = drag.to;
  list.forEach((r, i) => {
    if (r === drag.row) return;
    let delta = 0;
    if (to > from && i > from && i < to) delta = -drag.step;
    else if (to < from && i >= to && i < from) delta = drag.step;
    r.style.transform = delta ? shiftCss(delta, drag.axis) : '';
  });
  if (drag.opts.onShift) {
    drag.opts.onShift({ from, to, step: drag.step, count: list.length, axis: drag.axis });
  }
}

/* 不足两行：没起拖、没挂 DOM 标记，只把监听和 onDragged 收干净 */
function abandon() {
  const d = drag;
  unbind();
  drag = null;
  if (d && d.opts.onDragged) d.opts.onDragged(false);
}

function unbind() {
  window.removeEventListener('pointermove', onMove, true);
  window.removeEventListener('pointerup', onUp, true);
  window.removeEventListener('pointercancel', onCancel, true);
  window.removeEventListener('keydown', onKey, true);
  window.removeEventListener('blur', onCancel);
}

/* 幽灵落点：竖列表按顶边逐行下移，横条按左边逐列右移 */
function rest(d, index) {
  return d.axis === 'x'
    ? { left: d.base[0].left + index * d.step, top: d.base[0].top }
    : { left: d.base[0].left, top: d.base[0].top + index * d.step };
}

function settle(g, left, top, done) {
  g.classList.add('qn-settle');
  g.style.left = left + 'px';
  g.style.top = top + 'px';
  setTimeout(() => { if (g.parentNode) g.parentNode.removeChild(g); done(); }, 190);
}

/* settle / 取消回调执行时全局 drag 已清空，清理必须读传进来的 d，不能读全局。 */
function finish(d) {
  document.body.classList.remove('qn-dragging');
  if (d && d.opts.list) d.opts.list.classList.remove('qn-sorting');
  if (d && d.opts.onDragged) d.opts.onDragged(false);
}

function onUp() {
  if (!drag) return;
  const d = drag;
  unbind();
  drag = null;
  if (!d.active) return;
  const final = d.to > d.from ? d.to - 1 : d.to;
  const moved = final !== d.from;
  const place = rest(d, final);
  settle(d.ghost, place.left, place.top, () => {
    if (!moved) {
      d.row.classList.remove('qn-lift');
      rows(d.opts.list, d.opts.rowSel).forEach((r) => { r.style.transform = ''; });
    } else if (d.opts.onReorder) {
      d.opts.onReorder(d.id, final);   // 回调里重画列表，源行随 DOM 一起重建
    }
    finish(d);
  });
}

/* 取消：幽灵回源位，数据不动 */
function onCancel() {
  if (!drag) return;
  const d = drag;
  unbind();
  drag = null;
  if (!d.active) return;
  settle(d.ghost, d.base[d.from].left, d.base[d.from].top, () => {
    d.row.classList.remove('qn-lift');
    rows(d.opts.list, d.opts.rowSel).forEach((r) => { r.style.transform = ''; });
    finish(d);
  });
}

/* Esc 在拖拽中只归拖拽：window capture 比弹层的 document 监听先跑，
   这里吃掉事件，免得「取消一次拖拽」顺手把整个弹层也关了。 */
function onKey(e) {
  if (e.key !== 'Escape' || !drag || !drag.active) return;
  e.preventDefault();
  e.stopPropagation();
  onCancel();
}

G.petQuickSort = { attach, state: () => (drag ? { active: drag.active, from: drag.from, to: drag.to } : null) };
})(window.Garden);
