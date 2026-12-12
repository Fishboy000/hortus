window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 内置浏览器工具栏「收藏当前页」。

   语义跟 Edge 对齐：没收藏时点星弹「收藏至」面板（选文件夹 / 新建文件夹 / 改名），
   已收藏时星是实心金色，点它弹同一张面板，可以换文件夹、改名、移除，或去管理页。

   五件事写在最前面，改之前先看一眼：

   1. **星标状态从本地缓存算，不等后端。** `items` 是收藏列表的副本，`refresh()`
      整份拉一次，之后切标签、页内跳转只是 `urlKey()` 查一次数组——以前每点一次
      都要等接口回来，那 100~300ms 就是「点了没反应」的由来。
   2. **写回是乐观的，失败才回滚。** 先改缓存、立刻点亮星、放粒子，再发请求。
   3. **面板画在网页内部**（`web/js/bm/save-panel.js`）：内置网页是原生 WebView2，
      应用页 DOM 永远盖不过它——压层会让网页整块消失（用户报的「点收藏按钮，网页
      挤空白」），让位会把网页挤窄。所以这里只把数据推下去（`hostFav`）、把面板发来
      的动作执行掉（`reportFav` → `onHostAction`）。
   4. **判重、上限、id 生成仍在后端**（一次读一次写），前端不整份写回。
   5. **点了必须立刻有动静**：按下有 `:active` 缩放、松开有回弹，且**永不设
      `disabled`**（禁用按钮连 click 都不派发）；不可收藏时 `.off` 淡下去，
      照样收点击、照样给一句解释。

   反馈落在星本身与 `#bFavNote`——都在 DOM 里、都在浏览器层上方，网页盖不住。 */

const { api } = G.api;
const { toast } = G.ui;
/* 收藏身份键 / 站点名 / 内部页判定 / 分组名单都放在 bm/model.js（纯口径，Node 可测），
   这里只消费——重复实现一套最容易和后端 url_key 漂开。 */
const M = (window.DGbm && window.DGbm.model) || {};

const BASE_TITLE = '收藏当前页';
const NOTE_MS = 2400;                 // 与开始页「已收藏」提示的观感对齐，够看完一句话

let els = { btn: null, note: null };
let items = [];                       // 收藏缓存：[{id, name, url, group}]
let seq = 0;                          // 竞态守卫：只有最新一轮 refresh 能写 items
let busy = false;                     // 一次增删改在飞
let noteTimer = 0;
let url = '';                         // 当前标签地址，由 browser-tabs 推来
let pushed = false;                   // 宿主至少推过一次状态（含「这一页是空的」）
let dlg = null;                       // 弹层打开时的状态（含它自己的 DOM 引用）
let started = false;
const hostLive = () => typeof window.hostTabs === 'function';

function $(id) {
  return document.getElementById(id);
}

function stateOf(target) {
  const key = M.urlKey(target);
  return key ? items.filter((item) => M.urlKey(item.url) === key)[0] || null : null;
}

/* ---------------- 工具栏上的星 ---------------- */

function paint() {
  const btn = els.btn;
  if (!btn) return;
  const cur = pageUrl();
  const hit = stateOf(cur);
  const ok = /^https?:\/\//i.test(cur);
  /* 没可收藏的网页时按「不可用」画。用 `.off` 而不是 `disabled`：禁用按钮连 click
     都不派发，点了彻底没反应也没解释——用户只会说「按钮坏了」。 */
  const off = hostLive() && (!ok || M.isInternal(cur, location.host));
  btn.classList.toggle('on', !!hit);
  btn.classList.toggle('off', off);
  btn.setAttribute('aria-disabled', off ? 'true' : 'false');
  /* ★ 星形图标**只画一次**（`starDrawn` 记账），之后再也不碰：`paint()` 由 focus /
     宿主推状态 / 刷新触发，随时可能压在一次次按压中间，而重写 svg 子树会让那一下的
     `click` 直接不派发（按下命中的旧节点已离开文档，浏览器算不出共同祖先）。空 / 实心
     不用换图标——实心是 CSS `.bnav.on .ic{fill:currentColor}` 给的。 */
  if (!btn.dataset.starDrawn) {
    const ico = btn.querySelector('.star-ico') || btn.querySelector('.ic');
    if (ico && G.icons) { G.icons.fill(ico, 'star', 15); btn.dataset.starDrawn = '1'; }
  }
  btn.title = hit
    ? `已收藏${hit.group ? `到「${hit.group}」` : '（未分组）'} · 点击管理`
    : (off ? (ok ? '应用内部页面不用收藏' : '这一页没有可收藏的网页') : BASE_TITLE);
}

function note(text) {
  const node = els.note;
  if (!node) return;
  node.textContent = text;
  node.hidden = false;
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => { node.hidden = true; }, NOTE_MS);
}

/* 图标回弹（microfx.css 的 .star-ico）：pop = 收藏、shrink = 取消（庆祝取消会读反） */
function pulse(cls) {
  const ico = els.btn && els.btn.querySelector('.star-ico');
  if (!ico) return;
  ico.classList.remove('pop', 'shrink');
  void ico.offsetWidth;               // 强制重排，连点也能重播
  ico.classList.add(cls);
}

/* 与主界面星标节点同一套：回弹 + 一圈粒子（starfx.js，主界面也是这一份） */
function feedback(adding) {
  pulse(adding ? 'pop' : 'shrink');
  if (adding && G.starfx) G.starfx.burst(els.btn);
}

/* 当前标签的 {name, url}：**推过一次就以推送为准**（`pushed`）——宿主说「这一页是
   空的」（起始页）时，不该再从标签条旧标题捡地址回来，否则星亮着、收的却是上一页；
   地址栏 value 可能是打了一半的字，不作数。 */
function current() {
  const tab = document.querySelector('#bTabList .btab.active');
  const addr = $('bAddr');
  const raw = tab ? (tab.title || '') : '';
  const at = raw.indexOf('\n');
  /* 推过就以推的为准，哪怕它是空串（起始页）；没推过才从 DOM 里捡。 */
  const value = pushed ? url
    : ((addr ? addr.value.trim() : '') || (at >= 0 ? raw.slice(at + 1).trim() : ''));
  let name = '';
  if (tab) {
    const label = tab.querySelector('.btab-name');
    name = label ? label.textContent.trim() : raw.split('\n')[0].trim();
  }
  return { name, url: value };
}

function pageUrl() {
  return current().url;
}

/* ---------------- 收藏列表缓存 ---------------- */

async function refresh() {
  const mine = ++seq;
  let data = null;
  try {
    data = await api.startpageBookmarks();
  } catch (err) {
    data = null;                       // 业务错误（文件坏了之类）不该把星标打挂
  }
  if (!data || mine !== seq) return;    // 慢的那一轮回来时，新的一轮已经写过了
  items = (data.bookmarkRows || []).map((item) => ({
    id: item.id || '', name: item.name || '', url: item.url || '', group: item.group || '',
  }));
  paint();
  /* 面板开着时不重推：整份数据一推，用户正在输的名称就被覆盖了（原版只重画名单） */
}

/* ---------------- 「收藏至」面板（画在网页里） ---------------- */

/* 面板位置跟星标按钮走。坐标系换算（应用页视口 → 网页视口）在 model.js::panelSpot，
   那里也写着「为什么要减掉 stage 顶边」——不减就是面板掉到页面中间。 */
function panelPos() {
  const rect = els.btn && els.btn.getBoundingClientRect
    ? els.btn.getBoundingClientRect() : null;
  const stage = $('browserStage');
  const box = stage && stage.getBoundingClientRect ? stage.getBoundingClientRect() : null;
  return M.panelSpot ? M.panelSpot(rect, box, window.innerWidth, 8) : { top: 8, right: 16 };
}

function pushPanel(data) {
  if (typeof window.hostFav !== 'function') return false;
  try { window.hostFav(true, JSON.stringify(data)); return true; } catch (err) { return false; }
}

function openPanel(cur) {
  /* 点星 = 把最新数据推下去（开 / 或让网页把它收起来，见 save-panel 的 open()）。开关
     不在这侧做：这里只认 dlg，而 dlg 要等 reportFav 经桥回来才清，存在「面板已关、
     dlg 还没清」的窗口——拿它当开关判断，用户看到的就是「第一下没反应」。 */
  dlg = null;
  if (G.browserbm && G.browserbm.close) G.browserbm.close();   // 三块浮层只开一块
  if (G.browserhistory && G.browserhistory.close) G.browserhistory.close();
  const hit = stateOf(cur.url);
  const state = {
    url: cur.url,
    name: hit ? (hit.name || cur.name) : (cur.name || M.hostOf(cur.url) || cur.url),
    group: hit ? (hit.group || '') : '',
    hit,
  };
  const data = Object.assign({ url: state.url, name: state.name, group: state.group,
    hit: !!hit, folders: M.folderRows(items) }, panelPos());
  dlg = state;
  if (!pushPanel(data)) {
    dlg = null;
    note('收藏面板打不开，试试关掉网页重开');
    return;
  }
  refresh();                            // 后台对齐一次（面板已经在用了，不阻塞）
}

/* 收起面板：宿主只认当前标签，所以交给它按当前标签隐藏 */
function closePanel() {
  dlg = null;
  try {
    if (typeof window.hostFav === 'function') window.hostFav(false, '');
  } catch (err) { /* 宿主刚走就算了 */ }
}

/* 点「完成 / 保存修改」：名称留空沿用原值（后端 `_patch_bookmark` 同口径） */
async function submit(pick) {
  const state = dlg;
  dlg = null;
  if (!state || busy) return;
  const name = pick.name || state.name;
  const group = pick.group;
  if (state.hit && state.hit.name === name && (state.hit.group || '') === group) {
    return;                             // 什么都没改：不发请求
  }
  busy = true;
  try {
    if (state.hit) await move(state.hit, name, group);
    else await add(state.url, name, group);
  } finally {
    busy = false;                       // 出什么错都不能把这颗按钮锁死
  }
}

async function add(target, name, group) {
  const before = items;
  seq += 1;                             // 作废在飞的刷新：它带回来的是「加之前」的列表
  items = items.concat([{ id: '', name, url: target, group }]);
  paint();
  feedback(true);
  note(`已收藏至「${group || '未分组'}」`);
  let data = null;
  try {
    data = await api.startpageBookmarkAdd(name, target, group);
  } catch (err) {
    data = null;                        // api 层已经 toast 过原因
  }
  if (!data) {
    items = before;
    paint();
    note('收藏失败，稍后再试');
    return;
  }
  if (data.added) {
    refresh();                          // 拿回后端生成的 id（删改要用）
    return;
  }
  /* 后端说这一页已经在里面了（缓存过期 / 首次没读到）：以服务端为准重读一次。 */
  await refresh();
  note('这一页已经在收藏夹里了');
}

async function move(hit, name, group) {
  const before = items;
  seq += 1;                             // 同上：在飞的刷新会把旧名字/旧文件夹带回来
  const key = M.urlKey(hit.url);
  items = items.map((item) => (M.urlKey(item.url) === key ? { ...item, name, group } : item));
  paint();
  feedback(false);                      // 换文件夹不庆祝，只做图标回弹
  note(`已收藏至「${group || '未分组'}」`);
  let data = null;
  try {
    data = await api.startpageBookmarkUpdate(hit.url, { name, group });
  } catch (err) {
    data = null;
  }
  if (!data) {
    items = before;
    paint();
    note('保存失败，稍后再试');
    return;
  }
  if (!data.updated) await refresh();   // 那条在别的窗口被删了：以服务端为准
}

async function drop(hit) {
  if (busy) return;
  busy = true;
  dlg = null;
  const before = items;
  seq += 1;                             // 同上：别让在飞的刷新把刚删的那条带回来
  const key = M.urlKey(hit.url);
  items = items.filter((item) => M.urlKey(item.url) !== key);
  paint();
  feedback(false);
  note('已取消收藏');
  let data = null;
  try {
    data = await api.startpageBookmarkRemove(hit.url);
  } catch (err) {
    data = null;
  }
  busy = false;
  if (!data) {
    items = before;
    paint();
    note('取消收藏失败，稍后再试');
  }
}

/* ---------------- 接线 ---------------- */

function onClick() {
  pulse('pop');                       // 先动起来：面板还在等宿主让位
  if (!hostLive()) {
    note('只在原生窗口里可用');
    toast('内置浏览器只在原生窗口里可用（python main.py --window）');
    return;
  }
  const cur = current();
  if (!/^https?:\/\//i.test(cur.url)) {
    note('这个页面不能收藏');
    return;
  }
  if (M.isInternal(cur.url, location.host)) {
    note('应用内部页面不用收藏');
    return;
  }
  openPanel(cur);
}

/* 回到浏览器视图就重读一次：起始页那个标签是常驻的，用户可能在那边刚删过一条，
   而应用页这边没有推送通道（两个独立文档）。 */
function watchView() {
  const view = $('view-browser');
  if (!view || typeof MutationObserver !== 'function') return;
  const visible = () => view.style.display !== 'none' && !view.hidden;
  let was = visible();
  new MutationObserver(() => {
    const now = visible();
    if (now && !was) refresh();
    was = now;
  }).observe(view, { attributes: true, attributeFilter: ['style', 'hidden'] });
}

function init() {
  if (started) return;
  started = true;
  els.btn = $('bFav');
  els.note = $('bFavNote');
  if (!els.btn) return;
  els.btn.title = BASE_TITLE;
  els.btn.addEventListener('click', onClick);
  watchView();
  window.addEventListener('focus', refresh);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) refresh();
  });
  paint();
  refresh();
}

/* 自装配：与 browser.js / browser-tabs.js 同一路数，不依赖 app.js 调 init。 */
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}

/* 面板发来的动作（宿主把 reportFav 原样转回来）：保存 / 移除 / 去管理页 / 收起 */
function onHostAction(payload) {
  let msg = payload;
  if (typeof msg === 'string') {
    try { msg = JSON.parse(msg); } catch (err) { return; }
  }
  if (!msg || typeof msg !== 'object') return;
  /* 面板自己说关了（× / Esc / 点网页空白 / 再点一次星）：顺手把宿主那边的开合也复位，
     两条线才不会一边说开着一边说关着。hide 是幂等的，多喊一次不会闪。 */
  if (msg.act === 'close') { closePanel(); return; }
  if (msg.act === 'save') {
    submit({ name: String(msg.name || '').trim(), group: String(msg.group || '') });
    return;
  }
  if (msg.act === 'remove') {
    const hit = (dlg && dlg.hit) || stateOf(pageUrl());
    if (hit) drop(hit); else dlg = null;
    return;
  }
  if (msg.act === 'manage') {
    dlg = null;
    if (G.browserbm && typeof G.browserbm.open === 'function') G.browserbm.open();
  }
}

/* 网页导航了：注入的面板随旧文档一起没了（宿主在 loaded 里叫这一声） */
function onHostGone() {
  dlg = null;
}

/* 切标签：面板留在了原来那块网页里，应用页这边不能再认为它开着 */
function onTabSwitch() {
  dlg = null;
}

G.browserfav = { init, current, onClick, onHostAction, onHostGone, onTabSwitch,
  /* 面板开着的记账（供「点应用页别处收起」用，见 components/browser-fav-away.js）。
     `dlg` 是这一侧唯一的「面板在」证据：开面板时同步置上，收面板的每条路都清它。 */
  isOpen: () => !!dlg, closePanel,
  /* 宿主推来的地址没变就不重画：这条每收到一份标签状态就会走一次，而重画正好可能
     落在「按下星标、还没松开」的那几十毫秒里——那一下的 click 会被吞掉。 */
  onUrl: (next) => {
    const value = String(next || '');
    const changed = value !== url;
    url = value;
    pushed = true;
    if (changed) paint();
  },
  refresh, paint, stateOf, urlKey: M.urlKey, openPanel, submit, add, move, drop };
})(window.Garden);
