window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 关于：版本与运行时信息。版本号等后端提供，本期先按占位展示。

const { el } = G.ui;

const VERSIONS = [['应用版本', '—'], ['数据版本', '2.0'], ['最后修改', '—']];
const RUNTIME = [['后端', 'Python 3.11 · 标准库'], ['前端', '原生 JS，无构建链'],
  ['传输', 'WebSocket · 仅 127.0.0.1']];

function mount(host) {
  host.appendChild(kvGroup('版本', VERSIONS, ''));
  host.appendChild(kvGroup('运行时', RUNTIME, ''));
}

function kvGroup(label, rows, hint) {
  const wrap = el('div', 'set-group');
  wrap.appendChild(el('div', 'set-label', label));
  const kv = el('div', 'kv-list');
  for (const [k, v] of rows) {
    const line = el('div', 'kv');
    line.appendChild(el('span', 'k', k));
    line.appendChild(el('span', `v${v === '—' ? '' : ' mono'}`, v));
    kv.appendChild(line);
  }
  wrap.appendChild(kv);
  if (hint) wrap.appendChild(el('div', 'set-hint', hint));
  return wrap;
}

G.settings.register({ id: 'about', label: '关于', mount });
})(window.Garden);
