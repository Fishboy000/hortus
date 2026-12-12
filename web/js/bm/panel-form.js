/* 收藏夹浮层的「行菜单 + 表单」：与 panel.js 拼在同一段注入脚本里（同一个闭包），
   所以这里是一段裸代码、不是独立 IIFE —— 宿主按 model.js → panel.js → 本文件的
   顺序拼接，函数声明在拼接后的作用域里提升，panel.js 的事件委托能直接调到。

   单独成文件的理由只有体量：panel.js 已经贴着 400 行红线。这里只管「菜单画什么、
   表单收什么」，所有写动作仍然是 reportBm 交回宿主，不在这里发请求。
*/
  /* ---------------- 行菜单 ---------------- */

  function menuBtn(label, opt) {
    var b = el('button', 'mi' + (opt.danger ? ' danger' : ''), label);
    b.type = 'button';
    if (opt.disabled) { b.disabled = true; }
    if (opt.m) { b.setAttribute('data-m', opt.m); }
    if (opt.g !== undefined) { b.setAttribute('data-g', opt.g); }
    return b;
  }

  function openMenu(item, ev) {
    if (!item) { return; }
    closeLayer();
    var menu = ui.menu;
    clear(menu);
    menu.setAttribute('data-id', item.id);
    st.arm = null;

    var map = { open: '打开', copy: '复制链接', edit: '编辑…' };
    ['open', 'copy', 'edit'].forEach(function (k) {
      menu.appendChild(menuBtn(map[k], { m: k }));
      if (k === 'copy') { menu.appendChild(el('div', 'sep')); }
    });
    var cur = String(item.group || '');
    var names = [{ name: '', label: '未分组' }].concat(
      M.groupNames(st.groups, st.items).map(function (n) { return { name: n, label: n }; })
    );
    names.forEach(function (g) {
      menu.appendChild(menuBtn('移动到「' + g.label + '」',
        { m: 'move', g: g.name, disabled: g.name === cur }));
    });
    menu.appendChild(el('div', 'sep'));
    menu.appendChild(menuBtn('删除收藏', { m: 'remove', danger: true }));

    menu.hidden = false;
    var box = host.getBoundingClientRect();
    var w = menu.offsetWidth || 186;
    var h = menu.offsetHeight || 200;
    var x = Math.min(ev.clientX - box.left, box.width - w - 8);
    var y = Math.min(ev.clientY - box.top, box.height - h - 8);
    menu.style.left = Math.max(6, x) + 'px';
    menu.style.top = Math.max(6, y) + 'px';
  }

  function runMenu(btn) {
    var m = btn.getAttribute('data-m');
    var id = ui.menu.getAttribute('data-id');
    var item = itemOf(id);
    if (!item) { return; }
    if (m === 'open') { openItem(item.id); return; }
    if (m === 'edit') { editForm(item); return; }
    if (m === 'move') { closeLayer(); send({ act: 'move', url: item.url, group: btn.getAttribute('data-g') || '' }); return; }
    if (m === 'copy') {
      closeLayer();
      try {
        navigator.clipboard.writeText(item.url);
        send({ act: 'toast', text: '链接已复制' });
      } catch (e) { send({ act: 'toast', text: '复制失败，请手动选择' }); }
      return;
    }
    if (m === 'remove') {
      /* 两段式：第一次只翻红字，再点一次才发（菜单里没有模态确认的位置） */
      var now = Date.now();
      if (st.arm && st.arm.id === item.id && now - st.arm.at < 2600) {
        closeLayer();
        send({ act: 'remove', url: item.url });
        return;
      }
      st.arm = { id: item.id, at: now };
      btn.textContent = '再点一次删除';
      return;
    }
  }

  /* ---------------- 表单 ---------------- */

  function cardShell(title) {
    var card = ui.card;
    clear(card);
    var box = el('div', 'box');
    box.appendChild(el('h4', '', title));
    card.appendChild(box);
    card.hidden = false;
    return box;
  }

  function foot(box, okLabel) {
    var row = el('div', 'foot');
    var cancel = el('button', '', '取消');
    cancel.type = 'button'; cancel.setAttribute('data-f', 'cancel');
    var ok = el('button', 'pri', okLabel);
    ok.type = 'button'; ok.setAttribute('data-f', 'ok');
    row.appendChild(cancel); row.appendChild(ok);
    box.appendChild(row);
  }

  function groupForm() {
    closeLayer();
    ui.menu.hidden = true;
    var box = cardShell('新建分组');
    var label = el('label', '', '分组名');
    var input = el('input', 'f-group');
    input.type = 'text'; input.maxLength = M.GROUP_MAX; input.placeholder = '最多 ' + M.GROUP_MAX + ' 字';
    label.appendChild(input);
    box.appendChild(label);
    foot(box, '新建');
    input.focus();
    st.form = { kind: 'group', input: input };
  }

  function editForm(item) {
    closeLayer();
    var box = cardShell('编辑收藏');
    var nameLabel = el('label', '', '名称');
    var name = el('input', 'f-name');
    name.type = 'text'; name.maxLength = 80; name.value = item.name || '';
    nameLabel.appendChild(name);
    box.appendChild(nameLabel);
    var groupLabel = el('label', '', '分组');
    var select = el('select', 'f-pick');
    [{ v: '', t: '未分组' }].concat(
      M.groupNames(st.groups, st.items).map(function (n) { return { v: n, t: n }; })
    ).forEach(function (opt) {
      var o = el('option', '', opt.t);
      o.value = opt.v;
      if (opt.v === String(item.group || '')) { o.selected = true; }
      select.appendChild(o);
    });
    groupLabel.appendChild(select);
    box.appendChild(groupLabel);
    foot(box, '保存');
    name.focus();
    st.form = { kind: 'edit', item: item, name: name, select: select };
  }

  function runForm(what) {
    var f = st.form;
    if (!f) { closeLayer(); return; }
    if (what === 'cancel') { closeLayer(); return; }
    if (f.kind === 'group') {
      var g = String(f.input.value || '').trim().slice(0, M.GROUP_MAX);
      if (!g) { f.input.focus(); return; }
      closeLayer();
      send({ act: 'group_add', group: g });
      return;
    }
    var name = String(f.name.value || '').trim();
    var group = String(f.select.value || '');
    closeLayer();
    send({ act: 'update', url: f.item.url, name: name, group: group });
  }
