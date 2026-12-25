/* 白板「添加附件引用」选择窗。
   外壳与节点选择器（ctxmenu-move 的 openTarget）**同一套**：吸顶搜索条 .pick-search
   + .pick-tree 里的 .pick 行（折叠箭头位 / 图标 / 名字 / 右侧说明），样式全走
   ctxmenu-dialogs.css，本文件不另造外观。区别只有数据源是附件列表、右侧说明位留空。
   选行 → 「添加到白板」→ 回调 item。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const { api } = G.api;
const LIMIT = 200;                       // 大库不让对话框一次画几千行

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

/* 图标跟卡片一致：图片 / 视频用 image，其余按文档 */
function iconOf(item) {
  const kind = B.geo.fileKind(item.rel || item.relative_path || item.name || '');
  return kind === 'image' || kind === 'video' ? 'image' : 'doc';
}

function rowOf(item, view) {
  const row = el('div', 'pick' + (view.pick === item ? ' on' : ''));
  row.appendChild(el('span', 'pc'));                 // 没有子级，箭头位留空占宽
  const pi = el('span', 'pi');
  G.icons.fill(pi, iconOf(item), 14);
  row.appendChild(pi);
  row.appendChild(el('span', 'pn', item.name || item.rel || ''));
  row.appendChild(el('span', 'pm'));
  row.title = item.rel || item.name || '';
  row.addEventListener('click', () => {
    if (view.pick === item) return view.submit();    // 再点已选中的行 = 确认（同「添加到白板」）
    view.list.querySelectorAll('.pick').forEach((p) => p.classList.remove('on'));
    row.classList.add('on');
    view.pick = item;
    view.okBtn.disabled = false;
  });
  return row;
}

function paint(view) {
  const q = String(view.query || '').trim().toLowerCase();
  view.list.replaceChildren();
  const shown = view.items.filter((it) => !q
    || String(it.name || it.rel || '').toLowerCase().includes(q));
  if (!shown.length) {
    view.list.appendChild(el('div', 'ctxdlg-empty',
      view.items.length ? '没有匹配的附件' : '库里还没有附件'));
    return;
  }
  shown.slice(0, LIMIT).forEach((it) => view.list.appendChild(rowOf(it, view)));
}

function pickAttachment(onPick) {
  const ui = G.ctxmenuDialog.open({
    title: '选择要引用的附件', hint: '', okText: '添加到白板', okDisabled: true,
    picker: true });                       // 选择器档：底栏按钮与欢迎页主按钮同款
  const bar = el('div', 'pick-search');
  const input = el('input');
  input.type = 'search';
  input.placeholder = '搜索文件名…';
  bar.appendChild(input);
  const list = el('div', 'pick-tree');
  ui.body.append(bar, list);
  input.focus();

  const view = { items: [], query: '', pick: null, list, okBtn: ui.okBtn };
  view.submit = () => {
    if (!view.pick) return;
    ui.close();
    onPick(view.pick);
  };
  input.addEventListener('input', () => { view.query = input.value; paint(view); });
  // 焦点在搜索框时弹层那套 Esc 会主动放手，得自己收（并挡住冒泡，否则全局「Esc 退出白板」接手）
  input.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape') return;
    ev.preventDefault();
    ev.stopPropagation();
    ui.close();
  });
  ui.okBtn.addEventListener('click', () => view.submit());
  paint(view);

  api.attachmentsList(null, true, '', 'all').then((res) => {
    view.items = (res && res.items) || [];
    paint(view);
  }).catch(() => {
    view.items = [];
    list.replaceChildren(el('div', 'ctxdlg-empty', '附件列表没拿到'));
  });
}

B.pickAttachment = pickAttachment;
})(window.Garden);
