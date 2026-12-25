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
let pendingOrigin = null;   // 单击预览时暂存的来源页条目（欢迎页或上一篇笔记）：等真正跳转到目标路径才入栈
let previewing = false;     // 当前正停在列表/树的单击预览态：此时不显示任何返回按钮

/* 跳转前先瞄准：openNode 里画反链表发生在 jumpTo 返回之前，等成功后再记就晚了一拍。
   跳失败时这里留着也无妨——界面没重画，下一次成功跳转会覆盖。 */
function aim(fromId, toId) {
  lastFrom = fromId === undefined ? null : fromId;
  lastTo = toId === undefined ? null : toId;
}

/* 真正跳到了才压栈。entry 为 null 表示这篇没有上一篇。
   从欢迎页跳进的那一篇就是「首页返回」的唯一对象：之后再进入别的节点，
   这条欢迎页来路立即作废（哪怕从别的笔记退回原笔记，也不再亮「返回欢迎页」）。 */
function arrived(entry) {
  if (!entry) {
    sync();
    return;
  }
  previewing = false;
  pendingOrigin = null;
  if (entry.welcome) stack = [];      // 从欢迎页出发是新起点：丢掉之前残留的笔记返回链
  else if (stack.some((item) => item.welcome)) stack = [];
  if (stack.length >= LIMIT) stack.shift();
  stack.push(entry);
  sync();
}

/* 欢迎页「最近打开」对应的返回条目：只在真正离开欢迎页跳到目标路径时入栈。 */
function welcomeEntry() {
  return { id: null, welcome: true, scroll: 0, editScroll: 0, backGraph: false };
}

/* 单击树节点 / 历史列表行只是高亮预览（位置没变）：记下来源页条目并清掉当前返回栈，
   期间按钮一律不显示；等双击节点真正跳到目标路径时由 navigate 取出该来源并入栈。
   连续单击预览多个节点时保留最开始那次进入预览前的来源页。 */
function beginPreview(entry) {
  if (!previewing) {
    pendingOrigin = entry || null;
    previewing = true;
  }
  stack = [];
  lastFrom = null;
  lastTo = null;
}

function cancelPreview() {
  previewing = false;
  pendingOrigin = null;
}

function takePreviewOrigin() {
  const entry = pendingOrigin;
  pendingOrigin = null;
  previewing = false;
  return entry;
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
  cancelPreview();
  sync();
}

/* 每次正文载入后对账：当前篇不是这次跳转的目标，说明用户自己换了一篇（点树、取消选择），
   返回链就此作废——按钮只跟「刚从链接跳过来」这一件事出现，不做常驻入口。 */
function noteOpened(id) {
  if (id === null || id === undefined) cancelPreview();   // 回到欢迎页或清空正文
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
  const entry = top();
  const show = !previewing && !!entry && lastTo !== null && openId === lastTo;
  btn.hidden = !show;
  if (!show) return;
  const label = entry.welcome ? '返回欢迎页' : '返回原文';
  btn.title = label + '（Alt+←）';
  const text = document.getElementById('navBackLabel');
  if (text) text.textContent = label;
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

G.navhistory = { aim, arrived, restored, dropTop, top, sourceFor, clear, noteOpened,
  welcomeEntry, beginPreview, cancelPreview, takePreviewOrigin };
})(window.Garden);
