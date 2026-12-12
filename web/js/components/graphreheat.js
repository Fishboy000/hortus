window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 松手回弹：拖完一个节点，只把它 k 跳内的邻居解钉，把力学几十步摊到每一帧跑完。
   要的就是「邻居被拖过去」的过程，所以不能一次算完再画——
   同步跑完再写一次 DOM，眼睛只收到首尾两个位置，看到的是邻居瞬移。

   参数集中放 TUNE。三秒这一档是 frames 180 / decay 0.012 / alpha 0.1：
   decay 是「每帧掉多少劲」，越小弹得越久；alpha 是起始力度，必须跟着 decay 一起调——
   只拉长 decay 不降 alpha，总位移会翻两三倍，整圈会被慢慢撑开。

   边界：手势在 components/graphdrag.js，力参数在 components/graphdraw.js，
   这里只管「解钉 → 逐帧 tick → 重新钉住」。 */

const TUNE = {
  hops: 2,        // 解钉几跳内的邻居；可见节点超过 BIG 时降到 1（环太大就没意义）
  BIG: 1200,
  alpha: 0.1,     // 起始力度
  frames: 180,    // 跑多少帧（60fps 下约三秒）
  stop: 0.02,     // 力度掉到这个值就收工
  decay: 0.012,   // 动画期间的 alphaDecay，收工和中断时都要还原
};

let raf = 0;
let scene = null;       // 这段动画挂在哪张画布上
let moved = [];         // 解钉的邻居（不含被拖的那个）
let savedDecay = null;  // 动画期间临时改过 alphaDecay，结束要还回去

/* 邻域：按可见边 BFS。forceLink 初始化后边的 source/target 已经是节点对象 */
function ring(cur, root, hops) {
  const near = new Set([String(root.id)]);
  const edges = cur.link.data();
  for (let hop = 0; hop < hops; hop += 1) {
    const add = [];
    for (const l of edges) {
      const s = String(l.source.id);
      const t = String(l.target.id);
      if (near.has(s)) add.push(l.target);
      else if (near.has(t)) add.push(l.source);
    }
    for (const n of add) near.add(String(n.id));
  }
  return near;
}

/* 停：撤掉还没跑的帧，把节点钉回此刻的位置，alphaDecay 还原。
   换图、重置视图、再抓一个节点都要先走这里，免得两段动画抢同一批坐标。 */
function stop() {
  if (raf) {
    cancelAnimationFrame(raf);
    raf = 0;
  }
  if (scene) {
    if (savedDecay !== null) scene.sim.alphaDecay(savedDecay);
    scene.node.each((n) => {
      n.fx = n.x;
      n.fy = n.y;
      n.__gvHotX = undefined;
      n.__gvHotY = undefined;
    });
  }
  savedDecay = null;
  scene = null;
  moved = [];
}

/* 画这一帧：只碰真的挪了位置的邻居，没动的连 DOM 都不写 */
function paint() {
  for (const n of moved) {
    if (n.__gvHotX === n.x && n.__gvHotY === n.y) continue;
    G.graphdraw.moveOne(scene, n);
    n.__gvHotX = n.x;
    n.__gvHotY = n.y;
  }
}

/* 解钉这批邻居（不含被拖的那个），返回要跟着动的一圈 */
function unpin(cur, near, target) {
  const seeds = [];
  cur.node.each((n) => {
    if (String(n.id) === target) return;          // 被拖的那个留在用户放下的位置
    if (!near.has(String(n.id))) return;
    n.fx = null;
    n.fy = null;
    seeds.push(n);
  });
  return seeds;
}

function run(cur, root) {
  stop();
  if (!cur || !cur.sim || !cur.node || !root) return;
  const target = String(root.id);
  const hops = cur.node.size() > TUNE.BIG ? 1 : TUNE.hops;
  const near = ring(cur, root, hops);
  const seeds = unpin(cur, near, target);
  if (!seeds.length) return;                      // 孤立点：没有邻居可带
  scene = cur;
  moved = seeds;
  cur.sim.alpha(TUNE.alpha);
  savedDecay = cur.sim.alphaDecay();
  cur.sim.alphaDecay(TUNE.decay);
  let frames = 0;
  const step = () => {
    if (cur.sim.alpha() > TUNE.stop) cur.sim.tick();
    paint();
    frames += 1;
    if (frames < TUNE.frames && cur.sim.alpha() > TUNE.stop) {
      raf = requestAnimationFrame(step);
      return;
    }
    stop();
  };
  raf = requestAnimationFrame(step);
}

G.graphreheat = { run, stop };
})(window.Garden);
