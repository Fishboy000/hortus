/* 起始页搜索框的「聚焦沉浸」：用户把焦点放进搜索框时，壁纸退后（轻微放大 + 模糊），
   视觉重心收到输入上；点外面或窗口失焦再平滑复位。动画全在 CSS
   （`start-search.css` 的 `html.focusing` 一节），这里只决定「亮不亮」。

   为什么不直接写 `.search:focus-within`：`#q` 带 autofocus，起始页一打开
   `:focus-within` 就成立——整屏壁纸立刻糊掉，视频壁纸还会常态占着 GPU 做模糊。
   所以这里判的是「这一次聚焦是不是用户自己弄的」（armed），自动落地那次不点亮。

   判定三条件缺一不可（`shouldOn`，纯函数，Node 侧可测）：
   - armed    这次聚焦由用户主动触发（点输入框 / 打字 / Tab 或 `/` 进来）；
   - inForm   焦点仍在表单里（引擎按钮和它的菜单也在表单里，仍算在搜索框上）；
   - hasFocus 窗口自己在前台——切到别的窗口还继续模糊，纯属白烧 GPU。 */

(function (G, isNode) {
  'use strict';

  var CLASS = 'focusing';
  /* 这两个键按下就算「用户要动搜索框」：`/` 是直通输入框的快捷键（search.js），
     Tab 是键盘用户进场的方式。其余键要求焦点本来就在表单里。 */
  var ARM_KEYS = { '/': 1, Tab: 1 };

  function shouldOn(s) {
    return !!(s && s.armed && s.inForm && s.hasFocus);
  }

  /* 假 DOM 里不一定有 contains，绕父链兜底 */
  function within(node, box) {
    if (!node || !box) return false;
    if (box.contains) return box.contains(node);
    for (var cur = node; cur; cur = cur.parentNode) if (cur === box) return true;
    return false;
  }

  if (isNode) {
    module.exports = { shouldOn: shouldOn, within: within };
    return;
  }

  var S = { doc: null, root: null, form: null, armed: false, on: false };

  function setOn(want) {
    if (want === S.on) return;
    S.on = want;
    if (S.root && S.root.classList) S.root.classList.toggle(CLASS, want);
  }

  function apply() {
    var focus = S.doc.hasFocus ? S.doc.hasFocus() : true;
    setOn(shouldOn({
      armed: S.armed,
      inForm: within(S.doc.activeElement, S.form),
      hasFocus: focus
    }));
  }

  function onDown(e) {
    if (!within(e.target, S.form)) return;
    /* 自动聚焦那次已经把焦点放在输入框里了，此时再点不会发 focusin，
       光靠 focusin 会漏掉「打开页面后第一次点搜索框」这个最主要的入口。 */
    S.armed = true;
    apply();
  }

  function onKey(e) {
    var inside = within(S.doc.activeElement, S.form);
    if (!inside && !ARM_KEYS[e.key]) return;
    S.armed = true;
    apply();
  }

  function onFocusIn() { apply(); }

  /* 焦点离开：relatedTarget 是「下一个」焦点，仍在表单里就保持（点引擎按钮会
     把焦点短暂交给按钮）。给不出 relatedTarget 的场合等一拍再看 activeElement，
     因为 focusout 当下 activeElement 可能还是旧元素。 */
  function onFocusOut(e) {
    if (e && e.relatedTarget) {
      if (!within(e.relatedTarget, S.form)) setOn(false);
      return;
    }
    setTimeout(apply, 0);
  }

  function bind() {
    /* pointerdown / keydown 走捕获：必须在浏览器把焦点交给输入框之前改写 armed，
       冒泡阶段再改就晚了（那时 focusin 已经跑过）。 */
    S.doc.addEventListener('pointerdown', onDown, true);
    S.doc.addEventListener('keydown', onKey, true);
    S.form.addEventListener('focusin', onFocusIn);
    S.form.addEventListener('focusout', onFocusOut);
    if (G && G.addEventListener) G.addEventListener('blur', apply);
  }

  function boot() {
    S.doc = document;
    S.root = document.documentElement;
    S.form = document.getElementById('search');
    if (!S.form) return;
    bind();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
