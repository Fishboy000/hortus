window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 搜索框右侧的一键清除按钮：显隐交给 CSS（input:placeholder-shown 的相邻兄弟），
// 这样代码里直接改 input.value（比如全局搜索 pick 后的清空）也不会留下一个空壳 ×。
// 点按时不抢焦点，清空后派发 input 事件，让原有搜索 / 层级过滤走同一条输入链路。

function bind(input, btn) {
  if (!input || !btn) return;
  btn.addEventListener('mousedown', (event) => event.preventDefault());
  btn.addEventListener('click', () => {
    if (!input.value) return;
    input.value = '';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.focus();
  });
}

function init() {
  document.querySelectorAll('[data-search-clear]').forEach((btn) => {
    bind(document.getElementById(btn.dataset.searchClear), btn);
  });
}

init();
G.searchclear = { bind, init };
})(window.Garden);