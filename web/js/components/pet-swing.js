/* 桌宠 · 荡秋千组合（12-23）
   用户定：秋千不再从随机动作池里随便播（在窗口中间会悬空），改成「靠近顶部才出现的组合」——
   待机掷骰的 acts 桶在靠近顶部时把 荡秋千 作为带权虚拟候选加进来；抽中后先 run_crab 走到挂点
   （不固定点：top 对到顶栏底线让绳顶刚好卡上，left 保持当前只往两边收），收脚站定再播 荡秋千 → 待机。

   走位复用 pet-summon.toWander(dest, null, arrive)：不传 pace，走 toWander 的非工作自然配比档
   （pet-timing::WANDER_PACE：普通跑 195px/s·2.20×，pet-pace-run 执行），到位收脚回调接秋千；
   收脚也用它那套，不复制位移逻辑（同 pet-visit）。

   状态用 curState='swing'：掷骰链三处自带 curState!=='idle' 会自动停手，不用另加锁；
   不占 eventLock：单击 / 拖拽 / 右键菜单 / 工作态随时接管。
   常量在 pet-timing::SWING（范围 / 边距 / 绳顶偏移 / 权重 / 冷却）。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function SW() { return G.pet.timing.SWING; }

let lastAt = -1e9;

/* 挂点：top 让素材绳顶刚好落在顶栏底线上（50% 等小尺寸被 clampY 下限挡到时只差 ~2px）；
   left 不动，只把贴边的情况往内收 marginX，避免秋千左右摆被窗口裁掉。 */
function anchorFor(here) {
  const s = G.pet.scaleOf ? G.pet.scaleOf() : 1;
  const w = G.pet.PET_W * s;
  const app = G.pet.appSize();
  const m = SW().marginX * s;
  const top = G.pet.clampY(G.pet.topbarH() + SW().ropeLead * s);
  const left = Math.min(Math.max(here.left, m), Math.max(m, app.w - w - m));
  return { left: G.pet.clampX(left), top: top };
}

/* 靠近顶部：pos.top 在挂点往下 topBand 以内（默认待机位 / 拖到顶边都算；窗口中部不算）。 */
function nearTop() {
  const here = G.pet.pos();
  return here.top <= anchorFor(here).top + SW().topBand;
}

/* 能不能把秋千作为候选加进本次 acts 池：干净待机 + 靠近顶部 + 冷却已过 + 走位链在。 */
function canJoin() {
  const s = S();
  if (s.curState !== 'idle' || s.phase !== 'none' || s.eventLock) return false;
  if (!G.pet.summon || !G.pet.summon.toWander) return false;
  if (performance.now() - lastAt < SW().coolMs) return false;
  return nearTop();
}

/* 给 pet-react::rollNext 用：不满足条件原样返回池子；满足则追加 荡秋千（权重由下面的 boost 给）。 */
function pool(base) {
  const key = SW().key;
  if (!canJoin() || base.indexOf(key) >= 0) return base;
  return base.concat([key]);
}

function isSwing(key) { return key === SW().key; }

/* 掷骰选中了 荡秋千：消费这一抽。start 失败（极端状态变化）也回待机，绝不退回原地硬播。 */
function take(key) {
  if (!isSwing(key)) return false;
  S().lastActKey = key;
  if (!start()) G.pet.react.toIdle(true);
  return true;
}

/* start：先把挂点算好；已经在挂点附近（< minMove）直接起播，否则 toWander 用默认速度
   run_crab 走过去，收脚后由 arrive 接秋千。 */
function start() {
  if (!canJoin()) return false;
  const here = G.pet.pos();
  const dest = anchorFor(here);
  const dist = Math.hypot(dest.left - here.left, dest.top - here.top);
  lastAt = performance.now();
  G.pet.assets.ensureBlob(SW().key);          // 走位期间预载，到位不用等 fetch
  if (dist < SW().minMove) {
    S().curState = 'swing';
    G.pet.setPhase('none');
    G.pet.clearTimers();
    G.pet.place(dest.left, dest.top);         // 只差几像素，顺手吸附到挂点
    arrive();
    return true;
  }
  const ok = G.pet.summon.toWander(dest, null, arrive);
  if (!ok) { lastAt = -1e9; return false; }
  G.pet.log('🪝 秋千：靠近顶部 → run_crab 走位 ' + Math.round(dist) + 'px 到挂点 ('
    + Math.round(dest.left) + ',' + Math.round(dest.top) + ')');
  return true;
}

/* 到位（toWander 收脚后回调）或已在挂点：复位正面（秋千是正脸素材）→ 播整段 → 待机。
   curState 用 swing 占住，避免掷骰链在秋千播放期间插队；兜底定时器走 G.pet.later（可被 toIdle 清掉）。 */
function arrive() {
  const s = S();
  if (s.curState !== 'wander' && s.curState !== 'swing') return;
  s.curState = 'swing';
  G.pet.setPhase('none');
  G.pet.clearTimers();
  M().setFace(M().NATIVE_FACE);
  G.pet.log('🪝 秋千 → ' + SW().key + '（挂点 ' + Math.round(G.pet.pos().left) + ','
    + Math.round(G.pet.pos().top) + '）');
  G.pet.later(function () {
    if (S().curState !== 'swing') return;
    G.pet.log('🪝 秋千兜底：回调没来，强制回待机');
    G.pet.react.toIdle(true);
  }, SW().watchMs);
  G.pet.assets.ensureBlob(SW().key).then(function () {
    if (S().curState !== 'swing') return;
    M().playRange(SW().key, 0, Math.round(M().DUR * M().FPS) - 1, 1, function () {
      if (S().curState !== 'swing') return;
      G.pet.react.toIdle(true);
    });
  });
}

/* 权重：秋千只在靠近顶部时被塞进候选池，这里统一给 SWING.weight 倍（普通段 1）。
   pet-context 的 RULES 已撤掉旧的季节条目；没有 context 文件时退回均分，行为仍可跑。 */
if (G.pet.context && G.pet.context.addBoost) {
  G.pet.context.addBoost(function (key) {
    return key === SW().key ? SW().weight : 1;
  });
}

G.pet.swing = {
  pool, isSwing, take, canJoin, nearTop, anchorFor, start,
  level: 'top',       // 仅顶部入池
  state: function () {
    return { nearTop: nearTop(), cooling: performance.now() - lastAt < SW().coolMs,
             lastAt: lastAt, curState: S().curState };
  },
};

})(window.Garden);