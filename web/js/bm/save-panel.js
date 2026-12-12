/* 「收藏至」浮层：画在**网页内部**的那一层（星标 #bFav 的面板）。

   与收藏夹浮层（bm/panel.js）同一套做法、同一条桥：宿主（app/platform/browser_bm_page.py）
   把本文件注入网页，面板是 shadow DOM 里的小卡片，网页几何一动不动。压层会让网页
   整块消失（用户报的「点收藏按钮，网页挤空白」），让位会把网页挤窄，两条都不对。

   分工不变：这里只画 + 收集，保存 / 移除 / 去管理页全是 `reportFav(json)` 交回
   应用页（web/js/components/browser-fav.js），乐观更新与竞态都还在那边。
*/

(function () {
  if (window.__gardenFav) { return; }
  var CSS = __BM_CSS__;

  var host = null, root = null, ui = null;
  var st = null;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) { n.className = cls; }
    if (text !== undefined && text !== null) { n.textContent = text; }
    return n;
  }

  function clear(n) { while (n && n.firstChild) { n.removeChild(n.firstChild); } }

  function send(msg) {
    try { if (window.reportFav) { window.reportFav(JSON.stringify(msg)); } } catch (e) {}
  }

  function mount() {
    host = document.createElement('div');
    host.setAttribute('data-garden-fav', '1');
    var s = host.style;
    s.position = 'fixed'; s.top = '8px'; s.right = '8px';
    s.width = '320px'; s.zIndex = '2147483647'; s.display = 'none';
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
    var wrap = el('div', 'fwrap');
    var head = el('div', 'fhead');
    head.appendChild(el('span', 'ftitle', '收藏至'));
    var x = el('button', 'b', '\u00d7');
    x.type = 'button'; x.setAttribute('data-act', 'close'); x.title = '关闭（Esc）';
    head.appendChild(x);
    wrap.appendChild(head);

    var body = el('div', 'fbody');
    var label = el('label', 'flabel');
    label.appendChild(el('span', '', '名称'));
    var name = el('input', 'fname');
    name.type = 'text'; name.maxLength = 80; name.spellcheck = false;
    label.appendChild(name);
    body.appendChild(label);
    body.appendChild(el('div', 'fsub', ''));
    var folders = el('div', 'ffolders');
    body.appendChild(folders);
    wrap.appendChild(body);

    var foot = el('div', 'ffoot');
    var rm = el('button', 'frm', '移除收藏');
    rm.type = 'button'; rm.setAttribute('data-act', 'remove');
    var mg = el('button', 'fmg', '收藏夹…');
    mg.type = 'button'; mg.setAttribute('data-act', 'manage');
    var ok = el('button', 'fok', '完成');
    ok.type = 'button'; ok.setAttribute('data-act', 'save');
    foot.appendChild(rm); foot.appendChild(mg); foot.appendChild(ok);
    wrap.appendChild(foot);
    root.appendChild(wrap);

    ui = { wrap: wrap, title: wrap.querySelector('.ftitle'), name: name,
           sub: wrap.querySelector('.fsub'), folders: folders,
           rm: rm, ok: ok };
    wrap.addEventListener('click', onClick, true);
    wrap.addEventListener('mousedown', function (e) { e.stopPropagation(); }, true);
    wrap.addEventListener('keydown', onKey, true);
    document.addEventListener('mousedown', onDocDown, true);
  }

  /* ---------------- 画 ---------------- */

  function paintFolders() {
    clear(ui.folders);
    (st.folders || []).forEach(function (row) {
      var on = !st.newGroup && st.group === row.group;
      var b = el('button', 'frow' + (on ? ' on' : ''));
      b.type = 'button';
      b.setAttribute('data-g', row.group);
      b.appendChild(el('span', 'fgn', row.group || '未分组'));
      if (row.count) { b.appendChild(el('span', 'fcount', String(row.count))); }
      ui.folders.appendChild(b);
    });
    var add = el('button', 'frow fadd' + (st.newGroup ? ' on' : ''));
    add.type = 'button';
    add.setAttribute('data-new', '1');
    add.appendChild(el('span', 'fgn', st.newGroup ? '新文件夹名' : '新建文件夹'));
    ui.folders.appendChild(add);
    if (st.newGroup) {
      var box = el('div', 'fnew');
      var input = el('input', 'fnewinput');
      input.type = 'text'; input.maxLength = 24; input.placeholder = '最多 24 字';
      input.value = st.newName || '';
      box.appendChild(input);
      ui.folders.appendChild(box);
      input.focus();
      ui.newInput = input;
    } else {
      ui.newInput = null;
    }
  }

  function paint() {
    ui.title.textContent = st.hit ? '已收藏' : '收藏至';
    ui.name.value = st.name || '';
    ui.sub.textContent = st.hit
      ? '这一页已经在收藏夹里：可以换文件夹、改名，或把它移除'
      : '选一个文件夹；也可以新建一个，或直接存到「未分组」';
    ui.rm.hidden = !st.hit;
    ui.ok.textContent = st.hit ? '保存修改' : '完成';
    paintFolders();
  }

  /* ---------------- 交互 ---------------- */

  function onClick(e) {
    var t = e.target;
    if (!t || !t.closest) { return; }
    var act = t.closest('[data-act]');
    if (act) {
      var kind = act.getAttribute('data-act');
      if (kind === 'close') { closeLocal(); send({ act: 'close' }); }
      else if (kind === 'remove') { closeLocal(); send({ act: 'remove' }); }
      else if (kind === 'manage') { closeLocal(); send({ act: 'manage' }); }
      else if (kind === 'save') { save(); }
      return;
    }
    var add = t.closest('[data-new]');
    if (add) {
      st.newGroup = true;
      st.newName = '';
      paintFolders();
      return;
    }
    var row = t.closest('[data-g]');
    if (row) {
      st.group = row.getAttribute('data-g') || '';
      st.newGroup = false;
      paintFolders();
    }
  }

  function onKey(e) {
    if (e.key === 'Escape') {
      e.preventDefault(); e.stopPropagation();
      closeLocal(); send({ act: 'close' });
      return;
    }
    if (e.key !== 'Enter' || e.isComposing) { return; }   // 中文输入法回车是选字
    e.preventDefault();
    save();
  }

  function save() {
    var name = String(ui.name.value || '').trim();
    var group = st.group;
    if (st.newGroup && ui.newInput) {
      group = String(ui.newInput.value || '').trim().slice(0, 24);
    }
    closeLocal();
    send({ act: 'save', name: name, group: group });
  }

  function onDocDown(e) {
    if (!host || host.style.display === 'none') { return; }
    var path = e.composedPath ? e.composedPath() : [];
    if (path.indexOf(host) >= 0) { return; }
    closeLocal();
    send({ act: 'close' });
  }

  function closeLocal() {
    if (host) { host.style.display = 'none'; }
  }

  /* ---------------- 宿主接口 ---------------- */

  window.__gardenFav = {
    open: function (json) {
      var data = json;
      if (typeof data === 'string') {
        try { data = JSON.parse(data); } catch (e) { data = {}; }
      }
      data = data || {};
      if (!document.body) {
        document.addEventListener('DOMContentLoaded', function () { window.__gardenFav.open(json); },
          { once: true });
        return;
      }
      if (!host) { build(); }
      /* 已经亮着 = 这一下是「再点一次星」，收起。判断只能在网页里做：应用页那边要靠
         桥消息才知道面板关了，慢的那几十毫秒里它还以为开着——那就是以前「点两下才有
         反应」的来源。这里 host.style.display 是同一份真相，同步、不会漂。 */
      if (host.style.display !== 'none') {
        closeLocal();
        send({ act: 'close' });
        return;
      }
      st = { url: data.url || '', name: data.name || '', group: data.group || '',
             hit: !!data.hit, folders: data.folders || [], newGroup: false, newName: '' };
      var s = host.style;
      if (data.top >= 0) { s.top = Math.round(data.top) + 'px'; }
      if (data.right >= 0) { s.right = Math.round(data.right) + 'px'; }
      paint();
      s.display = 'block';
      ui.name.focus();
    },
    close: function () { if (host) { host.style.display = 'none'; } },
    alive: function () { return !!host; }
  };
})();
