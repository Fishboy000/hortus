/* 背景列表的竖向拖动调序（起始页 wall-pop 里的 #wall-list）。

   手势照「设置 → 功能区」那套（components/settings-features.js）：
   按下先不动，移动超过 4px 才算拖；一拖起来就把这行克隆成 fixed 幽灵跟着指针，
   源行 visibility:hidden 原位占坑，其余行按步长整体让位，松手后幽灵飞回落点再交差。
   和那边一样不引 Sortable：行是单列、顺序就是最终要存的数据，自己算最省事。

   与设置区那版的差别只有两处：
   1. 那边行高固定（drag.h = 首行高），这边按「首行→次行的基准间距」算 step，
      行高不等时也不会越让越歪；
   2. 那边行只有右键、没有单击，这里单击要「选中」，所以拖完必须吞掉浏览器补发的
      那一次 click，否则松手会顺手把落点那行选中。

   只做手势，不碰数据：落点由 onDrop(from, final) 交回调用方（wallpaper.js 的 reorder）。
   行是重新渲染的，所以监听挂在容器上做委托，不要逐行 bind。 */

(function (G) {
  'use strict';

  var THRESHOLD = 4;      // px：超过才算拖动，防手抖把点击当拖动
  var SETTLE_MS = 190;    // 幽灵飞回落点的时长，与 .wall-ghost 的过渡同口径
  var SWALLOW_MS = 320;   // 拖完吞 click 的窗口

  var drag = null;

  function bind(host, options) {
    if (!host) return;
    var opt = options || {};
    var sel = opt.rowSelector || '.wall-row';

    host.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 || drag) return;
      var row = e.target.closest ? e.target.closest(sel) : null;
      if (!row || !host.contains(row)) return;
      if (e.target.closest('button, a, input, textarea')) return;
      drag = {
        host: host, row: row, onDrop: opt.onDrop,
        sx: e.clientX, sy: e.clientY,
        active: false, from: -1, to: -1,
        ghost: null, rows: [], base: [], step: 0, gx: 0, gy: 0
      };
      window.addEventListener('pointermove', onMove, true);
      window.addEventListener('pointerup', onUp, true);
      window.addEventListener('pointercancel', onCancel, true);
      window.addEventListener('keydown', onKey, true);
      window.addEventListener('blur', onCancel);
    });
  }

  function rowsOf() {
    return Array.prototype.slice.call(drag.host.querySelectorAll('.wall-row'));
  }

  function onMove(e) {
    if (!drag) return;
    if (!drag.active) {
      if (Math.abs(e.clientY - drag.sy) < THRESHOLD
        && Math.abs(e.clientX - drag.sx) < THRESHOLD) return;
      start();
      if (!drag || !drag.active) return;      // 行数不足 2，start() 已收摊
    }
    e.preventDefault();
    drag.ghost.style.left = (e.clientX - drag.gx) + 'px';
    drag.ghost.style.top = (e.clientY - drag.gy) + 'px';
    var to = indexAt(e.clientY);
    if (to !== drag.to) { drag.to = to; shift(); }
  }

  function start() {
    var rows = rowsOf();
    if (rows.length < 2) { abandon(); return; }
    drag.rows = rows;
    drag.base = rows.map(function (r) { return r.getBoundingClientRect(); });
    /* 步长取首行→次行的间距（含 grid gap）；只有一行时退回自身高度 */
    drag.step = drag.base.length > 1
      ? drag.base[1].top - drag.base[0].top
      : drag.base[0].height;
    drag.from = rows.indexOf(drag.row);
    drag.to = drag.from;
    /* 抓取偏移按按下点算，不用首个 move：指针合并/快速移动时后者已离开按下点，幽灵会跳 */
    drag.gx = drag.sx - drag.base[drag.from].left;
    drag.gy = drag.sy - drag.base[drag.from].top;
    drag.active = true;

    var g = drag.row.cloneNode(true);
    g.className = drag.row.className + ' wall-ghost';
    g.style.left = drag.base[drag.from].left + 'px';
    g.style.top = drag.base[drag.from].top + 'px';
    g.style.width = drag.base[drag.from].width + 'px';
    /* 幽灵挂在 body 上，抽屉那套 --drawer-* 变量在它身上不存在（只在 .wall-drawer 作用域里），
       不抄过来就会有「毛玻璃滤镜在、底色却是透明」的半截样式，行里的小字也全掉成同一级。
       这里是按「这一行的快照」处理：把当前解析结果直接落到内联，不依赖页面级变量名。 */
    var cs = window.getComputedStyle(drag.row);
    ['--drawer-bg', '--drawer-line', '--drawer-text', '--drawer-muted', '--drawer-accent',
      '--drawer-accent-soft', '--drawer-panel', '--drawer-raised'].forEach(function (key) {
      var v = cs.getPropertyValue(key);
      if (v) g.style.setProperty(key, v);
    });
    g.style.color = cs.color;
    g.style.fontSize = cs.fontSize;
    document.body.appendChild(g);
    drag.ghost = g;

    drag.row.classList.add('is-lift');
    document.body.classList.add('wall-dragging');
    drag.host.classList.add('is-sorting');
    shift();
  }

  /* 用起拖时的基准位置算插入位（行已平移，实时 rect 不能再用） */
  function indexAt(y) {
    var b = drag.base;
    for (var i = 0; i < b.length; i++) {
      if (y < b[i].top + b[i].height / 2) return i;
    }
    return b.length;
  }

  /* 源行原位隐身占坑，其余行平移把「洞」挪到插入位 */
  function shift() {
    var from = drag.from;
    var to = drag.to;
    var step = drag.step;
    drag.rows.forEach(function (r, i) {
      if (i === from) return;
      var dy = 0;
      if (to > from && i > from && i < to) dy = -step;
      else if (to < from && i >= to && i < from) dy = step;
      r.style.transform = dy ? 'translateY(' + dy + 'px)' : '';
    });
  }

  function onUp() {
    if (!drag) return;
    var d = drag;
    unbind();
    drag = null;
    if (!d.active) return;
    var from = d.from;
    var final = d.to > from ? d.to - 1 : d.to;
    if (final < 0) final = 0;
    if (final > d.base.length - 1) final = d.base.length - 1;
    var same = final === from;
    swallowClick();
    settle(d, final);
    if (!same && d.onDrop) d.onDrop(from, final);
  }

  /* 幽灵飞回落点 → 收尾。与「设置 → 功能区」同一套 190ms 时序：
     先把幽灵挪到位（CSS 过渡负责飞），再拆 DOM、清 transform、交差。 */
  function settle(d, index) {
    var g = d.ghost;
    g.classList.add('is-settle');
    g.style.left = d.base[0].left + 'px';
    g.style.top = d.base[index].top + 'px';
    setTimeout(function () {
      if (g.parentNode) g.parentNode.removeChild(g);
      d.row.classList.remove('is-lift');
      d.rows.forEach(function (r) { r.style.transform = ''; });
      chromeOff(d.host);
    }, SETTLE_MS);
  }

  function onCancel() {
    if (!drag) return;
    var d = drag;
    unbind();
    drag = null;
    if (!d.active) return;
    settle(d, d.from);
  }

  function abandon() {
    var d = drag;
    unbind();
    drag = null;
    if (d) chromeOff(d.host);
  }

  function onKey(e) {
    if (e.key === 'Escape') onCancel();
  }

  function unbind() {
    window.removeEventListener('pointermove', onMove, true);
    window.removeEventListener('pointerup', onUp, true);
    window.removeEventListener('pointercancel', onCancel, true);
    window.removeEventListener('keydown', onKey, true);
    window.removeEventListener('blur', onCancel);
  }

  function chromeOff(host) {
    document.body.classList.remove('wall-dragging');
    if (host) host.classList.remove('is-sorting');
  }

  /* 拖完浏览器还会补发一次 click（落点在行上就选中它）。捕获阶段吞掉，
     过窗再摘——比逐行判时间戳可靠，也覆盖「指针在列表外松手」的情况。 */
  function swallowClick() {
    var stop = function (e) { e.stopPropagation(); e.preventDefault(); };
    document.addEventListener('click', stop, true);
    setTimeout(function () { document.removeEventListener('click', stop, true); }, SWALLOW_MS);
  }

  G.DGStart = G.DGStart || {};
  G.DGStart.listDrag = { bind: bind };
})(window);
