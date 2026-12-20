window.Garden = window.Garden || {};
(function (G) {
'use strict';
const { api } = G.api;
const store = G.store;
const { el, clear, failCard, toast } = G.ui;

// 右侧栏：大纲（从标题行提取）+ 反链（后端真索引，见 renderBacklinks）。
// 结构照 demo：rp-rail 窄条折叠 + rp-section 可折叠 + 有内容才显示。

let tocOpen = true;
let blOpen = false;
let olOpen = false;
let rpCollapsed = false;
let onToc = null;
let onJump = null;

/* 偏好读取统一走 persist：localStorage 先行，后端 ui_state 兜底（private_mode
   下 localStorage 重启清空，没有后端兜底用户会觉得「状态切换不稳定」）。 */
function isMobileHost() {
  const root = document.documentElement;
  return !!(root && root.dataset && root.dataset.host === 'mobile');
}

function loadPrefs() {
  const mobile = isMobileHost();
  tocOpen = G.persist.readStr('dg-rp-toc') !== '0';
  if (mobile) {
    // 手机端（M25）：右栏是右缘滑出的抽屉，每次进 App 都从收起开始（与左树抽屉一致）；
    // 反链/引用区块默认展开，滑出就能看到。
    blOpen = G.persist.readStr('dg-rp-bl') !== '0';
    olOpen = G.persist.readStr('dg-rp-ol') !== '0';
    rpCollapsed = true;
  } else {
    blOpen = G.persist.readStr('dg-rp-bl') === '1';
    olOpen = G.persist.readStr('dg-rp-ol') === '1';
    rpCollapsed = G.persist.readStr('dg-rp') === '1';
  }
}

function init(refs) {
  onToc = refs.onToc;
  onJump = refs.onJump;
  loadPrefs();
  applyPrefs();
  G.ui.on('tocList', 'click', onTocClick);
  G.ui.on('backlinkList', 'click', onBacklinkClick);
  if (G.outlinks) G.outlinks.init({ onJump, onBodyVisibility: updateBodyVisibility });
  // 后端偏好到达后重放一遍（localStorage 为空时才有实际效果）
  G.persist.load().then(() => {
    const before = JSON.stringify([tocOpen, blOpen, olOpen, rpCollapsed]);
    loadPrefs();
    if (JSON.stringify([tocOpen, blOpen, olOpen, rpCollapsed]) !== before) applyPrefs();
  }).catch(() => {});
}

function applyPrefs() {
  G.rpcollapse.settlePanel(rpCollapsed);
  G.rpcollapse.settleSection('tocSection', tocOpen);
  G.rpcollapse.settleSection('blSection', blOpen);
  G.rpcollapse.settleSection('olSection', olOpen);
  updateBodyVisibility();
}

/* 整栏抽屉（» / «）与三个区块的展开收起都在 components/rpcollapse.js：
   宽度 / 高度两端由 inlineanim 驱动，这里只管偏好与状态。 */
function togglePanel() {
  // 状态以 rpCollapsed 为准，不看 class：收起动画播到一半时 .collapsed 还没挂，
  // 按 class 推会把「再点一次」误判成「又要收」，点了没反应
  rpCollapsed = !rpCollapsed;
  G.persist.set('dg-rp', rpCollapsed ? '1' : '0');
  G.rpcollapse.foldPanel(rpCollapsed);
}

/* 由手机端抽屉手势（components/mobile-rpanel.js）按落点直接置开/合，避免 toggle 在边界来回抖。 */
function setPanelCollapsed(collapsed) {
  const changed = rpCollapsed !== collapsed;
  rpCollapsed = collapsed;
  if (changed) G.persist.set('dg-rp', rpCollapsed ? '1' : '0');
  G.rpcollapse.foldPanel(rpCollapsed);
}

function toggleSection(which) {
  if (which === 'toc') {
    tocOpen = !tocOpen;
    G.rpcollapse.foldSection('tocSection', tocOpen);
    G.persist.set('dg-rp-toc', tocOpen ? '1' : '0');
    return;
  }
  if (which === 'ol') {
    olOpen = !olOpen;
    G.rpcollapse.foldSection('olSection', olOpen);
    G.persist.set('dg-rp-ol', olOpen ? '1' : '0');
    return;
  }
  blOpen = !blOpen;
  // 展开时等高度播完再滚：动画中途 scrollIntoView 是按收起态的布局算的，落定后会偏
  G.rpcollapse.foldSection('blSection', blOpen, blOpen ? scrollFromIntoView : null);
  G.persist.set('dg-rp-bl', blOpen ? '1' : '0');
}

/* 大纲与反链都没内容时把右栏主体也收掉：欢迎页空占一栏又不能交互，
   窄窗口下还会把正文挤到横向溢出。有内容时自动恢复。 */
function updateBodyVisibility() {
  const body = document.getElementById('rpBody');
  if (!body) return;
  const empty = document.getElementById('tocSection').style.display === 'none'
             && document.getElementById('blSection').style.display === 'none'
             && document.getElementById('olSection').style.display === 'none';
  body.classList.toggle('empty', empty);
}

/* ---------------- 大纲 ---------------- */
/* 抽标题：**跳过 ``` 代码块**。代码块里的 `# 检查Python版本` 是注释，
   渲染后根本没有对应的标题元素，收进大纲就是点了不动的死条目（实测就是这个原因）。 */
function extractToc(text) {
  const toc = [];
  let inFence = false;
  String(text || '').split('\n').forEach((line) => {
    const trimmed = line.trim();
    if (trimmed.startsWith('```')) {
      inFence = !inFence;
      return;
    }
    if (inFence) return;
    const hit = trimmed.match(/^(#{1,3})\s+(.*)/);
    if (hit) toc.push({ level: hit[1].length, text: hit[2].trim() });
  });
  return toc;
}

/* 折叠态只画前 24 条。488 节的长文一次建 488 个行要 ~50ms，而右栏只有 152px 宽，
   一屏本来就看不下十几条。序号仍按整份大纲的绝对下标给——大纲跳转靠「序号 + slug」
   定位（见 app-toc），截断只影响显示、不动定位。 */
const TOC_ROWS = 24;
let tocText = '';
let tocExpanded = false;

function renderToc(text) {
  const sec = document.getElementById('tocSection');
  const box = document.getElementById('tocList');
  if (text !== tocText) { tocExpanded = false; tocText = text; }   // 换了一篇：收起「全部」
  const toc = text ? extractToc(text) : [];
  if (!toc.length) {
    sec.style.display = 'none';
    updateBodyVisibility();
    return;
  }
  sec.style.display = '';
  if (G.inlineanim) G.inlineanim.cancel(box);   // 收起动画在途时重画：别让残留的内联高度裁掉新行
  clear(box);
  paintToc(box, toc);
  updateBodyVisibility();
}

/* 画前 24 条 + 尾行。序号一律用整份大纲里的绝对下标：跳转靠「序号 + slug」定位
   （见 app-toc），截断只影响显示、不动定位。 */
function paintToc(box, toc) {
  const shown = tocExpanded ? toc : toc.slice(0, TOC_ROWS);
  shown.forEach((item, index) => {
    const row = el('div', `rp-item lv${item.level}`, item.text);
    row.title = item.text;
    // 定位用序号 + slug（标题 id 就是渲染时算的 slug）；只靠文本精确匹配会失手
    row.dataset.index = String(index);
    row.dataset.slug = G.markdown.slug(item.text);
    box.appendChild(row);
  });
  // 尾行：「还有 N 节」展开全文 /「收起大纲」收回前 24 条。认 data-more、不认序号，
  // 免得被 onTocClick 当成一次跳转。
  if (toc.length > shown.length || (tocExpanded && toc.length > TOC_ROWS)) {
    const more = el('div', 'rp-item rp-more', tocExpanded
      ? '收起大纲'
      : `… 还有 ${toc.length - shown.length} 节`);
    more.dataset.more = '1';
    box.appendChild(more);
  }
}

function onTocClick(event) {
  const row = event.target.closest('.rp-item');
  if (!row) return;
  if (row.dataset.more === '1') {          // 展开 / 收起全文大纲：整块重画，不跳转
    tocExpanded = !tocExpanded;
    renderToc(tocText);
    return;
  }
  if (!onToc || row.dataset.index === undefined) return;
  onToc({
    text: row.textContent,
    index: Number(row.dataset.index),
    slug: row.dataset.slug || '',
  });
}

/* ---------------- 反链（谁引用了这篇） ----------------
   数据源是后端真索引：正文里的 [[名字]] 与 referenced_node_ids 都算，且跳过代码块
   里的语法示例。早先这里是 api.search(node.name) 的近似版——拿标题做全文搜索，
   既漏掉 referenced_node_ids（实测 21 条），又把正文里恰好提到同一个词、但没写
   [[]] 的笔记也当成反链。

   右栏主体是 var(--rp-w)（默认 152px），所以每项两行：来源名 + 一行片段。完整片段挂 title。 */

let blSeq = 0;

async function renderBacklinks(node) {
  if (G.navhistory) G.navhistory.noteOpened(node ? node.id : null);
  const sec = document.getElementById('blSection');
  const box = document.getElementById('backlinkList');
  const cnt = document.getElementById('blCount');
  const seq = ++blSeq;
  if (G.inlineanim) G.inlineanim.cancel(box);   // 收起动画在途时重画：别让残留的内联高度裁掉新行
  clear(box);
  if (!node) {
    sec.style.display = 'none';
    updateBodyVisibility();
    return;
  }
  const timer = setTimeout(() => {
    if (seq === blSeq && !box.childElementCount) box.appendChild(blSkeleton());
  }, 150);
  const data = await api.refBacklinks(node.id).catch(() => null);
  clearTimeout(timer);
  if (seq !== blSeq) return;              // 期间又切了节点，丢掉这份过期结果
  if (!data) { box.textContent = ''; showBlFailure(sec, cnt, box, node); return; }
  const items = data.items || [];
  if (!items.length) {
    box.textContent = '';                 // 撤掉占位，区块整段收起
    sec.style.display = 'none';
    updateBodyVisibility();
    return;
  }
  sec.style.display = '';
  box.textContent = '';                   // 撤骨架，换成真实行
  cnt.textContent = String((data && data.total) || items.length);
  cnt.style.display = 'inline-block';
  // 重名节点的反链是共用的，不提示的话用户会以为跳错了地方
  if (data.shared) box.appendChild(el('div', 'rp-empty', '同名节点共用这批反链'));
  const fromId = G.navhistory ? G.navhistory.sourceFor(node.id) : null;
  for (const item of items) box.appendChild(blRow(item, item.id === fromId));
  scrollFromIntoView();
  updateBodyVisibility();
}

/* 区块收起时没有布局可滚；展开时 toggleSection 会再补一次。 */
function scrollFromIntoView() {
  const row = document.querySelector('#backlinkList .bl-from');
  const section = document.getElementById('blSection');
  if (!row || !section || section.classList.contains('closed')) return;
  row.scrollIntoView({ block: 'nearest' });
}

/* 切笔记时反链要重拉：150ms 后才铺占位，本地秒回不闪。
   行高 38px 与 .bl-item（来源名 + 一行片段）一致，数据回来只是原地换行。 */
function blSkeleton() {
  const wrap = el('div', 'bl-skel');
  for (let i = 0; i < 4; i += 1) {
    const row = el('div', 'bl-item bl-skel-row');
    row.appendChild(el('div', 'bl-skel-line w1'));
    row.appendChild(el('div', 'bl-skel-line w2'));
    wrap.appendChild(row);
  }
  return wrap;
}

/* 没拿到就把区块照常显示 + 失败卡：藏掉区块等于替用户断言「这篇没有反链」 */
function showBlFailure(sec, cnt, box, node) {
  sec.style.display = '';
  cnt.style.display = 'none';
  box.appendChild(failCard({ className: 'rp-empty', text: '反链没有取到',
    hint: '',
    onRetry: () => renderBacklinks(node) }));
  updateBodyVisibility();
}

function blRow(item, from) {
  const row = el('div', 'bl-item' + (from ? ' bl-from' : ''));
  row.dataset.id = item.id;
  row.title = item.snippet || item.name;
  const head = el('div', 'bl-name');
  head.appendChild(el('span', '', item.name));
  if (from) {
    const tag = el('span', 'bl-from-tag', '来路');
    tag.title = '刚才就是从这一篇跳过来的';
    head.appendChild(tag);
  }
  if (item.via === 'ref') {
    head.appendChild(el('span', 'bl-via', '关联'));
    // 关联引用（referenced_node_ids）是显式挂上去的，能给一个「移除」入口；
    // 正文里的 [[名字]] 引用没法在这里单点移除，只能去编辑正文。
    const rm = el('button', 'bl-remove', '移除引用');
    rm.title = `从「${item.name}」的关联清单里移除当前节点`;
    rm.addEventListener('click', (event) => {
      event.stopPropagation();
      removeRefLink(item.id, item.name);
    });
    head.appendChild(rm);
  }
  row.appendChild(head);
  if (item.snippet) row.appendChild(el('div', 'bl-snip', item.snippet));
  return row;
}

/* 移除一条关联引用：ref_remove(source=当前这篇, target=来源节点)，随后重拉反链。
   认编辑器载入的这篇，不认 currentId——单选笔记时 currentId 还停在父文件夹。 */
async function removeRefLink(targetId, targetName) {
  const current = G.editView && G.editView.openId ? G.editView.openId() : store.get().currentId;
  if (current === undefined || current === null) return;
  const res = await api.refRemove(current, targetId).catch(() => null);
  if (!res) return;
  toast(`已移除「${targetName}」对这篇的引用`);
  if (res.changed && G.refinline) G.refinline.remove(targetId, current);   // 左树清单同步摘掉
  if (G.graphview) G.graphview.invalidate();
  // 反链随当前节点刷新：重开一次即可（renderBacklinks 有请求序号护栏）
  const node = store.nodeOf(current);
  if (node) renderBacklinks(node);
}

function onBacklinkClick(event) {
  const row = event.target.closest('.bl-item');
  if (!row || row.dataset.id === undefined || !onJump) return;
  onJump(Number(row.dataset.id));
}

/* 出链（这篇引用了谁）渲染在 components/outlinks.js，这里只做转发。 */
function renderOutlinks(node) {
  if (G.outlinks) G.outlinks.render(node);
}

G.rightpanel = { init, togglePanel, setPanelCollapsed, toggleSection, renderToc, renderBacklinks, renderOutlinks };
})(window.Garden);
