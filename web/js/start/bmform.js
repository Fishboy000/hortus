/* 起始页收藏面板的表单层：新增 / 编辑 / 新建文件夹 / 重命名文件夹。

   面板（bookmarks.js）负责数据与写请求，这里只做一张表单：
   1. 新增 / 编辑：名称、网址、文件夹（落点用文件夹 id，根目录 = 空串）；
   2. 新建 / 重命名文件夹：只填文件夹名；
   3. 删除放在表单里，**点两次才算数**（起始页没有 confirm 模态框，
      与 keynav 的 nav-ask 同一套纪律）；
   4. 保存的返回值 / 错误由面板决定，这里只提供 hint 通道与关闭。

   表单是一层盖在面板上的卡片，不新开窗口；Esc 先关表单再关面板。 */

(function (G) {
  'use strict';

  var F = G.DGStart && G.DGStart.bmfolder;
  var TITLES = {
    add: '新增收藏', edit: '编辑收藏',
    folderAdd: '新建文件夹', folderRename: '重命名文件夹'
  };
  var ARM_MS = 2200;

  var els = null;
  var ctx = null;
  var armed = false;
  var armTimer = 0;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function field(label, input) {
    var wrap = el('label', 'bm-field');
    wrap.appendChild(el('span', 'bm-field-label', label));
    wrap.appendChild(input);
    return wrap;
  }

  function build(panel) {
    if (els) return els;
    els = cardOf(panel);
    wire(els);
    return els;
  }

  function cardOf(panel) {
    var box = el('div', 'bm-form');
    box.hidden = true;
    var card = el('div', 'bm-form-card');
    var title = el('h3', 'bm-form-title');
    var name = el('input', 'bm-input');
    name.type = 'text';
    name.spellcheck = false;
    name.autocomplete = 'off';
    var url = el('input', 'bm-input');
    url.type = 'text';
    url.spellcheck = false;
    url.autocomplete = 'off';
    url.placeholder = 'https://…';
    var folder = el('select', 'bm-input');
    var nameRow = field('名称', name);
    var urlRow = field('网址', url);
    var folderRow = field('文件夹', folder);
    var foot = el('div', 'bm-form-foot');
    var save = el('button', 'bm-primary', '保存');
    save.type = 'button';
    var cancel = el('button', 'bm-ghost', '取消');
    cancel.type = 'button';
    var remove = el('button', 'bm-danger', '删除');
    remove.type = 'button';
    remove.hidden = true;
    var hint = el('p', 'bm-form-hint');
    hint.hidden = true;

    foot.appendChild(save);
    foot.appendChild(cancel);
    foot.appendChild(remove);
    card.appendChild(title);
    card.appendChild(nameRow);
    card.appendChild(urlRow);
    card.appendChild(folderRow);
    card.appendChild(foot);
    card.appendChild(hint);
    box.appendChild(card);
    panel.appendChild(box);
    return { box: box, title: title, name: name, url: url, folder: folder,
      nameRow: nameRow, urlRow: urlRow, folderRow: folderRow,
      save: save, cancel: cancel, remove: remove, hint: hint };
  }

  function wire(e) {
    e.save.addEventListener('click', submit);
    e.cancel.addEventListener('click', close);
    e.remove.addEventListener('click', armRemove);
    e.box.addEventListener('click', function (ev) { if (ev.target === e.box) close(); });
    e.box.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') { ev.stopPropagation(); close(); }
      else if (ev.key === 'Enter' && ev.target.tagName === 'INPUT') {
        ev.preventDefault();
        submit();
      }
    });
  }

  function open(opt) {
    if (!els) return;
    ctx = opt || {};
    var mode = ctx.mode || 'add';
    var item = ctx.item || {};
    var folder = ctx.folder || {};
    els.title.textContent = TITLES[mode] || TITLES.add;
    els.urlRow.hidden = mode !== 'add' && mode !== 'edit';
    els.folderRow.hidden = mode !== 'add' && mode !== 'edit';
    els.name.value = mode === 'folderRename' ? (folder.name || '') : (item.name || '');
    els.url.value = item.url || '';
    els.url.readOnly = mode === 'edit';   // 地址是身份，改了也不会生效，别让人白改
    els.name.placeholder = mode === 'folderAdd' || mode === 'folderRename'
      ? '文件夹名' : '站点名称';
    paintFolders(currentFolder(mode));
    els.remove.hidden = mode !== 'edit' && mode !== 'folderRename';
    resetArm();
    hint('');
    els.box.hidden = false;
    var first = els.nameRow.hidden ? els.folder : els.name;
    setTimeout(function () { try { first.focus(); first.select && first.select(); } catch (e) { /* 假 DOM */ } }, 0);
  }

  /* 编辑时条目来自浏览态（树节点没有 folderId）或搜索结果（带 folderId，
     根层是空串）：前者按当前所在文件夹，后者必须尊重空串，否则根层条目
     会被当成「当前文件夹里的」，一保存就搬了家。 */
  function currentFolder(mode) {
    if (mode === 'add') return ctx.folderId || '';
    var item = ctx.item || {};
    return item.folderId != null ? item.folderId : (ctx.folderId || '');
  }

  function paintFolders(current) {
    els.folder.innerHTML = '';
    (F ? F.folderOptions(ctx.tree) : [{ id: '', path: '根目录' }]).forEach(function (row) {
      var option = document.createElement('option');
      option.value = row.id;
      option.textContent = row.path;
      els.folder.appendChild(option);
    });
    els.folder.value = current || '';
  }

  function values() {
    return { name: els.name.value.trim(), url: els.url.value.trim(),
      folder: els.folder.value || '' };
  }

  function problem(mode, got) {
    if (mode === 'folderAdd' || mode === 'folderRename') {
      return got.name ? '' : '文件夹名不能为空';
    }
    if (!got.name) return '名称不能为空';
    if (!/^https?:\/\//i.test(got.url)) return '网址要以 http:// 或 https:// 开头';
    return '';
  }

  function submit() {
    if (!ctx || !ctx.onSave || els.save.disabled) return;
    var mode = ctx.mode || 'add';
    var got = values();
    var bad = problem(mode, got);
    if (bad) { hint(bad); return; }
    els.save.disabled = true;
    hint('');
    Promise.resolve(ctx.onSave(got, mode)).catch(function (err) {
      hint((err && err.message) || '保存失败，稍后再试');
    }).then(function () { els.save.disabled = false; });
  }

  /* 删除两段式：第一次只把按钮换成确认，2.2 秒内再点才真删。 */
  function armRemove() {
    if (armed) {
      resetArm();
      if (ctx && ctx.onDelete) {
        els.remove.disabled = true;
        Promise.resolve(ctx.onDelete()).catch(function (err) {
          hint((err && err.message) || '删除失败，稍后再试');
        }).then(function () { els.remove.disabled = false; });
      }
      return;
    }
    armed = true;
    els.remove.textContent = '再点一次删除';
    els.remove.classList.add('arm');
    clearTimeout(armTimer);
    armTimer = setTimeout(resetArm, ARM_MS);
  }

  function resetArm() {
    clearTimeout(armTimer);
    armTimer = 0;
    armed = false;
    if (!els) return;
    els.remove.textContent = '删除';
    els.remove.classList.remove('arm');
  }

  function hint(text) {
    if (!els) return;
    els.hint.textContent = text || '';
    els.hint.hidden = !text;
  }

  function close() {
    if (!els) return;
    els.box.hidden = true;
    resetArm();
    hint('');
    ctx = null;
  }

  function isOpen() {
    return !!(els && !els.box.hidden);
  }

  G.DGStart = G.DGStart || {};
  G.DGStart.bmform = { build: build, open: open, close: close, isOpen: isOpen, hint: hint };
})(window);
