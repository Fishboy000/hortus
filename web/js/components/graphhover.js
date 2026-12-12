window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 节点悬停信息卡（2026-12-02）：替掉原生 title —— 那个要等 1 秒、样式不受主题控制，
   而且只给一个名字。这里自绘一张跟着鼠标的小卡：名字 + 类型/层级 + 子节点 + 最近修改。
   卡片挂 body、fixed 定位，跟画布缩放平移无关；pointer-events 关掉，不挡鼠标。 */

const DELAY = 520;   // 与图标条的 tip 同一档：太短会跟着鼠标一路闪
const GAP = 14;

const TYPE = { folder: '文件夹', note: '笔记', dangling: '断链', board: '白板' };

let box = null;
let timer = 0;
let want = null;     // 当前鼠标所在的节点 id：延迟到点时它变了就不出卡

function node() {
  if (box) return box;
  box = document.createElement('div');
  box.className = 'gv-hover';
  box.hidden = true;
  document.body.appendChild(box);
  return box;
}

function esc(text) {
  return String(text == null ? '' : text).replace(/[&<>"]/g, (ch) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]));
}

/* 时间只认日期：图谱是看结构的，秒级时间戳在这张卡片上没有信息量 */
function day(value) {
  const s = String(value || '');
  return s ? s.slice(0, 10) : '';
}

function body(d) {
  const kind = TYPE[d.type] || d.type || '节点';
  const bits = [kind];
  if (d.depth != null) bits.push('第 ' + d.depth + ' 层');
  if (d.kids) bits.push(d.kids + ' 个子节点');
  let html = '<div class="gv-hover-name">' + (d.is_starred ? '★ ' : '') + esc(d.name) + '</div>'
    + '<div class="gv-hover-meta">' + esc(bits.join(' · ')) + '</div>';
  const when = day(d.updated_at);
  if (when) html += '<div class="gv-hover-meta">最后修改 ' + esc(when) + '</div>';
  return html;
}

function place(box_, x, y) {
  const r = box_.getBoundingClientRect();
  const left = Math.min(x + GAP, window.innerWidth - r.width - 8);
  const top = Math.min(y + GAP, window.innerHeight - r.height - 8);
  box_.style.left = Math.max(8, left) + 'px';
  box_.style.top = Math.max(8, top) + 'px';
}

function show(d, event) {
  if (!d || !event) return;
  window.clearTimeout(timer);
  want = String(d.id);
  const box_ = node();
  const at = { x: event.clientX, y: event.clientY };
  timer = window.setTimeout(() => {
    if (want !== String(d.id)) return;         // 等待期间已经换到别的节点
    box_.innerHTML = body(d);
    box_.hidden = false;
    place(box_, at.x, at.y);
  }, DELAY);
}

function hide() {
  window.clearTimeout(timer);
  want = null;
  if (box) box.hidden = true;
}

G.graphhover = { show, hide };
})(window.Garden);
