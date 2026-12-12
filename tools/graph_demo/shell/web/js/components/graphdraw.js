window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱画布上「画什么」：SVG 图元、类名、半径、力导向模拟。
// 生命周期 / 交互 / 视图变换留在 graphrender.js —— 这里只认传入的 opts 与 d3 选择集。

const SPINE = 8;         // 密集模式里子节点数达到这个量的 folder，父子线算「骨架」
const LAYOUT_MS = 240;   // 同步布局的时间上限：超预算就先停，别让首开卡住主线程
const KEEP_MS = 100;     // 展开/收起只挪新节点，给得更短
const STOP_ALPHA = 0.005;
const KEEP_ALPHA = 0.03;
const TICK_GUARD = 400;

/* 建一次画布内容：连线、节点圆、标签、展开徽标，并起力导向模拟。
   返回这些选择集与 sim，由 graphrender 接拖拽、记录句柄、做生命周期。
   sync：所有节点的坐标算完后一次性写进 DOM（拖拽时不走它，走 moveOne）。 */
function build(root, opts, badges) {
  // forceLink 初始化前 source 还是 id，正好用来查父节点的 kids 分骨架线
  const kidCount = new Map(opts.visible.map((n) => [String(n.id), n.kids || 0]));
  const deg = degrees(opts.links);
  for (const n of opts.visible) n.__deg = deg.get(String(n.id)) || 0;
  // 引用/断链线排到父子线前面（SVG 后画的压在上面）：叠线时先看见骨架
  const drawn = opts.links.slice().sort((a, b) => paintRank(a) - paintRank(b));
  const link = root.append('g').selectAll('path').data(drawn).join('path')
    .attr('class', (d) => linkClass(d, kidCount));
  const node = drawNodes(root, opts);
  const label = drawLabels(root, opts, deg);
  const badge = drawBadges(root, opts, badges);
  const sim = forces(opts, link, node, label, badge, kidCount);
  return { link, node, label, badge, sim,
    sync: () => tick(link, node, label, badge) };
}

/* 同步跑布局：sim.tick() 只算坐标、不派发 tick 事件，所以整个过程零 DOM 写。
   以前靠正式动画跑 2.5 秒，帧率一掉布局就被 2.6 秒定时器冻在半路；这里一次算完。 */
function runLayout(sim, stopAlpha, budget) {
  const t0 = performance.now();
  let guard = 0;
  while (sim.alpha() > stopAlpha && guard < TICK_GUARD) {
    sim.tick();
    guard += 1;
    if ((guard & 15) === 0 && performance.now() - t0 > budget) break;
  }
}

function drawNodes(root, opts) {
  const node = root.append('g').selectAll('circle').data(opts.visible).join('circle')
    .attr('class', (d) => `gv-node ${nodeClass(d)}`)
    .attr('r', (d) => radius(d))
    .attr('data-node-id', (d) => d.id)
    .on('click', (event, d) => opts.onClick(event, d))
    .on('dblclick', (event, d) => opts.onDblClick(event, d));
  // 标签按密度收起后，悬停圆仍能看到全名（原生 title，不参与布局）
  node.append('title').text((d) => d.name);
  return node;
}

function drawLabels(root, opts, deg) {
  return root.append('g').selectAll('text').data(opts.visible).join('text')
    .attr('class', (d) => labelClass(d, deg))
    // 标签也算节点的一部分：单击/双击/右键都要命中所属节点，不能穿透成「空白」
    .attr('data-node-id', (d) => d.id)
    .on('click', (event, d) => opts.onClick(event, d))
    .on('dblclick', (event, d) => opts.onDblClick(event, d))
    .text(shortName);
}

/* 展开徽标：只给「还有隐藏子项」的 folder 画。做成独立手势而不是并在单击上，
   是因为单击已经承担高亮 + 打开面板；枢纽节点一点就爆几十个圆，误触还没法撤销。 */
/* 徽标尺寸：文案是 `+N` / `−N`，字符数固定可数，按字数估宽就够 ——
   不用 getComputedTextLength，布局期每帧量 DOM 会把同步布局拖成 O(n) 重排。
   宽只用于「看不见的点击热区」，比文字左右各宽 3px，纯为了好点。 */
const BADGE_H = 12;
const BADGE_PAD = 3;    /* 热区左右各 3px，不再给胶囊留内边距 */
const BADGE_CHAR = 5.5; /* 10px / 500 字重下的平均字宽（`+` 略窄、`−` 略宽，取中） */

function badgeText(badges, d) {
  return badges.get(String(d.id));
}

function badgeW(text) {
  return text.length * BADGE_CHAR + BADGE_PAD * 2;
}

/* 徽标 = 一块**看不见的**点击热区 rect + 一行数字，成对挂在 <g> 上：挪位置只改 g 的 transform。
   ⛔ 不给数字加底板（2026-11-16 用户定）：胶囊会变成画布上的第二种「面」，
   几十个铺开就是一片片色块，跟节点抢视觉。徽标只是路标 ⇒ 只留墨，不占面。
   rect 还留着，但 `fill: transparent` —— 光靠 10px 的小字当点击热区太小，
   手指/鼠标要吃亏；它是空心的，肉眼看不出来。
   ⛔ 也别回到「文字 + paint-order:stroke 描边抠底」：描边会把笔画啃掉一圈，字发胖发糊。
   ⛔ 也别把 '+' / '−' 去掉当纯数字：展开后 hiddenKids 仍然 > 0（它按 baseVisible 算，
   不看 expanded），徽标会变成 '−N' 表示「这 N 个是你点开的」，去符号就分不清进退。 */
function drawBadges(root, opts, badges) {
  const data = opts.visible.filter((n) => badges.has(String(n.id)));
  const sel = root.append('g').selectAll('g').data(data, (d) => d.id);
  const enter = sel.enter().append('g')
    .attr('class', 'gv-badge')
    // 带 data-node-id：命中热区 / 文字时，ctxmenu-graph 能顺着 closest 认回所属节点
    .attr('data-node-id', (d) => d.id)
    .on('click', (event, d) => {
      event.stopPropagation();             // 别冒到 svg 变成「点空白取消选中」
      if (opts.onExpand) opts.onExpand(d.id, d);
    })
    .on('dblclick', (event) => event.stopPropagation());   // 拦住 d3.zoom 的双击放大
  enter.append('rect').attr('class', 'gv-badge-hit')
    .attr('y', 0).attr('height', BADGE_H).attr('rx', 3);
  enter.append('text').attr('class', 'gv-badge-txt')
    // 基线居中交给 dominant-baseline：靠 dy 手调字，换字号就会偏
    .attr('y', BADGE_H / 2).attr('dominant-baseline', 'central');
  const g = enter.merge(sel);
  // 展开态看 graphexpand 的集合，不猜文案首字符
  const open = opts.expanded || new Set();
  g.attr('class', (d) => (open.has(d.id) ? 'gv-badge open' : 'gv-badge'));
  g.select('rect').attr('width', (d) => badgeW(badgeText(badges, d)));
  g.select('text')
    .attr('x', (d) => badgeW(badgeText(badges, d)) / 2)
    .text((d) => badgeText(badges, d));
  return g;
}

/* 徽标落点：贴在圆的右上外侧。垂直位置由 BADGE_H 反推 —— 胶囊底边固定压住节点上沿 1px，
   改高度不用再手调这个偏移量。 */
function badgeAt(d) {
  return `translate(${(d.x || 0) + radius(d) + 3},${(d.y || 0) - radius(d) - (BADGE_H - 1)})`;
}

/* 力导向参数（2026-10-29 第二轮）：第一版 -120/45-90 太挤（bbox 818×829、最近邻 28.8px），
   v1 的 -600/120 又太散（9000px 宽）。取中间档：斥力 -260 截断 430、边长 parent 78 / 引用 145、
   弱向心 0.025、碰撞 +8 —— 实测 bbox 1538×1570、最近邻 47.5px、适配后缩放 0.88x。 */
function forces(opts, link, node, label, badge, kidCount) {
  const cx = opts.size.w / 2;
  const cy = opts.size.h / 2;
  // forceLink 初始化后 source/target 已经是节点对象（不再挂 id 字符串），两头都认
  const idOf = (one) => (one && typeof one === 'object' ? one.id : one);
  const sim = d3.forceSimulation(opts.visible)
    .force('link', d3.forceLink(opts.links).id((d) => d.id)
      // 扇出大的枢纽把子节点圈撑开：20 个孩子的环半径只够写 9 个名字时，
      // 缩放到能看清时标签必然挤成一团。孩子越多的父节点，父子距离越远（上限 +46）。
      .distance((l) => (l.type === 'parent'
        ? 78 + Math.min(46, Math.max(0, (kidCount.get(String(idOf(l.source))) || 0) - 4) * 5)
        : 145)))
    .force('charge', d3.forceManyBody().strength(-260).distanceMax(430))
    .force('x', d3.forceX(cx).strength(0.025))
    .force('y', d3.forceY(cy).strength(0.025))
    .force('collision', d3.forceCollide().radius((d) => radius(d) + 8))
    .alphaDecay(0.045)                       // 收敛快一点（默认 .0228 要跑 300+ 帧才停）
    .stop();                                 // 不让它自己起 timer：下面同步算完再画
  // 增量重绘时老节点全是钉死的，forceCenter 直接改 x/y：钉住的下一帧又弹回原位，
  // 只有新节点被白推着往画布中心跑。布局已经定好了，这一档只在首次全量渲染时挂。
  if (!opts.keep) sim.force('center', d3.forceCenter(cx, cy));
  // 增量重绘只是把新节点从父节点旁边推开一点，升温低一档，收敛目标也放宽
  sim.alpha(opts.keep ? 0.45 : 1);
  runLayout(sim, opts.keep ? KEEP_ALPHA : STOP_ALPHA, opts.keep ? KEEP_MS : LAYOUT_MS);
  tick(link, node, label, badge);            // 终态只写一次 DOM
  return sim;
}

/* 拖单个节点：只动它自己的圆/标签/徽标和它两端的线。
   布局已收敛、其余节点全被 fx/fy 钉死 —— 重启模拟让整张图每帧重写一遍是纯浪费。 */
function moveOne(scene, d) {
  scene.node.filter((n) => n === d).attr('cx', d.x).attr('cy', d.y);
  scene.label.filter((n) => n === d)
    .attr('x', d.x).attr('y', d.y + radius(d) + 9);
  if (scene.badge) scene.badge.filter((n) => n === d).attr('transform', badgeAt(d));
  scene.link.filter((l) => l.source === d || l.target === d)
    .attr('d', pathOf);
}

function tick(link, node, label, badge) {
  link.attr('d', pathOf);
  node.attr('cx', (d) => d.x).attr('cy', (d) => d.y);
  // 标签压在圆下半沿之外的固定间距处：贴着圆心写会盖在节点上，越大的节点越糊
  label.attr('x', (d) => d.x)
    .attr('y', (d) => (d.y || 0) + radius(d) + 9);
  // 徽标挂在圆的右上外侧：标签在正下方，两者不打架。整组挪，内部坐标不动
  if (badge) badge.attr('transform', badgeAt);
}

/* 一级节点放大倍数：原来 ×1.25 时一级半径 8.4~10.8，和普通节点的最大值 11.0 几乎重合，
   尺寸上根本分不出来，只能靠 5px 粗边硬区分（环壁会吃到半径的一半）。
   提到 1.8 ⇒ 一级落到 12.3~15.6，稳稳高于普通节点 p99（10.6），可以靠"大"来认，
   描边也就没必要再粗。
   LV1_MIN：普通 folder 的半径有结构上限 11（base 5 + Math.min 6），一级 note 的基数却按
   size 走（"全库节点地图" size 才 6）⇒ 1.8 倍后只有 10.8，反而比普通节点小。下限兜住这一档。 */
const LV1_SCALE = 1.8;
const LV1_MIN = 12;

/* folder 半径不再吃 size：几十个子节点的枢纽会涨成大白球，把内容节点全压住。
   有正文的 folder 是内容节点（略大），空壳 folder 只当骨架（更小）。 */
function radius(d) {
  const r = d.type !== 'folder' ? d.size
    : (d.has_content ? 5 : 3.5) + Math.min(6, Math.sqrt(d.kids || 0) * 1.5);
  if (d.level !== 1) return r;
  return Math.max(LV1_MIN, r * LV1_SCALE);
}

/* 引用线画浅弧：和父子直线一眼分得开，两条线重叠时也能看出是两条。
   拱高取弦长 16%（封顶 48px）；方向按 id 顺序定死，重绘或数据反向都不会翻面。 */
const BOW_MAX = 48;
const BOW_RATIO = 0.16;

function pathOf(l) {
  const s = l.source;
  const t = l.target;
  if (l.type !== 'reference') return `M${s.x},${s.y}L${t.x},${t.y}`;
  const dx = t.x - s.x;
  const dy = t.y - s.y;
  const len = Math.hypot(dx, dy) || 1;
  const bow = Math.min(BOW_MAX, len * BOW_RATIO) / len
    * (String(s.id) < String(t.id) ? 1 : -1);
  const mx = (s.x + t.x) / 2;
  const my = (s.y + t.y) / 2;
  return `M${s.x},${s.y}Q${mx - dy * bow},${my + dx * bow} ${t.x},${t.y}`;
}

/* 画线层级：引用/断链在下，父子在上 */
const PAINT = { reference: 0, dangling: 1, parent: 2 };
function paintRank(d) {
  return PAINT[d.type] === undefined ? 2 : PAINT[d.type];
}

/* 密集模式默认只画父子骨架：引用/断链边不画（它们是横向乱线的主因），
   枢纽的父子线算 spine，亮度高一档；其余父子线压到很低但不删——树叶靠它定位。 */
function linkClass(d, kidCount) {
  const cls = `gv-link ${d.type}`;
  if (d.type === 'parent' && (kidCount.get(String(d.source)) || 0) >= SPINE) {
    return `${cls} spine`;
  }
  return cls;
}

function nodeClass(d) {
  if (d.type === 'dangling') return 'dangling';
  const parts = [d.type];
  if (d.type === 'folder') {
    parts.push(d.has_content ? 'hastext' : 'struct');
    if (!d.has_content && !d.kids) parts.push('void');
  }
  if (d.level === 1) parts.push('lv1');
  if (d.is_starred) parts.push('starred');
  return parts.join(' ');
}

/* 可见图里每个节点的连接数：标签分级只认屏幕上真看得见的边，
   被收起来的引用边不该把一个节点抬成「枢纽」。 */
function degrees(links) {
  const deg = new Map();
  for (const l of links) {
    const s = String(l.source), t = String(l.target);
    deg.set(s, (deg.get(s) || 0) + 1);
    deg.set(t, (deg.get(t) || 0) + 1);
  }
  return deg;
}

function labelClass(d, deg) {
  const bits = ['gv-label'];
  if (d.level === 1) bits.push('lv1');
  else if (d.size >= 12) bits.push('big');   // 高连接度的枢纽节点：缩小后也保留标签
  // key = 任何缩放下都常显：一级节点、大枢纽、可见连接数 ≥12 的内容节点
  if (d.level === 1 || d.size >= 12 || (deg.get(String(d.id)) || 0) >= 12) bits.push('key');
  if (d.type === 'note') bits.push('note');
  else if (d.type === 'folder') bits.push(d.has_content ? 'content' : 'struct');
  if (d.type === 'folder' && !d.has_content && !d.kids) bits.push('void');
  return bits.join(' ');
}

function shortName(d) {
  return d.name.length > 11 ? `${d.name.slice(0, 11)}…` : d.name;
}

/* 标签避让：同一档位放出来的名字会互相压住（日期笔记那一族最明显）。
   按优先级贪心放行：命中 > 邻居 > key > 笔记 > 内容 > 结构；冲突的整条隐藏。
   只在跨缩放档位时跑，tier 不变不进这里。 */
const TIER_ALLOW = {
  off: ['key', 'near', 'hit'],
  mid: ['key', 'near', 'hit', 'note'],
  near: ['key', 'near', 'hit', 'note', 'content'],
  close: null,
};

function hasClass(t, name) {
  return t.classList.contains(name);
}

function priority(t) {
  if (hasClass(t, 'hit')) return 0;
  if (hasClass(t, 'near')) return 1;
  if (hasClass(t, 'key')) return 2;
  if (hasClass(t, 'note')) return 3;
  return 4;
}

function cull(svg, tier) {
  const allow = TIER_ALLOW[tier];
  const all = [...svg.querySelectorAll('text.gv-label')];
  for (const t of all) t.classList.remove('cull');
  const list = all.filter((t) => !allow || allow.some((k) => hasClass(t, k)));
  // 同一优先级里先留连接度高的：扇出很密的叶子被挤掉，枢纽的名字保住
  list.sort((a, b) => priority(a) - priority(b)
    || ((b.__data__ && b.__data__.__deg) || 0) - ((a.__data__ && a.__data__.__deg) || 0));
  const boxes = [];
  for (const t of list) {
    if (priority(t) === 0) continue;      // 命中项永远显示，也不参与占位
    const w = t.getComputedTextLength();
    if (!w) continue;                     // 被 CSS 藏起来的标签量不出宽度
    const fs = parseFloat(getComputedStyle(t).fontSize) || 10;
    const x = +t.getAttribute('x');
    const y = +t.getAttribute('y');
    const box = [x - w / 2 - 5, y - fs - 2, x + w / 2 + 5, y + 4];
    const clash = boxes.some((b) => box[0] < b[2] && b[0] < box[2]
      && box[1] < b[3] && b[1] < box[3]);
    if (clash) t.classList.add('cull');
    else boxes.push(box);
  }
}

G.graphdraw = { build, moveOne, runLayout, shortName, cull };
})(window.Garden);
