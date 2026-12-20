/* 桌宠 · 报余额（待机掷骰里的概率事件，2026-12-10 用户点单）

   —— 像追鼠标那样「掷骰决定播不播」，但内容是：查一次 DeepSeek 余额，
   按档位挑一段 `余额-*.webm`，边播边把数字报出来。

   三档（用户口径）：<5 口袋空空 / 5~10 中 / >10 充足（10 算「中」）。
   查询是异步的，所以一进事件就先占 `curState='balance'` —— 掷骰链与随机段
   的三处回调都带 `curState !== 'idle'` 判断，画面自然不会被抢；查询失败则
   静默回待机并冷静 `retryMs`，不弹错误、不打断闲聊。

   说话时机（2026-12-10 二改，用户口径）：不预先念「让我看看余额」，
   直接进片子；气泡等她把钱袋掏出来之后才冒——先看钱包，才知道余额。
   各段的「钱袋出手帧」在 SAY_AT，按视频 currentTime 判，不与倍速绕线。

   收尾口径照 pet-event：令牌作废迟到回调、只在自己的 curState 上回待机、
   绝不反手掐别人的链。概率 / 文案 / 收尾帧全在 `pet-timing::BALANCE`。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function S() { return G.pet.S; }
function M() { return G.pet.motion; }
function B() { return G.pet.timing.BALANCE; }
function rnd(a) { return a[Math.floor(Math.random() * a.length)]; }

/* ---------------- 素材对齐修正（2026-12-10 真机反馈：余额段「小一圈、脚离地」） ----------------
   逐帧 alpha 连通域量过（tools 里的临时探针，结论见表）：
     · 待机池三段 idle / idle_stretch / idle_hum：角色高 265~266 像素、脚底 y=329；
     · 余额六段里五段与之一致（高 264~265、脚底 328~329，差 ≤1px，肉眼看不出）；
     · 只有「钱袋满溢」是整体小 4.5%（高 254）且脚底高 11px——换进来那一下会「缩一圈 + 浮起来」，
       换出去再「落回地面再长回来」，这就是接缝发跳的来源。
   修法不是重导素材，而是给它一条片段级修正：绕角色脚底原点等比 1.0446、再整体下移
   2.75 CSS px，由 pet-motion.applyXform 叠在 transform 上——落点、拖拽、Q 弹坐标都不动。
   以后哪段素材再量出偏差，往这张表加一行即可（k 等比 / dy 下移的 CSS 像素）。 */
const FIT = { '余额-钱袋满溢': { k: 1.0446, dy: 2.75 } };
if (G.pet.motion && G.pet.motion.registerFits) G.pet.motion.registerFits(FIT);

/* ---------------- 「钱袋出手」帧：气泡的开口时刻 ----------------
   用户口径：先看钱包，再报数。这六段同一套节拍——前面都在掏兜，约 f72~f108
   袋子才完整入画。逐帧看着标的（土黄/暖灰的袋子第一次成块出现在手里，见
   docs/05-施工日志/2026-12-10-桌宠报余额.md 的补记），再 +6 帧等她拿稳。
   表里没有的片段按 0 处理（立刻说），与旧行为一致。 */
const SAY_AT = { '余额-分文不剩': 78, '余额-数金皱眉': 96, '余额-袋空如洗': 114,
                 '余额-金袋叮当': 108, '余额-钱袋如常': 114, '余额-钱袋满溢': 108 };

let token = 0;
let guardTimer = 0;
let lastAt = -1e9;      // performance.now 口径，初值必须远离 0（同 pet-event 的教训）
let retryAt = -1e9;
let lastKey = '';

/* 只在干净待机时插一段：播放中 / 工作态 / 事件链 / 正被摸 / 花盘开着 / 睡着都不插 */
function free() {
  if (S().curState !== 'idle' || S().phase !== 'none' || S().eventLock) return false;
  if (G.pet.menu && G.pet.menu.isOpen()) return false;
  if (G.pet.stroke && G.pet.stroke.state().active) return false;
  return !(G.pet.nap && G.pet.nap.state().asleep);
}

/* 掷骰链入口：先查冷却，再按 p 掷，掷中才真查接口。
   掷中就记冷却（失败也算一轮），免得接口不通时每轮都试。 */
function tryStart() {
  const b = B();
  const now = performance.now();
  if (now - lastAt < b.cooldownMs || now - retryAt < b.retryMs) return false;
  if (!free() || Math.random() >= b.p) return false;
  lastAt = now;
  query();
  return true;
}

function query() {
  const b = B();
  const tok = ++token;
  S().curState = 'balance';
  G.pet.setPhase('none');
  G.pet.clearTimers();
  G.pet.log('💰 余额事件：掷中，查询中');
  const p = G.bridge && G.bridge.call ? G.bridge.call('ai_balance') : Promise.resolve(null);
  Promise.resolve(p).then(function (res) {
    if (tok !== token || S().curState !== 'balance') return;
    if (!res || res.ok !== true || !res.data) {
      const err = (res && res.error) || {};
      G.pet.log('💰 余额查询失败（' + (err.code || 'NO_RESPONSE') + '）：' + (err.message || ''));
      retryAt = performance.now();
      finish(tok, '诶…余额没查到，待会儿再看吧', 1800);
      return;
    }
    show(tok, res.data);
  });
}

function symbolOf(cur) {
  if (cur === 'USD') return '$';
  if (cur === 'CNY') return '¥';
  return (cur || '') + ' ';
}

/* <5 空 / 5~10 中（含 10）/ >10 充足；`available=false` 一律按见底算 */
function tierOf(total) {
  const ts = B().tiers;
  if (total < 5) return ts[0];
  if (total <= 10) return ts[1];
  return ts[2];
}

function show(tok, data) {
  const b = B();
  const raw = data.total === undefined || data.total === null ? '' : String(data.total).trim();
  const total = Number(raw);
  if (!raw || !isFinite(total)) {
    retryAt = performance.now();
    G.pet.log('💰 余额字段不可用：' + JSON.stringify(data).slice(0, 120));
    finish(tok, '诶…余额没查到，待会儿再看吧', 1800);
    return;
  }
  const tier = data.available === false ? b.tiers[0] : tierOf(total);
  const amt = symbolOf(data.currency) + total.toFixed(2);
  const others = tier.keys.filter(function (k) { return k !== lastKey; });
  const key = rnd(others.length ? others : tier.keys);
  lastKey = key;
  play(tok, key, rnd(tier.say).replace('{amt}', amt));
}

function play(tok, key, text) {
  const b = B();
  G.pet.log('💰 余额档位 → ' + key + '（' + text + '）');
  G.pet.assets.ensureBlob(key).then(function () {
    if (tok !== token || S().curState !== 'balance') return;
    const end = b.end[key] === undefined ? Math.round(M().DUR * M().FPS) - 1 : b.end[key];
    if (guardTimer) clearTimeout(guardTimer);
    guardTimer = setTimeout(function () {
      guardTimer = 0;
      if (tok !== token || S().curState !== 'balance') return;
      G.pet.log('💰 余额段收尾兜底：回调没来，强制回待机');
      token++;
      G.pet.react.toIdle(true);
    }, b.watchMs);
    M().playRange(key, 0, end, b.rate, function () {
      if (tok !== token || S().curState !== 'balance') return;
      finish(tok, '', 0);
    });
    sayAtBag(tok, key, text);
  });
}

/* 气泡等到「钱袋出手」那一帧：跟视频 currentTime 比，倍速与 seek 抖动都不影响同步；
   令牌作废 / 换段 / 回待机都当场停，不会把上一段的话飘到下一段头上。 */
function sayAtBag(tok, key, text) {
  const b = B();
  const v = G.pet.video();
  const at = (SAY_AT[key] === undefined ? 0 : SAY_AT[key]) / M().FPS;
  let live = true;
  function tick() {
    if (!live) return;
    if (tok !== token || S().curState !== 'balance' || v.dataset.key !== key) { live = false; return; }
    if (v.currentTime + 0.02 >= at) { live = false; G.pet.say(text, b.sayMs); return; }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}

/* 报完就走：ms=0 立刻交还待机，否则先把这句说完（失败时用） */
function finish(tok, text, ms) {
  if (tok !== token) return;
  if (guardTimer) { clearTimeout(guardTimer); guardTimer = 0; }
  if (text) G.pet.say(text, Math.max(1400, ms || 0));
  if (!ms) { done(tok); return; }
  guardTimer = setTimeout(function () { guardTimer = 0; done(tok); }, ms);
}

function done(tok) {
  if (tok !== token || S().curState !== 'balance') return;
  G.pet.react.toIdle(true);
}

G.pet.balance = {
  tryStart: tryStart,
  state: function () {
    return { token: token, cooling: Math.round(performance.now() - lastAt), lastKey: lastKey };
  },
  /* 给探针 / 手动验证：绕过概率与冷却，直接走一遍查询-播放 */
  _checkNow: function () { query(); },
};
})(window.Garden);
