/* 起始页收藏夹：文件夹浏览 / 搜索 / 管理。口径在 bmfolder，表单 bmform、行 bmrows、
   移动选择器 bmmove；这里只留 DOM 接线与写请求，全走专用接口不整份写回（与星标
   同开时整份写会互相覆盖）。删除两段式（起始页没有 confirm）；loaded 闸门防误写。 */

(function () {
  'use strict';

  var F = window.DGStart.bmfolder;
  var M = window.DGStart.bmmenu;
  var form = window.DGStart.bmform;
  var R = window.DGStart.bmrows;
  var MV = window.DGStart.bmmove;
  if (!F || !form || !R || !MV) {
    if (window.console) console.warn('[bookmarks] bmfolder / bmform / bmrows / bmmove 未加载');
    return;
  }

  var api = window.DGStart.api;
  var els = {};
  var tree = [];
  var view = '';                  // 当前文件夹 id，'' = 根层
  var keyword = '';
  var loaded = false;
  var busy = false;
  var nav = null;                 // keynav 实例：重画后要清掉旧光标
  var dragUrl = '';
  var noteTimer = 0;

  function $(id) { return document.getElementById(id); }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function open() {
    form.close(); MV.close();
    els.scrim.hidden = false;
    els.panel.hidden = false;
    window.DGStart.bmhover.hide(els.list);
    document.body.classList.add('bm-open');   // 让图标盘的键盘导航让位
    els.btn.setAttribute('aria-expanded', 'true');
    els.search.value = '';
    keyword = '';
    els.search.focus();
    load();                                   // 每次打开都重读：别的窗口可能刚改过
  }

  function close() {
    form.close(); MV.close();
    els.panel.hidden = true;
    els.scrim.hidden = true;
    document.body.classList.remove('bm-open');
    els.btn.setAttribute('aria-expanded', 'false');
    if (nav) nav.clear();
  }

  function toggle() {
    if (els.panel.hidden) open();
    else close();
  }

  function note(text, bad) {
    if (!els.note) return;
    els.note.textContent = text || '';
    els.note.hidden = !text;
    els.note.classList.toggle('bad', !!bad);
    clearTimeout(noteTimer);
    if (text) noteTimer = setTimeout(function () { note(''); }, 3200);
  }

  function paintGate() {
    if (els.add) els.add.disabled = !loaded || busy;
    if (els.folder) els.folder.disabled = !loaded || busy;
  }

  function load() {
    return api('startpage_get', {}).then(function (data) {
      tree = (data && data.bookmarks) || [];
      loaded = true;
      view = F.resolveView(tree, view);
      paintGate();
      render();
    }).catch(function () {
      loaded = false;
      paintGate();
      render();
      note('收藏读取失败，稍后再试', true);
    });
  }

  /* 写请求统一出入口：一次只发一笔；成功后重读整棵树，失败把错误交回表单。 */
  function run(promise) {
    if (busy) return Promise.reject(new Error('正在保存，稍等一下'));
    busy = true;
    paintGate();
    return promise.then(function (data) {
      return load().then(function () { return data; });
    }).then(function (data) {
      busy = false;
      paintGate();
      return data;
    }, function (err) {
      busy = false;
      paintGate();
      throw err;
    });
  }

  function render() {
    paintCrumbs();
    window.DGStart.bmhover.reset(els.list);
    if (nav) nav.clear();           // 旧光标指着的节点已经被换掉
    var rows = keyword ? searchRows() : browseRows();
    if (!rows.length) {
      els.list.appendChild(el('p', 'bm-empty', emptyText()));
      return;
    }
    rows.forEach(function (row) { els.list.appendChild(row); });
  }

  function emptyText() {
    if (!loaded) return '收藏读取失败，稍后再试';
    if (keyword) return '没有匹配的收藏';
    if (view) return '这个文件夹还是空的';
    return '还没有收藏，点右上角 ＋ 添加';
  }

  function paintCrumbs() {
    els.crumbs.hidden = !!keyword;
    els.crumbs.innerHTML = '';
    if (keyword) return;
    els.crumbs.appendChild(R.crumb('全部收藏', { current: !view,
      onGo: goRoot, drop: function (node) { bindDrop(node, ''); } }));
    F.breadcrumb(tree, view).forEach(function (one, i, all) {
      els.crumbs.appendChild(el('span', 'bm-sep', '›'));
      els.crumbs.appendChild(R.crumb(one.name, {
        current: i === all.length - 1,
        onGo: function () { go(one.id); },
        drop: function (node) { bindDrop(node, one.id); }
      }));
    });
  }

  function goRoot() { go(''); }

  function go(id) {
    keyword = '';
    els.search.value = '';
    view = id;
    render();
  }

  function browseRows() {
    var out = [];
    var nodes = F.childrenOf(tree, view);
    nodes.forEach(function (node) {
      if (F.isFolder(node)) {
        out.push(R.folderRow(node, {
          onEnter: function () { go(node.id); },
          drop: function (row) { bindDrop(row, node.id); }
        }));
      }
    });
    nodes.forEach(function (node) {
      if (!F.isFolder(node)) out.push(itemRow(node, false));
    });
    return out;
  }

  function searchRows() {
    return F.search(tree, keyword).map(function (item) {
      return itemRow(item, true);
    });
  }

  function itemRow(item, showPath) {
    return R.itemRow(item, showPath, {
      onDragStart: function (row, e) {
        dragUrl = item.url;
        if (e.dataTransfer) {
          e.dataTransfer.effectAllowed = 'move';
          e.dataTransfer.setData('text/plain', item.url);
        }
        row.classList.add('dragging');
      },
      onDragEnd: function (row) {
        dragUrl = '';
        row.classList.remove('dragging');
      }
    });
  }

  /* 拖到文件夹行 / 面包屑上 = 移动那一条。 */
  function bindDrop(node, folderId) {
    node.addEventListener('dragover', function (e) {
      if (!dragUrl) return;
      e.preventDefault();
      node.classList.add('drop-on');
    });
    node.addEventListener('dragleave', function () {
      node.classList.remove('drop-on');
    });
    node.addEventListener('drop', function (e) {
      e.preventDefault();
      node.classList.remove('drop-on');
      var url = dragUrl || (e.dataTransfer && e.dataTransfer.getData('text/plain'));
      if (!url) return;
      moveTo(url, folderId);
    });
  }

  function parentOf(folderId) {
    var chain = F.breadcrumb(tree, folderId);
    return chain.length > 1 ? chain[chain.length - 2].id : '';
  }

  function saveItem(item, got, mode) {
    var payload = { name: got.name, url: got.url, folder: got.folder };
    var call = mode === 'add'
      ? api('startpage_bookmark_add', payload)
      : api('startpage_bookmark_update', {
        url: item.url, name: got.name, folder: got.folder
      });
    return run(call).then(function (data) {
      form.close();
      if (mode === 'add') {
        note(data && data.duplicate ? '这个网址已经在收藏夹里了' : '已添加');
        return;
      }
      // updated=false：没改动（item 还在）或另一窗口刚删（item 为 null）
      if (!data || data.item == null) note('这条收藏已经不在了', true);
      else note(data.updated === false ? '没有改动' : '已保存');
    });
  }

  function removeItem(item) {
    return run(api('startpage_bookmark_remove', { url: item.url })).then(function () {
      form.close();
      note('已删除');
    });
  }

  /* 同层重名后端会静默合并，面板得说出来，否则只看到「已重命名」而文件夹不见了。 */
  function siblingNamed(node, name) {
    return F.childrenOf(tree, parentOf(node.id)).some(function (one) {
      return F.isFolder(one) && one.id !== node.id && one.name === name;
    });
  }

  function saveFolder(node, got, mode) {
    var name = F.folderName(got.name);
    if (!name) return Promise.reject(new Error('文件夹名不能为空'));
    var params = mode === 'folderAdd'
      ? { op: 'folder_add', name: name }
      : { op: 'folder_rename', folder: node.id, to: name };
    var merged = mode === 'folderRename' && siblingNamed(node, name);
    return run(api('startpage_bookmark_batch', params)).then(function (data) {
      form.close();
      if (mode !== 'folderAdd') {
        note(merged ? '同层已有同名文件夹，已合并' : '已重命名');
      } else if (data && data.changed === 0) {
        note('同名文件夹已经存在');
      } else {
        note(view ? '已新建文件夹（在根目录）' : '已新建文件夹');
      }
    });
  }

  function removeFolder(node) {
    var back = parentOf(node.id);
    return run(api('startpage_bookmark_batch', { op: 'folder_remove', folder: node.id }))
      .then(function () {
        view = back;
        form.close();
        note('已删除文件夹及其中的收藏');
        render();
      });
  }

  /* 移动的公共壳：发 batch 写 + 报结果，失败带后端原因；同层由后端回 changed=0，免前端预检。 */
  function batchMove(params, done) {
    note('移动中…');
    run(api('startpage_bookmark_batch', params)).then(function () {
      if (done) done(); else note('已移动');
    }).catch(function (err) { note((err && err.message) || '移动失败', true); });
  }

  function moveTo(url, folderId) { batchMove({ op: 'move', urls: [url], folder: folderId }); }

  /* 文件夹连同收藏一起搬（to 空串 = 根层；后端挡成环/超深/同名）；成功后回根层。 */
  function moveFolder(node, to) {
    batchMove({ op: 'folder_move', folder: node.id, to: to }, function () {
      view = ''; form.close(); note('已移动文件夹'); render(); });
  }

  function openItemForm(item) {
    form.open({
      mode: item ? 'edit' : 'add',
      tree: tree,
      item: item || {},
      folderId: view,
      onSave: function (got, mode) { return saveItem(item || {}, got, mode); },
      onDelete: item ? function () { return removeItem(item); } : null
    });
  }

  function openFolderForm(node) {
    form.open({
      mode: node ? 'folderRename' : 'folderAdd',
      tree: tree,
      folder: node || {},
      onSave: function (got, mode) { return saveFolder(node || {}, got, mode); },
      onDelete: node ? function () { return removeFolder(node); } : null
    });
    if (!node && view) form.hint('新文件夹会建在「全部收藏」根层');
  }

  function bindKeys() {
    var keynav = window.DGStart.keynav;
    if (!keynav || !els.list) return;
    nav = keynav.bind({
      root: els.list,
      item: '.bm-entry',
      cls: 'nav-on',
      askCls: 'nav-ask',
      active: function () { return !els.panel.hidden && !form.isOpen() && !MV.isOpen(); },
      from: '#bm-search',
      deletable: function (row) { return !!row.dataset.url; },
      onOpen: function (row) {
        var link = row.querySelector('a.bm-item');
        if (link) link.click();
        else if (row.dataset.folder) go(row.dataset.folder);   // 文件夹行：回车 = 进入
      },
      onDelete: function (row) {
        run(api('startpage_bookmark_remove', { url: row.dataset.url }))
          .then(function () { note('已删除'); }, function (err) {
            note((err && err.message) || '删除失败', true); });
      }
    });
  }

  function bind() {
    els.btn.addEventListener('click', function (e) { e.stopPropagation(); toggle(); });
    els.scrim.addEventListener('click', close);
    els.close.addEventListener('click', close);
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape' || els.panel.hidden) return;
      // 选择器自己会在 box 内 stopPropagation；焦点落到不可聚焦的行上时到不了它，这里兜底
      if (MV.isOpen()) MV.close();
      else if (form.isOpen()) form.close();
      else close();
    });
    els.search.addEventListener('input', function () {
      keyword = els.search.value.trim(); render();
    });
    if (els.add) els.add.addEventListener('click', function () { openItemForm(null); });
    if (els.folder) els.folder.addEventListener('click', function () { openFolderForm(null); });
  }

  function boot() {
    els = {
      btn: $('bm-btn'), scrim: $('bm-scrim'), panel: $('bm-panel'),
      search: $('bm-search'), list: $('bm-list'), crumbs: $('bm-crumbs'),
      note: $('bm-note'), add: $('bm-add'), folder: $('bm-folder'),
      close: $('bm-close')
    };
    if (!els.panel || !els.list) return;
    form.build(els.panel);
    MV.build(els.panel);
    if (window.DGStart.menu && M) {
      window.DGStart.menu.setEntryMenu(M.factory({
        tree: function () { return tree; },
        folder: function (id) { return F.folderOf(tree, id); },
        renameFolder: openFolderForm, removeFolder: removeFolder,
        moveFolder: function (node) { MV.fromBookmark({ F: F, tree: tree,
          kind: 'folder', node: node, parent: parentOf(node.id),
          onPick: function (to) { moveFolder(node, to); } }); },
        editItem: openItemForm,
        moveItem: function (item, at) { MV.fromBookmark({ F: F, tree: tree,
          kind: 'item', node: item, parent: at,
          onPick: function (to) { moveTo(item.url, to); } }); },
        removeItem: removeItem
      }));
    }
    bind();
    bindKeys();
    paintGate();
    load();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
