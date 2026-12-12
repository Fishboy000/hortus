/* 「插件管理」浮层：与收藏夹 / 「收藏至」同一套做法——画在**网页内部**的 shadow DOM。

   为什么不能再用应用页的 ctxmenuDialog：内置网页是铺在 browser-stage 上的原生
   WebView2，应用页弹层要先把网页压下去（overlayHold）才看得见，用户看到的是
   「打开插件管理，浏览器页面整块消失」。宿主（app/platform/browser_bm_page.py）
   把本文件注入网页，工具栏只发 hostPlugins()，状态从宿主推下来、开关动作
   reportPlugin 交回应用页执行。

   2026-11-25 改成 Edge 插件管理器的列表形制：一行一个插件，右侧三点常驻
   （hover 才亮），点开是「启用 / 禁用」「在工具栏显示 / 隐藏」两项。插件的
   enabled / shown 两种偏好只由应用页 localStorage 持有，这里只画和收集。
*/
(function () {
  if (window.__gardenPlugin) { return; }
  var CSS = __BM_CSS__;

  var host = null, root = null, ui = null, st = null;
  /* 顶栏翻译图标右键的语种菜单也画在网页里：应用页 DOM 盖不过原生 WebView2，
     压层又会让整块网页变空白。单独挂一个不吃鼠标的浮层，只有菜单本身接事件，
     网页照常看/滚；语种按钮复用下面同一份 paintLangs，口径不会分叉。 */
  var floatHost = null, floatMenu = null, floatLangs = null;
  /* 翻译是插件条目之一；它的右键菜单里放语种，和顶栏翻译插件图标共用同一份
     langs / currentLang（由应用页 plugin-mgr 随状态推下来），选完都走同一动作。 */
  var IDS = ['translate', 'ndm'];
  var NAMES = {
    translate: '网页翻译（内置）',
    ndm: 'Neat Download Manager 扩展'
  };

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (text !== undefined && text !== null) { n.textContent = text; }
    return n;
  }

  function send(msg) {
    try { if (window.reportPlugin) { window.reportPlugin(JSON.stringify(msg)); } } catch (e) {}
  }

  /* 面板与顶栏语种浮层共用同一套配色变量，别抄两份（漏一份按钮就裸奔成白块）。 */
  function applyVars(node) {
    var s = node.style;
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
  }

  /* 同一份 bm-panel.css 要喂两个 shadow root：面板本体 + 顶栏语种浮层。 */
  function adoptCss(shadow) {
    try {
      var sheet = new CSSStyleSheet();
      sheet.replaceSync(CSS);
      shadow.adoptedStyleSheets = [sheet];
    } catch (e) {
      var style = document.createElement('style');
      style.textContent = CSS;
      shadow.appendChild(style);
    }
  }

  function mount() {
    host = document.createElement('div');
    host.setAttribute('data-garden-plugin', '1');
    var s = host.style;
    s.position = 'fixed'; s.top = '8px'; s.right = '8px';
    s.width = '380px'; s.zIndex = '2147483647'; s.display = 'none';
    applyVars(host);
    root = host.attachShadow({ mode: 'open' });
    adoptCss(root);
    (document.body || document.documentElement).appendChild(host);
  }

  function menuButton(id, act) {
    var b = el('button', 'mi', '');
    b.type = 'button';
    b.setAttribute('data-act', act);
    b.setAttribute('data-id', id);
    return b;
  }

  function row(id) {
    var box = el('div', 'pl-row');
    box.setAttribute('data-id', id);
    var mark = el('span', 'pl-mark', id === 'ndm' ? 'NDM' : '译');
    if (id === 'ndm') { mark.setAttribute('data-ndm-mark', '1'); }
    var main = el('div', 'pl-main');
    var name = el('div', 'pl-name', NAMES[id]);
    var desc = el('div', 'pl-desc', '');
    var pill = el('span', 'pl-pill', '');
    main.appendChild(name);
    main.appendChild(desc);
    var dots = el('button', 'pl-more', '\u00b7\u00b7\u00b7');
    dots.type = 'button';
    dots.title = '管理插件';
    dots.setAttribute('data-act', 'menu');
    dots.setAttribute('data-id', id);
    var menu = el('div', 'pl-menu');
    menu.hidden = true;
    var toggle = menuButton(id, 'toggle');
    var show = menuButton(id, 'show');
    menu.appendChild(toggle);
    menu.appendChild(show);
    var langs = null;
    if (id === 'translate') {
      /* 翻译条目专用：语种清单贴在这一行（与顶栏图标右键菜单同一份数据）。
         用 .pl-langs 容器随菜单显隐，不在没开菜单时就铺一长串语种。 */
      var sep = el('div', 'mi-sep');
      menu.appendChild(sep);
      var cap = el('div', 'mi-cap', '目标语种');
      menu.appendChild(cap);
      langs = el('div', 'pl-langs');
      menu.appendChild(langs);
    }
    box.appendChild(mark);
    box.appendChild(main);
    box.appendChild(pill);
    box.appendChild(dots);
    box.appendChild(menu);
    /* 右键这一行 = 打开同一份菜单（与顶栏翻译图标右键同一口径） */
    box.addEventListener('contextmenu', function (e) {
      if (id !== 'translate') return;
      e.preventDefault();
      closeMenus(id);
      ui[id].menu.hidden = false;
      placeMenu(ui[id].menu, e);
    });
    ui[id] = { box: box, desc: desc, pill: pill, menu: menu, toggle: toggle,
               show: show, langs: langs };
    return box;
  }

  /* 右键菜单贴鼠标，夹进浮层；复用一份定位口径，别让菜单跑出面板。 */
  function placeMenu(menu, e) {
    var hostRect = host.getBoundingClientRect();
    var x = Math.max(6, Math.min(e.clientX - hostRect.left, 380 - 160));
    var y = Math.max(6, e.clientY - hostRect.top);
    menu.style.left = x + 'px';
    menu.style.top = y + 'px';
    menu.style.right = 'auto';
  }

  function build() {
    mount();
    ui = {};
    var wrap = el('div', 'fwrap');
    var head = el('div', 'fhead');
    head.appendChild(el('span', 'ftitle', '插件管理'));
    var x = el('button', 'b', '\u00d7');
    x.type = 'button'; x.setAttribute('data-act', 'close'); x.title = '关闭（Esc）';
    head.appendChild(x);
    wrap.appendChild(head);
    var body = el('div', 'fbody pl-list');
    IDS.forEach(function (id) { body.appendChild(row(id)); });
    wrap.appendChild(body);
    var foot = el('div', 'ffoot');
    var ok = el('button', 'fok', '完成');
    ok.type = 'button'; ok.setAttribute('data-act', 'close');
    foot.appendChild(ok);
    wrap.appendChild(foot);
    root.appendChild(wrap);
    wrap.addEventListener('click', onClick, true);
    wrap.addEventListener('mousedown', function (e) { e.stopPropagation(); }, true);
    wrap.addEventListener('keydown', onKey, true);
    document.addEventListener('mousedown', onDocDown, true);

    /* 顶栏右键的语种浮层：铺满网页但不吃鼠标，只有菜单本体接事件。
       ★ 必须自带 shadow root + 同一份 CSS + 同一套 --bm-* 变量：普通 DOM 吃不到
       面板 adoptedStyleSheets 的样式，按钮会裸奔成截图里那种白底小方块。 */
    floatHost = el('div', 'pl-float');
    floatHost.setAttribute('data-garden-plugin-float', '1');
    floatHost.style.cssText = 'position:fixed;inset:0;z-index:2147483647;pointer-events:none';
    applyVars(floatHost);
    var floatRoot = floatHost.attachShadow({ mode: 'open' });
    adoptCss(floatRoot);
    floatMenu = el('div', 'pl-menu');
    floatMenu.hidden = true;
    floatMenu.style.cssText =
      'position:absolute;left:0;top:0;right:auto;pointer-events:auto';
    floatMenu.appendChild(el('div', 'mi-cap', '目标语种'));
    floatLangs = el('div', 'pl-langs');
    floatMenu.appendChild(floatLangs);
    floatRoot.appendChild(floatMenu);
    /* 监听挂在 shadow root 上：事件委托的 closest 要能命中菜单里的按钮。 */
    floatRoot.addEventListener('click', onClick, false);
    floatMenu.addEventListener('mousedown', function (e) { e.stopPropagation(); }, true);
    (document.body || document.documentElement).appendChild(floatHost);
  }

  /* 缺省值按「插件默认启用、不钉在工具栏」走，不能让缺字段把整行画成停用。 */
  function prefsOf(data) {
    var p = (data && data.prefs) || {};
    var t = p.translate || {}, n = p.ndm || {};
    return {
      translate: {
        enabled: typeof t.enabled === 'boolean' ? t.enabled : false,
        shown: typeof t.shown === 'boolean' ? t.shown : true
      },
      ndm: {
        enabled: typeof n.enabled === 'boolean' ? n.enabled : true,
        shown: !!n.shown
      }
    };
  }

  function description(id, pref) {
    if (id === 'translate') {
      return pref.enabled
        ? '已开启：当前标签的网页会翻成目标语种，新页面自动翻。右键图标可换语种。'
        : '已停用：点工具栏的翻译图标开启；目标语种在右键菜单里改。';
    }
    var ndm = (st && st.ndm) || {};
    if (!ndm.found) { return '未在 Edge 中找到该扩展。安装并启用后重启应用即可接入。'; }
    return pref.enabled
      ? '已接入 Edge 中的扩展（v' + (ndm.version || '?') + '），网页里的媒体/附件气泡由它提供。'
      : '已停用：扩展不再嗅探或发送下载，普通下载由 WebView2 原生处理。';
  }

  function paint() {
    var prefs = prefsOf(st);
    IDS.forEach(function (id) {
      var u = ui[id], pref = prefs[id];
      u.box.classList.toggle('off', !pref.enabled);
      u.desc.textContent = description(id, pref);
      u.pill.textContent = id === 'ndm'
        ? (((st && st.ndm) || {}).found ? '已接入' : '未找到')
        : (pref.enabled ? '已启用' : '已停用');
      u.pill.classList.toggle('ok', pref.enabled);
      u.toggle.textContent = pref.enabled ? '禁用插件' : '启用插件';
      u.show.textContent = pref.shown ? '从工具栏隐藏' : '在工具栏显示';
      u.toggle.disabled = id === 'ndm' && !((st && st.ndm) || {}).found;
      if (id === 'ndm') {
        // NDM 插件行：把文字 mark 换成扩展自带图标（后端下发 data URL）
        var mark = u.box.querySelector('[data-ndm-mark="1"]');
        var icon = st && st.ndm_icon;
        if (mark && icon && !mark.querySelector('img')) {
          mark.textContent = '';
          var img = document.createElement('img');
          img.src = icon;
          img.alt = '';
          img.style.cssText = 'width:18px;height:18px;object-fit:contain;border-radius:4px;display:block';
          mark.appendChild(img);
        }
      }
      if (id === 'translate' && u.langs) {
        paintLangs(u.langs, pref.enabled);
        /* 顶栏右键那个浮层开着时也要跟着刷新打勾（宿主推状态会走到这里）。 */
        if (floatMenu && !floatMenu.hidden && floatLangs) {
          paintLangs(floatLangs, pref.enabled);
        }
      }
    });
  }

  /* 语种清单与当前语种都从应用页状态里取（plugin-mgr 下发），不在这里另抄一份。
     选中项加 .on（打勾）；「当前」是渲染那一刻的快照，菜单每次重画都重建。 */
  function paintLangs(box, enabled) {
    var langs = (st && st.langs) || [];
    var cur = (st && st.currentLang) || '';
    while (box.firstChild) { box.removeChild(box.firstChild); }
    if (!langs.length) {
      box.appendChild(el('div', 'mi-cap', '（语种列表未就绪）'));
      return;
    }
    langs.forEach(function (pair) {
      var code = pair[0], label = pair[1];
      var b = el('button', 'mi lang' + (code === cur ? ' on' : ''), label);
      b.type = 'button';
      b.setAttribute('data-act', 'lang');
      b.setAttribute('data-id', 'translate');
      b.setAttribute('data-code', code);
      box.appendChild(b);
    });
  }

  function closeMenus(except) {
    IDS.forEach(function (id) {
      if (id !== except && ui[id]) { ui[id].menu.hidden = true; }
    });
    if (floatMenu) { floatMenu.hidden = true; }
  }

  function anyMenuOpen() {
    return IDS.some(function (id) { return ui && ui[id] && !ui[id].menu.hidden; });
  }

  function onClick(e) {
    var btn = e.target && e.target.closest ? e.target.closest('[data-act]') : null;
    if (!btn) { closeMenus(); return; }
    var act = btn.getAttribute('data-act'), id = btn.getAttribute('data-id');
    if (act === 'close') { close(true); return; }
    if (!ui[id]) { return; }
    if (act === 'menu') {
      var open = ui[id].menu.hidden;
      closeMenus(id);
      /* 三点走 CSS 的 top/right：清掉右键可能留下的内联定位 */
      ui[id].menu.style.left = '';
      ui[id].menu.style.top = '';
      ui[id].menu.style.right = '';
      ui[id].menu.hidden = !open;
      return;
    }
    if (act === 'lang') {
      /* 语种选择：与顶栏图标右键菜单同一落点（插件层收到后交 browsertab.setLang）。
         菜单是「当前快照」——选完就收，避免语言已切、菜单还亮着旧勾。 */
      send({ act: 'lang', id: id, code: btn.getAttribute('data-code') });
      closeMenus();
      return;
    }
    if (btn.disabled) { return; }
    var pref = prefsOf(st)[id];
    var value = act === 'toggle' ? !pref.enabled : !pref.shown;
    send({ act: act, id: id, on: value });
    closeMenus();
    st = st || {};
    st.prefs = prefsOf(st);
    st.prefs[id][act === 'toggle' ? 'enabled' : 'shown'] = value;
    paint();
  }

  function onKey(e) {
    if (e.key !== 'Escape') { return; }
    e.preventDefault(); e.stopPropagation();
    if (floatMenu && !floatMenu.hidden) { floatMenu.hidden = true; return; }
    if (!host || host.style.display === 'none') { return; }
    if (anyMenuOpen()) { closeMenus(); return; }
    close(true);
  }

  function onDocDown(e) {
    var path = e.composedPath ? e.composedPath() : [];
    if (floatHost && path.indexOf(floatHost) >= 0) { return; }
    /* 浮层菜单开着时，点网页其它地方只收菜单，别顺手把面板也关了。 */
    if (floatMenu && !floatMenu.hidden) { floatMenu.hidden = true; return; }
    if (!host || host.style.display === 'none') { return; }
    if (path.indexOf(host) >= 0) { return; }
    close(true);
  }

  function close(report) {
    if (host) { host.style.display = 'none'; }
    closeMenus();
    if (report) { send({ act: 'close' }); }
  }

  function parse(data) {
    if (typeof data === 'string') {
      try { return JSON.parse(data); } catch (e) { return {}; }
    }
    return data || {};
  }

  /* ---------------- 宿主接口 ---------------- */
  window.__gardenPlugin = {
    open: function (json) {
      var data = parse(json);
      if (!document.body) {
        document.addEventListener('DOMContentLoaded', function () {
          window.__gardenPlugin.open(json);
        }, { once: true });
        return;
      }
      if (!host) { build(); }
      st = data;
      paint();
      host.style.display = 'block';
    },
    state: function (json) {
      /* 面板还没建也要存：顶栏右键首启时 menuAt 直接要用这份语种清单。 */
      st = parse(json);
      if (!host) { return; }
      paint();
    },
    close: function () { close(false); },
    alive: function () { return !!host; },
    /* 顶栏翻译图标右键：贴鼠标弹语种菜单。菜单本体复用同一份 paintLangs /
       onClick，选完照旧 reportPlugin 回应用页，不另立一套口径。 */
    menuAt: function (x, y) {
      if (!document.body) {
        document.addEventListener('DOMContentLoaded', function () {
          window.__gardenPlugin.menuAt(x, y);
        }, { once: true });
        return;
      }
      if (!host) { build(); }
      if (!st || !floatMenu) { return; }
      closeMenus();
      paintLangs(floatLangs, prefsOf(st).translate.enabled);
      floatMenu.hidden = false;
      floatMenu.style.left = Math.max(4, Number(x) || 0) + 'px';
      floatMenu.style.top = Math.max(4, Number(y) || 0) + 'px';
      floatMenu.style.right = 'auto';
    }
  };
})();
