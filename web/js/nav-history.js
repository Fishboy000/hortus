window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 笔记级返回栈：只记「上一篇停在哪」，不落盘——刷新后节点可能已被删/搬走，恢复一个
// 失效位置比丢掉历史更糟。每项存离开时的滚动位置与「返回图谱」按钮状态，返回时还原。

const LIMIT = 50;
const shell = G.shell;

let stack = [];
let lastFrom = null;    // 本次跳转的来源节点（反链表据此标「来路」）
let lastTo = null;      // 本次跳转的目标节点

/* 跳转前先瞄准：openNode 里画反链表发生在 jumpTo 返回之前，等成功后再记就晚了一拍。
   跳失败时这里留着也无妨——界面没重画，下一次成功跳转会覆盖。 */
function aim(fromId, toId) {
  lastFrom = fromId === undefined ? null : fromId;
  lastTo = toId === undefined ? null : toId;
}

/* 真正跳到了才压栈。entry 为 null 表示这篇没有上一篇。 */
function arrived(entry) {
  if (!entry) {
    sync();
    return;
  }
  if (stack.length >= LIMIT) stack.shift();
  stack.push(entry);
  sync();
}

/* 从返回栈回来：弹掉这一层；来源改成「刚离开的那篇」，反链表照样能标出来路。 */
function restored(fromId, toId) {
  stack.pop();
  aim(fromId, toId);
  sync();
}

/* 目标已经不在了：丢掉这一层，来源标记不动（否则会指向一个打不开的节点）。 */
function dropTop() {
  stack.pop();
  sync();
}

function top() {
  return stack.length ? stack[stack.length - 1] : null;
}

/* 只有当前打开的就是这次跳转的目标时才认来源；打开别的节点即作废，避免旧高亮残留。 */
function sourceFor(id) {
  if (lastTo !== id) {
    lastFrom = null;
    lastTo = null;
    return null;
  }
  return lastFrom;
}

function clear() {
  stack = [];
  lastFrom = null;
  lastTo = null;
  sync();
}

/* 每次正文载入后对账：当前篇不是这次跳转的目标，说明用户自己换了一篇（点树、取消选择），
   返回链就此作废——按钮只跟「刚从链接跳过来」这一件事出现，不做常驻入口。 */
function noteOpened(id) {
  if (lastTo !== id) {
    stack = [];
    lastFrom = null;
    lastTo = null;
  }
  sync();
}

function sync() {
  const btn = shell.dom.navBack;
  if (!btn) return;
  const openId = G.editView && G.editView.openId ? G.editView.openId() : null;
  btn.hidden = stack.length === 0 || lastTo === null || openId !== lastTo;
}

/* Alt+←：回上一篇。内置浏览器标签里让位给网页后退；设置/弹层盖着时不穿透。
   独立监听而不是塞进 app-keys：那边 onGlobalKey 正好卡在 50 行红线。 */
function onBackKey(event) {
  if (event.defaultPrevented || !event.altKey || event.ctrlKey || event.metaKey || event.shiftKey
    || event.key !== 'ArrowLeft') return;
  const browserView = document.getElementById('view-browser');
  if (browserView && browserView.style.display !== 'none') return;
  if (G.appkeys && G.appkeys.overlayOpen()) return;
  event.preventDefault();
  if (G.appnav) G.appnav.backNote();
}

window.addEventListener('keydown', onBackKey);

G.navhistory = { aim, arrived, restored, dropTop, top, sourceFor, clear, noteOpened };
})(window.Garden);
