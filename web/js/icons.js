window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 统一线条图标（方案 A）：24×24 网格、纯描边、无填充、1.5 线宽、圆头圆角。
   颜色跟随 currentColor，不写死任何色值；线间空隙即页面背景，天然镂空。
   两种用法：
     · 静态 HTML：<span data-icon="gear" data-size="18"></span>（载入时自动填充）
     · 动态生成：G.icons.html('gear', 16) 拼进模板；或 G.icons.fill(el, '⚙', 16)
   旧代码里的 emoji 不用改，EMOJI 表会翻译成同名图标；查不到的照旧按文字显示。 */

const PATHS = {
  tree: '<path d="M5 4.5v13A2.5 2.5 0 0 0 7.5 20H12"/><path d="M5 10h5M5 15h5"/>'
    + '<path d="M10 10h.01M10 15h.01M12.5 20h.01M5 4.5h.01"/>',
  clip: '<path d="M21.4 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66'
    + 'l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.2V12l3.2 1.9"/>',
  // 历史：开口圆弧 + 逆时针箭头 + 指针（与 Material「history」同语义，线宽随本套）。
  history: '<path d="M4.6 12a7.5 7.5 0 1 1 2.2 5.3"/><path d="M3.9 8.3v3.9h3.9"/><path d="M12 7.7V12l2.9 1.8"/>',
  star: '<path d="M12 3.4l2.7 5.5 6 .9-4.35 4.24 1.03 6-5.38-2.83-5.38 2.83'
    + ' 1.03-6L3.3 9.8l6-.9z"/>',
  /* 收藏：音乐卡的右键菜单与红心按钮共用（20.8 / 21.2 略出 24 格内框，与 Feather 一致） */
  heart: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1.1L12 21.2l7.8-7.8 1-1z"/>',
  bolt: '<path d="M13.6 2.8 5.9 13.6h4.7l-.9 7.6 8.1-11.1h-4.7z"/>',
  compass: '<circle cx="12" cy="12" r="8.5"/><path d="M15.6 8.4l-2.1 5.1-5.1 2.1 2.1-5.1z"/>',
  moon: '<path d="M20.3 14.7A8.7 8.7 0 0 1 9.3 3.7 8.5 8.5 0 1 0 20.3 14.7z"/>',
  /* 嫩芽原路径只占 10.4×13.2 格，同 data-size 下只有齿轮的 0.51×0.63，顶栏里
     明显小一圈。按 1.3 倍等比放大并把中心移到 (12,12)：笔画框 13.6×17.2 格，
     只比原图大一点，刻意不与齿轮等高（1.6 倍会拉成细长条）。线宽仍由 .ic 的
     1.5 继承，不改 data-size，也不让描边被 transform 一起放大。 */
  leaf: '<path d="M12 20.6v-10.4"/><path d="M12 10.2c0-3.9-2.6-6.8-6.8-6.8 0 3.9 2.6 6.8 6.8 6.8z"/>'
    + '<path d="M12 10.2c0-3.9 2.6-6.8 6.8-6.8 0 3.9-2.6 6.8-6.8 6.8z"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06'
    + 'a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21'
    + 'a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06'
    + 'a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3'
    + 'a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06'
    + 'a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3'
    + 'a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06'
    + 'a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21'
    + 'a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
  trash: '<path d="M4 6.5h16"/><path d="M9.5 6.5V4.5h5v2"/>'
    + '<path d="M6.5 6.5 7.5 20h9l1-13.5"/><path d="M10.5 10.5v6M13.5 10.5v6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  more: '<path d="M6 12h.01M12 12h.01M18 12h.01"/>',
  grid: '<rect x="4.5" y="4.5" width="5" height="5" rx="1"/>'
    + '<rect x="14.5" y="4.5" width="5" height="5" rx="1"/>'
    + '<rect x="4.5" y="14.5" width="5" height="5" rx="1"/>'
    + '<rect x="14.5" y="14.5" width="5" height="5" rx="1"/>',
  import: '<path d="M12 15.5V5.5"/><path d="M8 9.5 12 5.5l4 4"/>'
    + '<path d="M4.5 15v3.5A1.5 1.5 0 0 0 6 20h12a1.5 1.5 0 0 0 1.5-1.5V15"/>',
  /* 下载：向下箭头落进托盘（音乐卡在线曲目「下载到本地」用，与 import 的向上箭头相对） */
  download: '<path d="M12 4v10.5"/><path d="M8 11l4 4 4-4"/>'
    + '<path d="M4.5 16v2.5A1.5 1.5 0 0 0 6 20h12a1.5 1.5 0 0 0 1.5-1.5V16"/>',
  tag: '<path d="M3.6 12.1V5.6a2 2 0 0 1 2-2h6.5a2 2 0 0 1 1.4.6l6.3 6.3a2 2 0 0 1 0 2.8'
    + 'l-6.1 6.1a2 2 0 0 1-2.8 0L4.2 13.5a2 2 0 0 1-.6-1.4z"/>'
    + '<circle cx="8.4" cy="8.4" r="1.4"/>',
  layers: '<path d="M12 3.5 3.5 8l8.5 4.5L20.5 8z"/><path d="M3.5 13 12 17.5l8.5-4.5"/>',
  puzzle: '<path d="M9.5 4.5h2a2 2 0 1 1 4 0H18a1.5 1.5 0 0 1 1.5 1.5v2.5a2 2 0 1 1 0 4V18a1.5 1.5 0 0 1-1.5 1.5h-6a2 2 0 1 0-4 0H6A1.5 1.5 0 0 1 4.5 18v-2.5a2 2 0 1 0 0-4V6A1.5 1.5 0 0 1 6 4.5h3.5z"/>',
  graph: '<circle cx="12" cy="5.6" r="2"/><circle cx="5" cy="17.6" r="2"/>'
    + '<circle cx="19" cy="17.6" r="2"/><path d="M10.7 7.4 6.3 15.6"/>'
    + '<path d="M13.3 7.4l4.4 8.2"/><path d="M7 17.6h10"/>',
  refresh: '<path d="M19.5 12A7.5 7.5 0 1 1 17 6.2"/><path d="M20 4v4.5h-4.5"/>',
  undo: '<path d="M4 10h9.5a5 5 0 0 1 0 10H8"/><path d="M8 5.5 4 10l4 4.5"/>',
  /* 重做＝undo 的镜像：白板右侧竖条要用，单独镜像一遍比 transform 翻转干净 */
  redo: '<path d="M20 10h-9.5a5 5 0 0 0 0 10H16"/><path d="M16 5.5 20 10l-4 4.5"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  mirror: '<ellipse cx="12" cy="9" rx="6" ry="6.4"/><path d="M12 15.4v5.1"/>'
    + '<path d="M10.3 20.5h3.4"/><path d="M9.2 6.6a3.7 3.7 0 0 1 3-1.7"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  'arrow-left': '<path d="M20 12H4"/><path d="M10 6l-6 6 6 6"/>',
  'arrow-right': '<path d="M4 12h16"/><path d="M14 6l6 6-6 6"/>',
  'arrow-up': '<path d="M12 20V4"/><path d="M6 10l6-6 6 6"/>',
  'arrow-down': '<path d="M12 4v16"/><path d="M6 14l6 6 6-6"/>',
  'arrow-upleft': '<path d="M7 17 17 7"/><path d="M9 7h8v8"/>',
  'chevron-left': '<path d="M14.5 6 8.5 12l6 6"/>',
  'chevron-right': '<path d="M9.5 6l6 6-6 6"/>',
  'chevron-down': '<path d="M6 9.5l6 6 6-6"/>',
  folder: '<path d="M3.6 8.6a1.6 1.6 0 0 1 1.6-1.6h3.3l2 2.5h8.3a1.6 1.6 0 0 1 1.6 1.6'
    + 'v7.7a1.6 1.6 0 0 1-1.6 1.6H5.2a1.6 1.6 0 0 1-1.6-1.6z"/>',
  home: '<path d="M3.5 11 12 4l8.5 7"/><path d="M5.8 9.8V20h12.4V9.8"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>'
    + '<path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  scissors: '<circle cx="6" cy="6.5" r="2.4"/><circle cx="6" cy="17.5" r="2.4"/>'
    + '<path d="M8.2 8 19 18.5M19 5.5 8.2 16"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/>'
    + '<path d="M6.5 15H5.5A1.5 1.5 0 0 1 4 13.5V5.5A1.5 1.5 0 0 1 5.5 4h8A1.5 1.5 0 0 1 15 5.5v1"/>',
  clipboard: '<rect x="6" y="5" width="12" height="16" rx="2"/>'
    + '<path d="M9.5 5V3.6h5V5"/><path d="M9 11h6M9 15h4"/>',
  list: '<path d="M8.5 6.5h11M8.5 12h11M8.5 17.5h11"/>'
    + '<path d="M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01"/>',
  image: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="9.5" r="1.6"/>'
    + '<path d="M4.2 17.5 9.5 13l3.2 2.6 3-2.2 4.1 4.1"/>',
  expand: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M12 8.5v7M8.5 12h7"/>',
  collapse: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8.5 12h7"/>',
  path: '<circle cx="6" cy="18" r="2"/><circle cx="18" cy="6" r="2"/>'
    + '<path d="M8 18h4a3 3 0 0 0 3-3V9a3 3 0 0 1 3-3"/>',
  key: '<circle cx="8" cy="15.5" r="3.5"/>'
    + '<path d="M10.6 13.2 19.5 4.3M16.5 7.3l2.3 2.3M14.2 9.6l2.3 2.3"/>',
  lock: '<rect x="4.5" y="10.5" width="15" height="10" rx="2"/>'
    + '<path d="M8 10.5V7.2a4 4 0 0 1 8 0v3.3"/>',
  unlock: '<rect x="4.5" y="10.5" width="15" height="10" rx="2"/>'
    + '<path d="M8 10.5V7.2a4 4 0 0 1 7.4-2"/>',
  swap: '<path d="M4 8.5h14M15 5.5l3 3-3 3"/><path d="M20 15.5H6M9 12.5l-3 3 3 3"/>',
  pencil: '<path d="M4 20l4.6-1 9.7-9.7a2.1 2.1 0 0 0-3-3L5.6 16z"/>'
    + '<path d="M13.8 7.2 16.8 10.2"/>',
  fit: '<path d="M9.5 4H4v5.5M14.5 4H20v5.5M9.5 20H4v-5.5M14.5 20H20v-5.5"/>',
  toolbox: '<rect x="3.5" y="8" width="17" height="11" rx="2"/>'
    + '<path d="M9 8V6a1.5 1.5 0 0 1 1.5-1.5h3A1.5 1.5 0 0 1 15 6v2"/>'
    + '<path d="M3.5 12.5h17"/><path d="M10.5 12.5v2h3v-2"/>',
  truck: '<path d="M3.5 7.5h10v9h-10z"/>'
    + '<path d="M13.5 10.5h3.6l3.4 3v3h-7z"/>'
    + '<circle cx="7" cy="18.5" r="1.6"/><circle cx="17" cy="18.5" r="1.6"/>',
  search: '<circle cx="10.8" cy="10.8" r="6.3"/><path d="M15.5 15.5 20 20"/>',
  mic: '<rect x="9" y="3.2" width="6" height="10.8" rx="3"/>'
    + '<path d="M5.5 11.2a6.5 6.5 0 0 0 13 0"/><path d="M12 17.7V20.8"/>',
  doc: '<path d="M6 3.5h7.5l4.5 4.5v12.5H6z"/><path d="M13.5 3.5V8H18"/>'
    + '<path d="M9 12.5h6M9 16h4"/>',
  archive: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/>'
    + '<path d="M3.5 9h17"/><path d="M9.5 12.5h5"/>',
  chart: '<path d="M4 20h16"/><path d="M7.5 20V12M12 20V6.5M16.5 20v-5"/>',
  ban: '<circle cx="12" cy="12" r="8.5"/><path d="M6.2 17.8 17.8 6.2"/>',
};

/* 追加行为用同一支笔的图形 */
PATHS.write = PATHS.pencil;

/* 旧代码里的 emoji / 符号 → 图标名。表里没有的原样保留，方便渐进替换。 */
const EMOJI = {
  '🌳': 'tree', '📎': 'clip', '🕘': 'clock', '★': 'star', '☆': 'star',
  '⚡': 'bolt', '🎲': 'compass', '🌗': 'moon', '🤖': 'leaf', '🌿': 'leaf',
  '⚙': 'gear', '⚙️': 'gear', '🗑': 'trash', '🗑️': 'trash', '＋': 'plus', '+': 'plus',
  '⋯': 'more', '▦': 'grid', '🏷': 'tag', '🏷️': 'tag', '🕸': 'graph', '🕸️': 'graph',
  '⟳': 'refresh', '↻': 'refresh', '×': 'close', '✕': 'close', '✓': 'check', '✔': 'check',
  '‹': 'chevron-left', '›': 'chevron-right', '↓': 'arrow-down',
  '↗': 'arrow-upleft', '➜': 'arrow-right', '→': 'arrow-right', '←': 'arrow-left',
  '📁': 'folder', '📂': 'folder', '⌂': 'home', '☰': 'list', '🪞': 'mirror', '🔗': 'link', '⛓': 'link', '✂': 'scissors',
  '✂️': 'scissors', '⧉': 'copy', '📋': 'clipboard', '▤': 'list', '🖼': 'image',
  '🖼️': 'image', '⊞': 'expand', '⊟': 'collapse', '⌘': 'path', '🔑': 'key',
  '🔐': 'lock', '🔓': 'unlock', '⇄': 'swap', '✏️': 'pencil', '✎': 'pencil',
  '⤢': 'fit', '🧰': 'toolbox', '🚚': 'truck', '✍️': 'write', '🔍': 'search',
  '📄': 'doc', '🗂': 'archive', '📊': 'chart', '🚫': 'ban', '➖': 'minus', '─': 'minus',
};

function html(name, size, opts) {
  const key = EMOJI[name] || name;
  const path = PATHS[key];
  if (!path) return '';
  const s = Number(size) || 16;
  const bold = opts && opts.bold ? ' stroke-width="2"' : '';
  return `<svg class="ic" width="${s}" height="${s}" viewBox="0 0 24 24" aria-hidden="true"${bold}>${path}</svg>`;
}

/* 把元素内容换成图标；传进来的旧 emoji 会先查表。查不到就按原文字显示。

   ★ 图标没变就**一个字节都不写**。按钮上的图标节点一旦在「按下」与「松开」之间被
   重写，按下命中的旧 svg 已经离开文档、松开命中的是新 svg，浏览器算不出共同祖先，
   click 事件根本不派发——表现是「第一下点了没反应，第二下才开」。这条不是理论：
   收藏星每次 refresh/onUrl 都会重画，而它正好在鼠标按下的那几十毫秒里被重画过。
   所以这里既做幂等（同一份图标直接返回），也顺手省掉每次重画的重排。 */
function fill(el, key, size, opts) {
  if (!el) return;
  const out = html(key, size, opts);
  const next = out || (key == null ? '' : String(key));
  if (el.__icOut === next && el.firstChild) return;
  if (out) el.innerHTML = out;
  else el.textContent = next;
  el.__icOut = next;
}

/* 静态 HTML 的占位：<span data-icon="gear" data-size="18"></span> */
function hydrate(root) {
  const scope = root || document;
  scope.querySelectorAll('[data-icon]').forEach((node) => {
    if (node.dataset.iconDone === '1') return;
    const out = html(node.dataset.icon, Number(node.dataset.size) || 16,
      { bold: node.dataset.bold === '1' });
    if (out) node.innerHTML = out;
    node.__icOut = out;                  // 与 fill 的口径对齐，第一次重画才算变化
    node.dataset.iconDone = '1';
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => hydrate());
} else {
  hydrate();
}

G.icons = { html, fill, hydrate, has: (name) => !!(PATHS[EMOJI[name] || name]) };
})(window.Garden);
