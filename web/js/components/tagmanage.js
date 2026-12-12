window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 标签管理弹层：可搜索、默认收起的标签树；重命名 / 合并 / 删除 / 多选删除。
// 计算在 tagdata.js，数据取自 store.tagTree（count 已叠加成命中节点数），
// 写完由 app.js 统一刷新。

const { el, clear, toast } = G.ui;
const SORT_KEY = 'dg-tagm-sort';

function open(opts) {
  const ui = {
    conf: opts || {},
    api: G.api.api,
    mode: 'list',          // list | rename | merge | delete | batch
    selected: '',
    picked: new Set(),     // 多选删除用，独立于单选
    sort: G.persist.readSession(SORT_KEY, 'name'),
    query: '',
    open: new Set(),       // 展开的标签路径；默认全收起
    draft: '',
    mergeTo: '',
    busy: false,
    mask: null,
    body: null,
    foot: null,
    onEsc: null,
  };
  mount(ui);
}

function mount(ui) {
  const mask = el('div', 'ctxdlg-mask');
  mask.innerHTML = ''
    + '<div class="ctxdlg tagm" role="dialog" aria-modal="true">'
    + '<div class="ctxdlg-head"><span>标签管理</span>'
    + `<button class="ctxdlg-x" title="关闭（Esc）">${G.icons.html('close', 14)}</button></div>`
    + '<div class="ctxdlg-body"></div>'
    + '<div class="ctxdlg-foot"></div>'
    + '</div>';
  ui.mask = mask;
  ui.body = mask.querySelector('.ctxdlg-body');
  ui.foot = mask.querySelector('.ctxdlg-foot');
  ui.onEsc = (event) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();     // 弹层自己吃掉 Esc，别让 app-keys 的「返回上一级」跟着跳
    if (ui.mode === 'list') close(ui);
    else { ui.mode = 'list'; render(ui); }
  };
  mask.addEventListener('click', (event) => {
    if (event.target === mask) close(ui);
  });
  mask.querySelector('.ctxdlg-x').addEventListener('click', () => close(ui));
  document.addEventListener('keydown', ui.onEsc, true);
  document.body.appendChild(mask);
  render(ui);
}

function close(ui) {
  ui.mask.remove();
  document.removeEventListener('keydown', ui.onEsc, true);
  if (ui.conf.onClose) ui.conf.onClose();
}

function setFoot(ui, hint, buttons) {
  clear(ui.foot);
  if (hint) ui.foot.appendChild(el('span', 'ctxdlg-hint', hint));
  for (const item of buttons) {
    const btn = el('button', 'btn' + (item.cls ? ' ' + item.cls : ''), item.label);
    btn.disabled = !!item.disabled;
    btn.addEventListener('click', item.onClick);
    ui.foot.appendChild(btn);
  }
}

function render(ui) {
  clear(ui.body);
  const screen = { rename: renderRename, merge: renderMerge, delete: renderDelete, batch: renderBatch };
  (screen[ui.mode] || renderList)(ui);
}

function renderList(ui) {
  const rows = G.tagdata.rows(ui.sort);
  if (!rows.length) {
    ui.body.appendChild(el('div', 'ctxdlg-empty', '还没有任何标签'));
  } else {
    ui.body.appendChild(searchBar(ui));
    ui.body.appendChild(listTools(ui));
    ui.list = el('div', 'tagm-list');
    ui.body.appendChild(ui.list);
    paintList(ui, rows);
  }
  listFoot(ui);
}

/* 吸顶搜索：和「移动到…」的选择器同一套样式与行为，
   输入时只重画树、不动输入框，焦点和光标都留在原地。 */
function searchBar(ui) {
  const bar = el('div', 'pick-search tagm-search');
  const input = el('input');
  input.type = 'search';
  input.placeholder = '搜索标签…';
  input.value = ui.query;
  input.addEventListener('input', () => {
    ui.query = input.value.trim();
    paintList(ui, G.tagdata.rows(ui.sort));
  });
  bar.appendChild(input);
  return bar;
}

function listTools(ui) {
  const box = el('div', 'tagm-tools');
  const sort = el('button', 'tagm-sort',
    ui.sort === 'count' ? '排序：节点数' : '排序：名称');
  sort.title = '同级排序方式（本次运行有效）';
  sort.addEventListener('click', () => {
    ui.sort = ui.sort === 'count' ? 'name' : 'count';
    G.persist.writeSession(SORT_KEY, ui.sort);
    render(ui);
  });
  box.appendChild(sort);
  return box;
}

/* 只画当前看得见的行：搜索时留命中项和它们的祖先链；没搜索时按展开状态过滤。 */
function paintList(ui, rows) {
  const q = ui.query.toLowerCase();
  const kids = new Set();
  for (let i = 0; i < rows.length - 1; i += 1) {
    if (rows[i + 1].depth > rows[i].depth) kids.add(rows[i].path);
  }
  clear(ui.list);
  const visible = q ? matchingRows(rows, q) : rows.filter((row) => ancestorsOpen(ui, row));
  if (!visible.length) {
    ui.list.appendChild(el('div', 'ctxdlg-empty', '没有匹配的标签'));
    return;
  }
  for (const row of visible) ui.list.appendChild(listRow(ui, row, kids.has(row.path)));
}

function matchingRows(rows, q) {
  const keep = new Set();
  for (const row of rows) {
    if (!String(row.name).toLowerCase().includes(q)) continue;
    for (let cut = row.path.length; cut > 0; cut = row.path.lastIndexOf('/', cut - 1)) {
      keep.add(row.path.slice(0, cut));
    }
  }
  return rows.filter((row) => keep.has(row.path));
}

function ancestorsOpen(ui, row) {
  for (let cut = row.path.lastIndexOf('/'); cut > 0; cut = row.path.lastIndexOf('/', cut - 1)) {
    if (!ui.open.has(row.path.slice(0, cut))) return false;
  }
  return true;
}

function repaintList(ui) {
  const top = ui.body.scrollTop;
  paintList(ui, G.tagdata.rows(ui.sort));
  ui.body.scrollTop = top;
}

function listRow(ui, row, hasKids) {
  const item = el('div', 'tagm-row');
  item.style.paddingLeft = (8 + row.depth * 16) + 'px';
  item.title = row.path;
  item.classList.toggle('on', row.path === ui.selected);
  item.classList.toggle('picked', ui.picked.has(row.path));
  const open = !!ui.query || ui.open.has(row.path);
  const caret = el('span', 'tagm-caret', hasKids ? (open ? '▾' : '▸') : '');
  if (hasKids && !ui.query) {
    caret.addEventListener('click', (event) => {
      event.stopPropagation();               // 点箭头只折叠，不顺带选中这一行
      if (ui.open.has(row.path)) ui.open.delete(row.path);
      else ui.open.add(row.path);
      repaintList(ui);
    });
  }
  item.appendChild(caret);
  const pick = document.createElement('input');
  pick.type = 'checkbox';
  pick.className = 'tagm-pick';
  pick.checked = ui.picked.has(row.path);
  pick.addEventListener('click', (event) => event.stopPropagation());
  pick.addEventListener('change', () => {
    if (pick.checked) ui.picked.add(row.path); else ui.picked.delete(row.path);
    item.classList.toggle('picked', pick.checked);
    listFoot(ui);
  });
  item.appendChild(pick);
  item.appendChild(el('span', 'tn', row.name));
  item.appendChild(el('span', 'tc', String(row.count)));
  item.addEventListener('click', () => {
    ui.selected = row.path;
    ui.list.querySelectorAll('.tagm-row.on').forEach((node) => node.classList.remove('on'));
    item.classList.add('on');
    listFoot(ui);
  });
  return item;
}

function listFoot(ui) {
  const roots = G.tagdata.prune(ui.picked);
  const hint = roots.length
    ? `已勾选 ${roots.length} 个标签（含子标签一起删除）`
    : (ui.selected ? `已选：${ui.selected}` : '选择标签后可重命名或删除');
  const buttons = [
    { label: '关闭', onClick: () => close(ui) },
    { label: '删除', cls: 'danger', disabled: !ui.selected,
      onClick: () => { if (ui.selected) { ui.mode = 'delete'; render(ui); } } },
    { label: '重命名', cls: 'primary', disabled: !ui.selected,
      onClick: () => { if (ui.selected) { ui.draft = ui.selected; ui.mode = 'rename'; render(ui); } } },
  ];
  if (roots.length) {
    buttons.push({
      label: `删除选中（${roots.length}）`,
      cls: 'danger',
      onClick: () => { ui.mode = 'batch'; render(ui); },
    });
  }
  setFoot(ui, hint, buttons);
}

function renderRename(ui) {
  const impact = G.tagdata.impact(ui.selected);
  ui.body.appendChild(el('div', 'tagm-hint', `原标签：${ui.selected}`));
  const form = el('div', 'tagm-form');
  const input = document.createElement('input');
  input.type = 'text';
  input.value = ui.draft;
  input.spellcheck = false;
  input.addEventListener('input', () => { ui.draft = input.value; });
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      submitRename(ui);
    }
  });
  form.appendChild(input);
  form.appendChild(el('div', 'tagm-note',
    `将影响 ${impact.nodes} 个节点`
    + (impact.kids > 0 ? `，连同 ${impact.kids} 个子标签共 ${impact.tags} 条路径` : '')
    + '。'));
  ui.body.appendChild(form);
  setFoot(ui, '回车确认', [
    { label: '返回', onClick: () => { ui.mode = 'list'; render(ui); } },
    { label: '确认', cls: 'primary', onClick: () => submitRename(ui) },
  ]);
  setTimeout(() => { input.focus(); input.select(); }, 0);
}

function submitRename(ui) {
  if (ui.busy) return;
  const to = ui.draft.split('/').map((s) => s.trim()).filter(Boolean).join('/');
  if (!to) { toast('新标签不能为空'); return; }
  if (to === ui.selected) { ui.mode = 'list'; render(ui); return; }
  if (to.startsWith(ui.selected + '/')) { toast('不能移动到自身或子标签下'); return; }
  const exists = G.tagdata.rows().some((row) => row.path === to);
  if (exists) {
    ui.mergeTo = to;
    ui.mode = 'merge';
    render(ui);
    return;
  }
  applyRename(ui, ui.selected, to, false);
}

function renderMerge(ui) {
  const rows = G.tagdata.rows();
  const [from, to] = [ui.selected, ui.mergeTo].map((p) => G.tagdata.impact(p, rows));
  ui.body.appendChild(el('div', 'tagm-hint', `目标标签「${ui.mergeTo}」已存在`));
  ui.body.appendChild(el('div', 'tagm-note', '重复标签自动去重'));
  setFoot(ui, '合并后无法撤销', [
    { label: '返回', onClick: () => { ui.mode = 'rename'; render(ui); } },
    { label: '合并', cls: 'primary', onClick: () => applyRename(ui, ui.selected, ui.mergeTo, true) },
  ]);
}

function renderDelete(ui) {
  const impact = G.tagdata.impact(ui.selected);
  ui.body.appendChild(el('div', 'tagm-hint', `删除标签「${ui.selected}」`));
  ui.body.appendChild(el('div', 'tagm-warn',
    `将从 ${impact.nodes} 个节点上移除该标签`
    + (impact.kids ? `，并一并删除其下 ${impact.kids} 个子标签` : '')
    + '。此操作不可撤销。'));
  setFoot(ui, '', [
    { label: '返回', onClick: () => { ui.mode = 'list'; render(ui); } },
    { label: '删除', cls: 'danger', onClick: () => applyDelete(ui, ui.selected) },
  ]);
}

function renderBatch(ui) {
  const roots = G.tagdata.prune(ui.picked);
  const rows = G.tagdata.rows();
  const tags = roots.reduce((n, path) => n + G.tagdata.impact(path, rows).tags, 0);
  const nodes = roots.reduce((n, path) => n + G.tagdata.impact(path, rows).nodes, 0);
  ui.body.appendChild(el('div', 'tagm-hint', `删除 ${roots.length} 个标签`));
  ui.body.appendChild(el('div', 'tagm-warn',
    `含子标签共 ${tags} 条路径，最多影响 ${nodes} 个节点（同一节点只处理一次）。`
    + '此操作不可撤销。'));
  const list = el('div', 'tagm-picks');
  for (const path of roots) {
    const row = el('div', 'tagm-pickrow');
    row.appendChild(el('span', 'tn', path));
    row.appendChild(el('span', 'tc', String(G.tagdata.impact(path, rows).nodes)));
    list.appendChild(row);
  }
  ui.body.appendChild(list);
  setFoot(ui, '', [
    { label: '返回', onClick: () => { ui.mode = 'list'; render(ui); } },
    { label: '删除', cls: 'danger', onClick: () => applyDeleteMany(ui, roots) },
  ]);
}

/* 三个写操作共用：防连点、API 错误已由 api.call toast 过，这里只补日志。 */
async function run(ui, label, task) {
  if (ui.busy) return;
  ui.busy = true;
  try {
    await task();
  } catch (err) {
    if (!(err && err.name === 'ApiError')) console.warn(label, err);
  } finally {
    ui.busy = false;
  }
}

function finish(ui) {
  ui.selected = '';
  ui.mode = 'list';
  render(ui);
}

function applyRename(ui, from, to, merge) {
  return run(ui, '[tags] 重命名失败', async () => {
    const res = await ui.api.tagRename(from, to, merge);
    const nodes = (res && res.nodes) || 0;
    toast(`${merge ? '已合并' : '已重命名'}「${from}」→「${to}」，更新 ${nodes} 个节点`);
    if (ui.conf.onChanged) await ui.conf.onChanged({ from, to });
    finish(ui);
  });
}

function applyDelete(ui, path) {
  return run(ui, '[tags] 删除失败', async () => {
    const res = await ui.api.tagDelete(path);
    toast(`已删除标签「${path}」，更新 ${(res && res.nodes) || 0} 个节点`);
    if (ui.conf.onChanged) await ui.conf.onChanged({ path, deleted: true });
    finish(ui);
  });
}

function applyDeleteMany(ui, roots) {
  return run(ui, '[tags] 批量删除失败', async () => {
    const res = await ui.api.tagDeleteMany(roots);
    toast(`已删除 ${roots.length} 个标签，更新 ${(res && res.nodes) || 0} 个节点`);
    if (ui.conf.onChanged) await ui.conf.onChanged({ paths: roots, deleted: true });
    ui.picked.clear();
    finish(ui);
  });
}

G.tagmanage = { open };
})(window.Garden);
