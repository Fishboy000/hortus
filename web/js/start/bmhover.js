/* 收藏夹面板的悬停高亮滑块：鼠标在文件夹/站点行间移动时只移动一块绝对定位的
   高亮块（transform + opacity 过渡），不逐行切换背景重绘。列表重画时调用 reset()
   重建滑块；每次打开面板时 hide() 清掉上次留下的高亮态。 */
(function (G) {
  'use strict';

  var bound = new WeakSet();

  function barOf(list) {
    return list && list.querySelector ? list.querySelector('.bm-float-pill') : null;
  }

  function hide(list) {
    var bar = barOf(list);
    if (bar) bar.classList.remove('on');
  }

  function bind(list) {
    if (!list || bound.has(list)) return;
    bound.add(list);
    var active = null;

    list.addEventListener('pointerover', function (event) {
      if (event.pointerType && event.pointerType !== 'mouse') return;
      var row = event.target && event.target.closest ? event.target.closest('.bm-entry') : null;
      if (!row || !list.contains(row)) {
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
    list.addEventListener('dragstart', function () {
      active = null;
      hide(list);
    });
  }

  function reset(list) {
    if (!list) return;
    list.textContent = '';
    var bar = document.createElement('div');
    bar.className = 'bm-float-pill';
    list.appendChild(bar);
    bind(list);
  }

  G.DGStart = G.DGStart || {};
  G.DGStart.bmhover = { reset: reset, bind: bind, hide: hide };
})(window);