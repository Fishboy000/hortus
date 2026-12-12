/* 全部对话面板：标签栏放不下的都在这里——搜索、改名、归档、还原、删除。
   为什么不是把标签栏加宽：抽屉固定 404px，标签最大 136px，第三个就溢出，
   加宽会直接挤掉对话区。标签栏只负责「几段之间快速切」，找得到 / 管得住归这里。
   行上的动作（改名 / 归档 / 恢复 / 删除）统一收进右键菜单：早先每行挂两个按钮，
   窄面板里既挤标题又各自带一套「再点一次确认」，散。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { el, toast, clear } = G.ui;
const { call } = G.api;
const K = G.gardenerKit;
const st = K.st;

const DAY = 86400000;
const ROW_HINT = '';

let parts = null;             // 当前打开的弹层
let tab = 'active';           // active | archived
let keyword = '';             // 非空时展示搜索结果而不是分组列表
let hits = [];                // 搜索结果（后端已按最近使用排序）
let timer = 0;                // 搜索防抖句柄
let ui = null;                // { input, tabsRow, listBox }

function busy() { return !!st.busy; }

/* ---------------- 打开 / 关闭 ---------------- */
function open(which) {
  if (!G.ctxmenuDialog) { toast('对话列表暂不可用'); return; }
  if (parts) { parts.close(); parts = null; }
  tab = which === 'archived' ? 'archived' : 'active';
  keyword = '';
  hits = [];
  const made = G.ctxmenuDialog.open({
    title: '全部对话',
    okText: '关闭',
    hint: ROW_HINT,
    onOk: (close) => close(),
  });
  parts = made;
  made.body.classList.add('gd-panel');
  /* 尺寸钉死在弹层根上，不跟内容走：早先想在 .ctxdlg-body 上写 height，
     但那条规则带着 flex:1（basis 0%），height 根本不参与定高，切成空归档页
     弹层就缩一截。 */
  if (made.root) made.root.classList.add('gd-panel-dlg');
  ui = buildBody(made.body);
  wire(ui);
  paint();
  /* 先用内存里那份立刻画出来，再拉一次拿最新标题与条数 */
  K.sessions.refresh().then(() => { if (parts) paint(); }).catch(() => null);
}

/* 搜索框 + 分段 + 列表：三层各管一段，只有列表滚（搜索框不能被顶走）。 */
function buildBody(body) {
  const search = el('div', 'gd-panel-search');
  const icon = el('span', 'ico');
  icon.innerHTML = G.icons.html('search', 13);
  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'gd-panel-input';
  input.placeholder = '搜索标题或聊天内容';
  search.appendChild(icon);
  search.appendChild(input);

  const tabsRow = el('div', 'gd-panel-tabs');
  const listBox = el('div', 'gd-panel-list');
  clear(body);
  body.appendChild(search);
  body.appendChild(tabsRow);
  body.appendChild(listBox);
  return { input, tabsRow, listBox };
}

function wire(uiRef) {
  const { input, listBox } = uiRef;
  input.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => search_for(input.value.trim()), 300);
  });
  listBox.addEventListener('click', (event) => {
    const row = event.target.closest('[data-id]');
    if (row) pick(row.dataset.id);
  });
  /* 行的动作全走右键：菜单本体由 ctxmenu 提供，这里只负责「右键的是哪一行」。 */
  listBox.addEventListener('contextmenu', (event) => {
    const row = event.target.closest('[data-id]');
    if (!row) return;
    event.preventDefault();
    if (!G.ctxmenu) return;
    const item = rows().find((entry) => entry.id === row.dataset.id);
    if (!item) return;
    G.ctxmenu.open(menuFor(item, isArchived(item)), event.clientX, event.clientY, row);
  });
}

function closeAll() {
  if (parts) { parts.close(); parts = null; }
  ui = null;
}

/* ---------------- 数据 ---------------- */
function rows() {
  if (keyword) return hits;
  return tab === 'archived' ? (st.archived || []) : (st.sessions || []);
}

async function search_for(word) {
  keyword = word;
  if (!word) { hits = []; paint(); return; }
  /* 慢请求会比快请求后到：拿「我发出去时的那一句」比对当前关键词，
     对不上就是过期结果，直接丢掉——否则界面显示的是上一轮搜索的内容。 */
  const asked = word;
  let data = null;
  try {
    data = await call('ai_session_list', { keyword: word });
  } catch (err) {
    data = null;                          // call() 已经提示失败原因
  }
  if (asked !== keyword) return;
  hits = (data && data.sessions) || [];
  if (ui) paint();
}

/* ---------------- 渲染 ---------------- */
function paint() {
  if (!ui || !parts) return;
  paintTabs();
  clear(ui.listBox);
  const list = rows();
  if (!list.length) {
    ui.listBox.appendChild(el('div', 'ctxdlg-empty',
      keyword ? '没有匹配的对话' : (tab === 'archived' ? '还没有归档的对话' : '还没有对话')));
    return;
  }
  if (keyword) {
    list.forEach((item) => ui.listBox.appendChild(rowEl(item)));
    return;
  }
  let mark = '';
  list.forEach((item) => {
    const bucket = bucketOf(item.updated);
    if (bucket !== mark) {
      mark = bucket;
      ui.listBox.appendChild(el('div', 'gd-panel-group', bucket));
    }
    ui.listBox.appendChild(rowEl(item));
  });
}

function paintTabs() {
  clear(ui.tabsRow);
  [['active', '进行中', (st.sessions || []).length],
   ['archived', '已归档', (st.archived || []).length]].forEach((spec) => {
    const btn = el('button', 'gd-panel-tab' + (tab === spec[0] && !keyword ? ' on' : ''),
      `${spec[1]} ${spec[2]}`);
    btn.type = 'button';
    btn.addEventListener('click', () => {
      tab = spec[0];
      if (keyword) { keyword = ''; hits = []; ui.input.value = ''; }
      paint();
    });
    ui.tabsRow.appendChild(btn);
  });
}

function bucketOf(ts) {
  const at = Date.parse(ts) || 0;
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  if (at >= today) return '今天';
  if (at >= today - DAY) return '昨天';
  if (at >= today - DAY * 7) return '最近七天';
  return '更早';
}

/* 这一行属于哪一栏：搜索结果里每行自带 archived 标记（进行中与归档混在一起），
   分组列表则跟着当前分页走。两处口径必须一致，否则右键出来的菜单会错。 */
function isArchived(item) {
  return keyword ? !!item.archived : tab === 'archived';
}

function rowEl(item) {
  const row = el('div', 'gd-panel-row' + (item.id === st.sessionId ? ' on' : ''));
  row.dataset.id = item.id;

  const title = el('span', 't', item.title);
  title.title = '双击改名';
  title.addEventListener('dblclick', (event) => {
    event.stopPropagation();
    rename(row, item);
  });
  row.appendChild(title);

  row.appendChild(el('span', 'meta', metaText(item)));
  if (item.snippet) row.appendChild(el('span', 'snip', item.snippet));
  return row;
}

function metaText(item) {
  const when = String(item.updated || '').slice(5, 16).replace('T', ' ');
  const kind = item.title_kind === 'auto' ? ' · 自动命名' : '';
  return `${when} · ${item.messages || 0} 条${kind}`;
}

/* ------------- 右键菜单：一行只有这几件事，全在这里，不再散在行上 ------------- */
/* opts 是给「同一个菜单长在别处」用的：标签栏没有就地输入框（面板没开），
   改名要换成弹层版本；动作跑完后当前标签可能已被换掉，收尾回调也不同。
   不给 opts 就是面板自己的口径。 */
function menuFor(item, archived, opts) {
  const o = opts || {};
  const done = o.after || afterChange;
  const askName = o.rename || (() => renameHere(item));
  const off = busy();
  const why = '还有对话在回复，完成后再整理';
  const list = [];
  if (!archived && item.id !== st.sessionId) {
    list.push({ label: '打开', icon: 'doc', disabled: off, why, run: () => pick(item.id) });
  }
  list.push({ label: '改名…', icon: 'pencil', disabled: off, why, run: () => askName(item) });
  list.push({ sep: true });
  list.push(archived
    ? { label: '恢复到进行中', icon: 'undo', disabled: off, why, run: () => restore(item, done) }
    : { label: '归档', icon: 'archive', disabled: off, why, run: () => archive(item, done) });
  list.push({
    label: '删除…', icon: 'trash', danger: true, disabled: off, why,
    run: () => askDrop(item, archived, done),
  });
  return list;
}

/* 从菜单改名：菜单点完就关了，行还在原位，按 id 找回来就地换输入框。 */
function renameHere(item) {
  const row = ui && ui.listBox ? ui.listBox.querySelector(`[data-id="${item.id}"]`) : null;
  if (row) rename(row, item);
}

/* ---------------- 操作 ---------------- */
function pick(id) {
  if (busy()) { toast('还有对话在回复，完成后再切换'); return; }
  if (id === st.sessionId) { closeAll(); return; }
  if (!(st.sessions || []).some((item) => item.id === id)) {
    toast('这段已归档，先恢复再打开');
    return;
  }
  closeAll();
  K.sessions.switchTo(id);
}

async function archive(item, done) {
  if (busy()) { toast('还有对话在回复，完成后再整理'); return; }
  try {
    await call('ai_session_archive', { session_id: item.id });
  } catch (err) { return; }
  await (done || afterChange)();
  toast('已归档，可在「已归档」里恢复');
}

async function restore(item, done) {
  if (busy()) { toast('还有对话在回复，完成后再整理'); return; }
  try {
    await call('ai_session_restore', { session_id: item.id });
  } catch (err) { return; }
  await (done || afterChange)();
}

/* 归档 / 恢复 / 删除之后：搜索态必须重查一次。
   否则「刚删掉的那行」还挂在结果里，点它只会得到一句「这段已归档」；
   归档同理——行的 archived 标记还是旧的，按钮也不会变成「恢复」。 */
async function afterChange() {
  await K.sessions.refresh();
  if (!parts) return;
  if (keyword) { await search_for(keyword); return; }
  paint();
}

/* 删除是唯一不可逆的动作，所以在面板上再压一层确认。
   早先靠「点一次变确认删除、3 秒复位」省掉这一层，但按钮挪进右键菜单之后
   菜单自己点完就关，没有可复位的落点——改回独立确认层。
   叠层由 ctxmenu-dialog 的 stack 兜着：Esc 只关最上面这层，不会连带关面板。 */
function askDrop(item, archived, done) {
  if (busy()) { toast('还有对话在回复，完成后再整理'); return; }
  const made = G.ctxmenuDialog.open({
    title: `删除「${item.title}」`,
    okText: '彻底删除',
    hint: '删除不可找回',
    body: el('div', 'ctxdlg-text', '这段对话的记录、滚动梗概和改名会一起删掉。'
      + '只是暂时不想看到它，用「归档」。'),
    onOk: async (close) => {
      close();
      try {
        await call('ai_session_delete', { session_id: item.id, archived });
      } catch (err) {
        return;                             // call() 已经提示失败原因
      }
      await (done || afterChange)();
      toast('已彻底删除这段对话');
    },
  });
  /* 主按钮默认是强调色实底；删除要红——先摘掉 primary，别让红字落在青色底上 */
  if (made && made.okBtn) {
    made.okBtn.classList.remove('primary');
    made.okBtn.classList.add('danger');
  }
}

/* 双击改名：就地换成一个 input，Enter 或失焦保存，Esc 撤销。
   Esc 不会关掉整个面板——ctxmenu-dialog 的 onEsc 看到焦点在输入框里会先让路。 */
function rename(row, item) {
  if (row.querySelector('input')) return;
  const title = row.querySelector('.t');
  const box = document.createElement('input');
  box.type = 'text';
  box.className = 'gd-panel-rename';
  box.maxLength = 40;
  box.value = item.title;
  title.replaceWith(box);
  box.focus();
  box.select();

  let done = false;
  const finish = async (save) => {
    if (done) return;
    done = true;
    const name = box.value.trim();
    if (!save || !name || name === item.title) { paint(); return; }
    try {
      await call('ai_session_rename', { session_id: item.id, title: name });
      await K.sessions.refresh();
    } catch (err) {
      /* call() 已经提示失败原因 */
    }
    if (parts) paint();
  };

  box.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      finish(true);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      finish(false);
    }
  });
  box.addEventListener('click', (event) => event.stopPropagation());
  box.addEventListener('dblclick', (event) => event.stopPropagation());
  box.addEventListener('blur', () => finish(true));
}

/* 从标签栏改名：那时面板没开，行也不在眼前，就地换输入框无从谈起，
   所以单独给一个只有输入框的弹层。保存成功后交给调用方的收尾回调。 */
function renameDialog(item, after) {
  const box = document.createElement('input');
  box.type = 'text';
  box.className = 'gd-rename-input';
  box.maxLength = 40;
  box.value = item.title;
  const wrap = el('div', 'ctxdlg-text');
  wrap.appendChild(box);
  G.ctxmenuDialog.open({
    title: '改名',
    okText: '保存',
    body: wrap,
    onOk: async (close) => {
      const name = box.value.trim();
      if (!name || name === item.title) { close(); return; }
      try {
        await call('ai_session_rename', { session_id: item.id, title: name });
      } catch (err) {
        return;                             // call() 已经提示失败原因
      }
      close();
      await (after || afterChange)();
    },
  });
  box.focus();
  box.select();
}

K.sessionPanel = { open, close: closeAll, menuFor, renameDialog };
})(window.Garden);
