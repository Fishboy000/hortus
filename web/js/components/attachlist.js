window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件列表的「画」：行 / 网格 / 空态 / 缩略图占位。
// 取数、范围、缓存都在 views/attachments.js——这里只认「给我一批条目」。
// 拆开的原因很实际：attachments.js 已经顶到 300 行红线，而画一行和算范围是两件事。
// 树内附件组与正文卡片复用这里的 isImage / fillThumb / menu 回调。

const { el, failCard } = G.ui;

const STATE_LABEL = { relocated: '路径已变', ambiguous: '待认领', missing: '离线' };
const IMAGE_EXT = new Set(['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'svg', 'avif']);
const VIDEO_EXT = new Set(['mp4', 'webm', 'ogg', 'mov', 'avi', 'mkv']);
const CARD_W = 320;                             // 正文 148px 卡片

let deps = {
  click: () => {},                              // 单击一行：选中 / 第二次点才打开（见 views/attachments.js）
  open: () => {},                               // 打开这一行（回车、或第二次点击）
  menu: () => {},                               // 右键（写操作在 components/attachmenu.js）
  retry: () => {},                              // 失败卡上的「重试」
  kindLabel: () => '',                          // 空态里说清楚是哪一类筛空了
};

function init(next) {
  deps = Object.assign(deps, next || {});
}

function isImage(item) {
  if (G.markdownMedia && G.markdownMedia.isImage) return G.markdownMedia.isImage(item.suffix);
  return IMAGE_EXT.has(item.suffix || '');
}

function isVideo(item) {
  if (G.markdownMedia && G.markdownMedia.isVideo) return G.markdownMedia.isVideo(item && item.suffix);
  return VIDEO_EXT.has((item && item.suffix) || '');
}

function url(item, width) {
  const base = `/attachment/${encodeURIComponent(item.id || '')}`;
  return width ? `${base}?w=${width}` : base;
}

/* 行先挂上去，图排到下一帧再取（lazy 仍按视口决定何时真拉）：
   缩略图慢不挡条目出现，滚动时也不会整列空白等着。 */
function fillThumb(box, item, width) {
  const img = el('img');
  img.alt = '';
  img.loading = 'lazy';
  img.decoding = 'async';
  box.classList.add('loading');
  img.addEventListener('load', () => {
    box.classList.remove('loading');
    box.classList.add('ready');
  });
  img.addEventListener('error', () => {
    box.classList.remove('loading');
    img.remove();
    box.appendChild(el('span', 'att-ext', (item.suffix || '文件').toUpperCase().slice(0, 4)));
  });
  box.appendChild(img);
  requestAnimationFrame(() => { if (img.isConnected) img.src = url(item, width); });
}

/* 视频封面：和后端小图缓存走同一个地址（`/attachment/<id>/cover?w=<宽>`），
   实现在 components/attachcover.js。这里只转发——树内附件组与正文卡片都从
   `G.attachpanel.fillVideoThumb` 下来。AVI/MKV 浏览器解不出，只有后端 ffmpeg 抽得出。 */
function fillVideoThumb(box, item, width) {
  if (G.attachcover) {
    G.attachcover.fill(box, item, width || 96);
    return;
  }
  box.appendChild(el('span', 'att-ext', (item.suffix || '视频').toUpperCase().slice(0, 4)));
}


/* state = {host, items, mode, failed, keyword, maxRows, thumbWidth, viewNodeId} */
function paint(state) {
  const host = state.host;
  if (!host) return;
  host.textContent = '';
  host.classList.toggle('grid', state.mode === 'grid');
  if (!state.items.length) {
    emptyState(host, state);
    return;
  }
  const shown = state.items.slice(0, state.maxRows);   // 全库视图会到千行，先截断再说
  shown.forEach((item, i) => host.appendChild(row(item, i, state)));
  if (state.items.length > shown.length) {
    host.appendChild(el('div', 'side-empty',
      `仅列出前 ${state.maxRows} 个（共 ${state.items.length} 个），用上面的筛选缩小范围`));
  }
}

function countText(state) {
  if (!state.items.length) return '';
  if (state.items.length <= state.maxRows) return `${state.items.length} 个`;
  return `显示 ${state.maxRows} / 共 ${state.items.length} 个`;
}

/* 加载占位：只画形状不画内容，真实数据回来整体替换。
   与 .att-row 共用行布局，网格模式下同样铺成卡片（见 attgrid.css）。 */
function skeleton(host, rows) {
  if (!host) return;
  host.textContent = '';
  for (let i = 0; i < rows; i += 1) {
    const box = el('div', 'att-row att-skel');
    box.appendChild(el('span', 'att-skel-thumb'));
    const body = el('div', 'att-body');
    body.appendChild(el('span', 'att-skel-line w1'));
    body.appendChild(el('span', 'att-skel-line w2'));
    box.appendChild(body);
    host.appendChild(box);
  }
}

function emptyState(host, state) {
  if (state.failed) {
    host.appendChild(failCard({
      text: '附件列表没有取到',
      hint: '',
      onRetry: deps.retry,
    }));
    return;
  }
  const box = el('div', 'side-empty');
  box.appendChild(el('b', '', state.keyword ? '没有匹配的附件' : '这里还没有附件'));
  const typeName = deps.kindLabel();
  box.appendChild(el('div', '', typeName
    ? `「${typeName}」下没有命中，换个类型或关键词`
    : (state.keyword ? '换个关键词试试' : '把文件拖进来，或点 ＋ 选择文件')));
  host.appendChild(box);
}

function row(item, i, state) {
  const dead = item.state === 'missing';
  const box = el('div', `att-row${dead ? ' dead' : ''}`);
  box.dataset.id = item.id;
  box.dataset.i = i;
  // F2 改名要拿回条目本体（id 只在选中集里，条目本身没第二份缓存），挂在行上最省事
  box._attItem = item;
  box.tabIndex = 0;
  box.title = item.rel || item.name || '';
  box.appendChild(thumb(item, state.thumbWidth));
  box.appendChild(body(item));
  // 单击先选中、再点一次才打开（与左树「点选中、双击进入」同一套肌肉记忆）；
  // 双击能打开是这个规则的副产品：第一下选中、第二下打开，不必再挂 dblclick。
  box.addEventListener('click', (event) => deps.click(item, event));
  box.addEventListener('contextmenu', (event) => {
    event.preventDefault();
    deps.menu(item, event, state.viewNodeId);   // 写操作要带「这一栏看的是哪个节点」
  });
  box.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') deps.open(item);
  });
  return box;
}

function thumb(item, width) {
  const box = el('div', 'att-thumb');
  if (!item.exists) {
    box.appendChild(el('span', 'att-ext', '离线'));
    return box;
  }
  if (isImage(item)) {
    fillThumb(box, item, width);
    return box;
  }
  if (isVideo(item)) {
    fillVideoThumb(box, item, width);
    return box;
  }
  box.appendChild(el('span', 'att-ext', (item.suffix || '文件').toUpperCase().slice(0, 4)));
  return box;
}

function body(item) {
  const box = el('div', 'att-body');
  const nameRow = el('div', 'att-rname');
  nameRow.appendChild(el('span', 'att-name', item.name || '(未命名附件)'));
  // 引用条目打标：主归属在别的节点，这里只是被引用进来
  if (item.is_ref) nameRow.appendChild(G.attachpanel.refTag(item));
  box.appendChild(nameRow);
  const meta = el('div', 'att-meta');
  meta.appendChild(el('span', 'att-owner', item.node_name || '未归属'));
  const label = STATE_LABEL[item.state];
  if (label) meta.appendChild(el('span', `att-state st-${item.state}`, label));
  box.appendChild(meta);
  return box;
}

G.attachlist = { init, paint, skeleton, countText, isImage, isVideo, url, fillThumb, fillVideoThumb, CARD_W };
})(window.Garden);
