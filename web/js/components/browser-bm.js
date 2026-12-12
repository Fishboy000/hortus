window.Garden = window.Garden || {};
(function (G) {
'use strict';
const { api } = G.api;
/* 工具栏「收藏夹」按钮的应用页侧。

   **面板本身不在这里画**：内置网页是铺在 browser-stage 上的原生 WebView2，应用页
   DOM 永远盖不过它。压层（overlayHold）会让网页整块消失、只剩空白占位（用户报的
   「点收藏夹，浏览器变一片空白」），让位（dockHold）会把网页挤窄（用户：「不要挤占」）。
   所以面板搬进了网页内部：`app/platform/browser_bm_page.py` 把 `web/js/bm/panel.js`
   注入网页、画在一层 shadow DOM 里，网页几何一动不动。

   这个文件只负责两件事：
   1. **把数据推下去**：`hostBm(开合, JSON)` —— items / groups 的唯一真相在这里，
      页面只读推下去的那份、自己不请求（口径用 model.js，页面与这里跑同一段代码）。
   2. **把动作执行掉**：面板里点「移动 / 删除 / 改名 / 新建分组」都走 `reportBm`，
      宿主原样转回 `onHostAction`，在这里用同一套 afterWrite 闸门写库。

   仍然有效的纪律：
   - 写操作不做乐观回滚：saving 挡连点、写完必须重读（绝不拿本地数组当真相）；
   - afterWrite 收**工厂函数**：实参在进闸门前就会求值，直接传 api 调用等于闸门失效；
   - 写完顺手拉平星标缓存（G.browserfav.refresh）。

   没有宿主桥（浏览器里直接打开 index.html）时按钮只提示一句，不静默失效。 */

const HOLD_MS = 90000;                // 写请求的超时上限，超过当失败处理

let opened = false;                   // 面板是否亮着（宿主侧由 BrowserTabs.bm_on 记账）
let saving = false;                   // 写闸门：挡连点，不挡浏览
let items = [];                       // 全量收藏（唯一真相）
let groups = [];                      // 顶层分组实体（空组也是组）

const live = () => typeof window.hostBm === 'function';

/* 推一份数据下去：页面自己算页签、过滤、排序（model.js），只认这份 items/groups */
function push() {
  if (!live() || !opened) return;
  try {
    window.hostBm(true, JSON.stringify({ items, groups }));
  } catch (err) {
    G.ui.toast('收藏夹没打开，稍后再试', true);
  }
}

function refresh() {
  return api.startpageBookmarks().then((data) => {
    /* 树是存储口径；面板按扁平行显示，读服务端投影好的 bookmarkRows */
    items = (data && data.bookmarkRows) || [];
    groups = (data && data.groups) || [];
    push();
    return data;
  }).catch(() => {
    G.ui.toast('收藏读取失败，稍后再试', true);
  });
}

/* 写完必须重读；顺带把星标组件的缓存也拉平。收「工厂函数」而不是 promise：
   实参在进闸门前会求值，直接传 api 调用等于闸门还没拦、请求已经出去了。 */
function afterWrite(make, okText) {
  if (saving) return Promise.resolve();
  saving = true;
  let timer = 0;
  let promise;
  try {
    promise = make();
  } catch (err) {
    saving = false;
    return Promise.reject(err);
  }
  return Promise.race([promise, new Promise((_, rej) => {
    timer = setTimeout(() => rej(new Error('timeout')), HOLD_MS);
  })]).then(() => refresh().then(() => {
    if (okText) G.ui.toast(okText);
    if (G.browserfav && G.browserfav.refresh) G.browserfav.refresh();
  })).catch((err) => {
    G.ui.toast((err && err.message) || '操作失败，稍后再试', true);
  }).then(() => {
    saving = false;
    clearTimeout(timer);
  });
}

/* ---------------- 开合 ---------------- */

function open() {
  if (opened) return;
  if (!live()) {
    G.ui.toast('收藏夹只在桌面窗口里可用');
    return;
  }
  opened = true;
  /* 三块浮层（收藏夹 / 收藏至 / 历史）同一时刻只开一块：它们都在网页右上角，
     叠着出现只会互相遮，而且遮住的那块还活着，点一下命中谁全看谁后画。 */
  if (G.browserhistory && G.browserhistory.close) G.browserhistory.close();
  window.hostBm(true, '{}');          // 先亮骨架：读数据要一个来回，别让按钮像没反应
  refresh();
}

function close() {
  if (!opened) return;
  opened = false;
  if (live()) window.hostBm(false, '');
}

function toggle() {
  if (opened) close(); else open();
}

/* ---------------- 面板发来的动作 ---------------- */

const urlOf = (msg) => String(msg.url || '');

function onHostAction(payload) {
  let msg = payload;
  if (typeof msg === 'string') {
    try { msg = JSON.parse(msg); } catch (err) { return; }
  }
  if (!msg || typeof msg !== 'object') return;
  const act = msg.act;
  /* 面板自己已经收起了（× / Esc / 点外面 / 点条目打开）：这里只把状态对齐，
     不再回头关一次页面里的面板。 */
  if (act === 'close') { opened = false; return; }
  if (act === 'open') {
    /* 面板里点条目：交给宿主切到浏览器并新开标签（`openurl` → `tabs.open(new=True)`）。
       不走 window.open——WebView2 会把它当新窗口请求，弹出一个独立浏览器窗口。 */
    const url = urlOf(msg);
    if (url && typeof window.hostOpen === 'function') window.hostOpen(url);
    return;
  }
  if (act === 'toast') { if (msg.text) G.ui.toast(String(msg.text)); return; }
  if (act === 'move') {
    afterWrite(() => api.startpageBookmarkBatch(
      { op: 'move', urls: [urlOf(msg)], group: String(msg.group || '') }), '已移动');
    return;
  }
  if (act === 'remove') {
    afterWrite(() => api.startpageBookmarkBatch(
      { op: 'remove', urls: [urlOf(msg)] }), '已删除');
    return;
  }
  if (act === 'update') {
    const patch = {};
    if (msg.name) patch.name = String(msg.name);
    if ('group' in msg) patch.group = String(msg.group || '');
    afterWrite(() => api.startpageBookmarkUpdate(urlOf(msg), patch), '已保存');
    return;
  }
  if (act === 'group_add') {
    afterWrite(() => api.startpageBookmarkBatch(
      { op: 'group_add', group: String(msg.group || '') }), '已新建分组');
  }
}

/* 网页导航了：注入的面板随旧文档一起没了（宿主在 loaded 里叫这一声） */
function onHostGone() {
  opened = false;
}

G.browserbm = { open, close, toggle, isOpen: () => opened, refresh,
  onHostAction, onHostGone };
})(window.Garden);
