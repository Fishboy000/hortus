window.Garden = window.Garden || {};
(function (G) {
'use strict';
// aria-modal 浮层的共用焦点约束。改前只有登录门禁自己写了 Tab 循环
// （js/components/login-gate.js::onKey），其余设置 / 回收站 / 主题 / 标签 /
// 附件核对 / 右键弹层都只有 Esc 关闭，Tab 能一路走进被遮住的主界面。
//
// 不碰任何组件的 open / close / Esc：只用三个 document 级观察点。
//   focusin（冒泡）      → 焦点一旦落到浮层外就拉回来（等效背景 inert，但不用
//                          真的写 inert 属性：那些 .mask 是 .app 的子节点，
//                          给 .app 加 inert 会把浮层自己也一起禁掉）
//   keydown Tab（冒泡）  → 首尾循环；组件已 preventDefault / stopPropagation 的
//                          （登录门禁的 onKey 在 gate 上截断冒泡）直接放过，不抢
//   MutationObserver     → 浮层消失时把焦点还给打开前的那个元素
//
// 选中「最顶层浮层」的办法：可见的 aria-modal 里取 DOM 顺序最后一个。后开的浮层
// 都是 append 到 body 尾部（ctxdlg / theme / tagmanage），天然排在后面；不用
// 去比 z-index——那些值挂在 .mask 上，dialog 自己往往没有 position。

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), '
  + 'select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

let activeModal = null;
let restoreTo = null;

function visible(el) {
  if (!el || !el.isConnected) return false;
  if (el.closest && el.closest('[hidden]')) return false;   // .mask[hidden]
  const cs = getComputedStyle(el);
  if (cs.display === 'none' || cs.visibility === 'hidden') return false;
  if (parseFloat(cs.opacity) < 0.01) return false;          // .lg.out
  return el.getClientRects().length > 0;
}

function topModal() {
  const list = [].filter.call(
    document.querySelectorAll('[role="dialog"][aria-modal="true"]'), visible);
  return list.length ? list[list.length - 1] : null;
}

function focusables(modal) {
  return [].filter.call(modal.querySelectorAll(FOCUSABLE), (el) => {
    if (!el.getClientRects().length) return false;
    if (el.closest && el.closest('[hidden]')) return false;
    const cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden';
  });
}

function onFocusIn(event) {
  const modal = topModal();
  if (!modal) { activeModal = null; restoreTo = null; return; }
  const target = event.target;
  if (modal.contains(target)) {
    // 从浮层外第一次进来：relatedTarget 就是打开前的焦点，留着关闭时还回去
    const from = event.relatedTarget;
    if (!activeModal && from && !modal.contains(from) && from.isConnected) restoreTo = from;
    activeModal = modal;
    return;
  }
  // 焦点漏到背景：拉回浮层内，效果等同 inert，且不改 DOM 结构
  activeModal = modal;
  const items = focusables(modal);
  if (!items.length) return;
  const dest = items.includes(document.activeElement) ? document.activeElement : items[0];
  if (dest !== target) dest.focus();
}

function onKeyDown(event) {
  if (event.key !== 'Tab' || event.defaultPrevented) return;
  const modal = topModal();
  if (!modal) return;
  const items = focusables(modal);
  if (!items.length) return;
  const first = items[0], last = items[items.length - 1];
  const cur = document.activeElement;
  if (!modal.contains(cur)) { event.preventDefault(); first.focus(); return; }
  if (event.shiftKey && cur === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && cur === last) { event.preventDefault(); first.focus(); }
}

function onMutation() {
  if (!activeModal || visible(activeModal)) return;
  const back = restoreTo;
  activeModal = null;
  restoreTo = null;
  // 关掉一个又立刻开了另一个时，别把焦点从新浮层里抢走
  if (back && back.isConnected && typeof back.focus === 'function' && !topModal()) back.focus();
}

function init() {
  if (init.done || typeof MutationObserver === 'undefined') return;
  init.done = true;
  document.addEventListener('focusin', onFocusIn);
  document.addEventListener('keydown', onKeyDown);
  new MutationObserver(onMutation).observe(document.body, {
    childList: true, subtree: true, attributes: true,
    attributeFilter: ['hidden', 'class', 'style'],
  });
}

// 测试与排障用：只读当前状态，不改行为
function state() {
  return { modal: activeModal && (activeModal.id || activeModal.className),
           restore: restoreTo && (restoreTo.id || restoreTo.tagName) };
}

G.focustrap = { init, state, topModal, focusables };
})(window.Garden);
