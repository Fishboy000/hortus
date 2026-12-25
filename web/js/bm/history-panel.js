/* 浏览历史浮层：和收藏夹同一层（画在网页内部的 shadow DOM），不是独立页面。

   为什么不做 `history.html`：玻璃态要糊住背后的内容，独立页背后只有自己的底色，
   只能糊出一块假玻璃；画在网页里才有东西可糊。开合、数据、动作全走宿主那三条桥，
   与应用页的分工照收藏夹（browser_bm_page.py 注入、browser-history.js 推数据）。

   数据只认应用页推下来的那份；分组与过滤用 DGhistory.model，不在面板里另算一套。
*/
(function () {
  'use strict';
  if (window.__gardenHistory) { return; }

  var M = window.DGhistory && window.DGhistory.model;
  if (!M) { return; }
  var CSS = __BM_CSS__;

  var ICON = {
    page: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8"/><path d="M4.3 12h15.4"/><path d="M12 4a13 13 0 0 1 0 16a13 13 0 0 1 0-16z" opacity=".55"/></svg>',
    search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.2"/><path d="M12 7.4V12l3 1.8"/></svg>'
  };
  var ARM_MS = 3000;

  var host = null, root = null, ui = null, st = null, armTimer = 0;

  function blank() { return { items: [], limits: {}, keyword: '', arm: '' }; }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (text !== undefined && text !== null) { n.textContent = text; }
    return n;
  }

  function clear(n) { while (n && n.firstChild) { n.removeChild(n.firstChild); } }

  function send(msg) {
    try { if (window.reportHistory) { window.reportHistory(JSON.stringify(msg)); } } catch (e) {}
  }

  function mount() {
    host = document.createElement('div');
    host.setAttribute('data-garden-history', '1');
    var s = host.style;
    s.position = 'fixed'; s.top = '8px'; s.right = '8px';
    s.width = '420px'; s.height = 'min(600px, calc(100vh - 16px))';
    s.zIndex = '2147483647'; s.display = 'none';
    /* 玻璃配方与收藏夹逐项对齐：--gdl-* 由 page_skin 铺在 documentElement 上，
       取不到时用近实心深色兜底，绝不跟着浅色网页变白。 */
    s.setProperty('--bm-panel', 'var(--gdl-panel, rgba(30,33,41,.97))');
    s.setProperty('--bm-pop', 'rgba(34,37,45,.99)');
    s.setProperty('--bm-line', 'var(--gdl-line, rgba(255,255,255,.14))');
    s.setProperty('--bm-text', 'var(--gdl-text, #e8e8e4)');
    s.setProperty('--bm-muted', '#a9a9a3');
    s.setProperty('--bm-faint', '#7d7d78');
    s.setProperty('--bm-accent', 'var(--gdl-accent, #8f83f8)');
    s.setProperty('--bm-soft', 'rgba(143,131,248,.18)');
    s.setProperty('--bm-hover', 'var(--gdl-hover, rgba(255,255,255,.08))');
    s.setProperty('--bm-scrollbar', 'var(--gdl-line, rgba(255,255,255,.22))');

    root = host.attachShadow({ mode: 'open' });
    try {
      var sheet = new CSSStyleSheet();
      sheet.replaceSync(CSS);
      root.adoptedStyleSheets = [sheet];
    } catch (e) {
      var style = document.createElement('style');
      style.textContent = CSS;
      root.appendChild(style);
    }
    (document.body || document.documentElement).appendChild(host);
  }

  function build() {
    mount();
    var wrap = el('div', 'wrap');
    var head = el('div', 'head');
    head.appendChild(el('span', 'title', '历史'));
    var q = el('input', 'q');
    q.type = 'search'; q.placeholder = '搜索历史'; q.spellcheck = false;
    head.appendChild(q);
    var clearBtn = el('button', 'b hclear', '清除');
    clearBtn.type = 'button'; clearBtn.title = '按时间段清除';
    clearBtn.setAttribute('data-act', 'clear');
    var x = el('button', 'b', '\u00d7');
    x.type = 'button'; x.title = '关闭（Esc）'; x.setAttribute('data-act', 'close');
    head.appendChild(clearBtn); head.appendChild(x);
    wrap.appendChild(head);

    var sub = el('div', 'sub'); wrap.appendChild(sub);
    var list = el('div', 'list'); wrap.appendChild(list);
    var empty = el('div', 'empty'); empty.hidden = true; wrap.appendChild(empty);
    var menu = el('div', 'menu hmenu'); menu.hidden = true; wrap.appendChild(menu);
    root.appendChild(wrap);

    ui = { wrap: wrap, q: q, sub: sub, list: list, empty: empty, menu: menu, clear: clearBtn };
    wrap.addEventListener('click', onClick, true);
    wrap.addEventListener('mousedown', function (e) { e.stopPropagation(); }, true);
    q.addEventListener('input', function () { st.keyword = q.value; paintList(); });
    q.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && q.value) { e.stopPropagation(); q.value = ''; st.keyword = ''; paintList(); }
    });
    document.addEventListener('mousedown', onDocDown, true);
    document.addEventListener('keydown', onDocKey, true);
  }

  /* ---------------- 画 ---------------- */

  function paint() {
    if (!ui) { return; }
    ui.sub.textContent = M.subtitle(countOf(st.items), st.limits);
    paintList();
  }

  function countOf(items) { return (items || []).length; }

  function paintList() {
    var rows = M.filterItems(st.items, st.keyword);
    if (window.DGbm && window.DGbm.hover) { window.DGbm.hover.reset(ui.list, '.hrow'); }
    else { clear(ui.list); }
    ui.list.hidden = rows.length === 0;      // 空态独占整块高度，列表别占半屏空白
    ui.empty.hidden = rows.length > 0;
    ui.empty.textContent = M.emptyText(st.limits);
    M.groups(rows, Date.now()).forEach(function (group) {
      ui.list.appendChild(el('div', 'hgroup', group.label));
      group.items.forEach(function (item) { ui.list.appendChild(rowOf(item)); });
    });
  }

  function rowOf(item) {
    var row = el('div', 'hrow');
    row.setAttribute('data-id', String(item.id || ''));
    row.setAttribute('data-kind', String(item.kind || 'page'));
    if (item.url) { row.setAttribute('data-url', String(item.url)); }
    if (item.query) { row.setAttribute('data-query', String(item.query)); }
    var ico = el('span', 'hico');
    ico.innerHTML = M.isSearch(item) ? ICON.search : ICON.page;
    row.appendChild(ico);
    var main = el('div', 'main');
    main.appendChild(el('div', 'name', M.titleOf(item)));
    main.appendChild(el('div', 'host', M.metaOf(item)));
    row.appendChild(main);
    row.appendChild(el('span', 'htime', M.fmtTime(item.last)));
    var del = el('button', 'hdel', '\u00d7');
    del.type = 'button'; del.title = '从历史中删除';
    del.setAttribute('data-del', String(item.id || ''));
    row.appendChild(del);
    return row;
  }

  /* ---------------- 交互 ---------------- */

  function onClick(e) {
    var act = e.target && e.target.closest ? e.target.closest('[data-act]') : null;
    if (act) {
      var name = act.getAttribute('data-act');
      if (name === 'close') { dismiss(); }
      if (name === 'clear') { openClearMenu(); }
      return;
    }
    var mi = e.target.closest ? e.target.closest('.mi') : null;
    if (mi && mi.getAttribute('data-range')) { pickRange(mi.getAttribute('data-range')); return; }
    var del = e.target.closest ? e.target.closest('.hdel') : null;
    if (del) { dropOne(del.getAttribute('data-del'), del.closest('.hrow')); return; }
    var row = e.target.closest ? e.target.closest('.hrow') : null;
    if (row) { openRow(row); }
  }

  function openRow(row) {
    var query = row.getAttribute('data-query');
    if (row.getAttribute('data-kind') === 'search' && query) {
      send({ act: 'search', query: query });
      return;
    }
    var url = row.getAttribute('data-url');
    if (url) { send({ act: 'open', url: url }); }
  }

  /* 乐观摘掉这一行：后端失败时应用页会整份重推，行会在下一个来回里回来。 */
  function dropOne(id, row) {
    if (!id) { return; }
    st.items = (st.items || []).filter(function (one) { return String(one.id) !== String(id); });
    if (row && row.parentNode) { row.parentNode.removeChild(row); }
    ui.sub.textContent = M.subtitle(countOf(st.items), st.limits);
    updateEmpty();
    send({ act: 'remove', id: id });
  }

  function updateEmpty() {
    var rows = ui.list.querySelectorAll('.hrow');
    ui.list.hidden = rows.length === 0;
    ui.empty.hidden = rows.length > 0;
  }

  function openClearMenu() {
    var menu = ui.menu;
    clear(menu);
    var ranges = [
      ['hour', '\u6700\u8fd1 1 \u5c0f\u65f6'], ['day', '\u4eca\u5929'],
      ['week', '\u6700\u8fd1 7 \u5929'], ['all', '\u5168\u90e8\u5386\u53f2'],
    ];
    ranges.forEach(function (pair) {
      var b = el('button', 'mi' + (pair[0] === 'all' ? ' danger' : ''), pair[1]);
      b.type = 'button'; b.setAttribute('data-range', pair[0]);
      menu.appendChild(b);
    });
    menu.style.left = 'auto'; menu.style.right = '10px'; menu.style.top = '44px';
    menu.hidden = false;
  }

  /* 「全部」两段式：第一次点只把按钮改成确认文案，3 秒没再点就收回。
     其余三个时间段点了就删——它们范围明确，误点的代价也小。 */
  function pickRange(range) {
    if (range === 'all') {
      if (st.arm !== 'all') {
        armAll();
        return;
      }
      send({ act: 'clear', range: 'all' });
      closeMenu();
      return;
    }
    send({ act: 'clear', range: range });
    closeMenu();
  }

  function armAll() {
    st.arm = 'all';
    var btn = ui.menu.querySelector('[data-range="all"]');
    if (btn) { btn.textContent = '\u518d\u70b9\u4e00\u6b21\u786e\u8ba4\u6e05\u7a7a'; }
    clearTimeout(armTimer);
    armTimer = setTimeout(function () {
      st.arm = '';
      if (ui && ui.menu) {
        var again = ui.menu.querySelector('[data-range="all"]');
        if (again) { again.textContent = '\u5168\u90e8\u5386\u53f2'; }
      }
    }, ARM_MS);
  }

  function closeMenu() {
    if (ui) { ui.menu.hidden = true; clear(ui.menu); }
    if (st) { st.arm = ''; }
    clearTimeout(armTimer);
  }

  function onDocDown(e) {
    if (!host || host.style.display === 'none') { return; }
    var path = e.composedPath ? e.composedPath() : [];
    if (path.indexOf(host) >= 0) { return; }
    dismiss();
  }

  function onDocKey(e) {
    if (!host || host.style.display === 'none' || e.key !== 'Escape') { return; }
    e.preventDefault(); e.stopPropagation();
    if (!ui.menu.hidden) { closeMenu(); return; }
    if (ui.q.value) { ui.q.value = ''; st.keyword = ''; paintList(); return; }
    dismiss();
  }

  function dismiss() {
    if (host) { host.style.display = 'none'; }
    if (ui) { ui.q.value = ''; }
    if (st) { st.keyword = ''; }
    closeMenu();
    send({ act: 'close' });
  }

  /* ---------------- 宿主接口 ---------------- */

  window.__gardenHistory = {
    render: function (json) {
      var data = json;
      if (typeof data === 'string') {
        try { data = JSON.parse(data); } catch (e) { data = {}; }
      }
      data = data || {};
      if (!document.body) {
        document.addEventListener('DOMContentLoaded', function () {
          window.__gardenHistory.render(data);
        }, { once: true });
        return;
      }
      if (!host) { build(); }
      if (!st) { st = blank(); }
      st.items = data.items || [];
      st.limits = data.limits || {};
      closeMenu();
      host.style.display = 'block';
      paint();
    },
    close: function () {
      if (host) { host.style.display = 'none'; }
      if (ui) { ui.q.value = ''; }
      if (st) { st.keyword = ''; }
      closeMenu();
    },
    alive: function () { return !!host; }
  };
})();
