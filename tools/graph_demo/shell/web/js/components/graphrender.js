window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱画布：画什么、怎么缩放、怎么高亮。只认 d3 选择集，不认业务状态与 HTML 结构。
// 与 views/attachview.js、components/graphpanel.js 同一个拆分理由——在此之前
// views/graph.js 会越过 tools/map_check.py 的 300 行红线。
// 图谱全屏且同时只有一张，句柄在模块里记一份，省得每个函数都传一堆参数。

const PAD = 24;     // 适配四周留白
const FLY = 500;    // 飞行 / 适配动画时长，照 v1
const DENSE = 420;  // 超过这个可见量就进「密集模式」：标签分级 + 只留父子骨架
const LABEL_MID = 0.95;  // 放出笔记标签的缩放阈值（首屏适配约 0.68，先只留 key）
const LABEL_CLOSE = 1.4; // 再放大才放出结构型 folder 的标签
const { build, shortName } = G.graphdraw;

let at = null;
let framed = false;        // 布局是否已收敛并钉住
let interacted = false;    // 用户是否自己缩放/平移过（动过就别再自动 fit，否则视图会突然跳）
let keepView = false;      // 本次是增量重绘（展开/收起）：收敛后不许再自动适配
let panTimer = 0;          // 手势结束后多久摘掉 .panning（标签/滤镜恢复）

/* opts.keep = 增量重绘：在同一张图上加/减节点，缩放与"用户动过"的标记都要带过去。
   不带的话点一下展开徽标视图就弹回 1x —— 那比不展开更难受。
   opts.badges: Map(String(id) → 徽标文字 "+N" / "−N")，由 components/graphexpand.js 算；
   opts.expanded: 已展开的 id 集合（graphexpand.openSet 的只读引用）—— 徽标据此在实心/空心间切，
                  不要拿 "+N" / "−N" 的首字符去猜状态；
   opts.onExpand(id, d): 点徽标时回调（单击节点仍是高亮 + 面板，两个手势不混用）。 */
function render(opts) {
  const badges = opts.badges || new Map();
  const prev = opts.keep && at
    ? { t: d3.zoomTransform(at.svg.node()), moved: interacted } : null;
  interacted = false;                      // 新一张图：重置"用户动过视图"的标记
  d3.select(opts.canvas).selectAll('svg').remove();
  const { svg, root, size, zoom } = canvasOf(opts, prev);
  // 点空白取消选中：只排除"点在节点圆/文字上"，其余一律算空白。
  // （原来判 event.target === svg 永远不成立——点在 <g>/<rect> 上都不匹配，所以点了没反应。）
  svg.on('click', onBlankClick(opts.onBlank));
  // 图元画法与力导向在 components/graphdraw.js；这里只接拖拽与生命周期
  const scene = build(root, opts, badges);
  scene.node.call(drag());
  at = { svg, root, size, zoom, links: opts.allLinks || [], ...scene };
  // 布局在 build 里已经同步收敛（见 graphdraw.js::runLayout），这里直接钉住：
  // 不钉的话之后任何一次交互都可能把位置再推一点，用户看到的是"图一直在飘"。
  window.clearTimeout(panTimer);
  panTimer = 0;
  framed = false;
  settle(false);                           // 首开不播 fit 动画，画完就是终态
  // 增量重绘不重排也不换档：新标签没有经过 setZoom，得在这里补一次避让
  G.graphdraw.cull(svg.node(), svg.node().__gvTier || 'mid');
  return at;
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

/* 重置视图：解钉 → 同步重排 → 钉住并适配（不再等异步模拟收敛） */
function relayout() {
  if (!at) return false;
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

/* 缩放档位：lbl-off 沿用原行为（全局只留一级/枢纽）；z-* 只在 dense 下细分，
   让「显示全部文件夹」在大图状态先把普通节点标签收起来，放大了再逐级放出。 */
function setZoom(svg, k) {
  // 只在跨档时改 class：平移/缩放每帧都调这里，档位没变就没必要碰整棵子树的样式。
  const tier = k < 0.62 ? 'off' : k < LABEL_MID ? 'mid' : k < LABEL_CLOSE ? 'near' : 'close';
  const node = svg.node();
  if (node.__gvTier === tier) return;
  node.__gvTier = tier;
  svg.classed('lbl-off', tier === 'off')
    .classed('z-mid', tier === 'mid')
    .classed('z-near', tier === 'near')
    .classed('z-close', tier === 'close');
  G.graphdraw.cull(svg.node(), tier);      // 同档位里互相压住的名字按优先级收掉
}

/* 引用线常显开关：只切 svg 上的 refs-off，不重排、不重建。
   关着时引用线默认隐藏，选中节点后它的引用靠 .lit 露出来（见 graph.css）。 */
function setRefs(on) {
  if (!at) return false;
  at.svg.classed('refs-off', !on).classed('refs-on', !!on);
  return true;
}

/* 当前画布是否在密集模式：views/graph.js 据此在计数栏提示"点击节点看连线"。 */
function isDense() {
  return !!(at && at.svg.classed('dense'));
}

/* 给定可见量会不会进密集模式：展开前先问一句，别让"点一下徽标"把整张图切档
   （密集模式的引用边是收起来的，跨档那一刻连线会整片消失）。 */
function isDenseAt(count) {
  return count >= DENSE;
}

/* 就地改单个节点：只动这一个元素的标签/类名，不重建布局、不重贴别处的
   hit/near/dim —— 右键菜单改完名或收藏后，画面其余部分必须原样。 */
function setName(id, name) {
  if (!at) return false;
  at.label.filter((d) => String(d.id) === String(id))
    .text((d) => { d.name = name; return shortName(d); });
  return true;
}

function setStarred(id, on) {
  if (!at) return false;
  at.node.filter((d) => String(d.id) === String(id)).classed('starred', !!on);
  return true;
}

function drag() {
  return d3.drag()
    .on('start', (event, d) => {
      interacted = true;             // 拖过节点也算"用户动过"，之后不再自动 fit
      // 正常路径下布局已收敛钉住；万一还没收敛，先钉死再拖，别让整图跟着重排
      if (!framed) settle(false);
      d.fx = d.x;
      d.fy = d.y;
    })
    .on('drag', (event, d) => {
      d.x = d.fx = event.x;
      d.y = d.fy = event.y;
      // 只写被拖节点和它两端的线；其余节点都钉死了，不需要重跑模拟
      G.graphdraw.moveOne(at, d);
    })
    .on('end', (event, d) => {
      // 拖完就钉在原地（不 null 掉 fx/fy）：布局是固定的，用户摆哪儿就是哪儿
      d.fx = event.x;
      d.fy = event.y;
    });
}

/* 单击高亮一跳邻居：复用 v1 的 highlightNode 思路（邻居进白名单，其余 dim）。
   搜索传多个命中 id 时，白名单是「所有命中项 + 它们的一跳邻居」。 */
function highlight(target) {
  if (!at) return;
  const roots = (Array.isArray(target) ? target : [target]).map((one) => String(one));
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
  // dense 下默认只留父子骨架，点中节点再把「至少一端是命中节点」的链路提亮；非 dense 时 .lit 无样式
  const incident = (l) => roots.includes(String(linkId(l.source)))
    || roots.includes(String(linkId(l.target)));
  at.link.classed('dim', (l) => !(inside(linkId(l.source)) && inside(linkId(l.target))))
    .classed('lit', incident);
  // 徽标跟着一起压暗：不然一圈亮点浮在灰掉的图上，看着像另一层 UI
  if (at.badge) at.badge.classed('dim', (d) => !inside(d.id));
}

function clearHighlight() {
  if (!at) return;
  at.node.classed('hit', false).classed('near', false).classed('dim', false);
  at.label.classed('dim', false).classed('hit', false).classed('near', false);
  at.link.classed('dim', false).classed('lit', false);
  if (at.badge) at.badge.classed('dim', false);
}

/* 飞行定位：照 v1 的 animateToPosition（500ms），换成 d3 的 zoom transition */
function flyTo(target) {
  if (!at) return false;
  const x = target && target.x !== undefined ? target.x : at.size.w / 2;
  const y = target && target.y !== undefined ? target.y : at.size.h / 2;
  const cur = d3.zoomTransform(at.svg.node());
  const next = d3.zoomIdentity.translate(at.size.w / 2, at.size.h / 2)
    .scale(Math.max(1.5, cur.k)).translate(-x, -y);
  at.svg.transition().duration(FLY).call(at.zoom.transform, next);
  return true;
}

/* 适配：按内容组真实 bbox（含标签文字）缩放居中，四周留 PAD。
   animate=false 直接落到终态：首开画完就稳定，不用再等 500ms 动画。 */
function fit(animate = true) {
  if (!at) return false;
  const box = at.root.node().getBBox();
  if (!box.width || !box.height) return false;
  const scale = Math.min((at.size.w - PAD * 2) / box.width,
    (at.size.h - PAD * 2) / box.height, 4);
  const next = d3.zoomIdentity.translate(at.size.w / 2, at.size.h / 2).scale(scale)
    .translate(-(box.x + box.width / 2), -(box.y + box.height / 2));
  const run = animate ? at.svg.transition().duration(FLY) : at.svg;
  run.call(at.zoom.transform, next);
  return true;
}

function resize(size) {
  if (!at) return false;
  const changed = at.size.w !== size.w || at.size.h !== size.h;
  at.size = size;
  at.svg.attr('viewBox', `0 0 ${size.w} ${size.h}`);
  return changed;
}

/* 关闭图谱时调用：停模拟并取消还没跑的 settle。
   返回布局是否已经收敛——没收敛说明缓存里的坐标不能用，调用方应当丢弃缓存。 */
function pause() {
  window.clearTimeout(panTimer);
  panTimer = 0;
  if (at) at.svg.classed('panning', false);
  if (at && at.sim) at.sim.stop();
  return framed;
}

G.graphrender = { render, highlight, clearHighlight, flyTo, fit, relayout, resize, pause,
  setName, setStarred, isDense, isDenseAt, setRefs };
})(window.Garden);
