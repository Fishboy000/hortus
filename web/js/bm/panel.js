/* 收藏夹浮层：画在**网页内部**的那一层（不再是应用页 DOM 弹层）。

   为什么画进网页：内置网页是铺在 browser-stage 上的原生 WebView2，应用页 DOM 永远
   盖不过它——压层会让网页整块消失、让位会把网页挤窄，两条路用户都不接受。宿主
   （app/platform/browser_bm_page.py）把它和 web/js/bm/model.js 拼成一段注入到网页，
   于是「面板浮在网页上、网页一点不动」才成立。

   它在网页的 shadow DOM 里跑，所以：样式一律走 shadow（见 css/bm-panel.css）、事件
   一律 stopPropagation（不许回流给网页脚本）、数据由应用页推下来（口径用 model.js，
   不在这里复制一份）、所有动作 reportBm(json) 交回宿主执行。
*/
(function () {
  if (window.__gardenBm) { return; }

  var M = window.DGbm && window.DGbm.model;   // 口径层由宿主先拼在前面
  if (!M) { return; }
  var CSS = __BM_CSS__;                       // 宿主注入时替换成 css/bm-panel.css 的内容
  var host = null, root = null, ui = null, st = null;

  function blank() {
    return { items: [], groups: [], scope: { mode: 'all', name: '' }, keyword: '', arm: null, form: null };
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (text !== undefined && text !== null) { n.textContent = text; }
    return n;
  }

  function clear(n) { while (n && n.firstChild) { n.removeChild(n.firstChild); } }

  function send(msg) {
    try { if (window.reportBm) { window.reportBm(JSON.stringify(msg)); } } catch (e) {}
  }

  function hostOf(url) {
    try { return new URL(url).hostname.replace(/^www\./, ''); } catch (e) { return String(url || ''); }
  }
  function initial(name, url) { return (String(name || url || '?').trim().charAt(0) || '?').toUpperCase(); }

  /* 浮层外壳：一块 fixed 的 shadow host。位置与尺寸写死在 style 上（内联样式不受
    网页 CSP 约束），配色走自定义属性，样式表塞进 shadow root。 */
  function mount() {
    host = document.createElement('div');
    host.setAttribute('data-garden-bm', '1');   // 宿主 / 冒烟脚本靠它找这块浮层
    var s = host.style;
    s.position = 'fixed'; s.top = '8px'; s.right = '8px';
    s.width = '400px'; s.height = 'min(560px, calc(100vh - 16px))';
    s.zIndex = '2147483647'; s.display = 'none';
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

    /* open 而不是 closed：宿主窗口调试与冒烟测试要看得到里面（网页拿不到 profit，
       但这是本地软件，可测性优先） */
    root = host.attachShadow({ mode: 'open' });
    try {
      var sheet = new CSSStyleSheet();
      sheet.replaceSync(CSS);
      root.adoptedStyleSheets = [sheet];
    } catch (e) {                       // 老内核兜底：CSP 严格时可能被拦，面板仍可用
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
    head.appendChild(el('span', 'title', '收藏夹'));
    var q = el('input', 'q');
    q.type = 'search'; q.placeholder = '搜索收藏'; q.spellcheck = false;
    head.appendChild(q);
    var add = el('button', 'b', '+');
    add.type = 'button'; add.setAttribute('data-act', 'group'); add.title = '新建分组';
    var x = el('button', 'b', '\u00d7');
    x.type = 'button'; x.setAttribute('data-act', 'close'); x.title = '关闭（Esc）';
    head.appendChild(add); head.appendChild(x);
    wrap.appendChild(head);
    var tabs = el('div', 'tabs'); wrap.appendChild(tabs);
    var list = el('div', 'list'); wrap.appendChild(list);
    var empty = el('div', 'empty'); empty.hidden = true; wrap.appendChild(empty);
    var menu = el('div', 'menu'); menu.hidden = true; wrap.appendChild(menu);
    var card = el('div', 'card'); card.hidden = true; wrap.appendChild(card);
    root.appendChild(wrap);

    ui = { wrap: wrap, q: q, tabs: tabs, list: list, empty: empty, menu: menu, card: card };
    /* 面板里的一切都不许回流给网页：网页的全局点击/快捷键监听会被它误触发 */
    wrap.addEventListener('click', onClick, true);
    wrap.addEventListener('mousedown', function (e) { e.stopPropagation(); }, true);
    wrap.addEventListener('contextmenu', onCtx, true);
    q.addEventListener('input', function () { st.keyword = q.value; paintList(); });
    q.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && q.value) { e.stopPropagation(); q.value = ''; st.keyword = ''; paintList(); }
    });
    document.addEventListener('mousedown', onDocDown, true);
    document.addEventListener('keydown', onDocKey, true);
  }

  /* ---------------- 画 ---------------- */

  function paint() { if (!ui) { return; } paintTabs(); paintList(); }

  function paintTabs() {
    clear(ui.tabs);
    M.sideRows(st.groups, st.items).forEach(function (row) {
      var on = st.scope.mode === row.mode && st.scope.name === row.name;
      var b = el('button', 'tab' + (on ? ' on' : ''));
      b.type = 'button';
      b.setAttribute('data-mode', row.mode);
      b.setAttribute('data-name', row.name);
      b.appendChild(el('span', '', row.label));
      b.appendChild(el('span', 'n', String(row.count)));
      ui.tabs.appendChild(b);
    });
  }

  function paintList() {
    var shown = M.visible(st.items, st.scope, st.keyword, 'recent');
    if (window.DGbm.hover) { window.DGbm.hover.reset(ui.list, '.row'); }
    else { clear(ui.list); }
    ui.list.hidden = shown.length === 0;
    ui.empty.hidden = shown.length > 0;
    if (!shown.length) {
      ui.empty.textContent = st.keyword ? '没有匹配的收藏'
        : (st.scope.mode === 'none' ? '未分组还没有收藏' : '还没有收藏，点工具栏星标收下这一页');
      return;
    }
    shown.forEach(function (item) { ui.list.appendChild(rowEl(item)); });
  }

  function rowEl(item) {
    var row = el('div', 'row');
    row.setAttribute('data-id', item.id);
    row.title = (item.name || '') + '\n' + (item.url || '');
    row.appendChild(el('span', 'fav', initial(item.name, item.url)));
    var main = el('div', 'main');
    main.appendChild(el('div', 'name', item.name || item.url));
    main.appendChild(el('div', 'host', hostOf(item.url)));
    row.appendChild(main);
    return row;
  }

  /* ---------------- 交互 ---------------- */

  function itemOf(id) {
    for (var i = 0; i < st.items.length; i += 1) {
      if (String(st.items[i].id) === String(id)) { return st.items[i]; }
    }
    return null;
  }

  function openItem(id) {
    var item = itemOf(id);
    if (!item || !/^https?:\/\//i.test(item.url || '')) { return; }
    /* 不用 window.open：WebView2 会把新窗口请求交给系统，开出独立浏览器窗口。
       交回宿主（应用页再转 hostOpen），由内置浏览器老老实实新开一个标签。 */
    send({ act: 'open', url: item.url });
    dismiss();                          // 一次点击完成「打开 + 收窗」（高频动作）
  }

  function onClick(e) {
    var t = e.target;
    if (!t || !t.closest) { return; }
    var act = t.closest('[data-act]');
    if (act) {
      var kind = act.getAttribute('data-act');
      if (kind === 'close') { dismiss(); }
      else if (kind === 'group') { groupForm(); }
      return;
    }
    var mi = t.closest('.mi');
    if (mi) { runMenu(mi); return; }
    var fb = t.closest('[data-f]');
    if (fb) { runForm(fb.getAttribute('data-f')); return; }
    var tab = t.closest('.tab');
    if (tab) {
      st.scope = { mode: tab.getAttribute('data-mode'), name: tab.getAttribute('data-name') || '' };
      paint();
      return;
    }
    var row = t.closest('.row');
    if (row) { openItem(row.getAttribute('data-id')); }
  }

  function onCtx(e) {
    var row = e.target && e.target.closest ? e.target.closest('.row') : null;
    if (!row) { return; }
    e.preventDefault();
    e.stopPropagation();
    openMenu(itemOf(row.getAttribute('data-id')), e);
  }

  function onDocDown(e) {
    if (!host || host.style.display === 'none') { return; }
    var path = e.composedPath ? e.composedPath() : [];
    if (path.indexOf(host) >= 0) { return; }
    dismiss();
  }

  function onDocKey(e) {
    if (!host || host.style.display === 'none' || e.key !== 'Escape') { return; }
    e.preventDefault();
    e.stopPropagation();
    if (!ui.menu.hidden || !ui.card.hidden) { closeLayer(); return; }   // 先收上层
    dismiss();
  }

  /* 两种「关」不许混：closeLayer 只收菜单/卡片（写完重推数据时面板要留着），
     dismiss 才是整块收起并上报宿主。 */
  function closeLayer() {
    if (ui) {
      ui.menu.hidden = true; ui.card.hidden = true;
      clear(ui.menu); clear(ui.card);
    }
    if (st) { st.arm = null; st.form = null; }
  }

  function dismiss() {
    if (host) { host.style.display = 'none'; }
    if (ui && ui.q) { ui.q.value = ''; }
    if (st) { st.keyword = ''; }
    closeLayer();
    send({ act: 'close' });
  }

  /* ---------------- 宿主接口 ---------------- */

  window.__gardenBm = {
    open: function () {
      if (!document.body) {
        document.addEventListener('DOMContentLoaded', function () { window.__gardenBm.open(); }, { once: true });
        return;
      }
      if (!host) { build(); }
      if (!st) { st = blank(); }
      host.style.display = 'block';
      paint();
    },
    render: function (json) {
      var data = json;
      if (typeof data === 'string') {
        try { data = JSON.parse(data); } catch (e) { data = {}; }
      }
      data = data || {};
      if (!st) { st = blank(); }
      st.items = data.items || [];
      st.groups = data.groups || [];
      /* 应用页只推 items/groups：页签停在哪儿由面板自己记，分组被删就地退回全部 */
      st.scope = M.resolveScope(st.groups, st.items, data.scope || st.scope);
      if (!data.keepLayer) { closeLayer(); }
      window.__gardenBm.open();
      paint();
    },
    close: function () {
      if (host) { host.style.display = 'none'; }
      closeLayer();
    },
    alive: function () { return !!host; }
  };

  /* 行菜单与表单（panel-form.js）必须插在**这个闭包里**：它们要读写 st / ui / send。
     宿主（app/platform/browser_bm_page.py）把源码原样替换到下面这一行，拆文件只是
     为了各自的体量红线，运行期仍是一段脚本。 */
__BM_FORM__
})();
