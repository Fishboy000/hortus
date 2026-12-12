/* 起始页收藏的「移动…」选择器：一个吸顶搜索框 + 一棵可折叠的目标树。
   对齐应用页 components/ctxmenu-move.js 的口径，但不复用它的壳：起始页是
   独立文档，没有 G.store / G.api / G.ctxmenuDialog，弹层是盖在 bm-panel 上的卡片。

   纯函数（descendantIds / keepSet / visibleRows）挂 module.exports，Node 直接测；
   DOM 那一半要真元素，走 tools/_bm_move.js 假 DOM 冒烟。

   禁选口径与后端 bookmark_ops.folder_move / move 一致：源文件夹自身与它的后代
   不可选、当前所在文件夹不可选（根目录同理），禁选行仍列出来但置灰写原因；
   网址移动没有后代，只禁当前所在文件夹。id=null 表示根目录。 */

(function (G, isNode) {
  'use strict';

  /* 文件夹节点的直接子文件夹，网址节点没有 children（不参与树） */
  function folders(nodes) {
    return (nodes || []).filter(function (n) { return n && n.type === 'folder'; });
  }

  function findFolder(tree, id) {
    var want = String(id || '');
    var hit = null;
    if (!want) return hit;
    (function walk(nodes) {
      folders(nodes).forEach(function (node) {
        if (hit) return;
        if (node.id === want) hit = node;
        else walk(node.children || []);
      });
    })(tree || []);
    return hit;
  }

  /* 自身后代的 id（不含自己）：只用来禁选，不参与提交 */
  function descendantIds(tree, id) {
    var out = [];
    (function walk(nodes) {
      folders(nodes).forEach(function (node) {
        out.push(node.id);
        walk(node.children || []);
      });
    })((findFolder(tree, id) || {}).children || []);
    return out;
  }

  /* 搜索命中 + 整条祖先链：命中项的父亲不命中也要留，否则那行没有路径可循 */
  function keepSet(tree, q) {
    var key = String(q || '').toLowerCase();
    var keep = {};
    (function walk(nodes) {
      var any = false;
      folders(nodes).forEach(function (node) {
        var self = String(node.name || '').toLowerCase().indexOf(key) >= 0;
        var kid = walk(node.children || []);
        if (self || kid) { keep[node.id] = true; any = true; }
      });
      return any;
    })(tree || []);
    return keep;
  }

  /* bmfolder.folderMoveTargets 的 disabled 列表 → 禁选映射（含逐条原因）。
     与后端 folder_move 同口径：自己 / 后代 / 当前父层 / 会超 DEPTH_MAX。
     根目录目标在列表里是空串，选择器里对应 id=null 的根行，所以两边都写。 */
  function bannedFromTargets(targets, sourceId, parentId) {
    var list = targets || [];
    var src = null;
    list.forEach(function (t) { if (t.id === sourceId) src = t; });
    var prefix = src ? String(src.path || '') + ' / ' : '';
    var out = {};
    list.forEach(function (t) {
      if (!t.disabled) return;
      var why = t.id === sourceId ? '不能移动到自身'
        : (t.id === (parentId || '') ? (t.id ? '已在此处' : '已在此处')
        : (prefix && String(t.path || '').indexOf(prefix) === 0
          ? '不能移动到自己的子级' : '移到此处会超过最大层级'));
      out[t.id] = why;
      if (!t.id) out[''] = why;
    });
    return out;
  }

  /* 一行能否选中及原因。root 用 id=null 表示，current 为空串表示当前在根层。
     banned 可带原因字符串：外部（folderMoveTargets）算好的禁选走这里。 */
  function rowState(id, opts) {
    var ban = opts.banned && (opts.banned[id] || (id === null ? opts.banned[''] : null));
    if (id === null) {
      if (ban) return { off: true, why: typeof ban === 'string' ? ban : (opts.currentText || '已在此处') };
      return opts.current ? { off: false, why: '' }
        : { off: true, why: opts.currentText || '已在此处' };
    }
    if (id === opts.current) return { off: true, why: opts.currentText || '已在此处' };
    if (ban) return { off: true, why: (typeof ban === 'string' && ban) || '不能移动到自身或自己的子级' };
    return { off: false, why: '' };
  }

  /* 把树按「展开状态 / 搜索命中」扁平化成可见行，顺带算好禁选。
     opts: {banned:对象, current:字符串, query:字符串, expanded:对象,
            allowRoot:布尔, rootLabel, currentText}
     返回 [{id,name,depth,kids,expanded,off,why,isRoot}]，搜索时全部展开。 */
  function visibleRows(tree, opts) {
    var o = opts || {};
    var q = String(o.query || '').toLowerCase();
    var keep = q ? keepSet(tree, q) : null;
    var rows = [];
    var withRoot = o.allowRoot !== false;
    if (withRoot) {
      var rs = rowState(null, o);
      rows.push({ id: null, name: o.rootLabel || '根目录', depth: 0,
        kids: 0, expanded: false, off: rs.off, why: rs.why, isRoot: true });
    }
    (function walk(nodes, depth) {
      folders(nodes).forEach(function (node) {
        if (keep && !keep[node.id]) return;
        var kids = folders(node.children || []);
        var open = !!q || !!(o.expanded && o.expanded[node.id]);
        var st = rowState(node.id, o);
        rows.push({ id: node.id, name: node.name, depth: depth,
          kids: kids.length, expanded: open, off: st.off, why: st.why, isRoot: false });
        if (kids.length && open) walk(kids, depth + 1);
      });
    })(tree || [], withRoot ? 1 : 0);
    return rows;
  }

  var pure = {
    folders: folders, findFolder: findFolder, descendantIds: descendantIds,
    keepSet: keepSet, rowState: rowState, visibleRows: visibleRows,
    bannedFromTargets: bannedFromTargets,
    build: build, open: open, close: close, isOpen: isOpen, fromBookmark: fromBookmark
  };
  if (isNode) { module.exports = pure; }
  if (G) { G.DGStart = G.DGStart || {}; G.DGStart.bmmove = pure; }
  if (!G) { return; }

  /* ---------------- 以下只在浏览器里跑 ---------------- */

  var els = null;
  var ctx = null;
  var expanded = {};        // 展开的文件夹 id
  var picked;               // undefined = 还没选；null = 根目录；字符串 = 文件夹 id

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function cardOf(panel) {
    var box = el('div', 'bm-move');
    box.hidden = true;
    var card = el('div', 'bm-move-card');
    var title = el('h3', 'bm-move-title');
    var search = el('input', 'bm-input bm-move-search');
    search.type = 'search';
    search.placeholder = '搜索文件夹…';
    search.spellcheck = false;
    search.autocomplete = 'off';
    var list = el('div', 'bm-move-tree');
    var foot = el('div', 'bm-move-foot');
    var cancel = el('button', 'bm-ghost', '取消');
    cancel.type = 'button';
    var ok = el('button', 'bm-primary', '移动到此处');
    ok.type = 'button';
    ok.disabled = true;
    foot.appendChild(cancel);
    foot.appendChild(ok);
    card.appendChild(title);
    card.appendChild(search);
    card.appendChild(list);
    card.appendChild(foot);
    box.appendChild(card);
    panel.appendChild(box);
    return { box: box, title: title, search: search, list: list, ok: ok, cancel: cancel };
  }

  function build(panel) {
    if (els) return els;
    els = cardOf(panel);
    els.ok.addEventListener('click', submit);
    els.cancel.addEventListener('click', close);
    els.box.addEventListener('click', function (e) { if (e.target === els.box) close(); });
    els.search.addEventListener('input', function () { paint(); });
    els.box.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { e.stopPropagation(); close(); }
      else if (e.key === 'Enter' && e.target === els.search && !els.ok.disabled) {
        e.preventDefault(); submit();
      }
    });
    return els;
  }

  function open(opt) {
    if (!els) return;
    ctx = opt || {};
    expanded = {};
    picked = undefined;
    els.title.textContent = ctx.title || '移动到…';
    els.search.value = '';
    els.ok.disabled = true;
    paint();
    els.box.hidden = false;
    try { els.search.focus(); } catch (e) { /* 假 DOM */ }
  }

  function rowDom(row) {
    var line = el('div', 'bm-pick' + (row.off ? ' off' : '') + (picked === row.id ? ' on' : ''));
    line.style.paddingLeft = (8 + row.depth * 14) + 'px';
    if (row.why) line.title = row.why;
    var caret = el('span', 'bm-pc', row.kids ? (row.expanded ? '▾' : '▸') : '');
    if (row.kids) {
      caret.addEventListener('click', function (e) {
        e.stopPropagation();                 // 点箭头只折叠，不顺带选中
        if (expanded[row.id]) delete expanded[row.id];
        else expanded[row.id] = true;
        paint();
      });
    }
    line.appendChild(caret);
    line.appendChild(el('span', 'bm-pn', row.name));
    line.appendChild(el('span', 'bm-pm', row.why || (picked === row.id ? '已选' : '')));
    if (row.off) return line;
    line.addEventListener('click', function () {
      picked = row.id;
      var all = els.list.querySelectorAll('.bm-pick');
      for (var i = 0; i < all.length; i++) all[i].classList.remove('on');
      line.classList.add('on');
      els.ok.disabled = false;
      var marks = els.list.querySelectorAll('.bm-pm');
      for (var j = 0; j < marks.length; j++) marks[j].textContent = '';
      line.querySelector('.bm-pm').textContent = '已选';
    });
    return line;
  }

  function paint() {
    if (!els || !ctx) return;
    var q = els.search.value.trim();
    var banned = ctx.banned;
    if (!banned) {
      banned = {};
      var source = ctx.sourceId || '';
      if (source) {
        banned[source] = true;
        descendantIds(ctx.tree, source).forEach(function (id) { banned[id] = true; });
      }
    }
    var rows = visibleRows(ctx.tree, {
      banned: banned, current: ctx.current || '', query: q, expanded: expanded,
      allowRoot: ctx.allowRoot !== false, rootLabel: ctx.rootLabel,
      currentText: ctx.currentText
    });
    els.list.textContent = '';
    rows.forEach(function (row) { els.list.appendChild(rowDom(row)); });
    if (q && !rows.some(function (r) { return !r.isRoot; })) {
      els.list.appendChild(el('div', 'bm-move-empty', '没有匹配的文件夹'));
    }
  }

  function submit() {
    if (!ctx || !ctx.onPick || els.ok.disabled) return;
    var to = picked;
    var done = ctx.onPick;      // close() 会把 ctx 清空，回调必须先抄出来再关
    close();
    done(to);
  }

  function close() {
    if (!els) return;
    els.box.hidden = true;
    ctx = null;
    picked = undefined;
    expanded = {};
  }

  function isOpen() { return !!(els && !els.box.hidden); }

  /* 收藏面板的两种移动都走这里：build/panel 由 bookmarks.js 在 boot 里接好。
     kind='folder' 的禁选由 bmfolder.folderMoveTargets 算（成环 / 超深 / 当前父层），
     kind='item' 只禁当前所在文件夹。onPick 收到 null=根目录、字符串=文件夹 id。 */
  function fromBookmark(opt) {
    if (!els) return;
    var o = opt || {};
    var F = o.F;
    var tree = o.tree || [];
    var kind = o.kind === 'folder' ? 'folder' : 'item';
    var node = o.node || {};
    var parent = o.parent || '';
    var banned = kind === 'folder' && F
      ? bannedFromTargets(F.folderMoveTargets(tree, node.id, parent), node.id, parent)
      : null;
    open({
      title: o.title || (kind === 'folder' ? '移动文件夹' : '移动收藏'),
      tree: tree, banned: banned, current: parent,
      onPick: function (to) { if (o.onPick) o.onPick(to == null ? '' : to); }
    });
  }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
