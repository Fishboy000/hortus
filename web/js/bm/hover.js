/* 注入式收藏夹 / 历史浮层共用的悬停高亮滑块：列表行在 shadow DOM 里，鼠标来回滑过
   时只移动一块 translate3d 高亮块，不逐行重绘底色；面板背后是带毛玻璃的网页，
   减少整层重绘能直接减轻悬停卡顿。 */
(function (root) {
  'use strict';
  var DG = root.DGbm = root.DGbm || {};
  var bound = new WeakSet();

  function barOf(list) {
    return list && list.querySelector ? list.querySelector('.float-pill') : null;
  }

  function hide(list) {
    var bar = barOf(list);
    if (bar) bar.classList.remove('on');
  }

  function bind(list, itemSel) {
    if (!list || bound.has(list)) return;
    bound.add(list);
    var active = null;

    list.addEventListener('pointerover', function (event) {
      if (event.pointerType && event.pointerType !== 'mouse') return;
      var row = event.target && event.target.closest ? event.target.closest(itemSel) : null;
      if (!row || !list.contains(row) || row.closest('.hgroup')) {
        active = null;
        hide(list);
        return;
      }
      if (row === active) return;
      var bar = barOf(list);
      if (!bar) return;
      active = row;
      var box = list.getBoundingClientRect();
      var rect = row.getBoundingClientRect();
      bar.style.height = rect.height + 'px';
      bar.style.transform = 'translate3d(0, ' + (rect.top - box.top + list.scrollTop) + 'px, 0)';
      bar.classList.add('on');
    });
    list.addEventListener('pointerleave', function () {
      active = null;
      hide(list);
    });
    list.addEventListener('scroll', function () {
      active = null;
      hide(list);
    }, { passive: true });
  }

  function reset(list, itemSel) {
    if (!list) return;
    while (list.firstChild) list.removeChild(list.firstChild);
    var bar = root.document.createElement('div');
    bar.className = 'float-pill';
    list.appendChild(bar);
    bind(list, itemSel);
  }

  DG.hover = { reset: reset, bind: bind, hide: hide };
})(typeof window !== 'undefined' ? window : globalThis);