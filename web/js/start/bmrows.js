/* 起始页收藏面板的行渲染：面包屑、文件夹行、站点行、行尾「⋯」。

   只负责画 DOM，不碰数据与请求：进文件夹 / 打开菜单 / 拖拽都通过传入的
   回调转给 bookmarks.js。拆出来的直接原因是 bookmarks.js 贴到 400 行红线，
   而这块恰好是「纯粹的界面长相」，与数据口径（bmfolder.js）分得开。 */

(function (G) {
  'use strict';

  var F = G.DGStart && G.DGStart.bmfolder;

  function initial(name) {
    var text = String(name || '').trim();
    return text ? text.charAt(0).toUpperCase() : '?';
  }

  function hostOf(url) {
    try {
      return new URL(url).hostname.replace(/^www\./, '');
    } catch (e) {
      return url;
    }
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  /* opt: { current, onGo(id), drop(node, id) } */
  function crumb(label, opt) {
    var o = opt || {};
    if (o.current) return el('span', 'bm-crumb bm-crumb-on', label);
    var btn = el('button', 'bm-crumb', label);
    btn.type = 'button';
    btn.addEventListener('click', function () { if (o.onGo) o.onGo(); });
    if (o.drop) o.drop(btn);
    return btn;
  }

  /* opt: { onEnter(), onMore(), drop(node) } */
  function folderRow(node, opt) {
    var o = opt || {};
    var row = el('div', 'bm-folder bm-entry');
    row.dataset.folder = node.id;
    row.setAttribute('role', 'button');
    row.setAttribute('tabindex', '0');
    row.appendChild(el('span', 'bm-fico', '▤'));
    var text = el('span', 'bm-text');
    text.appendChild(el('span', 'bm-name', node.name));
    text.appendChild(el('span', 'bm-host', F.count(node) + ' 个收藏'));
    row.appendChild(text);

    row.addEventListener('click', function () { if (o.onEnter) o.onEnter(); });
    row.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        if (o.onEnter) o.onEnter();
      }
    });
    if (o.drop) o.drop(row);
    return row;
  }

  /* 条目「打开」交回宿主：内置浏览器里 `<a target=_blank>` 可能被 WebView2 当成
     新窗口请求，开出独立浏览器窗口。有桥时显式走 reportBm（应用页 → hostOpen →
     新标签）；没有桥（普通浏览器打开起始页）返回 false，保留 `<a>` 原生行为。 */
  function openViaHost(url) {
    if (!url || typeof window.reportBm !== 'function') return false;
    try {
      window.reportBm(JSON.stringify({ act: 'open', url: url }));
      return true;
    } catch (e) {
      return false;
    }
  }

  /* opt: { onMore(), onDragStart(row, e), onDragEnd(row) }；showPath = 搜索结果 */
  function itemRow(item, showPath, opt) {
    var o = opt || {};
    var row = el('div', 'bm-row bm-entry');
    row.setAttribute('tabindex', '-1');
    row.setAttribute('draggable', 'true');
    row.dataset.url = item.url;

    var link = el('a', 'bm-item');
    link.href = item.url;
    link.title = item.url;
    link.target = '_blank';           // 与图标盘一致：新标签打开，起始页常驻
    link.rel = 'noopener';

    var route = function (e) {
      if (e.defaultPrevented) { return; }
      if (e.type === 'auxclick' ? e.button !== 1 : e.button !== 0) { return; }
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) { return; }
      if (!openViaHost(item.url)) { return; }
      e.preventDefault();
      e.stopPropagation();
    };
    link.addEventListener('click', route, true);
    link.addEventListener('auxclick', route, true);

    var ico = el('span', 'bm-ico', initial(item.name));
    var img = new Image();
    img.alt = '';
    img.onload = function () {
      ico.textContent = '';
      ico.appendChild(img);
    };
    img.src = '/icon/fetch?u=' + encodeURIComponent(item.url);
    link.appendChild(ico);

    var text = el('span', 'bm-text');
    text.appendChild(el('span', 'bm-name', item.name));
    text.appendChild(el('span', 'bm-host',
      showPath ? (item.folderId ? item.path : hostOf(item.url)) : hostOf(item.url)));
    link.appendChild(text);
    row.appendChild(link);

    row.addEventListener('dragstart', function (e) {
      if (o.onDragStart) o.onDragStart(row, e);
    });
    row.addEventListener('dragend', function () {
      if (o.onDragEnd) o.onDragEnd(row);
    });
    return row;
  }

  G.DGStart = G.DGStart || {};
  G.DGStart.bmrows = { initial: initial, hostOf: hostOf, crumb: crumb,
    folderRow: folderRow, itemRow: itemRow };
})(window);
