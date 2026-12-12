window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 表格：`| a | b |` + 第二行 `|:--|--:|` 决定对齐（同 v1 markdown_renderer 的三对齐口径）。
// v2 出 HTML 表格，不再画 ASCII 框线。

const SEP_CELL = /^:?-{1,}:?$/;

function isRow(line) {
  const t = (line || '').trim();
  return t.startsWith('|') && t.split('|').length >= 3;
}

function isSeparator(line) {
  const t = (line || '').trim();
  if (!t.startsWith('|')) return false;
  const parts = cells(t);
  return parts.length > 0 && parts.every((c) => SEP_CELL.test(c.replace(/\s/g, '')));
}

function cells(line) {
  const t = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return t.split('|').map((c) => c.trim());
}

function alignOf(sep) {
  const s = sep.replace(/\s/g, '');
  const left = s.startsWith(':');
  const right = s.endsWith(':');
  if (left && right) return 'center';
  if (right) return 'right';
  if (left) return 'left';
  return '';
}

/* 从第 start 行开始收一张表；不像表就返回 null（交回普通段落处理） */
function collect(lines, start) {
  if (!isRow(lines[start])) return null;
  if (start + 1 >= lines.length || !isSeparator(lines[start + 1])) return null;

  const head = cells(lines[start]);
  const aligns = cells(lines[start + 1]).map(alignOf);
  const body = [];
  let i = start + 2;
  while (i < lines.length && isRow(lines[i])) {
    body.push(cells(lines[i]));
    i += 1;
  }
  return { html: render(head, aligns, body), next: i };
}

function render(head, aligns, body) {
  const style = (idx) => (aligns[idx] ? ` style="text-align:${aligns[idx]}"` : '');
  const md = G.markdown.inline;                     // 单元格里也吃行内语法
  const thead = `<thead><tr>${head.map((c, idx) =>
    `<th${style(idx)}>${md(c)}</th>`).join('')}</tr></thead>`;
  const rows = body.map((row) => `<tr>${head.map((_h, idx) =>
    `<td${style(idx)}>${md(row[idx] || '')}</td>`).join('')}</tr>`);
  const tbody = rows.length ? `<tbody>${rows.join('')}</tbody>` : '';
  return `<div class="md-table"><table>${thead}${tbody}</table></div>`;
}

G.markdownTable = { isRow, isSeparator, collect };
})(window.Garden);
