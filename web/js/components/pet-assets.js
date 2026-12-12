/* 桌宠 · 素材地址与 blob 缓存
   行为手册：docs/04-模块手册/桌宠.md §4.1

   从 pet-motion.js 拆出来的：播放内核已经顶着 400 行红线，而「素材在哪、怎么取」
   与「怎么把帧放到屏幕上」是两件事，拆开各自都短。

   ★ blob 不是优化，是**能不能 seek 的前提**
   这 15 段 webm 是没有 Cues 索引的流式封装（逐字节查过：全都没有 Cues / SeekHead）。
   Chromium 对这种源把 seekable 定成 [0,0]，于是 `currentTime = x` 被静默丢弃、
   播放永远从第 0 帧开始 —— 表现为「压缩前先站 2 秒」「敲击从头播」
   「花朵菜单晚 1.5 秒才弹」。实测（tools/_pet_seek_dbg2 / dbg3）：
     · http 源 → seekable [0,0]，74/90/120/200 帧逐帧 seek 全部停在 0
     · blob 源 → seekable [0,10.04]，同样四帧全部到位
   所以启动时把 A 表的基础段并行 fetch 成 blob（本地磁盘 ~60ms、合计约 7.8MB），之后一律用 blob。
   还没就绪就先退回原路径：只是那一段不能 seek，别为了它卡住启动。

   ★ 随机动作大池是后来搬进来的 89 段 random（45MB，见 pet-timing::ACTS_POOL）：
   不能照上面那样启动全量 prefetch，否则开机就要拉 52MB、卡好几秒。改为**按需 blob**——
   掷到哪段才 fetch 哪段，转 blob 后缓存复用；失败退回 http 源（整段播放不需要 seek）。
   srcOf 对老英文别名 / 新中文名统一兜底成 BASE+key+'.webm'，不必维护第二张表。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

/* knock 走 knock24.png 的离散帧序列（19 帧不连续，seek 会抖），所以素材表里没有 knock.webm */
const BASE = 'assets/pet/';
const MANIFEST = BASE + 'manifest.json';
let manifestState = null;

/* 素材包是否已安装：manifest.json 由 tools/pet_assets.py 生成。
   公开仓库默认不带 62MB 的第三方素材；没有 manifest 时语义层会跳过桌宠，
   不会去 fetch 一串必然 404 的 webm。 */
function check() {
  if (manifestState !== null) return Promise.resolve(manifestState);
  manifestState = fetch(MANIFEST, { cache: 'no-store' })
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null)
    .then((m) => {
      G.pet.assets.available = !!m;
      return m;
    });
  return manifestState;
}

const A = {
  idle: BASE + 'idle.webm', stretch: BASE + 'idle_stretch.webm', hum: BASE + 'idle_hum.webm',
  tap: BASE + 'busy_tap.webm', coding: BASE + 'coding.webm',
  error: BASE + 'error.webm', squat: BASE + 'squat.webm',
  runLeft: BASE + 'run_left.webm', runFloat: BASE + 'run_float.webm', runCrab: BASE + 'run_crab.webm',
  /* 长距离跑位（pet-summon 的 JIZA 阈值切换）：241 帧全程低姿冲刺，没有起步/收脚段，
     到点后由 collectFeet 硬切回 runCrab 165→200 收脚。必须进 A 表预转 blob：
     收脚切段要 seek 到 165，不走 blob 时 http 源 seekable 是 [0,0]。 */
  jiza: BASE + '侧身急躁跑.webm',
  /* 传送两段（12-10）：从「小小魔法-开合」按光效消失帧 f64 切成 A/B 两条独立素材
     （A = 0~63 施法，B = 64~83 落地，切点依据见 pet-timing::TELEPORT）。
     淡出/淡入要逐帧读 currentTime 算透明度，走 blob 才保证 seekable。 */
  teleCast: BASE + 'tele_cast.webm',
  teleArrive: BASE + 'tele_arrive.webm',
  clickPout: BASE + 'click_pout.webm', clickShy: BASE + 'click_shy.webm',
  clickHop: BASE + 'click_hop.webm', clickTickle: BASE + 'click_tickle.webm',
  clickWave: BASE + 'click_wave.webm',
  /* 拖拽悬空段（drag_hover.webm）：从原片「被拖拽悬空反馈」切出 f40~f240 共 201 帧。
     松手回落要从 f176 起播 → 必须可 seek，所以也走 A 表的 prefetch→blob，不走懒加载。 */
  dragHover: BASE + 'drag_hover.webm',
  /* 思考态收尾抽帧短片：原「工作状态-思考冒泡」170~240 每 2 帧取 1 重封（36 帧/1.5s）。
     收尾要 seek 到片内帧且随时可能回执，走 A 表预转 blob 保证 seekable（同 dragHover）。
     ★ 重烘必须带 alpha（19:00 踩过）：这批素材的透明通道不在主轨（yuv420p 无 alpha），
     而是每帧一个 BlockAdditional 附属流。用 ffmpeg 抽帧重封时若不加
     `-c:v libvpx-vp9` 解码（默认解码器不输出 alpha）和 `-pix_fmt yuva420p`，
     附属流就整段丢失 → 播到这一段时背景变黑（用户报「思考结果出来那几帧变黑」）。
     自检：容器里 BlockGroup(0xA0) 与 BlockAdditional(0xA5) 的数量必须等于帧数。 */
  thinkTail: BASE + 'think_tail.webm',
  /* 落地眩晕（碰撞回应-眩晕扶额，217 帧/9.04s）：抛掷落地后按冲击结算才播一次，
     playRange 要 seek 到片内 188 帧收口，所以进 A 表预转 blob（同 dragHover）。 */
  dizzy: BASE + '碰撞回应-眩晕扶额.webm',
  /* 计划落地庆祝（12-10）：用户同意 AI 计划且改动全部落地后播一次「收好啦等夸」。
     4.04s / 97 帧。整段从 0 播到 96，单次不需要片内 seek；进 A 表只为让
     常用段在启动时转好 blob，第一次触发不用等懒加载。 */
  planDone: BASE + '收好啦等夸.webm',
};

const SRC = {};
const PENDING = {};        // 懒加载去重：同一段同时被请求只发一次 fetch

/* A 表里的基础段走 blob；新增的中文名段按文件名直推。
   decodeURIComponent 是给日志看的，实际 URL 直接交给浏览器（中文会被自动编码）。 */
function pathOf(key) { return A[key] || (BASE + key + '.webm'); }
function srcOf(key) { return SRC[key] || pathOf(key); }

/* 掷骰链选中的大池段：首次播放前转 blob 再播。
   不走 seek 也能整段播完，所以失败时回退 http 源不会卡住，只是那段不能中途跳帧。 */
function ensureBlob(key) {
  if (SRC[key]) return Promise.resolve(SRC[key]);
  if (PENDING[key]) return PENDING[key];
  PENDING[key] = fetch(pathOf(key)).then((r) => r.blob())
    .then((b) => { SRC[key] = URL.createObjectURL(b); delete PENDING[key]; return SRC[key]; })
    .catch((e) => {
      delete PENDING[key];
      G.pet.log('随机段转 blob 失败（' + key + '），用 http 源播：' + e.message);
      return pathOf(key);
    });
  return PENDING[key];
}

function prefetch() {
  Object.keys(A).forEach((k) => {
    fetch(A[k]).then((r) => r.blob())
      .then((b) => { SRC[k] = URL.createObjectURL(b); })
      .catch((e) => G.pet.log('素材转 blob 失败（' + k + '）：' + e.message));
  });
}

G.pet.assets = { BASE, MANIFEST, A, srcOf, prefetch, ensureBlob, check };

})(window.Garden);
