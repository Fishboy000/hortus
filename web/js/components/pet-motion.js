/* 桌宠 · 播放内核 —— 素材表、片段循环器、位移曲线、朝向与 Q 弹
   行为手册：项目记录/2026-11-21_桌宠交互_取证与实现手册.md §4.1~4.4 / §2.9 / §4.8

   这个文件只做「怎么把一帧帧画面放到屏幕上」，不做任何业务判断（谁该被唤出、
   什么时候弹起都在 pet-react.js）。样机里两者是混在一个 IIFE 里的，拆开是为了
   让每个文件守住工程红线（函数 50 行 / B 类文件 400 行）。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

/* ---------------- 素材地址 ----------------
   A / srcOf / prefetch 都在 pet-assets.js：这里只用，不定义。
   一律走 blob URL 的原因见那个文件开头（这批基础段 webm 无 Cues，http 源根本 seek 不动）。 */
const A = G.pet.assets.A;
const srcOf = G.pet.assets.srcOf;
const prefetch = G.pet.assets.prefetch;

/* 帧号 / 随机池 / 手感参数全在 pet-timing.js（纯数据，改数值不用进这个文件）。
   本地解构一份是为了让下面的播放代码读起来跟变量一样，不必处处写 T.xxx。 */
const T = G.pet.timing;
const {
  FPS, DUR, IDLE_POOL, CLICK_POOL, CLICK_END,
  SQ_HOLD_FROM, SQ_SQUASH_END, SQ_CHARGE, SQ_SPRING, SQ_STAND, SQ_START, SQ_END,
  TRAVEL_END, COLLECT_END, RATE_MIN, RATE_MAX, BRAKE_WINDOW, CFG,
  SQUASH_MS, SQUASH_SX, SQUASH_SY, SFX_VOLUME, KNOCK_SEQ, KNOCK_HIT, KS, NATIVE_FACE,
} = T;

/* ---------------- 运行时 ---------------- */
let pet = null, v = null, vk = null, kctx = null, sfx = null;
let curKey = null;
let squashSX = 1, squashSY = 1, squashRaf = 0, squashT0 = 0;
/* 素材对齐修正（由各动作模块登记，见 registerFits）：不是每个上游片段的角色都按
   同一套导出参数裁的，差得多的那段一换进来就「小一圈 / 脚离地」，接缝于是发跳。 */
let fitK = 1, fitDY = 0;
const FITS = {};
let rangeToken = null, seqToken = null;
let MOVE_DATA = null;
let kimg = null, kReady = false;
/* 音效音量的运行时副本：出厂值 SFX_VOLUME（pet-timing），用户改过后由
   pet-prefs.apply() 经 setSfx() 覆盖。标量不能靠改 CFG 生效，必须走 setter。 */
let sfxVol = SFX_VOLUME;

const RUN_KEY_MAP = { runLeft: '左转奔跑', runCrab: '螃蟹走路', runFloat: '漂浮踏步' };

function S() { return G.pet.S; }

/* ---------------- transform：镜像与 Q 弹共用一条 ----------------
   只写 <video> / <canvas>，**不碰 #pet 容器**：容器里有气泡和悬停提示，翻了就是反写的字；
   而且容器的 left/top 是布局量，动它会牵连落点计算和探针读数。
   旋转中心在 css/pet.css 里定为「角色水平中心 / 脚底」（74.9px 78.4px），
   不是盒子的 50% 100% —— 盒子只有 52 宽，绕盒子中心翻会让角色横跳。
   同一串里还叠着**片段级素材修正** fitK / fitDY：绕这个脚底原点等比缩放、再整体
   下移，改的是「她在画面里多高、站在哪条线上」，不动落点与拖拽坐标。 */
function applyXform() {
  const m = S().face === NATIVE_FACE ? 1 : -1;
  const sx = squashSX * fitK, sy = squashSY * fitK;
  let tf = '';
  if (sx !== 1 || sy !== 1 || m !== 1 || fitDY) {
    tf = (fitDY ? 'translate(0px, ' + fitDY.toFixed(2) + 'px) ' : '')
      + 'scale(' + (m * sx).toFixed(4) + ', ' + sy.toFixed(4) + ')';
  }
  v.style.transform = tf;
  if (vk) vk.style.transform = tf;
  if (pet) pet.dataset.sq = squashSX.toFixed(3) + 'x' + squashSY.toFixed(3);
}

/* 登记片段修正：{key: {k: 等比, dy: 下移的 CSS 像素}}。各动作模块在自己的素材
   体检完之后调一次；没登记的片段 k=1 / dy=0，行为与从前完全一致。 */
function registerFits(map) { Object.assign(FITS, map || {}); }
function setFit(key) {
  const f = FITS[key];
  fitK = f && f.k > 0 ? f.k : 1;
  fitDY = f && isFinite(f.dy) ? f.dy : 0;
}

function pulseSquash() {
  if (squashRaf) cancelAnimationFrame(squashRaf);
  squashT0 = performance.now();
  const step = (t) => {
    const p = Math.min(1, (t - squashT0) / SQUASH_MS);
    const s = Math.sin(Math.PI * p);
    squashSX = 1 + SQUASH_SX * s;
    squashSY = 1 - SQUASH_SY * s;
    applyXform();
    squashRaf = p < 1 ? requestAnimationFrame(step) : 0;
  };
  squashRaf = requestAnimationFrame(step);
}

function playClickSfx() {
  if (!sfx || sfxVol <= 0) return;   // 音量拖到 0 = 静音，连播放都不发起
  try {
    sfx.currentTime = 0;
    const pr = sfx.play();
    if (pr && pr.catch) pr.catch(() => {});
  } catch (e) { /* 音效失败不影响动画 */ }
}

/* 音量 / 静音：pet-prefs.apply() 调（0 = 静音）。设置的音效开关走这里，不走 CFG */
function setSfx(vol) {
  const num = Number(vol);
  if (!isFinite(num)) return;
  sfxVol = Math.min(1, Math.max(0, num));
  if (sfx) sfx.volume = sfxVol;
}

/* 单击互动的收尾帧：出厂标定 CLICK_END 打底，按用户选的时长档位乘系数
   （short≈3s / normal≈6s / long=现状不裁）。pet-react.toReact 用。 */
function clickEnd(key) {
  const base = CLICK_END[key] !== undefined ? CLICK_END[key] : 217;
  const prefs = G.pet.prefs;
  return prefs ? prefs.reactEnd(base) : base;
}

/* ---------------- 朝向 ---------------- */
function setFace(dir) {
  S().face = dir >= 0 ? 1 : -1;
  applyXform();
  if (pet) pet.dataset.face = S().face > 0 ? 'right' : 'left';
}

function faceOf(dx) {
  if (Math.abs(dx) < 1) return S().face;      // 原地唤出时沿用当前朝向，别来回翻
  return dx > 0 ? 1 : -1;
}

/* 待命朝向（用户 13:03 口径）：跑到位之后把脸转向 AI 窗，之后压缩/压扁/弹起/站立
   整条链路都不再翻。用「抽屉左缘 + 宽」而不是 rect：关着时 rect 在屏幕外。 */
function faceToPanel() {
  const petCx = G.pet.pos().left + G.pet.PET_W / 2;
  const panelCx = G.pet.panelLeft() + G.pet.panelWidth() / 2;
  const dx = panelCx - petCx;
  if (Math.abs(dx) < 1) return;
  const want = dx > 0 ? 1 : -1;
  if (want === S().face) return;
  setFace(want);
  G.pet.log('待命朝向：AI 窗在' + (want > 0 ? '右' : '左') + '边 → 转' + (want > 0 ? '朝右（镜像）' : '朝左（原生）'));
}

/* ---------------- 播放 ---------------- */
function cancelRange() { rangeToken = null; }
function cancelSeq() { seqToken = null; }
function cancelAll() { cancelRange(); cancelSeq(); }
function stop() { if (v) v.pause(); cancelRange(); }

/* ---------------- 换源过渡：把上一帧冻在屏上 ----------------
   改 `src` 会把 <video> 清成空白，Chromium 要到 readyState≥2 才有新帧可画 —— 实测这一步
   有 2 帧空白（`_pet_home_probe` C 段，`vD=block && vR<2`），肉眼就是「闪一下」。
   所以换源期间让 canvas 顶一会儿：
   · 视频在台上 → 把当前帧画进 canvas（同位置同尺寸同 transform，画进去就等于冻住）；
   · 画布本来就在台上（敲击帧序列）→ 保留它自己的末帧（别拿压扁帧把它盖掉）。 */
function holdFrame() {
  if (vk.style.display === 'block') return;
  if (!kctx || !v.videoWidth || v.readyState < 2) return;
  kctx.clearRect(0, 0, vk.width, vk.height);
  kctx.drawImage(v, 0, 0, vk.width, vk.height);
  vk.dataset.cell = '-1';             // 这是冻结帧，不是帧序列里的某一格（探针据此区分）
  vk.style.display = 'block';
  v.style.display = 'none';
}

function releaseHold(key) {
  if (v.dataset.key !== key || seqToken) return;   // 已换到别的片 / 画布正忙着播敲击
  v.style.display = 'block';
  vk.style.display = 'none';
}

function reveal(key, waitPaint) {
  let done = false;
  const fin = () => { if (done) return; done = true; releaseHold(key); };
  if (!waitPaint && v.readyState >= 2) { fin(); return; }
  const afterSeek = () => {
    if (v.readyState < 2) { v.addEventListener('loadeddata', afterSeek, { once: true }); return; }
    requestAnimationFrame(() => requestAnimationFrame(fin));   // seeked 只说明帧解出来，垫两帧等合成器画上屏
  };
  if (v.seeking) v.addEventListener('seeked', afterSeek, { once: true });
  else afterSeek();
  setTimeout(fin, 600);
}

function play(key, opts) {
  opts = opts || {};
  const loop = opts.loop !== false;
  const rate = opts.rate || 1;
  const from = opts.from === undefined ? null : opts.from;
  const toFrame = opts.toFrame === undefined ? null : opts.toFrame;
  curKey = key;
  cancelSeq();
  /* 换源判定看**实际地址**而不是 key：blob 就绪前用 http 路径顶了一段，就绪后同一 key
     也要再换一次源，否则一直卡在不可 seek 的那个 URL 上。 */
  const url = srcOf(key);
  const changed = v.dataset.src !== url;
  if (changed || from !== null) {
    v.pause();                                   // 换源/seek 前先停，别让旧片继续走
    holdFrame();                                 // 空白期由上一帧顶着
    if (changed) {
      v.src = url;
      v.dataset.src = url;
    }
  }
  v.dataset.key = key;
  v.loop = loop;
  v.playbackRate = rate;
  /* 传送会按帧写 <video> 的 inline opacity（pet-teleport）；任何一次正常换段都意味着
     画面已经交给别人，把淡出淡到一半的残值清掉，别让她半透明地站着。 */
  if (v.style.opacity) v.style.opacity = '';
  /* 指定起播帧时必须等 seek 到位再 play：换 src 后 readyState=0，
     立刻 play 会先把第 0 帧（站立）播出来再跳到起播帧 —— 起播帧不是 0 就是一次可见的闪帧。 */
  let armed = false;
  const start = () => {
    if (armed || v.dataset.key !== key) return;   // 500ms 兜底可能晚于状态切换
    armed = true;
    setFit(key);                                  // 新片段的素材修正，赶在第一帧露脸前套上
    applyXform();
    if (from !== null) v.currentTime = from;
    const pr = v.play();
    if (pr && pr.catch) pr.catch(() => {});
    reveal(key, changed || v.seeking);              // 有帧了才把 canvas 撤下来
  };
  if (from !== null && (changed || v.readyState < 1)) {
    v.pause();                                   // 先停住，画面保留上一段末帧
    v.onloadedmetadata = () => { v.onloadedmetadata = null; start(); };
    G.pet.later(start, 500);                     // 兜底：元数据迟迟不来也别卡死
  } else {
    v.onloadedmetadata = null;
    start();
  }
  if (toFrame !== null) armAtFrame(toFrame, rate);
  return v;
}

/* 片段循环器：把 [fromFrame, toFrame] 当成一个 loop。
   squat 是长片段，整段 loop 会把弹起也播出来，所以不能用 v.loop。 */
function playRange(key, fromFrame, toFrame, rate, onEnd, keepPos) {
  cancelRange();
  const token = {};
  rangeToken = token;
  const t0 = fromFrame / FPS, t1 = toFrame / FPS;
  play(key, { loop: false, rate: rate, from: keepPos ? null : t0 });

  /* 起播确认：换片源时 seek 还没生效，currentTime 仍是上一段的旧值。旧值若已超过 t1，
     第一帧就会误判「段末已到」，前 0.4s 就跳走。所以先等 currentTime 落到起播点附近。
     ★ 不能只认「±0.5s 窗口」：窗口最小化/被降频时 rAF 一帧能跳几百毫秒，第一个 tick
     到来时 ct 已经越过 0.5s → 永远 arm 不上 → 段末判定整段失效（表现为她卡在某个状态
     再也不动，只能等 guard 兜）。补一条「已经在段内推进」，仍然排除 ct ≥ t1 那种真正的
     陈旧值（那才是「第一帧误判段末」的来源）。 */
  let armed = false;
  const bornAt = performance.now();
  const step = () => {
    if (rangeToken !== token || v.dataset.key !== key) return;
    if (!armed) {
      /* ① 落到起播帧附近 ② 已在段内推进 ③ 起播已过 900ms 且确实在播
         （③ 专治「段很短 + rAF 降频」：0.4s 的起身段会整段落在两次 tick 之间） */
      const ct = v.currentTime;
      if (Math.abs(ct - t0) < 0.5 || (ct > t0 && ct < t1) ||
          (performance.now() - bornAt > 900 && !v.paused)) armed = true;
      requestAnimationFrame(step);
      return;
    }
    /* `v.ended` 必须一起判：站立待命循环的是 209~241 帧（8.71~10.04s），正好顶着素材末尾。
       只判 `!paused && ct >= t1` 的话，视频先 ended（paused 变 true）→ 条件永远不成立 →
       循环卡死在末帧不动（样机上「站立待命不呼吸」就是这个原因）。 */
    if (v.ended || (!v.paused && v.currentTime >= t1)) {
      if (onEnd) { const f = onEnd; onEnd = null; rangeToken = null; f(); return; }
      play(key, { loop: false, rate: rate, from: t0 });   // 回跳走同一套「冻帧 → seek → 等新帧」
    }
    requestAnimationFrame(step);   // 回跳之后必须继续排帧，否则只循环一次就散架
  };
  requestAnimationFrame(step);
}

/* 帧序列播放器：离散帧号按固定帧率画到 canvas。一次性播完，播完藏起来交还 video。 */
function playSeq(frames, rate, onDone, hit, onFrame) {
  if (!kReady) { setTimeout(() => playSeq(frames, rate, onDone, hit, onFrame), 30); return; }
  cancelRange();
  cancelSeq();
  const token = {};
  seqToken = token;
  v.pause();
  v.style.display = 'none';
  vk.style.display = 'block';
  applyXform();                       // canvas 刚显示：带上当前朝向（镜像）/Q 弹
  const cols = KS.cols, per = 1000 / (KS.fps * (rate || 1));
  const t0 = performance.now();
  const draw = (i) => {
    const cell = i % frames.length;
    const sx = (cell % cols) * KS.cw, sy = Math.floor(cell / cols) * KS.ch;
    kctx.clearRect(0, 0, vk.width, vk.height);
    kctx.drawImage(kimg, sx, sy, KS.cw, KS.ch, 0, 0, vk.width, vk.height);
    /* 上屏的格子号记下来：命中帧对不对齐、身位有没有跟上，探针都得读这个（见 _pet_knock_probe） */
    vk.dataset.cell = String(cell);
    vk.dataset.seq = String(i);
  };
  draw(0);
  let hitDone = false;
  const step = (now) => {
    if (seqToken !== token) return;
    const i = Math.floor((now - t0) / per);
    if (i >= frames.length) { seqToken = null; if (onDone) onDone(); return; }
    draw(i);
    if (onFrame) onFrame(i, i % frames.length);
    /* 命中判定放在 draw 之后：那一帧先画上屏，再触发「窗跟着动」，
       否则 close() 会比命中帧早一帧，看起来是她还没碰到窗、窗就先走了。 */
    if (hit && !hitDone && i >= hit.i) { hitDone = true; if (hit.fn) hit.fn(); }
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/* 蹲到底 → 压扁待命。用「帧号到点」而不是 setTimeout：倍速会变，定时器算不准。 */
function armAtFrame(frame, rate) {
  const targetT = frame / FPS;
  const check = () => {
    if (v.dataset.key !== 'squat' || S().curState !== 'summon') return;
    if (v.currentTime >= targetT - 0.02) { G.pet.react.enterHold(rate); return; }
    requestAnimationFrame(check);
  };
  requestAnimationFrame(check);
}

/* ---------------- 位移：速度恒定，时长与倍速由距离反推 ----------------
   t净 = dist / v；倍速 = 动画「真正在走」那段 1× 时长 ÷ t净。
   curve 前段是起步静帧（螃蟹 0~21），不产生位移，所以从 firstMove 起算。
   旧唤出/停靠跑位退路（现正常链路 toWander / toSummon / summonToClose 已改走
   pet-pace-run.js 自然配比档：位移速度与播放倍率各自独立配置）。 */
function planRun(dist, stride, endF, speed, maxRate) {
  const vSpeed = speed || CFG.moveSpeed;
  const curve = stride ? stride.curve : null;
  const firstMove = curve ? Math.max(0, curve.findIndex((x) => x > 0)) : 0;
  const moveFrames = Math.max(1, endF - firstMove);
  const moveSec1x = moveFrames / FPS;
  const tMove = Math.max(0.02, dist / Math.max(1, vSpeed));
  const rawRate = moveSec1x / tMove;
  const rate = Math.max(RATE_MIN, Math.min(maxRate || RATE_MAX, rawRate));
  const sec = moveSec1x / rate;
  const leadSec = (firstMove / FPS) / rate;
  return {
    v: vSpeed, dist, firstMove, endF, moveFrames, rawRate,
    rate: +rate.toFixed(2), sec, leadSec, totalSec: sec + leadSec,
    clamped: Math.abs(rate - rawRate) > 0.005, realSpeed: dist / sec,
  };
}

function brakeFactor(prog) {
  const floor = 1 - CFG.brake;
  if (floor >= 0.999) return 1;
  if (prog <= 1 - BRAKE_WINDOW) return 1;
  const k = (prog - (1 - BRAKE_WINDOW)) / BRAKE_WINDOW;
  return 1 - (1 - floor) * k;
}

function stride(key) { return MOVE_DATA && MOVE_DATA[RUN_KEY_MAP[key]]; }
function travelEnd(key) {
  if (TRAVEL_END[key] !== undefined) return TRAVEL_END[key];
  const st = stride(key);
  return st ? st.curve.length - 1 : 240;
}

/* ---------------- 启动：绑元素、预载曲线与贴图 ---------------- */
function boot() {
  pet = G.pet.el();
  v = G.pet.video();
  vk = G.pet.canvas();
  sfx = G.pet.audio();
  if (!v || !vk || !sfx) return false;
  kctx = vk.getContext('2d');
  sfx.volume = sfxVol;

  kimg = new Image();
  kimg.onload = () => { kReady = true; };
  kimg.src = KS.src;

  prefetch();                       // 基础段素材转 blob（可 seek），详见文件上方 SRC 的说明

  fetch(G.pet.assets.BASE + 'move_strides.json').then((r) => r.json()).then((d) => {
    MOVE_DATA = d;
    G.pet.log('位移曲线已载入：' + Object.keys(d).join(' / '));
  }).catch((e) => G.pet.log('位移曲线载入失败，跑位退回线性：' + e.message));

  applyXform();
  return true;
}

G.pet.motion = {
  A, CFG, FPS, DUR, KS, KNOCK_SEQ, KNOCK_HIT, NATIVE_FACE,
  SQ_HOLD_FROM, SQ_SQUASH_END, SQ_CHARGE, SQ_SPRING, SQ_STAND, SQ_START, SQ_END,
  COLLECT_END, IDLE_POOL, CLICK_POOL, CLICK_END, SFX_VOLUME,
  boot, play, playRange, playSeq, stop, cancelAll, cancelRange, cancelSeq,
  applyXform, pulseSquash, playClickSfx, setSfx, setFace, faceOf, faceToPanel,
  registerFits,
  clickEnd,
  planRun, brakeFactor, stride, travelEnd, armAtFrame,
};

})(window.Garden);
