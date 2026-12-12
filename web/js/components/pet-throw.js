/* 桌宠 · 甩出弹动 —— 松手测速 + 抛掷飞行（照搬原版 pet/physics.py）
   来源：pet-demo/_fishsrc/physics.py + sprite_physics.py（反汇编还原源码，参数逐行可读）。
   本文件只管「飞起来之后怎么走」：测末速、重力积分、四边反弹、落地收尾。
   要不要甩、甩出前播什么动画由 pet-react.js 决定；跟手位置由 pet-mount.js 决定。

   为什么单独成文件：pet-react.js 已 372 行（400 红线），这段物理 + 常量 ~180 行放进去会破线。
   原版 SPRING_K/SPRING_C（弹簧跟随）刻意不搬——它会给拖拽加橡皮筋延迟，
   牺牲已验收的 1:1 跟手感；甩出本身不需要弹簧。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

/* ---------------- 常量：逐行对齐 physics.py ----------------
   单位：位移 px、速度 px/s、时间 s。原版注释里的取值依据一并保留，改前先想清楚。 */
const K = {
  /* 测速 */
  TRAIL_KEEP_SEC: 0.15,      // 拖拽途中只保留这么长的轨迹
  RELEASE_WINDOW_SEC: 0.12,  // 末速取末尾这段窗口
  RELEASE_STALE_SEC: 0.15,   // 松手前停顿超过它 = 静止放下（不带残余速度）
  MIN_SPAN_SEC: 0.02,        // 窗口太短不可估算
  SEG_MIN_DT: 0.008,         // 分段速度最小 dt：高回报率鼠标 1ms 间隔会把抖动放大成假峰值
  DEAD_ZONE_SPEED: 500,      // 低于此速度 = 原地放下（px/s）
  MAX_THROW_SPEED: 6000,     // 甩出软上限渐近值（px/s）
  PEAK_WEIGHT: 0.5,          // 初速 = 端点均值*(1-w) + 窗口峰值*w
  ACCEL_REF: 8000,           // 参考加速度：末段达到即吃满增益
  ACCEL_GAIN_MAX: 0.6,       // 仍在加速的甩动最多放大 60%
  /* 抛掷 */
  GRAVITY: 1400,             // px/s²
  RESTITUTION: 0.68,         // 碰边恢复系数：0.78 要弹 11s 才停（画面卡住），0.68 收敛到 ~5s/8 跳
  GROUND_FRICTION: 2.5,      // 地面水平摩擦 /s
  REST_VY: 40,               // 落地 |vy| 小于它直接停竖直
  GROUND_BOUNCE_STOP_VY: 120,// 落地小跳截止：40 只等效 0.6px 抖却多算 3~4 次尾巴；120=5px 不可辨
  REST_VX: 15,               // 地面 |vx| 小于它认为静止
  WALL_BOUNCE_STOP_VX: 60,   // 撞侧墙低速截止：贴墙一帧黏住再弹回很怪，低速直接沿墙滑落
  MAX_SUB_DT: 0.008,         // 子步 ≤8ms：单步积整个 dt 会把反弹拖到 tick 末、丢掉剩余飞行时间
  MAX_FLIGHT_SEC: 12,        // web 端兜底：异常 dt 时不让飞行无限跑（原版靠子步已收敛，这里双保险）
  HARD_HIT_MIN: 300,         // px/s：撞前速度低于它不算「硬碰撞」；地板静止帧的 vy≈11 会被排掉
};

/* ---------------- 纯函数：逐行对齐 physics.py ---------------- */
function softClampSpeed(speed, cap) {
  // cap*(1-e^(-s/cap))：软膝，任意力度速度仍单调可区分，硬钳会把快甩全压成一个速度
  if (speed <= 0 || cap <= 0) return 0;
  return cap * (1 - Math.exp(-speed / cap));
}

function windowOf(trail, now, span) {
  const cutoff = now - span;
  return trail.filter((s) => s[0] >= cutoff);
}

/* 由拖拽轨迹估算松手初速 (vx, vy)。
   方向 = 窗口首末端点位移（抗抖）；大小 = 端点均值 + 峰值按 PEAK_WEIGHT 加权；
   末段仍在加速按比例放大（最多 60%）；停顿过久返回零速。 */
function estimateReleaseVelocity(trail, now, cap) {
  cap = cap === undefined ? K.MAX_THROW_SPEED : cap;
  if (!trail || !trail.length) return [0, 0];
  if (now - trail[trail.length - 1][0] > K.RELEASE_STALE_SEC) return [0, 0];
  const win = windowOf(trail, now, K.RELEASE_WINDOW_SEC);
  if (win.length < 2) return [0, 0];
  const t0 = win[0][0], x0 = win[0][1], y0 = win[0][2];
  const t1 = win[win.length - 1][0], x1 = win[win.length - 1][1], y1 = win[win.length - 1][2];
  const span = t1 - t0;
  if (span < K.MIN_SPAN_SEC) return [0, 0];

  const dx = x1 - x0, dy = y1 - y0;
  const baseVx = dx / span, baseVy = dy / span;
  const baseSpeed = Math.hypot(baseVx, baseVy);

  // 分段速度：过密采样向前合并（dt < SEG_MIN_DT 的段丢弃）
  const seg = [];
  let px = x0, py = y0, pt = t0;
  for (let i = 1; i < win.length; i++) {
    const t = win[i][0], x = win[i][1], y = win[i][2];
    const dt = t - pt;
    if (dt >= K.SEG_MIN_DT) {
      seg.push([Math.hypot(x - px, y - py) / dt, t]);
      px = x; py = y; pt = t;
    }
  }
  const peak = seg.length ? Math.max.apply(null, seg.map((s) => s[0])) : baseSpeed;

  let accel = 0;
  if (seg.length >= 2) {
    accel = (seg[seg.length - 1][0] - seg[0][0]) /
      Math.max(seg[seg.length - 1][1] - seg[0][1], K.MIN_SPAN_SEC);
  }

  let speed = (1 - K.PEAK_WEIGHT) * baseSpeed + K.PEAK_WEIGHT * peak;
  const gain = 1 + Math.min(Math.max(accel, 0) / K.ACCEL_REF, 1) * K.ACCEL_GAIN_MAX;
  speed = softClampSpeed(speed * gain, cap);

  if (baseSpeed < 1e-6) return [0, speed];   // 纯抖动没方向 → 垂直下落
  return [baseVx / baseSpeed * speed, baseVy / baseSpeed * speed];
}

/* 单步积分 + 四边反弹，返回 [px, py, vx, vy, bounced]。 */
function throwStep(px, py, vx, vy, dt, left, top, right, bottom) {
  vy += K.GRAVITY * dt;
  px += vx * dt;
  py += vy * dt;
  let bounced = false;
  if (px < left) {
    px = left;
    vx = Math.abs(vx) < K.WALL_BOUNCE_STOP_VX ? 0 : Math.abs(vx) * K.RESTITUTION;
    bounced = true;
  } else if (px > right) {
    px = right;
    vx = Math.abs(vx) < K.WALL_BOUNCE_STOP_VX ? 0 : -Math.abs(vx) * K.RESTITUTION;
    bounced = true;
  }
  if (py < top) {
    py = top; vy = Math.abs(vy) * K.RESTITUTION; bounced = true;
  } else if (py >= bottom) {
    py = bottom;
    vx *= Math.max(0, 1 - K.GROUND_FRICTION * dt);
    vy = Math.abs(vy) < K.GROUND_BOUNCE_STOP_VY ? 0 : -Math.abs(vy) * K.RESTITUTION;
    bounced = true;
  }
  return [px, py, vx, vy, bounced];
}

function isAtRest(py, vx, vy, bottom, bounced, speed) {
  if (py >= bottom - 1 && Math.abs(vy) < 1 && Math.abs(vx) < K.REST_VX) return true;
  return bounced && speed < K.REST_VY && Math.abs(vy) < 1;
}

/* 飞行期动画倍率：高速时频闪 = 帧数低的观感，随速升到 1.75×（等效 ~42fps）。 */
function flightAnimSpeed(speed) {
  return 1 + Math.min(Math.max(0, speed) / K.GRAVITY, 1) * 0.75;
}

/* ---------------- 飞行运行时 ---------------- */
let raf = 0, flying = false;
let px = 0, py = 0, vx = 0, vy = 0;
let lastT = 0, elapsed = 0, onLand = null;
let lastRate = 1;
/* 本轮飞行的碰撞账：硬碰撞次数与最大撞前速度。落地时随 done(info) 交给语义层结算，
   决定要不要播眩晕。地板上静止的那些帧 vy≈11，过不了 HARD_HIT_MIN，不会刷计数。 */
let hardHits = 0, peakImpact = 0;

function bounds() {
  // 借 mount 的 clamp 反推四边，边界口径永远和拖拽/落点一致（缩放时 effW/effH 自动跟上）
  return {
    left: G.pet.clampX(-1e6),
    right: G.pet.clampX(1e6),
    top: G.pet.clampY(-1e6),
    bottom: G.pet.clampY(1e6),
  };
}

function setRate(r) {
  const v = G.pet.video();
  if (!v) return;
  const q = Math.max(0.5, Math.min(3, r));
  if (Math.abs(q - lastRate) < 0.02) return;
  lastRate = q;
  v.playbackRate = q;          // 直接写内核实例：playRange 按 currentTime 判段末，倍速不影响循环
}

function resetRate() {
  const v = G.pet.video();
  if (v) v.playbackRate = 1;
  lastRate = 1;
}

function step(now) {
  if (!flying) return;
  let dt = (now - lastT) / 1000;
  lastT = now;
  if (!(dt > 0)) dt = 1 / 60;
  dt = Math.min(dt, 0.05);       // 切后台/断点回来别一次跳一大截
  elapsed += dt;

  const b = bounds();
  let remaining = dt, bouncedAny = false, speed = Math.hypot(vx, vy);
  while (remaining > 1e-6) {
    const h = Math.min(K.MAX_SUB_DT, remaining);
    const inSpeed = Math.hypot(vx, vy);      // 撞击前的速度，反弹后会被改掉
    const s = throwStep(px, py, vx, vy, h, b.left, b.top, b.right, b.bottom);
    px = s[0]; py = s[1]; vx = s[2]; vy = s[3];
    bouncedAny = bouncedAny || s[4];
    if (s[4] && inSpeed >= K.HARD_HIT_MIN) {
      hardHits += 1;
      if (inSpeed > peakImpact) peakImpact = inSpeed;
    }
    remaining -= h;
    speed = Math.hypot(vx, vy);
    if (isAtRest(py, vx, vy, b.bottom, bouncedAny, speed)) break;
  }
  G.pet.place(px, py);
  setRate(flightAnimSpeed(speed));

  const rest = isAtRest(py, vx, vy, b.bottom, bouncedAny, speed);
  if (rest || elapsed >= K.MAX_FLIGHT_SEC) {
    G.pet.place(px, py);
    resetRate();
    flying = false;
    raf = 0;
    const done = onLand;
    onLand = null;
    if (done) done({ x: px, y: py, forced: !rest, hits: hardHits, peak: Math.round(peakImpact), sec: +elapsed.toFixed(2) });
    return;
  }
  raf = requestAnimationFrame(step);
}

/* 开飞：react 判完末速够了才调。起点用 pos() 的当前位置，速度由测速函数给出。 */
function launch(vx0, vy0, done) {
  if (flying) cancel();
  const p = G.pet.pos();
  px = p.left; py = p.top;
  vx = vx0; vy = vy0;
  elapsed = 0;
  lastT = performance.now();
  onLand = done || null;
  hardHits = 0;
  peakImpact = 0;
  flying = true;
  raf = requestAnimationFrame(step);
}

/* 打断：飞行中再次被抓住（或切走状态）时立即停，交还位置控制权。 */
function cancel() {
  if (raf) cancelAnimationFrame(raf);
  raf = 0;
  flying = false;
  onLand = null;
  resetRate();
}

G.pet.throw = {
  K, estimateReleaseVelocity, softClampSpeed, throwStep, isAtRest, flightAnimSpeed,
  launch, cancel, bounds,
  isFlying: () => flying,
};

})(window.Garden);
