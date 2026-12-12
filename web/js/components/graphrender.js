window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱画布：画什么、怎么缩放、怎么高亮。只认 d3 选择集，不认业务状态与 HTML 结构。
// 与 views/attachview.js、components/graphpanel.js 同一个拆分理由——在此之前
// views/graph.js 会越过 tools/map_check.py 的 300 行红线。
// 图谱全屏且同时只有一张，句柄在模块里记一份，省得每个函数都传一堆参数。

const PAD = 24;     // 适配四周留白
/* 右侧图标条占的宽度：16 外边距 + 42 条宽 + 8 呼吸。适配时扣掉这一条，
   画面才是「在看得见的那块里居中」，否则整张图会被那根条子抵到左边去。 */
const SAFE_R = 66;
const FLY = 500;    // 飞行 / 适配动画时长，照 v1
const DENSE = 420;  // 超过这个可见量就进「密集模式」：标签分级 + 只留父子骨架
const LABEL_MID = 0.95;  // 放出笔记标签的缩放阈值（首屏适配约 0.68，先只留 key）
const LABEL_CLOSE = 1.4; // 再放大才放出结构型 folder 的标签
/* 标签分层阈值（2026-12-01 用户定「按层放名字」）：k 每跨一档多放一层。
   缩到最远（<0.55）只留根；fit 后约 0.68 放出根 + 一级，之后 0.90 / 1.20 / 1.55
   逐层加深，1.95 以上不设限。层数指节点深度（根 = 0）。 */
const DEPTH_STEPS = [0.55, 0.90, 1.20, 1.55, 1.95];
function depthFor(k) {
  if (k >= 1.95) return Infinity;
  let cap = 0;
  for (const step of DEPTH_STEPS) if (k >= step) cap += 1;
  return cap;
}
const { build, labelText } = G.graphdraw;

let at = null;
let framed = false;        // 布局是否已收敛并钉住
let interacted = false;    // 用户是否自己缩放/平移过（动过就别再自动 fit，否则视图会突然跳）
let keepView = false;      // 本次是增量重绘（展开/收起）：收敛后不许再自动适配
let panTimer = 0;          // 手势结束后多久摘掉 .panning（标签/滤镜恢复）
let litRoots = [];         // 当前高亮的根（聚焦视图要读「选中了谁」）

/* opts.keep = 增量重绘：在同一张图上加/减节点，缩放与"用户动过"的标记都要带过去。
   不带的话点一下展开徽标视图就弹回 1x —— 那比不展开更难受。
   opts.badges: Map(String(id) → 徽标文字 "+N" / "−N")，由 components/graphexpand.js 算；
   opts.expanded: 已展开的 id 集合（graphexpand.openSet 的只读引用）—— 徽标据此在实心/空心间切，
                  不要拿 "+N" / "−N" 的首字符去猜状态；
   opts.onExpand(id, d): 点徽标时回调（单击节点仍是高亮 + 面板，两个手势不混用）。 */
function render(opts) {
  const badges = opts.badges || new Map();
  G.graphreheat.stop();                      // 换一张图：上一段回弹作废
  if (G.graphhover) G.graphhover.hide();     // 重绘会把鼠标下那个圆换掉，不留旧卡在屏上
  const prev = opts.keep && at
    ? { t: d3.zoomTransform(at.svg.node()), moved: interacted } : null;
  interacted = false;                      // 新一张图：重置"用户动过视图"的标记
  const oldSvg = G.graphswap.clear(opts.canvas, !opts.keep);   // 换一套节点时留旧图淡出
  const { svg, root, size, zoom } = canvasOf(opts, prev);
  // 点空白取消选中：只排除"点在节点圆/文字上"，其余一律算空白。
  // （原来判 event.target === svg 永远不成立——点在 <g>/<rect> 上都不匹配，所以点了没反应。）
  svg.on('click', onBlankClick(opts.onBlank));
  // 图元画法与力导向在 components/graphdraw.js；这里只接拖拽与生命周期
  const scene = build(root, opts, badges);
  G.graphdrag.wire(scene, beginDrag);
  at = { svg, root, size, zoom, links: opts.allLinks || [], ...scene };
  bindHover(scene);
  // 布局在 build 里已经同步收敛（见 graphdraw.js::runLayout），这里直接钉住：
  // 不钉的话之后任何一次交互都可能把位置再推一点，用户看到的是"图一直在飘"。
  window.clearTimeout(panTimer);
  panTimer = 0;
  framed = false;
  settle(false);                           // 首开不播 fit 动画，画完就是终态
  // 增量重绘不重排也不换档：新标签没经过 setZoom，分层与避让都在这补一次
  const node = svg.node();
  const cap = node.__gvDepth == null ? depthFor(node.__gvK || 1) : node.__gvDepth;
  node.__gvDepth = null;                   // 新标签是干净的：清掉记忆，强制整片重刷
  applyDepth(node, cap);
  node.__gvDepth = cap;
  G.graphdraw.cull(node, node.__gvTier || 'mid');
  return G.graphswap.fade(opts.canvas, oldSvg, opts.keep ? null : svg.node(), at);   // 旧图淡出、新图淡入
}

/* 建 svg 与 zoom 并恢复上一张视图；增量重绘的缩放与"用户动过"标记都在这里带过去。 */
function canvasOf(opts, prev) {
  const size = opts.size;
  const svg = d3.select(opts.canvas).append('svg')
    .attr('viewBox', `0 0 ${size.w} ${size.h}`)
    .attr('preserveAspectRatio', 'xMidYMid meet')
    .classed('dense', opts.visible.length >= DENSE)
    .classed('refs-on', !!opts.refs)
    .classed('refs-off', !opts.refs);
  const root = svg.append('g');
  const zoom = attachZoom(svg, root);
  bindBlankReset(svg);
  keepView = !!prev;
  if (prev) {
    // 程序化的 transform 不带 sourceEvent ⇒ 不会把 interacted 误置成真
    svg.call(zoom.transform, prev.t);
    interacted = prev.moved;
  } else {
    setZoom(svg, 1);
  }
  // zoom 一起存进 at：fit / flyTo 必须驱动这个挂载实例，
  // 新建的 d3.zoom() 没挂 'zoom' 监听，只会改 __zoom、不动 <g> 的 transform。
  return { svg, root, size, zoom };
}

function attachZoom(svg, root) {
  const zoom = d3.zoom().scaleExtent([0.1, 4])
    .on('zoom', (event) => {
      root.attr('transform', event.transform);
      // 只有真人操作（滚轮/拖拽）才带 sourceEvent；代码里的 fit/飞行不带 ⇒ 不会误判成"用户动过"
      if (event.sourceEvent) { interacted = true; markPan(svg); }
      setZoom(svg, event.transform.k);
    });
  svg.call(zoom);
  return zoom;
}

/* 节点悬停：圆和标签都带 data-node-id，只有圆挂 hover —— 标签悬停时也报同一个节点会闪。
   每次 render 都会换掉整批圆，所以绑在这里而不是绑定一次。 */
function bindHover(scene) {
  scene.node
    .on('mouseenter', (event, d) => { if (G.graphhover) G.graphhover.show(d, event); })
    .on('mouseleave', () => { if (G.graphhover) G.graphhover.hide(); });
}

/* 空白双击 = 复位视图。d3 默认那一下是「再放大两格」，几百个点上误触就找不着北。
   必须用捕获阶段：d3 的 dblclick 监听就挂在同一个 svg 上，冒泡阶段压不住它。
   节点和标签自己带 data-node-id，双击是「打开那篇笔记」，放行。 */
function bindBlankReset(svg) {
  svg.node().addEventListener('dblclick', (event) => {
    if (event.target.closest && event.target.closest('[data-node-id]')) return;
    event.stopPropagation();
    event.preventDefault();
    fit();
  }, true);
}

/* 手势期间给 svg 挂 .panning：CSS 先把标签和模糊滤镜收起来，停手 160ms 再放回。
   平移/缩放每帧都要重绘整棵 SVG，文字（双遍描边）和 drop-shadow 是最贵的两类。 */
function markPan(svg) {
  if (!panTimer) svg.classed('panning', true);
  window.clearTimeout(panTimer);
  panTimer = window.setTimeout(() => {
    panTimer = 0;
    svg.classed('panning', false);
    // 手势期间 .panning 把标签整片 display:none，量不到宽度，避让只能在停手后补做
    G.graphdraw.cull(svg.node(), svg.node().__gvTier || 'mid');
  }, 160);
}

function onBlankClick(cb) {
  return (event) => {
    const tag = event.target.tagName;
    if (tag === 'circle' || tag === 'text') return;
    if (cb) cb();
  };
}

/* 收敛后把每个节点坐标写进 fx/fy 并停掉模拟：之后布局就是死的，
   只有点「重置视图」才会解钉重排。手动拖过的节点同样保持拖后的位置。
   animateFit：首开/展开不播适配动画（画完即终态），重置视图才播。 */
function settle(animateFit) {
  if (!at || framed) return;
  framed = true;
  at.node.each((d) => { d.fx = d.x; d.fy = d.y; });
  at.sim.stop();
  // 用户自己缩放过就别再自动适配——那正是"拖视图时突然被缩小"的来源；
  // 增量重绘（展开/收起）同理：视图是用户当前看着的，不能被重新适配掉
  if (!interacted && !keepView) fit(!!animateFit);
}

/* 换了一张图（聚焦开 / 关）：必须解钉重排一次。
   旧钉子是上一张图坐标空间里的位置，不清掉的话新集合被钉在屏幕外，
   fit 只能把那一小块和几根长线装进视口（实测 10 个节点撑成 2424px 高、缩放 0.28）。 */
function refit() {
  return relayout();
}

/* 重置视图：解钉 → 同步重排 → 钉住并适配（不再等异步模拟收敛） */
function relayout() {
  if (!at) return false;
  G.graphreheat.stop();                    // 重排前先撤回弹：它正占着这批坐标
  framed = false;
  interacted = false;
  keepView = false;                        // 重置视图是"重新来过"，收敛后要重新适配
  at.node.each((d) => { d.fx = null; d.fy = null; });
  at.sim.alpha(1);
  G.graphdraw.runLayout(at.sim, 0.005, 240);
  at.sync();
  settle(true);
  return true;
}

/* 缩放档位：lbl-off 只留一级/枢纽；z-* 再细分，放大逐级放出标签（连线亮度也读这套类） */
function setZoom(svg, k) {
  // 只在跨档时改 class：平移/缩放每帧都调这里，档位没变就没必要碰整棵子树的样式。
  const tier = k < 0.62 ? 'off' : k < LABEL_MID ? 'mid' : k < LABEL_CLOSE ? 'near' : 'close';
  const node = svg.node();
  node.__gvK = k;
  const changed = node.__gvTier !== tier;
  if (changed) {
    node.__gvTier = tier;
    svg.classed('lbl-off', tier === 'off')
      .classed('z-mid', tier === 'mid')
      .classed('z-near', tier === 'near')
      .classed('z-close', tier === 'close');
  }
  // 分层只在「放出的层数」变了才重刷：缩放每帧都进来，逐条 toggle 几百个标签会掉帧
  const cap = depthFor(k);
  let deeper = false;
  if (node.__gvDepth !== cap) {
    node.__gvDepth = cap;
    applyDepth(node, cap);
    deeper = true;
  }
  // 同档位里互相压住的名字按优先级收掉；分层变了可见集也变了，避让得重算
  if (changed || deeper) G.graphdraw.cull(node, tier);
}

/* 按层放名字：超档的标签打 .deep；hit / near 由 CSS 豁免，选中项与一跳邻居永远读得出名字 */
function applyDepth(node, cap) {
  for (const t of node.querySelectorAll('text.gv-label')) {
    // 白板不占层级（depth 只是「挂在多深的节点下」），跟着归属的深度被收掉名字，
    // 用户就只剩一个认不出的虚线圈 —— 板本来也默认显示，这里一律放行。
    if (t.classList.contains('board')) { t.classList.remove('deep'); continue; }
    const d = Number(t.getAttribute('data-depth') || 0);
    t.classList.toggle('deep', cap !== Infinity && d > cap);
  }
}

/* 引用线常显开关：只切 svg 上的 refs-off，不重排、不重建；关着时靠 .lit 露出来 */
function setRefs(on) {
  if (!at) return false;
  at.svg.classed('refs-off', !on).classed('refs-on', !!on);
  return true;
}

/* 当前画布是否在密集模式：views/graph.js 据此在计数栏提示"点击节点看连线"。 */
function isDense() {
  return !!(at && at.svg.classed('dense'));
}

/* 给定可见量会不会进密集模式：展开前先问，跨档那一刻引用边会整片消失 */
function isDenseAt(count) {
  return count >= DENSE;
}

/* 就地改单个节点：只动这一个元素的标签/类名，不重建布局、不重贴别处的
   hit/near/dim —— 右键菜单改完名或收藏后，画面其余部分必须原样。 */
function setName(id, name) {
  if (!at) return false;
  at.label.filter((d) => String(d.id) === String(id))
    .text(function (d) { d.name = name; return labelText(d, this); });
  return true;
}

function setStarred(id, on) {
  if (!at) return false;
  at.node.filter((d) => String(d.id) === String(id)).classed('starred', !!on);
  return true;
}

/* 拖拽按下：算「用户动过」（之后不再自动 fit）；布局万一还没收敛，先钉死再拖，
   别让整图跟着重排。手势本身在 components/graphdrag.js。 */
function beginDrag() {
  interacted = true;
  if (!framed) settle(false);
}

/* 高亮变化后重贴标签：命中 / 邻居给全名，其余回短名 */
function relabel() {
  if (!at) return;
  at.label.text(function (d) { return labelText(d, this); });
}

/* 单击高亮一跳邻居：白名单 = 命中项（可多个）+ 它们的一跳邻居，其余 dim */
function highlight(target) {
  if (!at) return;
  const roots = (Array.isArray(target) ? target : [target]).map((one) => String(one));
  litRoots = roots.slice();
  const near = new Set(roots);
  for (const one of at.links) {
    const src = String(one.source);
    const dst = String(one.target);
    if (roots.includes(src)) near.add(dst);
    if (roots.includes(dst)) near.add(src);
  }
  const inside = (each) => near.has(String(each));
  at.node.classed('hit', (d) => roots.includes(String(d.id)))
    .classed('near', (d) => inside(d.id) && !roots.includes(String(d.id)))
    .classed('dim', (d) => !inside(d.id));
  at.label.classed('dim', (d) => !inside(d.id))
    .classed('near', (d) => inside(d.id))
    .classed('hit', (d) => roots.includes(String(d.id)));   // 命中项标签强制显示（缩小时也不许藏）
  // forceLink 已经把绘制用的 source/target 换成节点对象，两端都得转回 id 再比
  const linkId = (one) => (one && typeof one === 'object' ? one.id : one);
  const ends = (l) => [linkId(l.source), linkId(l.target)];
  // 命中圈内（命中项 + 一跳邻居）之间的线全亮；直接连着命中项的记 .spoke 再亮一档（见 graph-edge.css）
  const linked = (l) => ends(l).every(inside);
  const incident = (l) => ends(l).some((id) => roots.includes(String(id)));
  at.link.classed('dim', (l) => !linked(l)).classed('lit', linked).classed('spoke', incident);
  // 徽标跟着一起压暗：不然一圈亮点浮在灰掉的图上，看着像另一层 UI
  if (at.badge) at.badge.classed('dim', (d) => !inside(d.id));
  relabel();
}

function clearHighlight() {
  if (!at) return;
  litRoots = [];
  at.node.classed('hit', false).classed('near', false).classed('dim', false);
  at.label.classed('dim', false).classed('hit', false).classed('near', false);
  at.link.classed('dim', false).classed('lit', false).classed('spoke', false);
  if (at.badge) at.badge.classed('dim', false);
  relabel();
}

/* 视口定位（FLY 过渡）：把 origin 挪到中央、按 minK 兜底缩放。走同一个 zoom 实例才不会跟 d3 的 record 打架 */
function place(origin, minK) {
  if (!at || !origin || origin.x === undefined) return false;
  const next = d3.zoomIdentity.translate(at.size.w / 2, at.size.h / 2)
    .scale(Math.max(minK, scale())).translate(-origin.x, -origin.y);
  at.svg.transition().duration(FLY).call(at.zoom.transform, next);
  return true;
}

/* 飞行定位：照 v1 的 animateToPosition（500ms），至少 1.5x —— 这是「定位到某个节点」的路 */
function flyTo(target) {
  if (!at) return false;
  return place(target && target.x !== undefined
    ? target : { x: at.size.w / 2, y: at.size.h / 2 }, 1.5);
}

/* 缩放一档：右下角缩放条用；必须走同一个 zoom 实例，自己改 transform 下次滚轮就跳回原比例 */
function zoomBy(factor) {
  if (!at) return false;
  at.svg.transition().duration(180).call(at.zoom.scaleBy, factor);
  return true;
}

/* 当前缩放倍数：聚焦里换中心要带过去，否则每点一个节点都被 fit 重置一次比例 */
function scale() {
  return at ? d3.zoomTransform(at.svg.node()).k : 1;
}

/* 换中心专用：不设缩放下限。用户可能正缩在 3x 看细节，硬拉回 1.5x 就是「视图被重置」 */
function centerOn(target, k) {
  return place(target, k || 0);
}

/* 适配：按内容组真实 bbox 缩放居中（四周留 PAD，右边多让图标条）；animate=false 直接落终态 */
function fit(animate = true) {
  if (!at) return false;
  const box = at.root.node().getBBox();
  if (!box.width || !box.height) return false;
  const padR = PAD + SAFE_R;
  // 小集合（聚焦后十几二十个点）别一路放大到 4x：圆和标签会撑成巨物，1.9 封顶刚好读得清
  const cap = at.node.size() < 60 ? 1.9 : 4;
  const k = Math.min((at.size.w - PAD - padR) / box.width,
    (at.size.h - PAD * 2) / box.height, cap);
  // 视觉中心不是画布中心：把右边让出来的那条宽度分一半推到左边；
  // 详情面板从左边滑出时还压着 300px，再往右挪半个面板宽度
  const panel = document.getElementById('graphDetail');
  const shift = panel && !panel.hidden ? (panel.offsetWidth + 8) / 2 : 0;
  const cx = (PAD + at.size.w - padR) / 2 + shift;
  const next = d3.zoomIdentity.translate(cx, at.size.h / 2).scale(k)
    .translate(-(box.x + box.width / 2), -(box.y + box.height / 2));
  const run = animate ? at.svg.transition().duration(FLY) : at.svg;
  run.call(at.zoom.transform, next);
  return true;
}

/* 只改画布尺寸与 viewBox：返回"尺寸是否真的变了"，让调用方决定要不要重新适配 */
function resize(size) {
  if (!at) return false;
  const changed = at.size.w !== size.w || at.size.h !== size.h;
  at.size = size;
  at.svg.attr('viewBox', `0 0 ${size.w} ${size.h}`);
  return changed;
}

/* 关闭图谱时停模拟并取消还没跑的 settle；返回是否已收敛（没收敛则缓存坐标不可用） */
function pause() {
  window.clearTimeout(panTimer);
  panTimer = 0;
  G.graphreheat.stop();                    // 关图时连同回弹一起停，不留后台帧
  if (at) at.svg.classed('panning', false);
  if (at && at.sim) at.sim.stop();
  return framed;
}

G.graphrender = { render, highlight, clearHighlight, flyTo, fit, relayout, resize, pause,
  zoomBy, scale, centerOn, setName, setStarred, isDense, isDenseAt, setRefs, refit,
  lit: () => litRoots.slice() };
})(window.Garden);
