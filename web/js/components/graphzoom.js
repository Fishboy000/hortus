window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱右侧图标条（「全图标化」第二版）：搜索 + 缩放三件 ｜ 视图四件。
// 顶栏在 2026-12-02 取消，这条竖条成了唯一常驻控件带。
// 缩放组直接用 graphrender 的 zoom 实例；视图组借用顶栏遗留按钮的既有监听
// （#gvLegend / #gvStar / #gvClose 收在 .gv-legacy 里，display:none 也照样能 click）——
// 这样「只看星标」要标脏、「图例」要重开面板这些规则全走原路径，不复制第二套逻辑。
// 单独拆一个文件：views/graph.js 贴着 400 行红线，这条条子算自己的零件。

const SIZE = 18;
const TIP_DELAY = 520;   // 悬停多久出提示：太短会跟着鼠标乱闪，太长用户以为没提示

function item(act, icon, tip) {
  return '<li><button data-gvz="' + act + '" aria-label="' + tip + '" data-tip="' + tip + '" type="button">'
    + '<span data-icon="' + icon + '" data-size="' + SIZE + '"></span></button></li>';
}

/* 两组成员两回事（2026-12-02 用户定）：上一组都在动画面，下一组都在切视图。
   拆成两个列表、中间留 10px 空档——原来一条竖线反而把这八枚连成了一根长条。 */
const HTML = '<ul class="gv-list">'
  + item('in', 'plus', '放大（滚轮亦可）')
  + item('out', 'minus', '缩小')
  + item('fit', 'fit', '适配画布（空白处双击亦可）')
  + item('relayout', 'refresh', '重置视图：解除固定、重新分布')
  + '</ul><ul class="gv-list">'
  + item('search', 'search', '搜索笔记（Ctrl+F）')
  + item('focus', 'compass', '只看这一圈：开着时单击任意节点只看它两跳邻域（Esc 回全图）')
  + item('legend', 'layers', '图例与开关')
  + item('star', 'star', '只看星标节点')
  + item('back', 'close', '返回笔记')
  + '</ul>';

/* 懒建一次：首次开图才往 view 里挂，之后复用同一个节点。
   图标用 icons.js 的现成线条图标（24 网格、1.5 线宽），跟页面其余图标同族。 */
function ensure(view) {
  let bar = view.querySelector('.gv-zoom');
  if (bar) return bar;
  bar = document.createElement('div');
  bar.className = 'gv-zoom';
  bar.setAttribute('aria-label', '图谱控件');
  bar.innerHTML = HTML;
  view.appendChild(bar);
  G.icons.hydrate(bar);         // 启动时那次 hydrate 扫不到后插的节点，得补一遍
  return bar;
}

/* 搜索浮层：点图标开合，Esc 收起。输入监听仍由 views/graph.js 绑在 #gvSearch 上，
   这里只管「看得见 / 聚焦」，不碰检索逻辑。 */
function toggleSearch(view) {
  const box = view.querySelector('#gvSearchFloat');
  if (!box) return false;
  box.hidden = !box.hidden;
  if (box.hidden) return true;
  const inp = box.querySelector('#gvSearch');
  if (inp) { inp.focus(); inp.select(); }
  return true;
}

/* 视图是不是正开着：#view-graph 收起时（hidden）快捷键不该归图谱 */
function active() {
  const view = document.getElementById('view-graph');
  return !!view && !view.hidden;
}

/* Ctrl+F 的图谱分支：同一个键看语境 —— 图谱开着就开浮层，没开就回左栏层级搜索。
   组合键值仍读 keys-map 的 search（用户在设置页改过一次键，两边一起变）。 */
function focusSearch() {
  const view = document.getElementById('view-graph');
  if (!view || view.hidden) return false;
  const box = view.querySelector('#gvSearchFloat');
  if (!box) return false;
  box.hidden = false;
  const inp = box.querySelector('#gvSearch');
  if (inp) { inp.focus(); inp.select(); }
  return true;
}

/* 「只看这一圈」现在是开关（2026-12-03 用户定）：点一下打开/关闭，点亮表示「单击即聚焦」。
   业务状态全在 views/graph.js（开关、聚焦中心、进出重绘），这里只转发点击——
   本文件只管图标条：状态不复制一份，免得两处各记一个 boolean。 */
function toggleFocusMode() {
  if (!G.graphview || !G.graphview.setFocusMode) return false;
  const on = G.graphview.setFocusMode(!G.graphview.focusMode());
  G.ui.toast(on ? '只看这一圈：已开启，单击任意节点只看它这一圈'
    : '只看这一圈：已关闭，回到原来的视图');
  return true;
}

/* 视图组借用遗留按钮的监听：不在图标条里重写业务规则。 */
function proxy(id) {
  const btn = document.getElementById(id);
  if (!btn) return false;
  btn.click();
  return true;
}

function act(name, view) {
  if (name === 'search') return toggleSearch(view);
  if (name === 'focus') return toggleFocusMode();
  if (name === 'in') return G.graphrender.zoomBy(1.25);
  if (name === 'out') return G.graphrender.zoomBy(0.8);
  if (name === 'fit') return G.graphrender.fit();
  if (name === 'relayout') {
    if (!G.graphrender.relayout()) G.ui.toast('图还没画出来');
    return true;
  }
  if (name === 'legend') return proxy('gvLegend');
  if (name === 'star') return proxy('gvStar');
  if (name === 'back') return proxy('gvClose');
  return false;
}

/* 提示条：不用原生 title —— 系统气泡要等 1 秒、样式不受主题控制，深色面板上很跳。
   自绘一个贴在图标左侧 (16px gap)，悬停 520ms 才出，移开立刻收。 */
function tipEl(view) {
  let tip = view.querySelector('.gv-tip');
  if (tip) return tip;
  tip = document.createElement('div');
  tip.className = 'gv-tip';
  view.appendChild(tip);
  return tip;
}

function placeTip(tip, btn) {
  const view = tip.parentElement;
  if (!view) return;
  const vr = view.getBoundingClientRect();
  const br = btn.getBoundingClientRect();
  tip.style.top = (br.top - vr.top + br.height / 2) + 'px';
  tip.style.right = (vr.right - br.left + 8) + 'px';
}

/* 状态同步：只读 views/graph.js 的 show 对象与开关，不改它。
   「只看星标」开着时星星点亮 + 弹一下（CSS 的 .on），用户不用看别的就知道筛过了；
   「只看这一圈」同理——点亮的是**开关**，不是「此刻正在聚焦」：Esc 回全图后仍然亮着，
   因为下一次单击节点还会照旧聚焦。 */
function sync(state) {
  const bar = document.querySelector('.gv-zoom');
  if (!bar || !state) return;
  const star = bar.querySelector('[data-gvz="star"]');
  if (star) star.classList.toggle('on', !!state.starred);
  const focus = bar.querySelector('[data-gvz="focus"]');
  const mode = !!(G.graphview && G.graphview.focusMode && G.graphview.focusMode());
  if (focus) focus.classList.toggle('on', mode);
}

/* 事件委托到容器：按钮不重建，重画多少次都不掉监听。
   双击要拦 —— d3.zoom 把双击当成「再放大一格」，浮条上的双击不该冒到画布。 */
function bind(view) {
  const bar = ensure(view);
  if (!bar || bar.dataset.wired) return;
  bar.dataset.wired = '1';
  const tip = tipEl(view);
  let timer = 0;
  const hideTip = () => { window.clearTimeout(timer); timer = 0; tip.classList.remove('show'); };

  bar.addEventListener('click', (event) => {
    const btn = event.target.closest('[data-gvz]');
    if (!btn) return;
    hideTip();
    act(btn.getAttribute('data-gvz'), view);
  });
  bar.addEventListener('dblclick', (event) => event.stopPropagation());
  bar.addEventListener('mouseover', (event) => {
    const btn = event.target.closest('[data-gvz]');
    if (!btn) return;
    window.clearTimeout(timer);
    timer = window.setTimeout(() => {
      tip.textContent = btn.getAttribute('data-tip') || '';
      placeTip(tip, btn);
      tip.classList.add('show');
    }, TIP_DELAY);
  });
  bar.addEventListener('mouseout', (event) => {
    if (event.target.closest('[data-gvz]')) hideTip();
  });
  const box = view.querySelector('#gvSearchFloat');
  if (box && !box.dataset.esc) {
    box.dataset.esc = '1';
    box.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') { box.hidden = true; event.stopPropagation(); }
    });
  }
}

G.graphzoom = { bind, ensure, sync, active, focusSearch };
})(window.Garden);
