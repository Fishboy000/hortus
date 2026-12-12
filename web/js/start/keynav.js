/* 起始页键盘导航：↑↓←→ 移光标，Enter 打开，Delete 删除（按两次才算数）。

   图标盘是网格、收藏是单列，两边共用这一套：调用方给容器与条目选择器，
   网格轴（axis: 'grid'）自己按第一行的元素个数算列数，单列时←→自动不接管。

   三处**不接管**，这是这块最容易出事的地方：
   1. 焦点在输入框 / textarea / select / contenteditable 里 —— 否则在搜索框里
      按←→ 变成移光标，字都改不了；
   2. 调用方说此刻不该响应（收藏面板没开、图标编辑器开着）——active 回调；
   3. 条目一个都没有时。

   Delete 的二次确认做成「同一个条目 1.8 秒内按第二次」：第一次只上红框，
   不弹模态框（起始页没有对话框组件，confirm 会卡住整个 WebView）。
   可删性由可选的 deletable 判定——收藏的文件夹行也能用方向键选，但不能删。

   光标移动用 roving focus：高亮谁就把焦点交给谁。不这样做的话，焦点会停在
   上一张卡片上，而 Enter 又优先认焦点 —— 按↓再回车会打开**原来**那个站点。

   高亮是「键盘光标」，不是选中态，所以它必须**自己会走**：鼠标按下（任何位置）、
   焦点离开列表、窗口失焦、页面被隐藏、回车打开条目，都会收掉那一圈框。
   只靠 Escape 与调用方重画来清会粘住——用户按过一次方向键（最常见的是在搜索框里
   按↓落到第一格），之后点哪都不消失，最后只能拖一下卡片（松手会重画）才没有。

   纯函数（colsOf / moveIndex / isTyping）挂 module.exports，Node 里直接测。 */

(function (G, isNode) {
  'use strict';

  var ARM_MS = 1800;        // 二次确认的窗口：超过就当没按过
  var TOP_TOL = 8;          // px：top 差在这个范围内算同一行（小数取整容错）

  /* 首行有几个元素 = 网格列数。tops 是按 DOM 顺序给出的元素 top。 */
  function colsOf(tops, tol) {
    var gap = tol || TOP_TOL;
    if (!tops || !tops.length) return 1;
    var n = 1;
    for (var i = 1; i < tops.length; i++) {
      if (Math.abs(tops[i] - tops[0]) > gap) break;
      n += 1;
    }
    return n;
  }

  /* 下一个下标；-1 = 这个键不归我管（单列时的←→、非方向键）。
     index < 0 表示还没有光标，任何方向键都先落到第一格。
     行尾不绕回下一行，避免连按按飞。 */
  function moveIndex(index, key, cols, total) {
    if (!total) return -1;
    if (index < 0) return 0;
    var col = cols > 0 ? cols : 1;
    var left = key === 'ArrowLeft';
    var right = key === 'ArrowRight';
    if (left || right) {
      if (col < 2) return -1;             // 单列（收藏列表）里左右没有意义
      return right ? Math.min(total - 1, index + 1) : Math.max(0, index - 1);
    }
    if (key === 'ArrowDown') return Math.min(total - 1, index + col);
    if (key === 'ArrowUp') return Math.max(0, index - col);
    return -1;
  }

  function isTyping(el) {
    if (!el) return false;
    var tag = String(el.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
    return !!el.isContentEditable;
  }

  /* 焦点是不是还在列表里：假 DOM 未必实现 contains，绕父链兜底 */
  function withinRoot(S, node) {
    if (!node) return false;
    if (S.root.contains) return S.root.contains(node);
    for (var cur = node; cur; cur = cur.parentNode) if (cur === S.root) return true;
    return false;
  }

  var pure = {
    colsOf: colsOf, moveIndex: moveIndex, isTyping: isTyping,
    ARM_MS: ARM_MS, bind: bind
  };

  if (isNode) { module.exports = pure; }
  if (G) {
    G.DGStart = G.DGStart || {};
    G.DGStart.keynav = pure;
  }
  if (!G) { return; }

  /* ---------------- 以下只在浏览器里跑 ---------------- */

  function itemsOf(S) {
    var out = [];
    var nodes = S.root.querySelectorAll(S.opt.item);
    for (var i = 0; i < nodes.length; i++) {
      if (!S.opt.skip || !S.opt.skip(nodes[i])) out.push(nodes[i]);
    }
    return out;
  }

  function colsOfDom(S, list) {
    if (S.opt.axis !== 'grid') return 1;
    // 自由摆位后网格里可能有空洞，按「首行几张卡」数列数会数少——调用方
    // 能给出真实列数（CSS 的 auto-fill 列数）就优先用。
    if (typeof S.opt.cols === 'function') return Math.max(1, Number(S.opt.cols()) || 1);
    if (S.opt.cols) return Math.max(1, Number(S.opt.cols) || 1);
    var tops = list.map(function (el) { return el.getBoundingClientRect().top; });
    return colsOf(tops, S.opt.tol);
  }

  /* 焦点落在某条上就以它为准（用户可能刚用 Tab / 鼠标点到那条） */
  function atOf(S, list, target) {
    if (!target || !target.closest) return -1;
    var el = target.closest(S.opt.item);
    return el ? list.indexOf(el) : -1;
  }

  function paint(S, next) {
    var list = itemsOf(S);
    if (!list.length) { S.index = -1; return; }
    S.index = Math.max(0, Math.min(next, list.length - 1));
    list.forEach(function (el, k) {
      if (k === S.index) el.classList.add(S.cls);
      else el.classList.remove(S.cls);
    });
    var el = list[S.index];
    if (el.focus) el.focus({ preventScroll: true });     // 焦点跟着光标走，Enter 才不会打偏
    if (el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
  }

  function disarm(S) {
    if (S.timer) {
      S.win.clearTimeout(S.timer);
      S.timer = 0;
    }
    if (S.armed) S.armed.classList.remove(S.askCls);
    S.armed = null;
  }

  /* true = 这是第二次，调用方该真删了 */
  function arm(S, el) {
    if (S.armed === el) {
      disarm(S);
      return true;
    }
    disarm(S);
    S.armed = el;
    el.classList.add(S.askCls);
    S.timer = S.win.setTimeout(function () { disarm(S); }, ARM_MS);
    return false;
  }

  function clear(S) {
    itemsOf(S).forEach(function (el) { el.classList.remove(S.cls, S.askCls); });
    S.index = -1;
    disarm(S);
  }

  function onOpen(S, e, list, cur) {
    if (cur < 0) return false;
    e.preventDefault();
    clear(S);                       // 打开就收光标：新标签接管后，旧高亮留在页面上只是残留
    if (S.opt.onOpen) S.opt.onOpen(list[cur]);
    return true;
  }

  function onDelete(S, e, list, cur) {
    if (cur < 0) return false;
    if (S.opt.deletable && !S.opt.deletable(list[cur])) return false;
    e.preventDefault();
    if (arm(S, list[cur]) && S.opt.onDelete) S.opt.onDelete(list[cur]);
    return true;
  }

  /* 焦点在搜索框里按 ↓：把光标交给列表第一格。
     不这样做的话键盘导航等于不存在——起始页的输入框带 autofocus、收藏面板打开时
     也把焦点给了搜索框，用户按方向键永远得不到反应。只认 ↓：←→ 是输入框自己在用的
     键（挪字），↑ 留给「回到输入框开头」的既有习惯。 */
  function fromSearch(S, e) {
    if (e.key !== 'ArrowDown' || !S.opt.from) return false;
    var t = e.target;
    return !!(t && typeof t.matches === 'function' && t.matches(S.opt.from));
  }

  function onKey(S, e) {
    if (e.defaultPrevented) return;      // 条目自己的 Enter / 空格已处理，别再来一遍
    /* 带修饰键的是快捷键，不是移光标：Alt+←/→ 在内置浏览器里是「返回原文 / 前进」，
       Ctrl+←/→ 是输入框按词挪字。以前一并接管，按 Alt+← 会顺手点亮隔壁卡片并把
       事件吃掉——正好是「偶尔冒出高亮」最像的一条来路。 */
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    if (S.opt.active && !S.opt.active()) return;
    var typing = isTyping(e.target);
    if (typing && !fromSearch(S, e)) return;
    var list = itemsOf(S);
    if (!list.length) return;
    var key = e.key;
    if (key === 'Escape') { clear(S); return; }

    var cur = typing ? -1 : atOf(S, list, e.target);
    if (cur < 0) cur = S.index;
    else S.index = cur;       // 焦点是唯一真相：记下来，删除后调用方要问「刚才在第几条」

    if (key === 'Enter') { onOpen(S, e, list, cur); return; }
    if (key === 'Delete') { onDelete(S, e, list, cur); return; }

    var next = moveIndex(cur, key, colsOfDom(S, list), list.length);
    if (next < 0) return;
    e.preventDefault();
    disarm(S);                        // 挪了光标，上一个「待删」就作废
    paint(S, next);
  }

  /* 收光标的四个口子（见文件头）：鼠标按下、焦点离开列表、窗口失焦、页面被隐。
     鼠标那个挂 document 捕获：点在搜索框、空白、别的卡片上都该收，且要在浏览器
     挪焦点之前收掉，免得 focusout 又判一次。 */
  function listen(S) {
    S.onKey = function (e) { onKey(S, e); };
    S.onDown = function () { clear(S); };
    S.onFocusOut = function (e) {
      if (e && e.relatedTarget && withinRoot(S, e.relatedTarget)) return;
      clear(S);
    };
    S.onBlur = function () { clear(S); };
    S.onVis = function () { if (S.doc.hidden) clear(S); };
    S.doc.addEventListener('keydown', S.onKey);
    S.doc.addEventListener('pointerdown', S.onDown, true);
    S.doc.addEventListener('visibilitychange', S.onVis);
    S.root.addEventListener('focusout', S.onFocusOut);
    if (S.win && S.win.addEventListener) S.win.addEventListener('blur', S.onBlur);
  }

  function unlisten(S) {
    S.doc.removeEventListener('keydown', S.onKey);
    S.doc.removeEventListener('pointerdown', S.onDown, true);
    S.doc.removeEventListener('visibilitychange', S.onVis);
    S.root.removeEventListener('focusout', S.onFocusOut);
    if (S.win && S.win.removeEventListener) S.win.removeEventListener('blur', S.onBlur);
  }

  function bind(opt) {
    var S = {
      root: opt.root, opt: opt,
      doc: opt.doc || document, win: opt.win || window,
      cls: opt.cls || 'nav-on', askCls: opt.askCls || 'nav-ask',
      index: -1, armed: null, timer: 0
    };
    if (!S.root || !S.root.querySelectorAll) return null;
    listen(S);
    return {
      clear: function () { clear(S); },
      index: function () { return S.index; },
      /* 重画之后把光标放回第 at 格：删掉一条时不许把光标甩回第一格，
         不然连删几条键盘用户每次都得重新按十几下 ↓。越界会被 paint 钳住。 */
      focusAt: function (at) { paint(S, at); },
      unbind: function () { unlisten(S); }
    };
  }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
