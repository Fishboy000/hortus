window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 回收站面板：列表 / 展开看全文 / 恢复 / 彻底删除 / 清空。
// 条目身份一律用后端给的 index：旧数据 node id 会重复，按 id 找必命中错的。
// 危险操作（彻底删除 / 清空）用「按钮原地变红 + 再点一次」的 inline 确认，3 秒不点复原。
// 顶部 tab 拆在 trashtabs.js，展开全文拆在 trashexpand.js：这里持有 view 状态、
// 按 view 分派渲染与清空——笔记清软件回收站，附件清系统回收站里本库的条目。

const { el, toast, failCard, busyScope } = G.ui;
const { api } = G.api;

const ARM_MS = 3000;

const refs = {};
const timers = new WeakMap();
let ctx = null;
let busy = false;
let view = 'nodes';       // 当前视图：'nodes' 笔记 | 'attachments' 附件（默认笔记）
let loadSeq = 0;          // 连点 tab / 反复开关时只认最后一次
let cached = null;        // 最近一次结果：首屏只取节点，附件随后补进同一份缓存

const FOOT_NODE = '点一行看全文　·　悬停出操作';
const FOOT_ATT = '附件在系统回收站里';

function init(options) {
  ctx = options || {};
  refs.mask = document.getElementById('trashMask');
  refs.list = document.getElementById('trashList');
  refs.count = document.getElementById('trashCount');
  refs.close = document.getElementById('trashClose');
  refs.clear = document.getElementById('trashClear');
  refs.foot = document.getElementById('trashFoot');
  refs.tabs = document.getElementById('trashTabs');
  refs.tabNodes = document.getElementById('trashTabNodes');
  refs.tabAtts = document.getElementById('trashTabAtts');
  if (!refs.mask || !refs.list) return;
  refs.close.addEventListener('click', close);
  refs.mask.addEventListener('click', (event) => {
    if (event.target === refs.mask) close();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && isOpen()) {
      event.stopPropagation();     // 面板自己吃掉 Esc，别让 app-keys 的「返回上一级」跟着跳
      close();
    }
  });
  refs.clear.addEventListener('click', onClear);
  refs.list.addEventListener('click', onListClick);
  if (G.trashtabs) G.trashtabs.init(refs, {
    getView: () => view,
    // 切 tab 只换视图：首屏节点先到，附件那一侧按需补扫，不挡笔记列表。
    onSwitch: (v) => {
      view = v;
      if (!cached) { reload(); return; }
      paintView();
      if (v === 'attachments' && !cached.attLoaded) loadAttachments(loadSeq);
    },
  });
}

function isOpen() {
  return refs.mask && !refs.mask.hidden;
}

async function open() {
  if (!refs.mask) return;
  refs.mask.hidden = false;
  view = 'nodes';          // 每次打开都回到默认的「笔记」视图
  await reload(true);
}

function close() {
  if (refs.mask) refs.mask.hidden = true;
}

function toggle() {
  if (isOpen()) close();
  else open();
}

async function reload(force) {
  const my = ++loadSeq;
  if (force && refs.list) refs.list.textContent = '';   // 打开时旧列表可能正缺刚删的那条
  G.trashskel.schedule(refs.list, my, (token) => token === loadSeq, force);
  // 首屏只拿节点：系统回收站附件扫描很慢，不能让它挡着刚删的那条。
  const data = await api.trashList({ nodes: true, attachments: false }).catch(() => null);
  G.trashskel.clear();
  if (my !== loadSeq) return;
  if (!data) {
    if (G.trashskel.consume()) refs.list.textContent = '';   // 撤骨架，走失败卡
    // 首帧不能留白：空白读起来像「回收站是空的」
    if (!refs.list.childElementCount) {
      refs.clear.hidden = true;         // 没取到数据不能清空
      refs.list.appendChild(failCard({
        className: 'trash-empty',
        text: '回收站没有取到',
        hint: '',
        onRetry: reload,
      }));
    }
    return;
  }
  const items = data.items ? data.items : [];
  cached = {
    items, att: null, attSupported: true,
    attLoaded: false, attLoading: false, attError: false,
    nodeTotal: items.length, attTotal: null,
  };
  paintView();
  if (G.trashskel.consume()) G.trashskel.fadeIn(refs.list);  // 骨架 → 真实列表：淡一下
  loadAttachments(my);
}

async function loadAttachments(my) {
  if (!cached || cached.attLoading || cached.attLoaded) return;
  cached.attLoading = true;
  if (view === 'attachments') paintView();
  else if (G.trashtabs) G.trashtabs.sync(cached.nodeTotal, cached.attTotal, cached.attSupported, view);

  const data = await api.trashList({ nodes: false, attachments: true }).catch(() => null);
  if (my !== loadSeq || !cached) return;
  cached.attLoading = false;
  const att = data && data.attachments;
  if (!att) {
    cached.attError = true;
  } else {
    cached.att = att;
    cached.attSupported = att.supported !== false;
    cached.attTotal = (att.items || []).length;
    cached.attLoaded = true;
  }
  // 当前侧空、另一侧还有：附件补扫回来后再落到有内容的一侧
  if (view === 'nodes' && !cached.nodeTotal && cached.attTotal) view = 'attachments';
  paintView();
}

/* 用缓存重画当前这一侧：切 tab 走这里，不发请求。 */
function paintView() {
  if (!cached) return;
  if (G.trashtabs) G.trashtabs.sync(cached.nodeTotal, cached.attTotal, cached.attSupported, view);
  refs.list.textContent = '';
  disarm(refs.clear);                  // 重画后残留的二次确认作废
  refs.clear.hidden = true;            // 先藏，由各视图按自己的条数放出来
  if (view === 'attachments') renderAttachments(cached.att, cached.attTotal);
  else renderNodes(cached.items, cached.nodeTotal);
}

function renderNodes(items, nodeTotal) {
  refs.count.textContent = nodeTotal ? nodeTotal + ' 项' : '';
  refs.clear.hidden = !nodeTotal;
  refs.foot.hidden = !nodeTotal;
  refs.foot.textContent = FOOT_NODE;
  if (!nodeTotal) {
    refs.list.appendChild(emptyBlock('回收站是空的', '删除的笔记会出现在这里'));
    return;
  }
  for (const item of items) refs.list.appendChild(buildRow(item));
}

function renderAttachments(att, attTotal) {
  if (attTotal === null || attTotal === undefined) {
    refs.count.textContent = '';
    refs.clear.hidden = true;
    refs.foot.hidden = true;
    if (cached && cached.attError) {
      refs.list.appendChild(failCard({
        className: 'trash-empty',
        text: '附件回收站没有取到',
        hint: '',
        onRetry: () => loadAttachments(loadSeq),
      }));
    } else {
      refs.list.appendChild(emptyBlock('正在读取附件回收站…', '系统回收站里附件多时会稍慢'));
    }
    return;
  }
  refs.count.textContent = attTotal ? attTotal + ' 项' : '';
  refs.clear.hidden = !attTotal;
  refs.foot.hidden = !attTotal;
  refs.foot.textContent = FOOT_ATT;
  if (!attTotal) {
    refs.list.appendChild(emptyBlock('附件回收站是空的', '从软件删除的附件会出现在这里'));
    return;
  }
  if (G.trashattach) refs.list.appendChild(G.trashattach.section(att));
}

function emptyBlock(big, sub) {
  const box = el('div', 'trash-empty');
  box.appendChild(el('div', 'big', big));
  box.appendChild(el('div', 'sub', sub));
  return box;
}

function buildRow(item) {
  const row = el('div', 'trash-row');
  row.dataset.index = item.index;
  row.appendChild(iconNode(item.type));

  const main = el('div', 'trash-main');
  const line = el('div', 'trash-line');
  line.appendChild(el('span', 'trash-name', item.name));
  line.appendChild(el('span', 'trash-time', shortTime(item.deleted_at)));
  main.appendChild(line);
  main.appendChild(snippetNode(item));
  main.appendChild(metaNode(item));
  main.appendChild(el('div', 'trash-body'));
  row.appendChild(main);
  row.appendChild(actionsNode());

  if (item.broken) row.title = '这条结构异常，只能彻底删除';
  return row;
}

function iconNode() {
  // 不分类型：回收站里统一一个图标
  const box = el('div', 'trash-ico');
  box.innerHTML = '<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor"'
    + ' stroke-width="1" stroke-linejoin="round"><path d="M1.5 3.5h4l1 1.5h6v6.5h-11z"/></svg>';
  return box;
}

function snippetNode(item) {
  if (item.snippet) return el('div', 'trash-snippet', item.snippet);
  const names = (item.child_names || []).join('、');
  if (names) {
    return el('div', 'trash-snippet', `没有正文 · 连带 ${item.count - 1} 项：${names}`);
  }
  return el('div', 'trash-snippet', '（没有正文）');
}

function metaNode(item) {
  const parts = [];
  if (item.count > 1) parts.push(`含 ${item.count} 项`);
  parts.push('原位置：' + (item.where || '未知'));
  if (item.starred) parts.push('★');
  if (item.tags && item.tags.length) parts.push(item.tags.map((t) => '#' + t).join(' '));
  const node = el('div', 'trash-meta', parts.join(' · '));
  if (item.where_state === 'gone' || item.where_state === 'trashed') {
    node.classList.add('warn');
  }
  if (item.where_full) node.title = '原位置：' + item.where_full;
  return node;
}

function actionsNode() {
  const box = el('div', 'trash-acts');
  const restore = el('button', 'trash-btn ok', '恢复');
  restore.type = 'button';
  restore.dataset.op = 'restore';
  const purge = el('button', 'trash-btn danger', '删除');
  purge.type = 'button';
  purge.dataset.op = 'purge';
  box.appendChild(restore);
  box.appendChild(purge);
  return box;
}

function armThen(btn, label, run) {
  if (btn.dataset.armed === '1') {
    disarm(btn);
    run();
    return;
  }
  btn.dataset.armed = '1';
  btn.dataset.old = btn.textContent;
  btn.textContent = label;
  btn.classList.add('armed');
  const row = btn.closest('.trash-row');
  if (row) row.classList.add('armed');   // 鼠标移开也别把二次确认收回去
  timers.set(btn, setTimeout(() => disarm(btn), ARM_MS));
}

function disarm(btn) {
  const timer = timers.get(btn);
  if (timer) clearTimeout(timer);
  timers.delete(btn);
  if (btn.dataset.armed !== '1') return;
  btn.dataset.armed = '0';
  btn.classList.remove('armed');
  const row = btn.closest('.trash-row');
  if (row) row.classList.remove('armed');
  if (btn.dataset.old) btn.textContent = btn.dataset.old;
}

async function onListClick(event) {
  const btn = event.target.closest('.trash-btn');
  if (btn) {
    await onAction(btn);
    return;
  }
  const row = event.target.closest('.trash-row');
  if (row && G.trashexpand) await G.trashexpand.toggleRow(row, api);
}

async function onAction(btn) {
  if (busy) return;
  const row = btn.closest('.trash-row');
  const index = Number(row.dataset.index);
  const name = row.querySelector('.trash-name').textContent;
  if (btn.dataset.op === 'restore') {
    await runAction('restore', index, name, btn, row);
    return;
  }
  armThen(btn, '确认删除？', () => runAction('purge', index, name, btn, row));
}

async function runAction(op, index, name, btn, row) {
  if (busy) return;
  busy = true;
  // 恢复要落盘、删除要遍历子树：先把这一行锁住，别让按钮看着还能点
  const done = busyScope(row, btn, op === 'restore' ? '恢复中…' : '删除中…');
  try {
    if (op === 'restore') {
      await api.trashRestore(index);
      toast(`已恢复「${name}」`);
      if (ctx.onRestored) await ctx.onRestored();
    } else {
      await api.trashPurge(index);
      toast(`已彻底删除「${name}」`);
    }
    await reload();
  } catch (err) {
    /* api 层已 toast 过错误 */
  } finally {
    done();
    busy = false;
  }
}

async function onClear() {
  if (busy) return;
  const attView = view === 'attachments';   // 只数当前视图的行，算进另一侧会虚报
  const total = refs.list.querySelectorAll(attView ? '.trash-att' : '.trash-row[data-index]').length;
  if (!total) return;
  armThen(refs.clear, `确认清空 ${total} 项？`, async () => {
    busy = true;
    // 附件那侧是一项一项删的，能走半分钟：按钮自己也要显示在做什么
    const done = busyScope(refs.clear, refs.clear, '清空中…');
    try {
      if (attView) {
        const res = await api.trashAttachmentEmpty();
        const failed = (res && res.failed) || [];
        // 桥断了拿到的是 null（已提示过离线），不能报「已清空」
        if (res) {
          toast(failed.length ? `已清空 ${res.count} 个附件，${failed.length} 个失败` : '已清空附件回收站');
        }
      } else {
        const res = await api.trashEmpty();
        // 桥断了拿到 null；count 是真正删掉的条数。行数 >0 时清出 0 项一定是没清成，
        // 不能照样报「已清空」（2026-11-28 体检 P2-21）：提示要和列表实际状态一致。
        if (!res) toast('回收站没清空（后端没响应）');
        else if (res.count > 0) toast(`已清空回收站（${res.count} 项）`);
        else toast('回收站没有清掉任何一项，请重试');
      }
      await reload();
    } catch (err) {
      /* api 层已 toast 过错误 */
    } finally {
      done();
      busy = false;
    }
  });
}

function shortTime(stamp) {
  const text = String(stamp || '');
  return text.length >= 16 ? text.slice(5, 16) : text;
}

G.trashpanel = { init, open, close, toggle, isOpen, reload };
})(window.Garden);
