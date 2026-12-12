window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 回收站列表行「点开看全文」：懒加载正文，连带显示子项、字数截断与时间戳。
// 从 trashpanel.js 拆出来——那个文件已经顶到行数红线，这段与 tab / 操作无关。

const { el } = G.ui;

async function toggleRow(row, api) {
  if (row.classList.contains('open')) {
    row.classList.remove('open');
    return;
  }
  const body = row.querySelector('.trash-body');
  if (!body.dataset.loaded) {
    body.textContent = '读取中…';
    try {
      const detail = await api.trashDetail(Number(row.dataset.index));
      fillBody(body, detail);
      body.dataset.loaded = '1';        // 只有成功才记「已加载」，失败后还能再点一次重试
    } catch (err) {
      // 以前没有 try/catch：业务错误一抛，行就永久停在「读取中…」，也不会展开、不会重试
      // （2026-11-28 体检 P2-22）。错误提示由 api 层 toast 过，这里只把行恢复成可重试态。
      body.textContent = '';
      body.appendChild(note('读取失败，再点一次重试'));
      body.dataset.loaded = '';
      return;
    }
  }
  row.classList.add('open');
}

function note(text) {
  return el('div', 'trash-note', text);
}

function childList(children) {
  return children.map((c) => c.name + (c.content_len ? `（${c.content_len} 字）` : '')).join('、');
}

function fillBody(body, detail) {
  body.textContent = '';
  if (!detail) {
    body.appendChild(note('读取失败，请重试'));
    return;
  }
  const text = detail.content || '';
  body.appendChild(el('div', '', text || '这条没有正文'));
  if (detail.truncated) {
    body.appendChild(note(`正文共 ${detail.full_len} 字，此处只显示前 ${text.length} 字`));
  }
  if (detail.children && detail.children.length) {
    body.appendChild(note(`连带删除 ${detail.children.length} 项：${childList(detail.children)}`));
  }
  if (detail.updated_at) body.appendChild(note(`最后修改 ${detail.updated_at}`));
  if (detail.created_at) body.appendChild(note(`创建于 ${detail.created_at}`));
}

G.trashexpand = { toggleRow };
})(window.Garden);
