/* 起始页图标盘的拖拽：投影跟手、松手"落格 + 同列下推"。

   手势本身在 dragorder.js（pointer 事件 + 6px 阈值 + 拖完不开网页三道保险），
   这里只做业务：把指针位置换算成格子，松手时给出新的 apps 数组交给调用方保存。

   为什么落格不交换：拖到别人头上时用户预期是"占这个位置，他让开"，互相换家
   会让连续拖动来回弹。让位只针对**真正占着目标格的那一张**（参考 vue-grid-layout
   的 getAllCollisions：只对重叠元素让位），沿同列往下找第一个空位；相距几行的
   卡不是碰撞对象，坐标原样——旧的「同列该行及以下全 +1」会误挤远处的卡。 */

(function () {
  'use strict';

  var dragOrder = window.DGStart.dragOrder;
  var COLS = 12;   // 与 apps.js / 后端 app_grid.py 同一口径，三处必须一起改
  var opts = null;
  var cells = [];
  var ghost = null;
  var grab = null;

  function bind(options) {
    opts = options;
    if (!dragOrder || !opts || !opts.grid) return;
    dragOrder.bind({
      /* 卡片上没有按钮了（编辑 / 删除搬进右键菜单），所以不再传 ignore；
         右键按下由 dragorder 自己挡（只认左键），也不会起拖。 */
      grid: opts.grid, selector: 'a.app',
      isCard: function (el) { return el.classList.contains('app'); },
      onStart: onStart, onMove: onMove, onDrop: onDrop
    });
  }

  function cacheCells() {
    cells = [];
    var kids = opts.grid.children || [];
    for (var i = 0; i < kids.length; i++) {
      var slot = Number(kids[i].dataset.slot);
      if (!isNaN(slot)) cells.push({ slot: slot, rect: kids[i].getBoundingClientRect() });
    }
  }

  function killGhost() {
    if (ghost && ghost.parentNode) ghost.parentNode.removeChild(ghost);
    ghost = null;
  }

  function moveGhost(x, y) {
    if (!ghost) return;
    ghost.style.left = (x - grab.dx) + 'px';
    ghost.style.top = (y - grab.dy) + 'px';
  }

  function onStart(node, x, y) {
    cacheCells();
    var r = node.getBoundingClientRect();
    grab = { dx: x - r.left, dy: y - r.top };
    ghost = node.cloneNode(true);
    ghost.className = 'app app-ghost';
    ghost.style.width = r.width + 'px';
    document.body.appendChild(ghost);
    moveGhost(x, y);
  }

  function onMove(node, x, y) {
    moveGhost(x, y);
    var target = dragOrder.cellAt(cells, x, y);
    if (target < 0) return;
    // 不实时挪别人：实时重排会让整盘跟着指针跳，反而更晕。
    // 只挪被拖的占位卡本身；落点不画高亮框（去蓝框，只留跟手虚像）。
    if (target !== Number(node.dataset.slot)) {
      node.dataset.slot = String(target);
      node.style.gridColumn = String(target % COLS + 1);
      node.style.gridRow = String(Math.floor(target / COLS) + 1);
    }
  }

  function onDrop(node) {
    killGhost();
    grab = null;
    if (!opts.canWrite()) return;
    var slot = Number(node.dataset.slot);
    var x = slot % COLS, y = Math.floor(slot / COLS);
    var id = node.dataset.id;
    var before = opts.getApps().map(function (app) {
      return { id: app.id, x: app.x, y: app.y };
    });
    var moved = null;
    var others = [];
    opts.getApps().forEach(function (app) {
      if (app.id === id) moved = app; else others.push(app);
    });
    if (!moved) return;

    /* 只给真正撞上目标格的那张卡让位：同列往下找第一个空位（与后端
       app_grid._free 同口径）。远处同列但不重叠的卡一律不动——vue-grid-layout
       也是 getFirstCollision 取唯一重叠者再 moveElementAwayFromCollision。 */
    var taken = {};
    others.forEach(function (a) { taken[a.x + ',' + a.y] = true; });
    var next = others.map(function (app) {
      if (app.x !== x || app.y !== y) return app;
      var ny = y + 1;
      while (taken[x + ',' + ny]) ny += 1;
      taken[x + ',' + ny] = true;
      return { id: app.id, name: app.name, url: app.url, icon: app.icon,
               iconType: app.iconType, bg: app.bg, x: app.x, y: ny };
    });
    moved.x = x;
    moved.y = y;
    next.push(moved);
    opts.onCommit(next, function () {
      next.forEach(function (app) {
        before.forEach(function (old) {
          if (old.id === app.id) { app.x = old.x; app.y = old.y; }
        });
      });
    });
  }

  window.DGStart.appsDrag = { bind: bind };
})();
