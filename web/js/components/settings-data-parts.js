window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 数据与备份的展示零件：组头 / kv 行 / 数字输入 / 容量与计数格式化。
// 单独成文件，settings-data.js 才不至于越过 400 行红线。

const { el } = G.ui;

function kvRow(k, v) {
  const line = el('div', 'kv');
  line.appendChild(el('span', 'k', k));
  line.appendChild(el('span', 'v mono', String(v)));
  return line;
}

/* 数字输入 + 加减：写库走 settings_set 白名单，后端校验范围，前端不另造一份默认值 */
function paramRow(label, hint, key, low, high, step, conf) {
  const row = el('div', 'set-data-param');
  const info = el('div', 'set-data-param-i');
  info.appendChild(el('div', 'set-data-param-t', label));
  info.appendChild(el('div', 'set-hint', hint));
  const box = el('div', 'stepper');
  const minus = el('button', '', '−');
  const input = el('input');
  input.type = 'number';
  input.min = String(low);
  input.max = String(high);
  input.step = String(step);
  const fallback = key === 'history_min_chars' ? 50 : 20;
  input.value = String(clamp(Number(conf[key]), low, high, fallback));
  const plus = el('button', '', '+');
  minus.type = 'button';
  plus.type = 'button';
  const commit = (value) => {
    const next = clamp(Number(value), low, high, fallback);
    input.value = String(next);
    G.api.api.settingsSet({ [key]: next }).catch(() => {});
  };
  minus.addEventListener('click', () => commit(Number(input.value) - step));
  plus.addEventListener('click', () => commit(Number(input.value) + step));
  input.addEventListener('change', () => commit(input.value));
  box.appendChild(minus);
  box.appendChild(input);
  box.appendChild(plus);
  row.appendChild(info);
  row.appendChild(box);
  return row;
}

function clamp(value, low, high, fallback) {
  if (!Number.isFinite(value)) return fallback;
  return Math.max(low, Math.min(high, Math.round(value)));
}

/* 统一组头：左侧「标题 + 一行说明」，右侧可选操作按钮 */
function group(label, hint, ctl) {
  const wrap = el('div', 'set-group');
  const head = el('div', 'set-data-head');
  const info = el('div', 'set-data-info');
  info.appendChild(el('div', 'set-label', label));
  if (hint) info.appendChild(el('div', 'set-hint', hint));
  head.appendChild(info);
  if (ctl) {
    const box = el('div', 'set-data-ctl');
    box.appendChild(ctl);
    head.appendChild(box);
  }
  wrap.appendChild(head);
  return wrap;
}

function attachmentTotal(counts) {
  if (!counts) return null;
  if (Number.isFinite(counts.total)) return counts.total;
  const map = counts.counts || {};
  const sum = Object.keys(map).reduce((acc, k) => acc + (Number(map[k]) || 0), 0);
  return Number.isFinite(sum) ? sum : null;
}

function fileBytes(stats, names) {
  if (!stats || !Array.isArray(stats.files)) return null;
  const wanted = new Set(names);
  const picked = stats.files.filter((f) => wanted.has(f.name));
  if (!picked.length) return null;
  return picked.reduce((acc, f) => acc + (Number(f.bytes) || 0), 0);
}

function num(value) {
  return Number.isFinite(value) ? String(value) : '—';
}

function chars(value) {
  if (!Number.isFinite(value)) return '—';
  if (value < 10000) return String(value);
  return `${(value / 10000).toFixed(1).replace(/\.0$/, '')}万`;
}

function bytes(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0) return '—';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(1)} GB`;
}

function path(stats, key) {
  const value = stats && stats[key];
  return value || '—';
}

G.settingsDataParts = {
  group, kvRow, paramRow, attachmentTotal, fileBytes, num, chars, bytes, path,
};
})(window.Garden);
