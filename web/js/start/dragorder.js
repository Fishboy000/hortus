/* 起始页图标盘的拖拽手势：pointer 事件自实现，不引 Sortable 之类的库。

   自由摆位的分工（照桌面图标网格的通行做法——存序号，不存像素）：
   - dragorder 只管手势：按下拾取、6px 阈值内仍是普通点击、拖动中每帧上报
     指针位置、松手收尾；
   - 「拖完不开网页」有三道保险：① 拖动开始就摘掉 <a> 的 href（没有 href
     点了也绝不导航，最硬的一道），吞点击窗口（400ms）过了再还；② 真拖过后
     补发的那次 click 在 document / grid 两层捕获里拦掉（document 层兜底
     「指针在网格外松手、click 路径不经过 grid」的情况）；③ 拖动进行中的
     click 一律 preventDefault。
   - 「指针落在哪个格子」「和谁交换」归 apps.js：它按 dataset.slot 显式定位
     （grid-column / grid-row），交换只改两个元素的格子，DOM 顺序无关紧要。

   cellAt(rects, x, y) 是唯一的几何判定：指针到矩形外缘的距离平方最近者胜，
   全在格内时距离为 0、天然命中唯一格；拖出网格则贴到最近的边格——
   正是桌面拖拽「拖到哪都能落」的手感。不读 CSS 常量，假 DOM 里同样能测。
   Node 里 require 即测（tools/_start_drag.js）。 */

(function (G, isNode) {
  'use strict';

  var THRESHOLD = 6;      // px：超过才算拖动，防手抖把点击当拖动
  var SWALLOW_MS = 400;   // 吞补发 click 的兜底窗口，见 end()

  /* cells：[{slot, rect}]（slot 顺序无关）。返回命中的 slot。 */
  function cellAt(cells, x, y) {
    var best = -1;
    var bestD = Infinity;
    for (var i = 0; i < cells.length; i++) {
      var r = cells[i].rect;
      var dx = x < r.left ? r.left - x : (x > r.right ? x - r.right : 0);
      var dy = y < r.top ? r.top - y : (y > r.bottom ? y - r.bottom : 0);
      var d = dx * dx + dy * dy;
      if (d < bestD) { bestD = d; best = cells[i].slot; }
    }
    return best;
  }

  /* href 摘还：<a> 没了 href 就点不开网页——这是「拖完不导航」最硬的保险，
     不依赖任何 click 事件真的被拦到（真浏览器的补发 click 落点路径多样，
     单靠拦截总有测不到的缝）。拖动开始摘、吞点击窗口过了再还。 */
  function grabHref(node) {
    var saved = node.getAttribute('href');
    if ((saved === null || saved === '') && node.href) saved = String(node.href);
    node.removeAttribute('href');
    return saved;
  }

  function restoreHref(node) {
    var saved = node.__hrefBack;
    node.__hrefBack = undefined;
    if (saved === null || saved === undefined) return;
    node.setAttribute('href', saved);
  }

  /* ---------------- DOM 侧（只在浏览器里跑） ---------------- */

  function pick(S, target) {
    if (!target || !target.closest) return null;
    if (S.opt.ignore && target.closest(S.opt.ignore)) return null;
    var node = target.closest(S.opt.selector);
    return node && (!S.opt.isCard || S.opt.isCard(node)) ? node : null;
  }

  function mark(S, node, on) {
    if (!node) return;
    var body = S.doc.body && S.doc.body.classList;
    if (on) {
      node.classList.add('app-dragging');
      if (body) body.add('drag-sorting');
    } else {
      node.classList.remove('app-dragging');
      if (body) body.remove('drag-sorting');
    }
  }

  function start(S, e) {
    if (e.button !== undefined && e.button !== 0) return;   // 只认左键
    var node = pick(S, e.target);
    if (!node) return;
    S.node = node;
    S.x = e.clientX;
    S.y = e.clientY;
    S.moved = false;
    S.doc.addEventListener('pointermove', S.onMove);
    S.doc.addEventListener('pointerup', S.onUp);
    S.doc.addEventListener('pointercancel', S.onUp);
  }

  function move(S, e) {
    if (!S.node) return;
    if (!S.moved) {
      if (Math.abs(e.clientX - S.x) < THRESHOLD && Math.abs(e.clientY - S.y) < THRESHOLD) return;
      S.moved = true;
      mark(S, S.node, true);
      // 拖起来就摘 href：同一次按住的后续任何 click 都开不了网页
      if (S.node.tagName === 'A' && S.node.__hrefBack === undefined) {
        S.node.__hrefBack = grabHref(S.node);
      }
      if (S.opt.onStart) S.opt.onStart(S.node, S.x, S.y);
    }
    if (e.preventDefault) e.preventDefault();     // 拖起来就别再选文字
    if (S.opt.onMove) S.opt.onMove(S.node, e.clientX, e.clientY);
  }

  function unlisten(S) {
    S.doc.removeEventListener('pointermove', S.onMove);
    S.doc.removeEventListener('pointerup', S.onUp);
    S.doc.removeEventListener('pointercancel', S.onUp);
  }

  /* 松手：真拖过才回调。pointercancel 也走这里——画面可能已经变过，
     调用方得有机会把数据写回，不能「画面变了、数据没变」。 */
  function end(S) {
    var node = S.node;
    var moved = S.moved;
    unlisten(S);
    S.node = null;
    S.moved = false;
    if (!node || !moved) return;
    mark(S, node, false);
    S.lastDragged = node;             // 补发 click 到来时要把 href 还给它
    S.swallow = true;                 // 补发的那次 click 不许开网页
    // 吞点击窗口过了才把 href 还回去：窗口内任何 click（补发的那次也好、
    // 用户手快的第二下也好）都开不了网页；窗口一过立刻恢复正常点击。
    if (S.swallowTimer) S.win.clearTimeout(S.swallowTimer);
    S.swallowTimer = S.win.setTimeout(function () {
      S.swallow = false;
      S.swallowTimer = 0;
      restoreHref(node);
    }, SWALLOW_MS);
    if (S.opt.onDrop) S.opt.onDrop(node);
  }

  function onClick(S, e) {
    if (S.moved) { e.preventDefault(); return; }   // 拖动进行中的 click 一律不认
    if (!S.swallow) return;
    S.swallow = false;
    if (S.swallowTimer) { S.win.clearTimeout(S.swallowTimer); S.swallowTimer = 0; }
    e.preventDefault();
    e.stopPropagation();
    if (S.lastDragged) restoreHref(S.lastDragged);   // 补发 click 已到，危险解除
  }

  function bind(opt) {
    var S = {
      grid: opt.grid, opt: opt, doc: opt.doc || document,
      // 定时器走调用方的 window（浏览器里就是真 window；Node 冒烟里是可推进的假时钟）
      win: opt.win || G || { setTimeout: setTimeout, clearTimeout: clearTimeout },
      node: null, x: 0, y: 0, moved: false, swallow: false, swallowTimer: 0,
      lastDragged: null
    };
    S.onMove = function (e) { move(S, e); };
    S.onUp = function () { end(S); };
    S.grid.addEventListener('pointerdown', function (e) { start(S, e); });
    // 吞 click 挂两层：grid 捕获管网格内的补发 click；document 捕获兜底——
    // 指针在网格外松手时补发 click 的路径不经过 grid，漏 swallow 的后果
    // 是「拖完再点的第一下没反应」，有 href 摘还兜底，不至于开网页。
    S.doc.addEventListener('click', function (e) { onClick(S, e); }, true);
    S.grid.addEventListener('click', function (e) { onClick(S, e); }, true);
    // 原生 HTML5 拖拽与 pointer 手势不能并存：img / a 自带 dragstart，
    // 放行就会出现「自带影像 + 跟手卡」两个图标
    S.grid.addEventListener('dragstart', function (e) {
      if (e.preventDefault) e.preventDefault();
    });
    return {
      drop: function () { end(S); }
    };
  }

  var pure = { cellAt: cellAt, THRESHOLD: THRESHOLD, bind: bind };

  if (isNode) { module.exports = pure; }
  if (G) {
    G.DGStart = G.DGStart || {};
    G.DGStart.dragOrder = pure;
  }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
