/* 桌宠 · 传送 —— 远距离走位的第三种走法（跑 / 急躁跑 / 传送）
   两个入口，同一套动画：
     · pet-summon.js 的 toSummon（远距离召唤）：距离 ≥ TP.minDist 时不再跑，施法瞬移；
     · pet-self.js 的 corner（管理面板「回角落」/ 吩咐「回原位」）：同一阈值，
       远距离不再瞬移回待机位，走同一条链。
   素材与切点口径全在下面的 TP 表（pet-timing 已贴 400 红线，别再往里塞）。

   ★ 为什么要切成两段
   「小小魔法-开合」整段 84 帧里她从头到尾都站在原地（脚底 y=331 一帧没动），
   不是「化光消失」的素材 —— 直接播完再换位，观感是「站光旁边突然跳走」。
   按光效消失帧 f64 切开：A 段末尾淡出、换位、B 段开头淡入，硬切就被明暗盖住了。

   ★ 透明度只写 <video>
   容器 #pet 里还有气泡和描边；淡整个容器会把字一起淡掉（pet-motion::applyXform
   不碰容器也是同一个理由）。别人接手画面时 pet-motion::play 会把这层残留清掉。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const T = G.pet.timing;
/* 传送的帧号与阈值跟实现放同一个文件：pet-timing 已经贴着 400 行红线，
   再塞这张表就破线；这批数只有本模块读，放这儿反而一处能看全。
   · 素材「小小魔法-开合」按光效消失帧 f64 切成两条：A 0~63 施法 / B 64~83 落地
     （f63 右侧光效像素还剩 3px、f64 归零）
   · minDist 520（12-10 用户重定，原 900 → 620 → 520）：召唤与回角落共用同一个阈值；
     降级档 —— 召唤 420~520 归急躁跑、<420 归螃蟹走，回角落 <520 仍按原来的「一帧落位」
   · rate 2：整条链 1.33s 施法 + 0.42s 落地；1× 要 3.5s，比跑还慢
   · fadeOut/fadeIn 按帧算（不按毫秒），倍速变了淡入淡出的帧数也不变 */
const TP = {
  cast: 'teleCast',
  arrive: 'teleArrive',
  minDist: 520,
  rate: 2,
  castFrames: 64,
  fadeOut: 8,
  arriveFrames: 20,
  fadeIn: 6,
};

function S() { return G.pet.S; }
function M() { return G.pet.motion; }

/* 透明度写到哪：1 就清成空串，别留 inline 0.999 这种值让以后排查以为是别人写的 */
function alpha(o) {
  const v = G.pet.video();
  v.style.opacity = o >= 0.999 ? '' : o.toFixed(3);
}

/* 链路还归传送吗：拖拽/点击/关窗都会改写 curState 或 phase，任一变了就收手 */
function alive() { return S().curState === 'summon' && S().phase === 'tele'; }

/* 落地：换到目标点 → B 段淡入 → 播完把画面交回 summon 的下一步 */
function land(c, next) {
  const v = G.pet.video();
  G.pet.place(c.dest.left, c.dest.top);
  M().play(TP.arrive, { loop: false, rate: TP.rate });
  /* 顺序不能反：play() 会清掉上一段的 inline opacity，先清再写 0 才不会闪一帧。
     换源那 2 帧的「冻帧」由 canvas 顶着，但那是 A 段末帧（旧位置）—— 这里直接藏掉，
     否则她会在落点上出现 33~83ms 的残影。 */
  alpha(0);
  G.pet.canvas().style.display = 'none';

  const bornAt = performance.now();
  let armed = false;
  const step = () => {
    if (!alive()) { alpha(1); return; }
    const f = v.currentTime * M().FPS;
    /* 换源后 currentTime 还停在 A 段末帧（≈64）上，先等它落回 B 段范围再判定段末；
       元数据迟迟不来（<video> 卡在旧片）就按 900ms 兜底放行，别把她定在透明态。 */
    if (!armed) {
      if (f < TP.arriveFrames || (performance.now() - bornAt > 900 && !v.paused)) armed = true;
      else { requestAnimationFrame(step); return; }
    }
    alpha(Math.min(1, f / TP.fadeIn));
    if (f >= TP.arriveFrames - 1 || v.ended) { alpha(1); next(); return; }
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/* 施法 → 末段淡出 → 换位（落点在 land 里处理）
   face 不传就按位移方向翻面；回角落固定用素材原生朝向 —— 终点在右边，
   若按位移翻成朝右，落地那一刻要再翻回去，站定前会看见一次生硬的镜像跳。 */
function run(c, next, face) {
  S().curState = 'summon';
  G.pet.setPhase('tele');
  M().setFace(face == null ? M().faceOf(c.dest.left - c.start.left) : face);
  M().play(TP.cast, { loop: false, rate: TP.rate });
  alpha(1);
  G.pet.log('✦ 传送：' + c.dist + 'px ≥ ' + TP.minDist + 'px（急躁跑阈值 ' + T.JIZA.minDist
    + 'px 之上）→ 施法 ' + TP.castFrames + ' 帧 → 淡出 ' + TP.fadeOut + ' 帧 → 换位 → 落地 '
    + TP.arriveFrames + ' 帧 @ ' + TP.rate + '×');

  const v = G.pet.video();
  const fadeFrom = TP.castFrames - TP.fadeOut;
  const step = () => {
    if (!alive()) { alpha(1); return; }
    const f = v.currentTime * M().FPS;
    if (f >= TP.castFrames - 0.5 || v.ended) { land(c, next); return; }
    alpha(f <= fadeFrom ? 1 : (TP.castFrames - f) / TP.fadeOut);
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/* 回角落：离待机位太远就不瞬移，走同一条施法链；近处返回 false，让调用方
   维持原来的「一帧落位」（90px 的距离播 1.3 秒施法反而怪）。
   朝向固定原生：这是回家，不是朝目标跑，落定不该再翻一次面。 */
function toHome(next) {
  if (typeof next !== 'function') next = function () {};   // 调用方没给收尾（日志里见过 next is not a function）
  const start = G.pet.pos();
  const dest = G.pet.homeDest();
  const dist = Math.round(Math.hypot(dest.left - start.left, dest.top - start.top));
  if (dist < TP.minDist) return false;
  /* 和 toSummon 的起手同一套收尾：掐掉待机掷骰 / 悬空飞行 / 工作态标记，
     否则施法这 1.3 秒里有人收工，会把画面从半途抢走。 */
  G.pet.clearTimers();
  if (G.pet.throw && G.pet.throw.isFlying && G.pet.throw.isFlying()) G.pet.throw.cancel();
  if (G.pet.work && G.pet.work.reset) G.pet.work.reset();
  S().home = dest;                 // 落地后窗口缩放要按「她正待机位」贴新边
  G.pet.log('✦ 回角落：' + dist + 'px ≥ ' + TP.minDist + 'px → 不瞬移，走传送');
  run({ start, dest, dist }, function () {
    /* 这 1.3 秒里窗口若被拉过，按最新右边缘再收一次位（没变就是原地写一遍） */
    const h = G.pet.homeDest();
    if (h.left !== dest.left || h.top !== dest.top) {
      G.pet.place(h.left, h.top);
      S().home = h;
    }
    next();
  }, M().NATIVE_FACE);
  return true;
}

G.pet.teleport = { run, land, toHome, minDist: TP.minDist };

})(window.Garden);
