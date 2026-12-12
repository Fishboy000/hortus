/* 起始页右键菜单：空白处一套，站点图标一套（编辑 / 删除从图标角搬到这里）。

   为什么搬：卡片左上「⋯」与右上「×」是两个 18px 的圆点，正好压在 52px 图标块
   的角上，既挡图标又要瞄准；更要命的是它们长在 `<a class="app">` 里面——宿主
   注入的 REPORT_JS 在 document **捕获**阶段把整张卡的点击当成「开新标签」，
   preventDefault + stopPropagation 之后按钮永远收不到 click（2026-11-16 用
   headless Edge 真鼠标事件复现：点「⋯」弹出的是站点，编辑器不出现）。

   交互对齐应用页的 `components/ctxmenu.js`：贴鼠标出、右/下不够就翻到另一侧、
   ↑↓ 选、Enter 执行、Esc / 点外面 / 滚动 / 窗口尺寸变化就关。
   不直接复用它，是因为起始页是独立文档，拿不到那边的 `Garden.ui.el` 与图标集，
   而它带的「弹层提层」「mark 行高亮」这边都用不上。

   输入框与各弹层里**不拦**原生菜单：那边要的是复制 / 粘贴。

   纯函数（place / cardItems / blankItems）挂 module.exports —— Node 里直接测；
   DOM 那一半要真元素，走 tools/_start_menu.js 的假 DOM 冒烟。 */

(function (G, isNode) {
  'use strict';

  var GAP = 6;             // 菜单与鼠标之间的空隙

  /* 贴鼠标出，再夹进视口：右/下不够就翻到另一侧（与 ctxmenu.place 同口径） */
  function place(x, y, w, h, vw, vh) {
    /* 先把鼠标位置夹进视口：窗口比菜单还矮时 y 可能已贴底，翻转也要有落脚点 */
    var px = Math.min(Math.max(x, GAP), Math.max(GAP, vw - GAP));
    var py = Math.min(Math.max(y, GAP), Math.max(GAP, vh - GAP));
    return {
      left: px + w + GAP > vw ? Math.max(GAP, px - w) : px,
      top: py + h + GAP > vh ? Math.max(GAP, py - h) : py
    };
  }

  /* 图标上的菜单：站名当标题行（认得出点的是哪个），再编辑 / 删除。
     参考 Howdz 的 Collection 菜单：标题行不可点，删除放最后并标红。 */
  function cardItems(name) {
    var items = [];
    if (name) items.push({ label: name, head: true });
    if (items.length) items.push({ sep: true });
    items.push({ label: '编辑', act: 'edit' });
    items.push({ label: '删除', act: 'remove', danger: true });
    return items;
  }

  /* 空白处：全局入口。壁纸与收藏夹就是右下角那两个按钮，能鼠标点到的都能右键到 */
  function blankItems() {
    return [
      { label: '添加站点', act: 'add' },
      { sep: true },
      { label: '壁纸设置', act: 'wall' },
      { label: '收藏夹', act: 'bm' }
    ];
  }

  var pure = {
    GAP: GAP,
    place: place, cardItems: cardItems, blankItems: blankItems,
    bind: bind, open: open, close: close, isOpen: isOpen,
    setEntryMenu: setEntryMenu
  };

  if (isNode) { module.exports = pure; }
  if (G) {
    G.DGStart = G.DGStart || {};
    G.DGStart.menu = pure;
  }
  if (!G) { return; }

  /* ---------------- 以下只在浏览器里跑 ---------------- */

  var opt = null;
  var menu = null;
  var items = [];
  var hot = -1;
  var target = '';          // 打开时命中的 id（空白处为 ''）
  var targetKind = '';      // 'app' / 'folder' / 'item'：收藏里文件夹与网址要分开
  var entryMenu = null;     // bookmarks.js 注册的收藏条目菜单工厂 (id, kind) => items
  var ARM_MS = 2200;        // 删除两段式窗口，与 bmform.js 同口径
  var armed = -1;           // 待二次确认的菜单项下标
  var armTimer = 0;

  /* 这些地方右键仍归原生菜单：输入框要粘贴，弹层里已有自己的按钮 */
  /* .bm-panel 刻意不在这里：收藏夹的行要有自己的右键菜单（命名 / 移动 / 删除）。
     面板里非条目的空白仍留原生菜单，见 onCtx。 */
  var SKIP = 'input, textarea, .app-pop, .wall-pop, .engine-menu';

  function isOpen() { return !!menu; }

  /* 收藏面板单独注册，不与 apps.js 的 bind({find,run}) 抢同一个 opt。
     工厂返回带 run 闭包的菜单项，这边就不必知道树 / 视图 / 接口的形状。 */
  function setEntryMenu(fn) { entryMenu = typeof fn === 'function' ? fn : null; }

  function setHot(i) {
    hot = i;
    if (!menu) return;
    var rows = menu.querySelectorAll('.menu-item');
    for (var k = 0; k < rows.length; k++) {
      rows[k].classList.toggle('hot', Number(rows[k].dataset.i) === i);
    }
  }

  function firstAct() {
    for (var i = 0; i < items.length; i++) {
      if ((items[i].act || items[i].run) && !items[i].disabled) return i;
    }
    return -1;
  }

  function move(step) {
    var slots = [];
    items.forEach(function (it, i) {
      if ((it.act || it.run) && !it.disabled) slots.push(i);
    });
    if (!slots.length) return;
    var at = slots.indexOf(hot);
    setHot(slots[(at + step + slots.length) % slots.length]);
  }

  /* 按 data-i 找行：用 children 遍历而非 querySelector——假 DOM 探针只有前者。 */
  function rowAt(i) {
    if (!menu) return null;
    var rows = menu.children;
    for (var k = 0; k < rows.length; k++) {
      if (rows[k].dataset && Number(rows[k].dataset.i) === i) return rows[k];
    }
    return null;
  }

  /* 删除两段式：危险项第一次点只改文案、不关菜单，窗口内再点同一项才真执行。
     与 bmform / keynav 的删除同口径——级联删文件夹不可逆，不能一次点击就删。
     danger 项全走（站点图标 / 收藏文件夹 / 收藏网址）。 */
  function disarm() {
    if (armTimer) { G.clearTimeout(armTimer); armTimer = 0; }
    if (armed < 0) return;
    var row = rowAt(armed);
    if (row) row.textContent = items[armed].label;
    armed = -1;
  }

  function fire(i) {
    var it = items[i];
    if (!it || it.head || it.sep) return;
    if (it.disabled) return;          // 置灰项：既不能点，也进不了键盘序列
    if (!it.act && typeof it.run !== 'function') return;
    if (it.danger && armed !== i) {
      disarm();
      armed = i;
      var row = rowAt(i);
      if (row) row.textContent = '再点一次删除';
      armTimer = G.setTimeout(disarm, ARM_MS);
      return;                          // 菜单不关，给用户第二次机会
    }
    /* 先把 id 抄出来：close() 会清 target，否则动作拿到空 id，编辑/删除静默失效 */
    var id = target;
    var kind = targetKind;
    disarm();
    close();
    if (typeof it.run === 'function') it.run();
    else if (opt && opt.run) opt.run(it.act, id, kind);
  }

  function row(item, i) {
    var el = document.createElement('div');
    el.className = 'menu-item' + (item.danger ? ' danger' : '') + (item.disabled ? ' off' : '');
    el.dataset.i = String(i);
    el.setAttribute('role', 'menuitem');
    if (item.disabled) el.setAttribute('aria-disabled', 'true');
    el.textContent = item.label;
    el.addEventListener('mouseenter', function () { if (!item.disabled) setHot(i); });
    el.addEventListener('click', function () { fire(i); });
    return el;
  }

  function render(list) {
    var box = document.createElement('div');
    box.className = 'start-menu';
    box.tabIndex = -1;
    box.setAttribute('role', 'menu');
    /* 菜单里的点按**不许冒到 document**：apps.js 有一条「点编辑器外面就关掉」的
       文档级 click（起始页别处的面板也有类似的），菜单项执行「编辑」时刚把弹层
       open 出来，事件接着冒上去就当场又被关掉——表现是点「编辑」什么都不出现。 */
    ['mousedown', 'mouseup', 'click', 'pointerdown', 'pointerup'].forEach(function (t) {
      box.addEventListener(t, function (e) { e.stopPropagation(); });
    });
    list.forEach(function (item, i) {
      if (item.sep) {
        var sep = document.createElement('div');
        sep.className = 'menu-sep';
        box.appendChild(sep);
        return;
      }
      if (item.head) {
        var head = document.createElement('div');
        head.className = 'menu-head';
        head.textContent = item.label;
        box.appendChild(head);
        return;
      }
      box.appendChild(row(item, i));
    });
    return box;
  }

  function open(list, x, y, id, kind) {
    close();
    items = list;
    target = id || '';
    targetKind = kind || '';
    menu = render(list);
    document.body.appendChild(menu);
    /* 量出来再定位：宽度由内容决定（站名可能很长），估算会偏 */
    var box = menu.getBoundingClientRect();
    var pos = place(x, y, box.width, box.height,
                    window.innerWidth, window.innerHeight);
    menu.style.left = pos.left + 'px';
    menu.style.top = pos.top + 'px';
    menu.focus();
    setHot(firstAct());
    document.addEventListener('keydown', onKey, true);
  }

  function close() {
    disarm();
    if (!menu) return;
    if (menu.parentNode) menu.parentNode.removeChild(menu);
    menu = null;
    items = [];
    hot = -1;
    target = '';
    targetKind = '';
    /* Esc 的监听只在这一段加/摘：起始页的 keydown 有好几处（搜索 / 面板 / 键盘导航），
       常驻一个空转的捕获监听会白白抢在它们前面 */
    document.removeEventListener('keydown', onKey, true);
  }

  function onKey(e) {
    /* 菜单开着时这几个键归菜单：先 stopPropagation 再处理。
       少了这一句，Esc 收掉菜单后还会继续冒到抽屉 / 面板的 Esc 上，
       表现是「按一下 Esc，菜单和整块面板一起没了」。 */
    if (e.key !== 'Escape' && e.key !== 'ArrowDown'
      && e.key !== 'ArrowUp' && e.key !== 'Enter') return;
    e.stopPropagation();
    if (e.key === 'Escape') { e.preventDefault(); close(); return; }
    if (e.key === 'ArrowDown') { e.preventDefault(); move(1); return; }
    if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); return; }
    if (e.key === 'Enter') { e.preventDefault(); fire(hot); }
  }

  function onCtx(e) {
    var node = e.target;
    if (node && node.closest && node.closest(SKIP)) return;   // 留原生菜单
    /* 收藏面板：只有条目（文件夹 / 网址）出自己的菜单，面板空白留原生菜单。
       假 DOM 的 closest 只认简单选择器，分两次问，不写 '.bm-panel .bm-entry'。 */
    var inBm = node && node.closest ? node.closest('.bm-panel') : null;
    var bmRow = inBm && node.closest ? node.closest('.bm-entry') : null;
    var bmKind = bmRow && bmRow.dataset
      ? (bmRow.dataset.folder ? 'folder' : (bmRow.dataset.url ? 'item' : '')) : '';
    if (inBm && !bmKind) return;
    e.preventDefault();
    /* 在菜单自己身上再右键：留着这张菜单，别叠一张空白的新菜单上去 */
    if (node && node.closest && node.closest('.start-menu')) return;
    if (bmKind && entryMenu) {
      var bmId = bmRow.dataset.folder || bmRow.dataset.url;
      open(entryMenu(bmId, bmKind), e.clientX, e.clientY, bmId, bmKind);
      return;
    }
    var card = node && node.closest ? node.closest('a.app') : null;
    if (card && card.dataset && card.dataset.id) {
      var app = opt && opt.find ? opt.find(card.dataset.id) : null;
      open(cardItems(app ? app.name : ''), e.clientX, e.clientY, card.dataset.id);
      return;
    }
    open(blankItems(), e.clientX, e.clientY, '');
  }

  function onDown(e) {
    if (menu && !menu.contains(e.target)) close();
  }

  function bind(options) {
    opt = options || {};
    document.addEventListener('contextmenu', onCtx);
    document.addEventListener('mousedown', onDown, true);
    document.addEventListener('scroll', close, true);
    window.addEventListener('resize', close);
    window.addEventListener('blur', close);
  }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
