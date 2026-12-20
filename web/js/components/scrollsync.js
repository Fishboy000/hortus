/* 预览 ↔ 编辑滚动位置同步（正文内容定位）。
   旧实现只认 h1~h3 标题：没有标题的笔记退回「滚动比例」，预览等宽字体折行和
   编辑区等宽字体折行差很多，手机上很容易从 C 段跳回 A 段。
   现在 markdown 每个原文行都写 data-src（代码块/表格写起始行 + 行数），
   这里按「视觉中心落在第几行原文、行内纵向比例」双向换算：
   - 编辑区 textarea 没有逐行 DOM：用同字体/同宽/同折行的隐藏镜像量每行 top/height；
   - 预览区直接量 [data-src] 元素的 rect；
   - 两边都把锚点行摆到视口高度的 50% 处。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));

function lineHeightOf(el) {
  const cs = getComputedStyle(el);
  const lh = parseFloat(cs.lineHeight);
  if (Number.isFinite(lh) && lh > 0) return lh;
  return (parseFloat(cs.fontSize) || 16) * 1.5;
}

/* 用隐藏镜像复刻 textarea 的排版：同一套 padding / 字体 / 折行，每个原文行一个
   div，量出每行在滚动内容里的 top 与 height。量完立刻移除，不留在 DOM。 */
function measureTextarea(ta) {
  const cs = getComputedStyle(ta);
  const mirror = document.createElement('div');
  mirror.setAttribute('aria-hidden', 'true');
  const style = mirror.style;
  style.position = 'absolute';
  style.left = '-99999px';
  style.top = '0';
  style.visibility = 'hidden';
  style.pointerEvents = 'none';
  style.boxSizing = 'border-box';
  style.width = Math.max(0, ta.clientWidth) + 'px';
  style.margin = '0';
  style.border = '0';
  style.paddingTop = cs.paddingTop;
  style.paddingRight = cs.paddingRight;
  style.paddingBottom = cs.paddingBottom;
  style.paddingLeft = cs.paddingLeft;
  style.fontFamily = cs.fontFamily;
  style.fontSize = cs.fontSize;
  style.fontWeight = cs.fontWeight;
  style.fontStyle = cs.fontStyle;
  style.lineHeight = cs.lineHeight;
  style.letterSpacing = cs.letterSpacing;
  style.textTransform = cs.textTransform;
  style.textIndent = cs.textIndent;
  style.textAlign = cs.textAlign;
  style.whiteSpace = 'pre-wrap';
  style.overflowWrap = cs.overflowWrap === 'normal' ? 'break-word' : cs.overflowWrap;
  style.wordBreak = cs.wordBreak;
  style.tabSize = cs.tabSize;
  const lh = lineHeightOf(ta);
  const lines = String(ta.value || '').split(/\r?\n/);
  for (const line of lines) {
    const row = document.createElement('div');
    row.style.minHeight = lh + 'px';
    if (line) row.textContent = line;
    mirror.appendChild(row);
  }
  document.body.appendChild(mirror);
  const rows = Array.from(mirror.children).map((row) => ({
    top: row.offsetTop,
    height: row.offsetHeight || lh,
  }));
  mirror.remove();
  return rows;
}

/* 编辑区：取当前视觉中心落在第几行原文 + 行内比例 */
function captureEditor(ta) {
  if (!ta) return null;
  const rows = measureTextarea(ta);
  if (!rows.length) return null;
  const center = ta.scrollTop + ta.clientHeight / 2;
  let idx = rows.length - 1;
  for (let i = 0; i < rows.length; i += 1) {
    const r = rows[i];
    if (center < r.top + r.height) { idx = i; break; }
  }
  const row = rows[idx];
  const frac = row.height > 0 ? clamp((center - row.top) / row.height, 0, 1) : 0;
  return { line: idx, frac };
}

/* 编辑区：把锚点行（含行内比例）摆到视口 50% 处 */
function placeEditor(ta, anchor) {
  if (!ta || !anchor) return false;
  const rows = measureTextarea(ta);
  if (!rows.length) return false;
  const idx = clamp(Math.round(Number(anchor.line) || 0), 0, rows.length - 1);
  const row = rows[idx];
  const frac = clamp(Number(anchor.frac) || 0, 0, 1);
  const max = Math.max(0, ta.scrollHeight - ta.clientHeight);
  ta.scrollTop = clamp(row.top + frac * row.height - ta.clientHeight / 2, 0, max);
  return true;
}

/* 光标放到锚点行首（focus 时 preventScroll 不会把视图拉回开头） */
function caretAtSourceLine(ta, line) {
  if (!ta) return;
  const lines = String(ta.value || '').split(/\r?\n/);
  const idx = clamp(Math.round(Number(line) || 0), 0, lines.length - 1);
  let offset = 0;
  for (let i = 0; i < idx; i += 1) offset += lines[i].length + 1;
  ta.setSelectionRange(offset, offset);
}

function previewItems(md) {
  return Array.from(md.querySelectorAll('[data-src]')).map((el) => {
    const line = Number(el.dataset.src);
    if (!Number.isFinite(line)) return null;
    const count = Math.max(1, Number(el.dataset.srcCount) || 1);
    return { el, line, count };
  }).filter(Boolean);
}

/* 预览区：取当前视觉中心对应的原文行 + 行内比例 */
function capturePreview(body) {
  if (!body) return null;
  const md = body.querySelector('.md');
  if (!md) return null;
  const items = previewItems(md);
  if (!items.length) return null;
  const centerY = body.getBoundingClientRect().top + body.clientHeight / 2;
  let best = null;
  let bestDist = Infinity;
  for (const it of items) {
    const r = it.el.getBoundingClientRect();
    if (!(r.height > 0)) continue;
    let dist = 0;
    let frac = 0;
    if (centerY < r.top) {
      dist = r.top - centerY;
      frac = 0;
    } else if (centerY > r.bottom) {
      dist = centerY - r.bottom;
      frac = 1;
    } else {
      frac = clamp((centerY - r.top) / r.height, 0, 1);
    }
    if (dist < bestDist) {
      bestDist = dist;
      const pos = Math.min(it.count - 1e-6, Math.max(0, frac) * it.count);
      const delta = Math.floor(pos);
      best = { line: it.line + delta, frac: clamp(pos - delta, 0, 1) };
    }
  }
  return best;
}

/* 预览区：把锚点行摆到视口 50% 处；空白行/行内找不到对应块时吸附到最近的下一块 */
function placePreview(body, anchor) {
  if (!body || !anchor) return false;
  const md = body.querySelector('.md');
  if (!md) return false;
  const items = previewItems(md).filter((it) => it.el.getBoundingClientRect().height > 0);
  if (!items.length) return false;
  const line = Math.max(0, Math.round(Number(anchor.line) || 0));
  let frac = clamp(Number(anchor.frac) || 0, 0, 1);
  let target = items.find((it) => line >= it.line && line < it.line + it.count);
  if (!target) {
    target = items.find((it) => it.line > line);
    if (target) frac = 0;
    else {
      target = items[items.length - 1];
      frac = 1;
    }
  }
  const r = target.el.getBoundingClientRect();
  const br = body.getBoundingClientRect();
  const contentTop = r.top - br.top + body.scrollTop;
  const rel = target.count > 1
    ? clamp((line - target.line + frac) / target.count, 0, 1)
    : frac;
  const targetY = contentTop + rel * r.height;
  const max = Math.max(0, body.scrollHeight - body.clientHeight);
  body.scrollTop = clamp(targetY - body.clientHeight / 2, 0, max);
  return true;
}

G.scrollsync = { capturePreview, placePreview, captureEditor, placeEditor, caretAtSourceLine };
})(window.Garden);