/* 起始页图标盘：可自由摆放的应用网格（数据存 startpage.json）。

   坐标是 12 列网格里的 (x, y)，与 app/core/app_grid.py 同一口径；列数固定 12，
   与 apps-drag.js、后端三处同步——否则同一个 x 在不同宽度下会指到不同位置，
   拖到右边新列的坐标也会被后端判非法。窄窗口格子缩宽并允许横向滚动，不减列。
   网格始终多留两行空格，拖到底部空白也能落。

   拖拽落点 = 最近的格子；目标被占时**只给真正撞上的那张卡让位**（沿同列往下
   找第一个空位），而不是把同列下方全部下推、也不是交换——前者会误挤相距几行
   的卡，后者会让连续拖动来回弹。松手才写回，失败按坐标快照回滚。

   卡片的 DOM（图标块 / 站名 / _blank 链接）在 appcard.js；编辑与删除在右键菜单
   （menu.js），卡上不再挂常驻角标。拖拽手势在 dragorder.js，键盘导航在
   keynav.js；后三个没加载时只是缺功能，不报错——appcard.js 是必需的，
   和 core.js 一样必须先于本文件加载。 */

(function () {
  'use strict';

  var api = window.DGStart.api;
  var appCard = window.DGStart.appCard;
  var COLS = 12;
  var ROW_H = 80;    // 与 start-apps.css 的 grid-auto-rows 同一口径（贴合图标高度）
  var ROW_GAP = 10;  // 与 start-apps.css 的纵向 gap 同一口径（参考项目 gutter）
  var els = {};
  var apps = [];
  var nav = null;
  var keepAt = -1;
  var loaded = false;
  var editing = -1;
  var form = { mode: 'auto', text: '', bg: '#5b6ee1', icon: '' };

  function $(id) { return document.getElementById(id); }

  function newId(prefix) {
    return prefix + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  }

  /* ---------------- 坐标 ---------------- */

  function colsOf() { return COLS; }

  function maxY() { return apps.reduce(function (m, a) { return a.y > m ? a.y : m; }, 0); }

  /* 行数按图标盘实际高度铺满：中间空白也是真格子，往那儿拖就有落点。
     旧的 (maxY()+2) 只按已占用行算，图标都在 y=0 时只渲染 2 行、被 flex
     拉成巨行，中间看着空却无处可落（2026-11-16 复现）。
     N 行占 N*(ROW_H+ROW_GAP)，向下取整到刚好塞进容器，不多铺容器外的行——
     否则初始就冒纵向滚动条。高度读 clientHeight（render 前已先显形）：
     不能用 innerHeight 减一个写死的搜索框高度兜底——时钟一挪那块就变，
     兜底立即失准多铺一行（2026-11-16 时钟下移 48px 后冒 11px 滚动条）。 */
  function rowsToRender() {
    var h = els.grid.clientHeight;
    /* 没有布局引擎时（假 DOM 探针）为 NaN：给最小行数兜底，否则 total
       变 NaN、一个格子都画不出来。真浏览器走上面的实测高度。 */
    if (!(h > 0)) return Math.max(maxY() + 2, 2);
    var rows = Math.floor(h / (ROW_H + ROW_GAP));
    return Math.max(rows, maxY() + 2);
  }

  function placeAt(el, slot) {
    el.dataset.slot = String(slot);
    el.style.gridColumn = String(slot % COLS + 1);
    el.style.gridRow = String(Math.floor(slot / COLS) + 1);
  }

  function hole() {
    var el = document.createElement('span');
    el.className = 'app-hole';
    el.setAttribute('aria-hidden', 'true');
    return el;
  }

  /* 后端已经补过位；这里是前端最后一道：缺坐标的按数组顺序补，撞格的往下挪 */
  function withCells(list) {
    var used = {};
    list.forEach(function (app) {
      var x = Number(app.x), y = Number(app.y);
      var bad = isNaN(x) || isNaN(y) || x < 0 || x >= COLS || y < 0;
      if (!bad && !used[x + ',' + y]) {
        used[x + ',' + y] = true;
        return;
      }
      var slot = 0;
      while (used[(slot % COLS) + ',' + Math.floor(slot / COLS)]) slot += 1;
      app.x = slot % COLS;
      app.y = Math.floor(slot / COLS);
      used[app.x + ',' + app.y] = true;
    });
  }

  function render() {
    withCells(apps);
    /* 先显形再量高度：.apps 是 flex:1、高度与内容无关，显形后 clientHeight
       才是真实可用高度；否则 hidden 时为 0，rowsToRender 只能走兜底。 */
    els.grid.hidden = false;
    var total = rowsToRender() * COLS;
    var bySlot = {};
    apps.forEach(function (app) { bySlot[app.y * COLS + app.x] = app; });
    els.grid.innerHTML = '';
    for (var slot = 0; slot < total; slot++) {
      var el = bySlot[slot] ? appCard.card(bySlot[slot]) : hole();
      placeAt(el, slot);
      els.grid.appendChild(el);
    }
    if (nav) {
      nav.clear();
      if (keepAt >= 0) { nav.focusAt(keepAt); keepAt = -1; }
    }
  }

  /* ---------------- 卡片 ---------------- */

  /* ---------------- 编辑弹层 ---------------- */

  function syncMode() {
    var btns = els.mode.querySelectorAll('button[data-mode]');
    for (var i = 0; i < btns.length; i++) {
      btns[i].setAttribute('aria-pressed',
                           btns[i].dataset.mode === form.mode ? 'true' : 'false');
    }
    els.textRow.hidden = form.mode !== 'text';
    els.iconRow.hidden = form.mode !== 'url';
    syncPreview();
  }

  function syncPreview() {
    var box = els.preview;
    box.textContent = '';
    box.removeAttribute('style');
    if (form.mode === 'text') {
      box.textContent = form.text || appCard.initial(els.name.value);
      box.classList.add('is-text');
      box.style.background = form.bg;
      box.style.color = appCard.inkOn(form.bg);
      return;
    }
    box.classList.remove('is-text');
    var src = form.mode === 'url' && form.icon
      ? form.icon
      : '/icon/fetch?u=' + encodeURIComponent(els.url.value.trim());
    box.textContent = appCard.initial(els.name.value);
    var img = new Image();
    img.alt = '';
    img.onload = function () { box.textContent = ''; box.appendChild(img); };
    img.src = src;
  }

  function openEditor(index) {
    editing = index;
    var app = index >= 0 ? apps[index] : { name: '', url: '', iconType: 'auto', icon: '', bg: '' };
    els.name.value = app.name;
    els.url.value = app.url;
    form = {
      mode: app.iconType || 'auto',
      text: app.iconType === 'text' ? app.icon : '',
      bg: app.bg || '#5b6ee1',
      icon: app.iconType === 'url' ? app.icon : ''
    };
    els.text.value = form.text;
    els.bg.value = form.bg;
    els.icon.value = form.icon;
    els.remove.hidden = index < 0;
    els.hint.textContent = '';
    els.pop.hidden = false;
    els.name.focus();
    syncMode();
  }

  function closeEditor() { els.pop.hidden = true; }

  function flash(text) { els.hint.textContent = text; }

  /* 顶上那条公共提示条（config.js 也用它）：删除是从右键菜单发起的，弹层根本没开，
     只写弹层里的 app-hint 等于没提示——写回失败必须给用户一条看得见的话。 */
  function notify(text) {
    var el = $('cfg-toast');
    if (!el) { flash(text); return; }
    el.textContent = text;
    el.hidden = false;
    setTimeout(function () { el.hidden = true; }, 3200);
  }

  function canWrite() {
    if (loaded) return true;
    flash('起始页数据还没读出来，稍等一下再改');
    return false;
  }

  function save(undo) {
    api('startpage_set', { patch: { apps: apps } }).then(function (data) {
      apps = data.apps || [];
      render();
      closeEditor();
    }).catch(function (err) {
      if (undo) undo();
      render();
      var msg = err.message || '保存失败';
      flash(msg);
      notify('保存失败：' + msg);   // 右键删除时弹层没开，顶栏这条是唯一可见反馈
    });
  }

  function normalizeUrl(raw) {
    var url = String(raw || '').trim();
    if (!url) return null;
    if (/^https?:\/\//i.test(url)) return url;
    if (/^[a-z][a-z0-9+.-]*:/i.test(url)) return null;
    return 'https://' + url;
  }

  function commit() {
    var name = els.name.value.trim();
    var url = normalizeUrl(els.url.value);
    if (!name || !url) { flash('名称和网址都要填，且网址只支持 http / https'); return; }
    if (!canWrite()) return;
    var item = { id: '', name: name, url: url, iconType: form.mode,
                 icon: '', bg: form.mode === 'text' ? form.bg : '' };
    if (form.mode === 'text') item.icon = els.text.value.trim().slice(0, 1);
    if (form.mode === 'url') item.icon = els.icon.value.trim();
    if (editing >= 0) {
      var old = apps[editing];
      item.id = old.id;
      item.x = old.x;
      item.y = old.y;
      apps[editing] = item;
      save(function () { apps[editing] = old; });
      return;
    }
    item.id = newId('a');
    apps.push(item);          // 不带坐标：后端补第一个空位
    save(function () { apps.pop(); });
  }

  function removeAt(index) {
    if (!canWrite()) return;
    var removed = apps.splice(index, 1)[0];
    save(function () { apps.splice(index, 0, removed); });
  }

  function indexOf(id) {
    for (var i = 0; i < apps.length; i++) {
      if (apps[i].id === id) return i;
    }
    return -1;
  }

  function appById(id) {
    var at = indexOf(id);
    return at >= 0 ? apps[at] : null;
  }

  function removeById(id) {
    var at = indexOf(id);
    if (at >= 0) removeAt(at);
  }

  /* ---------------- 拖拽：落格 + 整列下推（实现见 apps-drag.js） ---------------- */

  function bindDrag() {
    var drag = window.DGStart.appsDrag;
    if (!drag || !els.grid) return;   // helper 没加载：只是不能拖，不报错
    drag.bind({
      grid: els.grid,
      getApps: function () { return apps; },
      canWrite: canWrite,
      onCommit: function (next, undo) { apps = next; save(undo); }
    });
  }

  /* ---------------- 右键菜单（实现见 menu.js） ---------------- */

  function menuOpen() {
    var menu = window.DGStart.menu;
    return !!(menu && menu.isOpen && menu.isOpen());
  }

  /* 菜单项的动作按「做什么」而不是「哪张卡」定义，菜单只回一个 act：
     这样 menu.js 不需要知道 apps 数组长什么样。壁纸 / 收藏夹两个入口就是
     右下角那两个按钮，直接点它们而不是另抄一份开面板的逻辑。 */
  function runAct(act, id) {
    if (act === 'edit' || act === 'remove') {
      var at = indexOf(id);
      if (at < 0) return;
      if (act === 'edit') openEditor(at);
      else removeAt(at);
      return;
    }
    if (act === 'add') { openEditor(-1); return; }
    var btn = $(act === 'wall' ? 'wall-btn' : 'bm-btn');
    var pop = $(act === 'wall' ? 'wall-pop' : 'bm-panel');
    if (btn && pop && pop.hidden) btn.click();   // 已经开着就别点（那是切换）
  }

  function bindMenu() {
    var menu = window.DGStart.menu;
    if (!menu || !els.grid) return;   // helper 没加载：只是没有右键菜单
    menu.bind({ find: appById, run: runAct });
  }

  /* ---------------- 键盘导航 ---------------- */

  function bindKeys() {
    var keynav = window.DGStart.keynav;
    if (!keynav || !els.grid) return;
    nav = keynav.bind({
      root: els.grid, item: 'a.app', axis: 'grid',
      cols: colsOf,
      active: function () {
        return els.pop.hidden && !document.body.classList.contains('bm-open')
          && !menuOpen();
      },
      from: '#q',
      onOpen: function (el) { el.click(); },
      onDelete: function (el) {
        keepAt = nav ? nav.index() : -1;
        removeById(el.dataset.id);
      }
    });
  }

  function bind() {
    els.save.addEventListener('click', commit);
    els.cancel.addEventListener('click', closeEditor);
    els.remove.addEventListener('click', function () {
      if (editing >= 0) removeAt(editing);
    });
    els.mode.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('button[data-mode]') : null;
      if (!btn) return;
      form.mode = btn.dataset.mode;
      syncMode();
    });
    [els.name, els.url].forEach(function (input) {
      input.addEventListener('input', syncPreview);
    });
    els.text.addEventListener('input', function () {
      form.text = els.text.value.trim().slice(0, 1);
      syncPreview();
    });
    els.bg.addEventListener('input', function () {
      form.bg = els.bg.value;
      syncPreview();
    });
    els.icon.addEventListener('input', function () {
      form.icon = els.icon.value.trim();
      syncPreview();
    });
    els.pop.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); commit(); }
      else if (e.key === 'Escape') { closeEditor(); }
    });
    els.url.addEventListener('blur', function () {
      var url = normalizeUrl(els.url.value);
      if (url && url !== els.url.value.trim()) els.url.value = url;
    });
    document.addEventListener('click', function (e) {
      if (!els.pop.hidden && !els.pop.contains(e.target)) closeEditor();
    });
  }

  function boot() {
    els = {
      grid: $('apps'),
      pop: $('app-pop'), name: $('app-name'), url: $('app-url'),
      save: $('app-save'), cancel: $('app-cancel'), remove: $('app-remove'),
      hint: $('app-hint'), preview: $('app-preview'), mode: $('app-mode'),
      text: $('app-text'), bg: $('app-bg'), icon: $('app-icon'),
      textRow: $('app-text-row'), iconRow: $('app-icon-row')
    };
    if (!els.grid) return;
    bind();
    bindDrag();
    bindMenu();
    bindKeys();
    api('startpage_get', {}).then(function (data) {
      apps = data.apps || [];
      loaded = true;
      render();
    }).catch(function () { /* 后端未就绪：保持纯色背景 */ });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
