window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 快捷记录的独立设置小窗：模板清单与编辑器。
// 读写全走后端，成功后用返回快照整体重画；面板顶部按这里的顺序显示。

const { api } = G.api;
const { el, clear, toast } = G.ui;

let root = null;
let snapshot = null;
let editing = null;
let busy = false;
let loading = false;

function mount(host) {
  root = el('div', 'qn-mgr');
  host.appendChild(root);
  load();
}

async function load() {
  if (!root || loading) return;
  loading = true;
  const data = await api.quickNoteTemplates().catch(() => null);
  loading = false;
  if (!data) return;
  snapshot = data;
  render();
}

function refresh() {
  if (!root) return;
  if (snapshot) render();
  else load();
}

function render() {
  if (!root) return;
  clear(root);
  root.appendChild(intro());
  root.appendChild(list());
  root.appendChild(editing ? editor() : addButton());
}

function intro() {
  const wrap = el('div', 'set-group');
  const label = el('div', 'set-label', '快捷记录模板');
  label.appendChild(el('span', 'badge', '已接通'));
  wrap.appendChild(label);
  return wrap;
}

function list() {
  const box = el('div', 'qn-tpl-list');
  const items = (snapshot && snapshot.templates) || [];
  if (!items.length) {
    return box;
  }
  for (const tpl of items) box.appendChild(row(tpl, items.length));
  return box;
}

function row(tpl, total) {
  const row = el('div', 'qn-tpl-row');
  const main = el('div', 'qn-tpl-main');
  main.appendChild(el('div', 'qn-tpl-name', tpl.name));
  main.appendChild(el('div', 'qn-tpl-meta', metaText(tpl)));
  main.appendChild(el('div', 'qn-tpl-body', preview(tpl.body)));
  row.appendChild(main);

  const actions = el('div', 'qn-tpl-actions');
  const edit = el('button', 'btn', '编辑');
  edit.type = 'button';
  edit.addEventListener('click', () => startEdit(tpl));
  const del = el('button', 'btn', '删除');
  del.type = 'button';
  del.disabled = total <= 1;
  del.title = del.disabled ? '至少保留一个模板' : '删除这个模板';
  del.addEventListener('click', () => removeTemplate(tpl, total));
  actions.append(edit, del);
  row.appendChild(actions);
  return row;
}

function startEdit(tpl) {
  editing = {
    id: tpl.id,
    name: tpl.name,
    body: tpl.body,
    // 失效目标在列表里还能看到名字，但保存时本来就回落到默认，编辑页直接从默认起步
    target_node_id: tpl.target_ok === false ? null : tpl.target_node_id,
    target_ok: tpl.target_ok,
  };
  render();
}

function metaText(tpl) {
  const inbox = (snapshot && snapshot.inbox) || {};
  const target = tpl.target_node_id === null
    ? `默认（${inbox.name || '草稿箱'}）` : tpl.target_name;
  return tpl.target_ok ? `目标：${target}` : `目标：${target}（已失效，回落到默认）`;
}

function preview(body) {
  const text = String(body || '').trim();
  if (!text) return '（空白模板，从零开始写）';
  const line = text.split('\n').filter(Boolean).slice(0, 2).join(' / ');
  return line.length > 72 ? `${line.slice(0, 72)}…` : line;
}

function addButton() {
  const btn = el('button', 'btn primary', '＋ 新建模板');
  btn.type = 'button';
  btn.addEventListener('click', () => {
    editing = { id: '', name: '', body: '', target_node_id: null, target_ok: true };
    render();
  });
  return btn;
}

/* ---------------- 编辑器 ---------------- */
function editor() {
  const box = el('div', 'qn-editor');
  const name = el('input', 'qn-input');
  name.type = 'text';
  name.value = editing.name;
  name.placeholder = '例如：日记';
  box.appendChild(field('模板名称', name));
  box.appendChild(field('目标文件夹', targetPicker()));
  const body = el('textarea', 'qn-textarea');
  body.value = editing.body;
  body.spellcheck = false;
  box.appendChild(field('模板正文', body));
  if (editing.target_ok === false) {
    box.appendChild(el('div', 'qn-legend', '目标失效将回落默认收件箱'));
  }
  box.appendChild(editorFoot(name, body));
  return box;
}

function field(label, control) {
  const wrap = el('div', 'qn-field');
  wrap.appendChild(el('label', '', label));
  wrap.appendChild(control);
  return wrap;
}

/* 目标用和「移动到…」同一个选择器；默认收件箱作为第一行，选它就是 null */
function targetPicker() {
  const btn = el('button', 'qn-target');
  btn.type = 'button';
  const ico = el('span', 'qn-target-ico', editing.target_node_id === null ? '📥' : '📁');
  const name = el('span', 'qn-target-name', targetLabel(editing.target_node_id));
  btn.append(ico, name, el('span', 'qn-target-act', '选择'));
  btn.addEventListener('click', () => openPicker(editing.target_node_id, (id) => {
    editing.target_node_id = id;
    ico.textContent = id === null ? '📥' : '📁';
    name.textContent = targetLabel(id);
  }));
  return btn;
}

function openPicker(selectedId, onPick) {
  const inbox = (snapshot && snapshot.inbox) || {};
  G.ctxmenuMove.openTarget({
    title: '模板目标文件夹',
    hint: '',
    okText: '设为目标',
    banned: new Set(),
    allowRoot: true,
    rootLabel: `默认收件箱（${inbox.name || '草稿箱'}）`,
    rootIcon: '📥',
    foldersOnly: true,
    selectedId,
    onPick: (id, close) => {
      close();
      onPick(id);
    },
  });
}

function targetLabel(id) {
  const inbox = (snapshot && snapshot.inbox) || {};
  if (id === null) return `默认收件箱（${inbox.name || '草稿箱'}）`;
  const hit = ((snapshot && snapshot.destinations) || []).find((item) => item.id === id);
  return hit.path || hit.name;
}

function editorFoot(name, body) {
  const foot = el('div', 'qn-editor-foot');
  const cancel = el('button', 'btn', '取消');
  cancel.type = 'button';
  cancel.addEventListener('click', () => {
    editing = null;
    render();
  });
  const save = el('button', 'btn primary fill-up-btn');
  save.appendChild(el('span', '', editing.id ? '保存模板' : '添加模板'));
  save.type = 'button';
  save.disabled = busy;
  save.addEventListener('click', () => saveTemplate(name, body, save));
  foot.append(cancel, save);
  return foot;
}

async function saveTemplate(nameEl, bodyEl, button) {
  if (busy) return;
  const payload = {
    id: editing.id || '',
    name: nameEl.value,
    target_node_id: editing.target_node_id,
    body: bodyEl.value,
  };
  busy = true;
  button.disabled = true;
  const res = await api.quickNoteTemplateSave(payload).catch(() => null);
  busy = false;
  if (!res) {
    button.disabled = false;
    return;
  }
  snapshot = res;
  editing = null;
  render();
  toast('模板已保存');
}

async function removeTemplate(tpl, total) {
  if (busy || total <= 1) return;
  if (!window.confirm(`删除模板「${tpl.name}」？`)) return;
  busy = true;
  const res = await api.quickNoteTemplateDelete(tpl.id).catch(() => null);
  busy = false;
  if (!res) return;
  snapshot = res;
  if (editing && editing.id === tpl.id) editing = null;
  render();
  toast('模板已删除');
}

// 右键「功能设置」打开的独立小窗内容：模板清单与编辑器，不占设置窗口导航。
G.featureSettings.register('quicknote', {
  title: '快捷记录',
  mount,
  unmount: () => { root = null; },
});
})(window.Garden);
