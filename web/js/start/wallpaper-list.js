/* 起始页背景抽屉里的「列表」这一层：画行、选中、预览、增删排、右键菜单。

   为什么单独成文件：这条链的时机是「列表变了」（点一行、拖一下、加/删一张），
   与 wallpaper.js 里那条「壁纸变了就重画」是两回事。混在一起时文件 700 行，
   改一个删除按钮要跨半个文件读上下文。

   init(ctx)：{ state, els, save, hint, applySelected, reduced }
   状态是同一个对象（引用传进来），本模块直接改 state.backgrounds / state.selected，
   wallpaper.js 那边读到的就是最新值 —— 不为「纯函数」再造一份镜像，那是另一种漂。 */

(function () {
  'use strict';

  var state = null;
  var els = null;
  var save = null;
  var hint = null;
  var applySelected = null;
  var reduced = null;
  var thumb = null;        /* DGStart.wallpaperThumb，视频行封面 */
  var busy = false;

  function init(ctx) {
    state = ctx.state;
    els = ctx.els;
    save = ctx.save;
    hint = ctx.hint;
    applySelected = ctx.applySelected;
    reduced = ctx.reduced;
    thumb = window.DGStart.wallpaperThumb || null;
  }

  function indexOf(file) {
    for (var i = 0; i < state.backgrounds.length; i++) {
      if (state.backgrounds[i].file === file) return i;
    }
    return -1;
  }

  function selected() { return state.backgrounds[state.selected] || null; }

  /* ---------------- 画行 ---------------- */

  /* 序号 + 拖拽手柄：序号就是轮换顺序，悬停时换成 ⠿ 提示「这行能拖」 */
  function rowLead(index) {
    var lead = document.createElement('div');
    lead.className = 'wall-lead';
    var idx = document.createElement('span');
    idx.className = 'wall-idx';
    idx.textContent = String(index + 1);
    var grip = document.createElement('span');
    grip.className = 'wall-grip';
    grip.textContent = '⠿';
    lead.appendChild(idx);
    lead.appendChild(grip);
    return lead;
  }

  /* 视频封面异步抽帧，回来时行可能已被拖动重画——按 file 查当前那一行再填，
     不能持有旧节点引用。播放三角是 .is-video::after，盖在封面上不受影响。 */
  function fillThumb(file, url) {
    if (!url) return;
    var slots = els.list.querySelectorAll('.wall-thumb[data-file]');
    for (var i = 0; i < slots.length; i++) {
      if (slots[i].dataset.file !== file || slots[i].firstChild) continue;
      var img = document.createElement('img');
      img.src = url;
      img.alt = '';
      img.draggable = false;
      slots[i].appendChild(img);
    }
  }

  function rowThumb(item) {
    var node = document.createElement('div');
    node.className = 'wall-thumb' + (item.kind === 'video' ? ' is-video' : '');
    var src = item.kind === 'video'
      ? (thumb ? thumb.get(item.file) : null)
      : '/wallpaper/' + encodeURIComponent(item.file);
    if (src) {
      var img = document.createElement('img');
      img.src = src;
      img.alt = '';
      img.draggable = false;
      img.addEventListener('error', function () { img.hidden = true; });
      node.appendChild(img);
    } else if (item.kind === 'video' && thumb) {
      node.dataset.file = item.file;
      thumb.shoot(item.file, function (url) { fillThumb(item.file, url); });
    }
    return node;
  }

  /* 名称 + 「当前」徽章 + 一行说明（视频/图片 · 暗度 · 模糊） */
  function rowCopy(item, index, current) {
    var copy = document.createElement('div');
    copy.className = 'wall-row-copy';
    var name = document.createElement('b');
    name.textContent = item.name || item.file;
    name.title = item.file;
    if (index === current) {
      var badge = document.createElement('span');
      badge.className = 'wall-current-badge';
      badge.textContent = '当前';
      name.appendChild(badge);
    }
    var kind = document.createElement('small');
    kind.textContent = (item.kind === 'video' ? '视频' : '图片')
      + ' · 暗度 ' + Math.round(item.dim * 100) + '%'
      + (item.blur ? ' · 模糊 ' + item.blur : '');
    copy.appendChild(name);
    copy.appendChild(kind);
    return copy;
  }

  /* 行内不再放任何按钮 —— 上移 / 下移 / 删除全进右键菜单（见 menu） */
  function row(item, index, current) {
    var node = document.createElement('div');
    node.className = 'wall-row' + (index === state.selected ? ' is-selected' : '');
    node.setAttribute('role', 'button');
    node.setAttribute('tabindex', '0');
    node.setAttribute('aria-pressed', index === state.selected ? 'true' : 'false');
    node.title = '拖动排序，右键管理';
    node.setAttribute('aria-haspopup', 'true');

    node.appendChild(rowLead(index));
    node.appendChild(rowThumb(item));
    node.appendChild(rowCopy(item, index, current));
    node.addEventListener('click', function () { select(index); });
    node.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        select(index);
        return;
      }
      /* 行里没有按钮了，键盘也得能开菜单：菜单键 / Shift+F10 是系统惯例 */
      if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
        e.preventDefault();
        var box = node.getBoundingClientRect();
        openMenu(index, box.left + 18, box.top + 24);
      }
    });
    return node;
  }

  function render() {
    els.list.textContent = '';
    var current = indexOf(state.wallpaper.file);
    state.backgrounds.forEach(function (item, index) {
      els.list.appendChild(row(item, index, current));
    });
    els.count.textContent = state.backgrounds.length + ' 个背景';
    els.empty.hidden = state.backgrounds.length !== 0;
    /* 只有一行时没什么可拖的，提示留着反而像坏掉的引导 */
    if (els.tip) els.tip.hidden = state.backgrounds.length < 2;
  }

  function select(index) {
    if (index === state.selected) return;
    state.selected = index;
    render();
    sync();
    preview();
  }

  /* ---------------- 控件与预览 ---------------- */

  function sync() {
    var item = selected();
    els.dim.value = String(Math.round((item ? item.dim : state.wallpaper.dim) * 100));
    els.blur.value = String(item ? item.blur : state.wallpaper.blur);
    var ink = item ? item.ink : state.wallpaper.ink;
    var buttons = els.ink.querySelectorAll('button[data-ink]');
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].setAttribute('aria-pressed',
        buttons[i].dataset.ink === ink ? 'true' : 'false');
    }
    els.rotate.setAttribute('aria-checked', state.rotation.enabled ? 'true' : 'false');
    els.rotateMode.setAttribute('aria-disabled', state.rotation.enabled ? 'false' : 'true');
    var modes = els.rotateMode.querySelectorAll('button[data-mode]');
    for (var j = 0; j < modes.length; j++) {
      modes[j].disabled = !state.rotation.enabled;
      modes[j].setAttribute('aria-pressed',
        modes[j].dataset.mode === state.rotation.mode ? 'true' : 'false');
    }
    els.apply.disabled = !item || (state.wallpaper.file === item.file);
    els.clear.disabled = !state.wallpaper.file;
    els.dim.disabled = !item;
    els.blur.disabled = !item;
    els.add.disabled = busy;
  }

  function preview() {
    var item = selected();
    stop();
    els.previewImg.hidden = true;
    els.previewImg.removeAttribute('src');
    els.previewVideo.hidden = true;
    els.previewVideo.removeAttribute('src');
    els.previewVideo.load();
    els.previewShade.style.opacity = String(item ? item.dim : 0);
    els.previewUi.style.color = item && item.ink === 'dark' ? '#20232a' : '#fff';
    els.previewName.textContent = item ? (item.name || item.file) : '未选择背景';
    els.previewKind.textContent = item
      ? (item.kind === 'video' ? '视频预览' : '图片预览')
      : '纯色背景';
    if (!item) return;
    var src = '/wallpaper/' + encodeURIComponent(item.file);
    if (item.kind === 'video') {
      els.previewVideo.hidden = false;
      els.previewVideo.src = src;
    } else {
      els.previewImg.hidden = false;
      els.previewImg.src = src;
    }
    syncPreview();
  }

  function syncPreview() {
    var v = els.previewVideo;
    var show = !v.hidden && !!v.getAttribute('src');
    els.previewPlay.hidden = !show;
    els.previewPlay.textContent = v.paused ? '播放预览' : '暂停预览';
  }

  function playPreview() {
    var v = els.previewVideo;
    if (!v.getAttribute('src') || v.hidden || els.pop.hidden) return;
    if (document.hidden || (reduced && reduced.matches)) { v.pause(); return; }
    var p = v.play();
    if (p && p.then) p.then(syncPreview).catch(function () {});
  }

  function stop() {
    els.previewVideo.pause();
    syncPreview();
  }

  /* ---------------- 增 / 删 / 排 ---------------- */

  /* 上传与转码进度在 wallpaper-upload.js；这里只负责逐项排队、并入列表并保存。 */
  function mergeAdded(added, failed) {
    if (!added.length) {
      hint(failed.length ? failed[0].message : '上传失败');
      return null;
    }
    state.backgrounds = state.backgrounds.concat(added);
    state.selected = state.backgrounds.length - 1;
    return save({ backgrounds: state.backgrounds }, '已添加 ' + added.length + ' 个背景')
      .then(function () {
        if (failed.length) {
          hint('已添加 ' + added.length + ' 个背景，'
            + failed.length + ' 个上传失败：' + failed[0].name);
        }
      });
  }

  function add(files) {
    if (!files || !files.length || busy) return;
    if (state.backgrounds.length + files.length > 30) {
      hint('背景最多 30 个');
      return;
    }
    busy = true;
    sync();
    var mod = window.DGStart.wallpaperUpload;
    var tasks = Array.prototype.slice.call(files).map(function (file) { return mod.task(file); });
    var anyVideo = tasks.some(function (t) { return t.video; });
    hint(anyVideo ? '上传中，视频会自动转成 1080p…' : '上传中…');
    var added = [];
    var failed = [];
    var chain = Promise.resolve();
    tasks.forEach(function (t, idx) {
      chain = chain.then(function () {
        if (tasks.length > 1) hint('正在处理 ' + (idx + 1) + '/' + tasks.length + '：' + t.name);
        return t.run().then(function (data) {
          t.finish();
          added.push({
            id: data.file, file: data.file, kind: data.kind, name: t.name,
            dim: state.wallpaper.dim, blur: state.wallpaper.blur, ink: state.wallpaper.ink
          });
        }).catch(function (err) {
          var message = (err && err.message) || '上传失败';
          t.fail(message);
          failed.push({ name: t.name, message: message });
        });
      });
    });
    chain.then(function () {
      return mergeAdded(added, failed);
    }).catch(function (err) {
      hint(err.message || '上传失败');
    }).then(function () {
      tasks.forEach(function (t) { t.remove(); });
      busy = false;
      sync();
    });
  }

  /* silent：右键菜单自己已经做过两段式确认（先变成「再点一次删除」），
     这里就不再叠一个系统 confirm —— 两次确认会让人以为点错了。 */
  function remove(index, silent) {
    var item = state.backgrounds[index];
    if (!item) return;
    if (!silent && !confirm('删除背景“' + (item.name || item.file) + '”？')) return;
    var wasCurrent = state.wallpaper.file === item.file;
    state.backgrounds.splice(index, 1);
    if (state.selected === index) state.selected = -1;
    else if (state.selected > index) state.selected--;
    var next = state.backgrounds[Math.min(index, state.backgrounds.length - 1)];
    var patch = { backgrounds: state.backgrounds };
    if (wasCurrent) {
      patch.wallpaper = next ? {
        file: next.file, kind: next.kind, dim: next.dim,
        blur: next.blur, ink: next.ink
      } : { file: '', kind: 'none', dim: state.wallpaper.dim,
            blur: state.wallpaper.blur, ink: state.wallpaper.ink };
    }
    save(patch, wasCurrent ? '已删除，当前背景已切换' : '已删除背景');
  }

  function move(index, delta) {
    var target = index + delta;
    if (target < 0 || target >= state.backgrounds.length) return;
    var item = state.backgrounds.splice(index, 1)[0];
    state.backgrounds.splice(target, 0, item);
    if (state.selected === index) state.selected = target;
    else if (state.selected === target) state.selected = index;
    save({ backgrounds: state.backgrounds }, '已调整顺序');
  }

  /* 拖动落点：from 是原索引，final 是「先把这行抽走、再插入的位置」（手势模块已换算）。
     选中项按对象身份跟着走 —— 直接平移 state.selected 会在两个方向上各错一格。 */
  function reorder(from, final) {
    if (from === final || from < 0 || !state.backgrounds[from]) return;
    var sel = selected();
    var moved = state.backgrounds.splice(from, 1)[0];
    state.backgrounds.splice(final, 0, moved);
    state.selected = sel ? state.backgrounds.indexOf(sel) : -1;
    save({ backgrounds: state.backgrounds }, '已调整顺序');
  }

  /* ---------------- 右键菜单 ---------------- */

  /* 菜单是对着「这一行」的快照：动作一律按文件回查索引，不用打开菜单时记下的
     下标 —— 中途重画过也不会作用到别的行上。 */
  function menu(index) {
    var item = state.backgrounds[index];
    if (!item) return [];
    var file = item.file;
    var at = function () { return indexOf(file); };
    var isCurrent = state.wallpaper.file === file;
    return [
      { label: isCurrent ? '已是当前背景' : '设为当前', disabled: isCurrent,
        run: function () {
          var i = at();
          if (i < 0) return;
          state.selected = i;
          applySelected();
        } },
      { sep: true },
      { label: '上移', disabled: index === 0,
        run: function () { var i = at(); if (i > 0) move(i, -1); } },
      { label: '下移', disabled: index === state.backgrounds.length - 1,
        run: function () { var i = at(); if (i >= 0 && i < state.backgrounds.length - 1) move(i, 1); } },
      { sep: true },
      { label: '删除', danger: true,
        run: function () { var i = at(); if (i >= 0) remove(i, true); } }
    ];
  }

  function onMenu(e) {
    var hit = e.target.closest ? e.target.closest('.wall-row') : null;
    if (!hit || !els.list.contains(hit)) return;   // 列表空白处留原生菜单
    var rows = Array.prototype.slice.call(els.list.querySelectorAll('.wall-row'));
    e.preventDefault();
    e.stopPropagation();      // 起始页 document 上的空白菜单（menu.js）别再走一遍
    openMenu(rows.indexOf(hit), e.clientX, e.clientY);
  }

  /* 右键与键盘（Shift+F10 / 菜单键）共用的入口：菜单是对着「某一行」的快照 */
  function openMenu(index, x, y) {
    if (index < 0) return;
    var m = window.DGStart && window.DGStart.menu;
    if (!m) return;
    var items = menu(index);
    if (items.length) m.open(items, x, y);
  }

  window.DGStart = window.DGStart || {};
  window.DGStart.wallpaperList = {
    init: init, render: render, select: select, sync: sync,
    preview: preview, syncPreview: syncPreview,
    playPreview: playPreview, stop: stop,
    add: add, remove: remove, move: move, reorder: reorder,
    menu: menu, onMenu: onMenu, openMenu: openMenu,
    indexOf: indexOf, selected: selected
  };
})();
