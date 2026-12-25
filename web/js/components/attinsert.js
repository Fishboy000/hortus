window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 编辑器右键「插入附件」：两种写法 —— 图片 `![](名字)`（预览内嵌出图）、
// 文字链接 `[名字](名字)`（点击打开）。选择页复用「移动到…」的 ctxmenuDialog 外壳 +
// 吸顶搜索 + .pick 列表：默认列当前笔记附件，输入关键词时后端按名全库检索。
// 插入走 editor.insert()（editor.js），选区被替换、光标落在插入串后、触发自动保存。

const { api } = G.api;
const store = G.store;
const { el, toast } = G.ui;

/* 每次重渲染 textarea 都是新元素，ctxmenu.bind 的 WeakSet 不会重复绑。 */
function bind(ta, editor) {
  G.ctxmenu.bind(ta, () => menu(ta, editor));
}

/* 菜单 = 编辑操作（剪切/复制/粘贴/全选）+ 插入附件两类。拦了默认菜单就得把复制粘贴
   补回来，否则编辑器里右键复制会整体消失。 */
function menu(ta, editor) {
  return [
    { label: '剪切', icon: '✂', key: 'Ctrl+X', run: () => exec(ta, 'cut') },
    { label: '复制', icon: '⧉', key: 'Ctrl+C', run: () => exec(ta, 'copy') },
    { label: '粘贴', icon: '📋', key: 'Ctrl+V', run: () => exec(ta, 'paste') },
    { label: '全选', icon: '▤', key: 'Ctrl+A', run: () => exec(ta, 'selectAll') },
    { sep: true },
    { label: '插入图片…', icon: '🖼', run: () => open(editor, 'image') },
    { label: '插入附件链接…', icon: '🔗', run: () => open(editor, 'link') },
    { sep: true },
    { label: '查看历史版本…', icon: '📜', run: () => openHistory(editor) },
  ];
}

function exec(ta, cmd) {
  ta.focus();
  if (cmd === 'selectAll') { ta.select(); return; }
  try { document.execCommand(cmd); } catch (err) { /* 剪贴板权限被拒就什么都不做 */ }
}

/* 编辑器内右键的第三个入口：看本篇的正文历史（与树节点右键同一个面板）。 */
function openHistory(editor) {
  const id = (editor && editor.nodeId !== null && editor.nodeId !== undefined)
    ? editor.nodeId : store.get().selectedId;
  if (!G.historyPanel) return toast('历史面板还没加载');
  if (id === null || id === undefined) return toast('先选中一篇笔记');
  return G.historyPanel.open({ nodeId: id });
}

/* 选择页：单击即插入，无需确定按钮，所以把 ok 按钮藏掉、只留取消 / Esc / 点遮罩。 */
function open(editor, mode) {
  const nodeId = (editor && editor.nodeId !== null && editor.nodeId !== undefined)
    ? editor.nodeId : store.get().selectedId;
  const dlg = G.ctxmenuDialog.open({
    title: mode === 'image' ? '插入图片' : '插入附件链接',
    hint: '',
    okText: '插入',
    okDisabled: true,
    picker: true,                          // 选择器档：底栏取消与欢迎页主按钮同款
    onOk: () => {},
  });
  dlg.okBtn.style.display = 'none';
  const state = { editor, mode, nodeId, dlg, seq: 0 };
  buildPicker(state);
  load(state, '');
}

function buildPicker(state) {
  const bar = el('div', 'pick-search');
  const input = el('input');
  input.type = 'search';
  input.placeholder = '搜索附件名…';
  // 有词时是全库检索（api.attachmentsList），敲三个字就是三次往返 + 三次整列表重建。
  // 与 views/attachments.js 同一口径：180ms 防抖，seq 仍挡迟到结果。
  const runLoad = G.ui.debounce((kw) => load(state, kw), 180);
  input.addEventListener('input', () => runLoad(input.value.trim()));
  bar.appendChild(input);
  const list = el('div', 'pick-tree');
  state.list = list;
  state.dlg.body.appendChild(bar);
  state.dlg.body.appendChild(list);
  input.focus();
}

/* 空关键词 = 当前笔记附件；有词 = 后端按名全库检索（list_all 的 keyword 语义）。 */
async function load(state, keyword) {
  const my = ++state.seq;
  let res = null;
  try {
    res = keyword
      ? await api.attachmentsList(null, false, keyword)
      : await api.attachmentsOf(state.nodeId);
  } catch (err) {
    res = null;
  }
  if (my !== state.seq) return;              // 输入太快，只认最后一次
  renderList(state, res ? (res.items || []) : [], keyword, !res);
}

function renderList(state, items, keyword, failed) {
  const list = state.list;
  list.textContent = '';
  if (failed) {
    list.appendChild(el('div', 'ctxdlg-empty', '未能获取附件列表'));
    return;
  }
  const shown = items.filter((it) =>
    state.mode !== 'image' || G.markdownMedia.isImage(it.suffix || ''));
  if (!shown.length) {
    list.appendChild(el('div', 'ctxdlg-empty',
      keyword ? '没有匹配的附件' : '当前笔记没有可插入的附件'));
    return;
  }
  for (const item of shown) list.appendChild(row(item, state));
}

function row(item, state) {
  const dead = item.exists === false;
  const r = el('div', `pick${dead ? ' off' : ''}`);
  const icon = dead ? 'close' : (G.markdownMedia.isImage(item.suffix || '') ? 'image' : 'clip');
  const pi = el('span', 'pi');
  G.icons.fill(pi, icon, 14);
  r.appendChild(pi);
  r.appendChild(el('span', 'pn', item.name || '(未命名附件)'));
  r.appendChild(el('span', 'pm', item.node_name || ''));
  if (dead) {
    r.title = '文件不在了，可在对账里认领或忽略';
    return r;
  }
  r.addEventListener('click', () => apply(state, item));
  return r;
}

function apply(state, item) {
  state.dlg.close();
  const md = markdownFor(state.mode, item);
  if (!state.editor.insert(md)) toast('插入失败：正文不在编辑态');
}

/* 名字含 ) 会提前闭合 destination，退回 id 形式；label 含 ] 会提前闭合方括号，
   统一走 markdownMedia.linkText / imageText（与 attachmenu.copyLink 同口径）。 */
function markdownFor(mode, item) {
  return mode === 'image'
    ? G.markdownMedia.imageText(item.name, item.id)
    : G.markdownMedia.linkText(item.name, item.id);
}

G.attinsert = { bind, open };
})(window.Garden);
