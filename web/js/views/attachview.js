window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 正文里的附件与双链（从 views/edit.js 拆出，原文件超 300 行红线）：
//   - 附件区：正文末尾降级成一行「📎 N 个附件 · 查看全部」+ 最多 6 个缩略图，
//     图片点击进 lightbox，视频/文档交给系统程序打开（方案 §6.3）
//     铺开状态只记在本次运行里（sessionStorage），重启软件回到收起
//   - [[双链]]：按名字找节点跳转；找不到给近似名（同 v1「断链要能改」的思路）
// 只认后端 attachments 目录里的文件（用户拍板：只允许 data/attachments 内）。

const { api } = G.api;
const store = G.store;
const { el, toast } = G.ui;

const MAX_PREVIEW = 6;
const OPEN_KEY = 'dg-attach-body-open';

let bodyEl = null;
let seq = 0;
let cur = null;                             // 正文当前对应的节点：附件被拖走后要按它重画
let pendingFocus = null;                    // { id, nodeId }：从附件页「前往所属节点」跳来，要定位的正文附件卡
let lastView = null;                        // 已画出的附件区视图：{ nodeId, has, isOpen, expand }

function bind(host) {
  bodyEl = host;
}

/* 铺开状态按节点记在 sessionStorage：刷新还在，重启软件就没了 */
function isOpen(id) {
  try {
    return JSON.parse(G.persist.readSession(OPEN_KEY, '[]')).includes(String(id));
  } catch (err) {
    return false;
  }
}

function setOpen(id, open) {
  let ids = [];
  try {
    ids = JSON.parse(G.persist.readSession(OPEN_KEY, '[]'));
  } catch (err) {
    ids = [];
  }
  const key = String(id);
  const next = open ? [...new Set([...ids, key])] : ids.filter((x) => x !== key);
  G.persist.writeSession(OPEN_KEY, JSON.stringify(next));
}

/* ---------------- 附件区 ---------------- */
async function load(node) {
  if (!bodyEl) return;
  cur = node ? node.id : null;
  if (pendingFocus && pendingFocus.nodeId !== cur) pendingFocus = null;
  lastView = null;
  const old = bodyEl.querySelector('.md-attach');
  if (old) old.remove();
  const my = ++seq;
  let items = [];
  try {
    const res = await api.attachmentsOf(node.id);
    items = (res && res.items) || [];
  } catch (err) {
    dropFocus(node.id);
    return;                                  // 附件服务不可用时静默，不打扰正文
  }
  if (my !== seq) return;                    // 请求期间已切到别的节点，别把区块贴错地方
  if (!items.length) { dropFocus(node.id); return; }
  const sec = el('div', 'md-attach');
  const grid = el('div', 'att-grid');
  let open = isOpen(node.id);
  const toggleBtn = el('button', 'att-more');
  toggleBtn.type = 'button';
  const paint = () => {
    grid.textContent = '';
    const shown = open ? items : items.slice(0, MAX_PREVIEW);
    for (const item of shown) grid.appendChild(card(item, items, node.id));
    toggleBtn.textContent = open ? '收起' : `查看全部 ${items.length} 个`;
    toggleBtn.title = open ? '收回到缩略图' : '在正文里铺开这一层的全部附件';
  };
  toggleBtn.addEventListener('click', () => {
    open = !open;
    setOpen(node.id, open);
    paint();
  });
  toggleBtn.hidden = items.length <= MAX_PREVIEW;
  sec.appendChild(head(items, toggleBtn));
  sec.appendChild(grid);
  paint();
  bodyEl.appendChild(sec);
  lastView = { nodeId: cur, has: (id) => items.some((it) => String(it.id) === id),
               isOpen: () => open,
               expand: () => { if (!open) { open = true; setOpen(cur, true); paint(); } } };
  applyFocus();
}

/* 附件被拖到别的节点后重画这一块：卡片还留在原笔记里就是在说假话 */
function reload() {
  if (cur === null || cur === undefined) return;
  load({ id: cur });
}

/* 删除/摘引用后就地移除正文区里对应附件的卡片，不重拉整个区块。
   删空则把整个 .md-attach 区块撤掉；计数文案也跟着更新。 */
function dropItem(itemId) {
  if (!bodyEl) return;
  const sec = bodyEl.querySelector('.md-attach');
  if (!sec) return;
  const cards = sec.querySelectorAll('.att-item');
  let hit = null;
  for (const card of cards) {
    if (card.dataset.attid === String(itemId)) {
      hit = card;
      break;
    }
  }
  if (!hit) return;                         // 正文区没有这一条，别动
  hit.remove();
  const remain = sec.querySelectorAll('.att-item');
  const countEl = sec.querySelector('.att-count');
  if (countEl) countEl.innerHTML = `${G.icons.html('clip', 12)} ${remain.length} 个附件`;
  const more = sec.querySelector('.att-more');
  if (more) {
    more.hidden = remain.length <= MAX_PREVIEW;
    // 铺开态（open）下按钮文案是「收起」，别删一个附件就把它改成「查看全部」；
    // 只更新收起态时的数字。收起态文案以「查看全部」开头，据此区分。
    if (remain.length > MAX_PREVIEW && !more.textContent.startsWith('收起')) {
      more.textContent = `查看全部 ${remain.length} 个`;
    }
  }
  if (!remain.length) sec.remove();         // 删空了，整块撤掉
}

function head(items, more) {
  const bar = el('div', 'att-head');
  const count = el('span', 'att-count');
  count.innerHTML = `${G.icons.html('clip', 12)} ${items.length} 个附件`;
  bar.appendChild(count);
  bar.appendChild(more);
  return bar;
}

function card(item, all, owner) {
  const dead = item.exists === false;
  const box = el('div', `att-item${dead ? ' dead' : ''}${item.is_ref ? ' is-ref' : ''}`);
  box.dataset.attid = item.id;              // 附件卡片用 data-attid，别占 .att-item 的 data-id（那是节点 id）
  box.tabIndex = dead ? -1 : 0;
  if (!dead) box.setAttribute('role', 'button');
  // 引用进来的那份不是这一层的原件，悬停先说清楚（原件位置与文件名都写出来）
  box.title = item.is_ref
    ? `引用自「${item.node_name || '其它节点'}」· ${item.rel || item.name || ''}`
    : (item.rel || item.name || '');
  const suffix = item.suffix || '';
  if (!dead && G.markdownMedia.isImage(suffix)) {
    const img = el('img');
    img.loading = 'lazy';
    img.alt = item.name || '';
    box.appendChild(img);
    // 卡片先占位（CSS aspect-ratio），图片下一帧再取，不挡文字先出现
    requestAnimationFrame(() => {
      if (img.isConnected) img.src = imageUrl(item, G.attachpanel ? G.attachpanel.cardThumbWidth : 320);
    });
  } else if (!dead && G.markdownMedia.isVideo(suffix)) {
    videoCover(box, item);
  } else {
    box.appendChild(el('span', 'att-kind', kindLabel(suffix, dead)));
  }
  const name = el('div', 'att-name', item.name || '(未命名附件)');
  name.title = item.rel || item.name || '';
  box.appendChild(name);
  // 引用徽标：与左栏总览、树内附件组同一个（G.attachpanel.refTag）
  if (item.is_ref && G.attachpanel && G.attachpanel.refTag) {
    box.appendChild(G.attachpanel.refTag(item));
  }
  if (!dead) {
    box.addEventListener('click', () => openItem(item, all));
    box.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') openItem(item, all);
    });
    // 右键与左栏同一套菜单：正文里的引用卡片同样要能「仅移除引用」
    box.addEventListener('contextmenu', (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (G.attachpanel) G.attachpanel.menu(item, event, owner);
    });
    // 拖到左树节点行 / 面包屑 = 改归属。与树内附件组共用 attachdrag，
    // 所以 5px 阈值、幽灵行、落点判定、收摊吞 click 都是同一套，不另写。
    // owner = 这张卡片挂在哪一层（引用条目的改挂得知道从哪儿摘）
    if (G.attachdrag) G.attachdrag.attach(box, item, owner);
  }
  return box;
}

/* 视频封面：和左栏列表、树内附件行走同一条路（components/attachcover.js）——
   后端缓存的静帧优先，没有才由浏览器抽一帧回传落盘。
   AVI / MKV / HEVC 浏览器根本解不出画面，只能靠后端那张图（ffmpeg 抽帧）；
   两边都拿不到才退回「▶ AVI」文字块，绝不把视频卡留成一块空白。 */
function videoCover(box, item) {
  const fallback = () => box.appendChild(el('span', 'att-kind', kindLabel(item.suffix, false)));
  if (G.attachcover && G.attachcover.fill) {
    G.attachcover.fill(box, item, G.attachpanel ? G.attachpanel.cardThumbWidth : 320, fallback);
    return;
  }
  fallback();
}

function kindLabel(suffix, dead) {
  if (dead) return '离线';
  if (!suffix) return '文件';
  if (G.markdownMedia.isVideo(suffix)) return '▶ ' + suffix.toUpperCase();
  return suffix.toUpperCase().slice(0, 4);
}

function imageUrl(item, width) {
  const base = `/attachment/${encodeURIComponent(item.id || '')}`;
  return width ? `${base}?w=${width}` : base;
}

function openItem(item, all) {
  const pics = (all || []).filter((it) => it.exists !== false && G.markdownMedia.isImage(it.suffix || ''));
  const at = pics.findIndex((it) => it.id === item.id);
  if (at >= 0 && G.lightbox) {
    return G.lightbox.open(pics.map((it) => ({ id: it.id, name: it.name })), at);
  }
  G.attopen.open(item.id, item.suffix);
}

/* ---------------- [[双链]] ---------------- */
function allNodes() {
  const out = [];
  const walk = (list) => {
    for (const n of list || []) {
      out.push(n);
      walk(n.children);
    }
  };
  walk(store.get().tree);
  return out;
}

async function openWiki(name, onJump) {
  const target = (name || '').trim();
  if (!target) return;
  const all = allNodes();
  const exact = all.filter((n) => n.name === target);
  if (exact.length) {
    if (exact.length > 1) toast(`有 ${exact.length} 个同名节点，已打开第一个`);
    if (onJump) await onJump(exact[0].id);
    return;
  }
  const loose = all.filter((n) => n.name.includes(target) || target.includes(n.name)).slice(0, 3);
  if (loose.length) {
    toast(`没有「${target}」：可能是 ${loose.map((n) => n.name).join(' / ')}`);
    return;
  }
  toast(`没有叫「${target}」的节点`);
}

/* ---------- 目录跳转高亮：等滚动停稳再闪 ----------
   实测（Chromium 157 / headless Edge + CDP，真实正文 + 真实 CSS）：
     1005 跳 876px → 550ms；跳 2710px → 916ms；跳 8882px → 1550ms
     683  跳 7758px → 1517ms；462 跳 54681px → 1566ms
   Chromium 的平滑滚动时长随距离增长（上限约 1.55s），而 .anchor-flash 只有
   1.4s ease-out，且能量压在最前面：到位时透明度已从 0.28 掉到 0.047 甚至 0。
   用户看到的就是「滚到了，高亮早没了」。所以高亮起点必须挪到滚动停稳之后。
   主用原生 scrollend（Chromium 114+，与真实到位只差 0~34ms）；老 WebView2
   没有它时退回 rAF 盯 scrollTop。只靠 rAF 稳定帧会在 683 的 7758px 跳转
   漏闪一次（中途微小停顿被误判成结束），故不能单靠它。 */
const FLASH_MAX_WAIT = 2500;      // 再慢也不能一直不闪（实测最长 1583ms，留足余量）
let pendingFlashToken = 0;        // 每次新跳转自增；旧等待看到 token 变了就不闪（连点/连跳只认最后一次）
let pendingFlashTimer = null;     // scrollend 不触发时的兜底定时器

function cancelPendingFlash() {
  pendingFlashToken += 1;         // 让任何在途的等待作废
  if (pendingFlashTimer) { clearTimeout(pendingFlashTimer); pendingFlashTimer = null; }
}

function flashNow(target, cls) {
  if (!target || target.isConnected === false) return;   // 正文被异步重绘过就别闪游离节点
  const name = cls || 'anchor-flash';
  target.classList.remove(name);
  void target.offsetWidth;                              // 强制回流，连点同一标题也能重播
  target.classList.add(name);
}

function targetInView(target, scroller) {
  const a = target.getBoundingClientRect && target.getBoundingClientRect();
  const b = scroller.getBoundingClientRect && scroller.getBoundingClientRect();
  if (!a || !b) return true;                             // 拿不到几何信息就不拦
  return a.bottom > b.top && a.top < b.bottom;           // 中途被用户滚走了就别乱闪
}

/* 等滚动真正停稳再高亮。主路径用原生 scrollend（Chromium/WebView2 均支持，实测与真实到位只差 0~34ms）；
   setTimeout 仅作 scrollend 不触发时的兜底。
   注意：早期用 rAF 轮询 scrollTop 判停稳，但在 headless + 超长笔记（>10 万字符）下，那个并发 rAF 循环
   会干扰平滑滚动动画，导致滚动被提前截断、到位时反而漏闪——故不再依赖 rAF。 */
function flashOnArrival(target, cls) {
  const scroller = bodyEl || document.scrollingElement || document.documentElement;
  if (!scroller) { flashNow(target, cls); return; }
  const myToken = ++pendingFlashToken;
  const startTop = scroller.scrollTop;
  let fired = false;
  const finish = () => {
    if (fired) return;
    fired = true;
    if (pendingFlashTimer) { clearTimeout(pendingFlashTimer); pendingFlashTimer = null; }
    scroller.removeEventListener('scrollend', finish);
    if (myToken !== pendingFlashToken) return;           // 已被新的跳转取代
    if (targetInView(target, scroller)) flashNow(target, cls);
  };
  scroller.addEventListener('scrollend', finish, { once: true });
  pendingFlashTimer = setTimeout(finish, FLASH_MAX_WAIT);
  // 目标本来就在位时 scrollIntoView 不产生滚动，scrollend 永远不来：隔两帧确认没动就当场闪，
  // 否则连点同一节要干等 2.5s 兜底。只查一次，不做轮询。
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (fired || myToken !== pendingFlashToken) return;
    if (Math.abs(scroller.scrollTop - startTop) < 0.5) finish();
  }));
}

/* 找锚点：精确 id → 同名重复时取离当前视口最近的 → 包含关系兜底（同 v1 的模糊匹配）。
   必须处理重复 id：代码转储类笔记里同名小标题很常见（真实数据 462 有 488 个标题、35 组重复），
   此时 getElementById 只返回文档里第一个，会跳到错误位置，越往下越明显。 */
function findAnchor(id) {
  if (!id) return null;
  let exact = [];
  if (bodyEl) {
    try { exact = Array.from(bodyEl.querySelectorAll(`#${CSS.escape(id)}`)); } catch (e) { exact = []; }
  }
  if (!exact.length) {
    const one = document.getElementById(id);
    if (one) exact = [one];
  }
  if (exact.length > 1) {
    const scroller = bodyEl || document.scrollingElement || document.documentElement;
    const base = scroller ? scroller.getBoundingClientRect().top : 0;
    const dist = (el) => Math.abs(el.getBoundingClientRect().top - base);
    exact.sort((a, b) => dist(a) - dist(b));          // 离当前阅读位置最近的那一处才是想跳的
  }
  if (exact.length) return exact[0];
  if (!bodyEl) return null;
  const all = Array.from(bodyEl.querySelectorAll('[id]'));
  return all.find((node) => node.id.includes(id) || id.includes(node.id)) || null;
}

/* 目录跳转：找锚点 → 先挂滚动停稳监听 → 平滑滚动，到位后高亮 */
function jumpAnchor(href) {
  const id = (href || '').replace(/^#/, '');
  const target = findAnchor(id);
  if (!target) {
    cancelPendingFlash();
    toast(`没找到「${id}」这一节`);
    return;
  }
  flashOnArrival(target);                                       // 先挂滚动停稳监听，再滚（与监听注册早于滚动启动一致，避免极端长笔记平滑滚动被提前截断）
  target.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

/* ---------------- 从附件页跳来：定位并高亮正文附件卡 ---------------- */
/* 附件页「前往所属节点」跳转成功后调 focusItem。此时目标笔记的 load 可能还在等接口，
   所以这里只记下目标，由 load 画完后 applyFocus 消费；折叠在「查看全部」后面的卡先
   展开再找。滚动与高亮沿用目录锚点那一套（滚动停稳后再闪，避免长文平滑滚动把高亮吃掉）。 */
function dropFocus(nodeId) {
  if (pendingFocus && pendingFocus.nodeId === nodeId) pendingFocus = null;
}

function findAttCard(id) {
  if (!bodyEl) return null;
  for (const card of bodyEl.querySelectorAll('.md-attach .att-item')) {
    if (String(card.dataset.attid) === String(id)) return card;
  }
  return null;
}

function applyFocus() {
  const want = pendingFocus;
  if (!want || !lastView || want.nodeId !== cur || lastView.nodeId !== cur) return;
  let card = findAttCard(want.id);
  if (!card && lastView.has(want.id) && !lastView.isOpen()) {
    lastView.expand();
    card = findAttCard(want.id);
  }
  pendingFocus = null;                         // 一次跳转只消费一次，别留给以后打开的笔记
  if (!card) return;
  flashOnArrival(card, 'att-focus');
  card.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function focusItem(attId, nodeId) {
  if (attId === null || attId === undefined || attId === '') return;
  pendingFocus = { id: String(attId), nodeId: nodeId === undefined ? cur : Number(nodeId) };
  applyFocus();
}

G.attachview = { bind, load, reload, dropItem, openWiki, allNodes, jumpAnchor, focusItem,
  getCur: () => cur };
})(window.Garden);
