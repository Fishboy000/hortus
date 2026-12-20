/* 应用在后台（最小化 / 失焦）时收掉常驻 CSS 动画开销。
   给根元素挂 `is-background`，base.css 暂停全局 CSS 无限动画（`#pet` 子树豁免，
   桌宠的挂机彩蛋动画照常运行）；同时向 document 派发 `garden:background`，
   其它模块可按需订阅，不强制暂停音乐或桌宠视频。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

let active = null;
let focused = true;

function isBackground() {
  return document.hidden === true || document.hasFocus() !== true;
}

function sync() {
  focused = document.hasFocus() === true;
  const next = isBackground();
  if (next === active) return;
  active = next;
  const root = document.documentElement;
  if (root && root.classList) root.classList.toggle('is-background', active);
  const detail = { active: active, hidden: document.hidden === true, focused: focused };
  const ev = typeof CustomEvent === 'function'
    ? new CustomEvent('garden:background', { detail: detail })
    : { type: 'garden:background', detail: detail };
  if (document.dispatchEvent) document.dispatchEvent(ev);
}

if (window.addEventListener) {
  window.addEventListener('focus', sync);
  window.addEventListener('blur', sync);
  window.addEventListener('pageshow', sync);
}
if (document.addEventListener) document.addEventListener('visibilitychange', sync);
sync();

G.backgroundPause = {
  active: function () { return active === true; },
  refresh: sync,
  stats: function () {
    return { active: active === true, hidden: document.hidden === true, focused: focused };
  },
};
})(window.Garden);