window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 外部 Agent 接入管理器：圈范围、控覆盖/删除、看口令与最近写入。
// 入口是「设置 → 功能区 → 外部接入 → 功能设置」，加到左栏后点按钮也能开。
// 与园丁范围完全独立：这里不读 ai_config.json 的屏蔽名单，也不提供「全库」档。

const { el, esc, toast } = G.ui;

const state = {
  rows: [],
  allowOverwrite: false,
  allowDelete: false,
  recent: [],
  host: null,
  statusEl: null,
  token: '',
  tokenHint: '',
  tokenCreated: '',
  saving: false,
  pending: false,
  dirty: false,
  error: '',
  version: 0,
};

// 提示词里的 skill 路径跟本机安装位置绑定；换机或搬目录时同步改这里。
const SKILL_PROMPT = [
  '你是本机 Windows 上的执行代理。',
  '优先使用 hortus-garden skill；若当前环境没有自动加载，先完整读取：',
  '%USERPROFILE%\\DoubaoWork\\skills\\hortus-garden\\SKILL.md',
  '',
  '严格按其中的 garden_cli.py 命令执行。不要走 /api，不要直接读写 data 目录，不要猜节点 id；先 ping，再 tree 认路，读正文用 cat；只在用户明确要求时操作，删除前先预览。不要向我索要口令，CLI 会自己读。',
  '',
  '任务：',
].join('\n');

function register() {
  if (!G.featureSettings) return;
  G.featureSettings.register('agent-access', {
    title: '外部 Agent 接入',
    cls: 'fset-wide',
    mount,
  });
}

async function mount(host) {
  state.host = host;
  state.statusEl = null;
  state.dirty = false;
  state.error = '';
  host.textContent = '';
  host.appendChild(el('div', 'aa-loading', '正在读取接入配置…'));
  try {
    const [access, token] = await Promise.all([
      G.api.api.agentAccessGet(),
      G.api.api.agentTokenGet().catch(() => null),
    ]);
    if (!access) throw new Error('读取接入配置失败');
    applyAccess(access);
    applyToken(token);
    render();
  } catch (err) {
    host.textContent = '';
    host.appendChild(el('div', 'aa-error',
      `读取接入配置失败：${(err && err.message) || '后端未响应'}`));
  }
}

function applyAccess(data) {
  state.rows = (data.scopes || []).map((row) => ({
    id: Number(row.id),
    name: row.name || `节点 ${row.id}`,
    path: row.path || '',
    type: row.type || '',
    valid: row.valid !== false,
    read: !!row.read,
    write: !!row.write,
  }));
  state.allowOverwrite = !!data.allow_overwrite;
  state.allowDelete = !!data.allow_delete;
  state.recent = Array.isArray(data.recent) ? data.recent : [];
  state.dirty = false;
}

function applyToken(data) {
  state.token = data && data.token ? String(data.token) : '';
  state.tokenHint = data && data.hint
    ? String(data.hint)
    : (state.token ? `…${state.token.slice(-4)}` : '…');
  state.tokenCreated = data && data.created_at ? String(data.created_at) : '';
}

function render() {
  const host = state.host;
  if (!host) return;
  host.textContent = '';
  host.appendChild(topLine());
  host.appendChild(scopeBox());
  host.appendChild(switchBox());
  host.appendChild(accessBox());
}

function topLine() {
  const line = el('div', 'aa-topline');
  line.appendChild(el('p', 'aa-sub', '仅本机 · 只访问已授权范围'));
  line.appendChild(saveStateBox());
  return line;
}

function scopeBox() {
  const box = el('section', 'aa-sec');
  const head = el('div', 'aa-sec-head');
  head.innerHTML = '<h4>可访问范围</h4>';
  const add = el('button', 'btn aa-mini', '+ 添加范围');
  add.type = 'button';
  add.addEventListener('click', pickScopes);
  head.appendChild(add);
  box.appendChild(head);

  if (!state.rows.length) {
    box.appendChild(el('div', 'aa-empty', '还没有范围，外部 Agent 无法读写。'));
    return box;
  }

  const table = el('table', 'aa-table');
  table.innerHTML = '<thead><tr><th>节点</th><th class="aa-c">可见</th>'
    + '<th class="aa-c">可写</th><th class="aa-c">操作</th></tr></thead>';
  const tbody = el('tbody');
  for (const row of state.rows) tbody.appendChild(scopeRow(row));
  table.appendChild(tbody);
  box.appendChild(table);
  return box;
}

function scopeRow(row) {
  const tr = el('tr', row.valid ? '' : 'aa-invalid');
  const name = el('td');
  const path = row.path && row.path !== row.name ? row.path : '';
  name.innerHTML = `<div class="aa-name">${esc(row.name)}`
    + (row.valid ? '' : '<span class="aa-badge">已失效</span>')
    + '</div>'
    + `<div class="aa-path">${esc(path || (row.valid ? '' : '原节点已不存在'))}</div>`;
  tr.appendChild(name);

  tr.appendChild(checkCell(row, 'read'));
  tr.appendChild(checkCell(row, 'write'));

  const op = el('td', 'aa-c');
  const del = el('button', 'aa-link', '移除');
  del.type = 'button';
  del.addEventListener('click', () => removeScope(row));
  op.appendChild(del);
  tr.appendChild(op);
  return tr;
}

function checkCell(row, key) {
  const td = el('td', 'aa-c');
  const input = el('input');
  input.type = 'checkbox';
  input.checked = !!row[key];
  input.setAttribute('aria-label', key === 'read' ? '可见' : '可写');
  if (!row.valid && key === 'write') input.disabled = true;
  input.addEventListener('change', () => {
    row[key] = input.checked;
    if (key === 'write' && input.checked) row.read = true;
    if (key === 'read' && !input.checked) row.write = false;
    const tr = input.closest('tr');
    if (tr) {
      const boxes = tr.querySelectorAll('input[type="checkbox"]');
      if (boxes[0]) boxes[0].checked = row.read;
      if (boxes[1]) boxes[1].checked = row.write;
    }
    touch();
  });
  td.appendChild(input);
  return td;
}

function switchBox() {
  const box = el('section', 'aa-sec');
  box.innerHTML = '<h4>写操作</h4>';
  box.appendChild(switchRow(
    '允许覆盖已有正文',
    '同名同父的正文可被改写',
    state.allowOverwrite,
    (checked) => { state.allowOverwrite = checked; }));
  box.appendChild(switchRow(
    '允许删除',
    '节点进回收站，附件进系统回收站',
    state.allowDelete,
    (checked) => { state.allowDelete = checked; }));
  return box;
}

function switchRow(title, desc, checked, onChange) {
  const row = el('div', 'aa-switch');
  const text = el('div', 'aa-switch-text');
  text.innerHTML = `<div class="aa-switch-title">${esc(title)}</div>`
    + `<div class="aa-switch-desc">${esc(desc)}</div>`;
  const btn = el('button', 'switch' + (checked ? ' on' : ''));
  btn.type = 'button';
  btn.setAttribute('role', 'switch');
  btn.setAttribute('aria-checked', checked ? 'true' : 'false');
  btn.setAttribute('aria-label', title);
  btn.title = desc;
  btn.innerHTML = '<span></span>';
  btn.addEventListener('click', () => {
    const next = !btn.classList.contains('on');
    btn.classList.toggle('on', next);
    btn.setAttribute('aria-checked', next ? 'true' : 'false');
    onChange(next);
    touch();
  });
  row.appendChild(text);
  row.appendChild(btn);
  return row;
}

function accessBox() {
  const box = el('section', 'aa-sec');
  box.innerHTML = '<h4>接入</h4>';

  const bar = el('div', 'aa-access-bar');
  const group = el('div', 'aa-token-group');
  group.appendChild(el('span', 'aa-label', '口令'));
  group.appendChild(el('code', 'aa-token-tail', state.tokenHint || '…'));

  const copy = el('button', 'btn aa-mini', '复制');
  copy.type = 'button';
  copy.disabled = !state.token;
  copy.title = '复制完整口令';
  copy.setAttribute('aria-label', '复制口令');
  copy.addEventListener('click', copyToken);
  group.appendChild(copy);

  const prompt = el('button', 'btn aa-mini aa-primary', '复制接入提示词');
  prompt.type = 'button';
  prompt.title = '复制给 Agent 的起步说明';
  prompt.setAttribute('aria-label', '复制接入提示词');
  prompt.addEventListener('click', copyPrompt);
  group.appendChild(prompt);

  const actions = el('div', 'aa-access-actions');
  const recent = el('button', 'btn aa-mini', '最近记录');
  recent.type = 'button';
  recent.title = '查看最近 20 条写入 / 删除';
  recent.addEventListener('click', openRecent);
  actions.appendChild(recent);

  const reset = el('button', 'aa-link aa-danger', '重置口令');
  reset.type = 'button';
  reset.title = '旧脚本手里的口令会立刻失效';
  reset.addEventListener('click', resetToken);
  actions.appendChild(reset);

  bar.appendChild(group);
  bar.appendChild(actions);
  box.appendChild(bar);
  return box;
}

async function copyPrompt() {
  try {
    await copyText(SKILL_PROMPT);
    toast('接入提示词已复制');
  } catch (err) {
    toast((err && err.message) || '复制失败');
  }
}

async function copyToken() {
  if (!state.token) {
    toast('口令还没读取到');
    return;
  }
  try {
    await copyText(state.token);
    toast('口令已复制');
  } catch (err) {
    toast((err && err.message) || '复制失败');
  }
}

async function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const area = document.createElement('textarea');
  area.value = text;
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  document.execCommand('copy');
  area.remove();
}

async function resetToken() {
  if (!window.confirm('重置后旧口令立刻失效，确定继续？')) return;
  try {
    const data = await G.api.api.agentTokenReset();
    applyToken(data);
    render();
    toast('口令已重置');
  } catch (err) {
    toast((err && err.message) || '重置失败');
  }
}

function openRecent() {
  if (!G.ctxmenuDialog || !G.ctxmenuDialog.open) {
    toast('记录窗口暂不可用');
    return;
  }
  const body = el('div', 'aa-recent-dialog');
  if (!state.recent.length) {
    body.appendChild(el('div', 'aa-empty aa-empty-small', '暂无记录。'));
  } else {
    body.appendChild(recentTable());
  }
  const dlg = G.ctxmenuDialog.open({
    title: '最近写入 / 删除',
    okText: '关闭',
    hint: '最近 20 条',
    body,
  });
  const cancel = dlg.mask.querySelector('[data-cancel]');
  if (cancel) cancel.hidden = true;
}

function recentTable() {
  const table = el('table', 'aa-table aa-recent');
  table.innerHTML = '<thead><tr><th>时间</th><th>动作</th><th>对象</th></tr></thead>';
  const tbody = el('tbody');
  for (const item of state.recent) {
    const tr = el('tr');
    tr.innerHTML = `<td>${esc(fmtTime(item.at))}</td>`
      + `<td>${esc(actionLabel(item.action))}</td>`
      + `<td>${esc(recentTarget(item))}</td>`;
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  return table;
}

function actionLabel(action) {
  return ({
    upsert: '写节点',
    attach: '导入附件',
    delete_node: '删节点',
    delete_attachment: '删附件',
  })[action] || action || '未知';
}

function recentTarget(item) {
  const name = item.name || '';
  const id = item.id != null ? `#${item.id}` : '';
  return [name, id].filter(Boolean).join(' ') || '—';
}

function fmtTime(text) {
  if (!text) return '—';
  return String(text).replace('T', ' ');
}

function saveStateBox() {
  const btn = el('button', 'aa-save-state');
  btn.type = 'button';
  btn.setAttribute('aria-live', 'polite');
  btn.addEventListener('click', () => {
    if (state.error) saveNow();
  });
  state.statusEl = btn;
  updateSaveState();
  return btn;
}

function updateSaveState() {
  const btn = state.statusEl;
  if (!btn) return;
  let text = '已自动保存';
  let cls = '';
  if (state.saving) {
    text = '保存中…';
    cls = 'is-saving';
  } else if (state.error) {
    text = '保存失败，点击重试';
    cls = 'is-error';
  } else if (state.dirty) {
    text = '等待保存…';
    cls = 'is-dirty';
  }
  btn.className = 'aa-save-state' + (cls ? ` ${cls}` : '');
  btn.textContent = text;
  btn.title = state.error || '改动会自动保存';
}

function touch() {
  state.version += 1;
  state.dirty = true;
  state.error = '';
  if (state.saving) {
    state.pending = true;
    return;
  }
  saveNow();
}

function currentPayload() {
  return {
    scopes: state.rows
      .filter((row) => row.read || row.write)
      .map((row) => ({ id: row.id, read: !!row.read, write: !!row.write })),
    allow_overwrite: !!state.allowOverwrite,
    allow_delete: !!state.allowDelete,
  };
}

async function saveNow() {
  if (state.saving) {
    state.pending = true;
    return;
  }
  state.saving = true;
  state.error = '';
  updateSaveState();
  const version = state.version;
  try {
    const out = await G.api.api.agentAccessSave(currentPayload());
    if (!out) throw new Error('保存失败');
    if (state.version === version) state.dirty = false;
    if (Array.isArray(out.recent)) state.recent = out.recent;
  } catch (err) {
    state.error = (err && err.message) || '保存失败';
    state.dirty = true;
  } finally {
    state.saving = false;
    const again = !state.error && (state.pending || state.version !== version);
    state.pending = false;
    if (again) saveNow();
    else updateSaveState();
  }
}

function removeScope(row) {
  state.rows = state.rows.filter((item) => item.id !== row.id);
  touch();
  render();
}

function pickScopes() {
  if (!G.ctxmenuMove || !G.ctxmenuMove.openScopePicker) {
    toast('节点选择器还没准备好');
    return;
  }
  G.ctxmenuMove.openScopePicker({
    title: '选择外部 Agent 范围',
    hint: '目录含整棵子树，笔记仅限本篇。',
    selectedIds: state.rows.map((row) => row.id),
    foldersOnly: false,
    maxIds: 200,
    onPick: (ids, close) => {
      mergeScope(ids);
      if (close) close();
    },
  });
}

function mergeScope(ids) {
  const wanted = Array.isArray(ids) ? ids.map(Number).filter(Boolean) : [];
  const old = new Map(state.rows.map((row) => [row.id, row]));
  state.rows = wanted.map((id) => {
    const hit = old.get(id);
    if (hit) return hit;
    const node = findNode(id);
    return {
      id,
      name: node ? node.name : `节点 ${id}`,
      path: node ? node.path : '',
      type: node ? node.type : '',
      valid: !!node,
      read: true,
      write: false,
    };
  });
  touch();
  render();
}

function findNode(nodeId) {
  const tree = G.store && G.store.get ? G.store.get().tree : null;
  if (!Array.isArray(tree)) return null;
  const hit = walkFind(tree, nodeId, []);
  return hit;
}

function walkFind(items, nodeId, parents) {
  for (const item of items) {
    const path = parents.concat(item.name);
    if (Number(item.id) === nodeId) {
      return { id: item.id, name: item.name, type: item.type,
               path: path.join(' / ') };
    }
    const kids = item.children || [];
    const found = walkFind(kids, nodeId, path);
    if (found) return found;
  }
  return null;
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', register);
} else {
  register();
}
})(window.Garden);