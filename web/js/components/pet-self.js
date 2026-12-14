window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 桌宠「自身」命令 —— 吩咐框里那几句关于她自己的话（安静点 / 别动 / 藏起来 /
   变大 / 回原位…）。单独成文件的两个原因：
     · pet-order-acts.js 的 EXEC 只放「应用界面」动作，这张表改的是**她自己**的参数
       （pet-prefs 的写出口），语义不同，混在一张表里以后不好找；
     · 执行要碰状态机（pet-react.toIdle）、甩出飞行（pet-throw.cancel）、花朵菜单，
       塞进那张纯 UI 表里就是把手伸到别人的地盘。

   词表仍留在 pet-order-acts.js 的 RULES 里 —— 顺序有意义：必须排在最后那条
   navigate 兜底之前，否则「回到角落」会被 `回到 + 角落` 当成节点名，回一句
   「没找到角落」还垂头叹气（那是 R35 报过的同一个坑）。

   写库走 pet-prefs.set（settings_set 的 pet 键），与设置页完全同一条路：
   本地先生效、再落库；落库失败只说实话、不回滚（下次启动读回旧值）。 */

function done(text) { return { ok: true, text: text }; }
function nope(text) { return { ok: false, text: text }; }

function api() { return (G.pet.prefs && G.pet.prefs.set) ? G.pet.prefs : null; }
function cur() { const p = G.pet.prefs; return (p && p.get && p.get()) || {}; }

function save(patch, text) {
  const p = api();
  if (!p) return nope('桌宠设置还没就绪');
  return Promise.resolve(p.set(patch)).then(
    () => done(text),
    (e) => nope('改了，但不一定能记住：' + ((e && e.message) || e)));
}

/* ---------------- 声音 / 动作 ---------------- */
function quiet() {
  if (cur().sfx === false) return done('已经安安静静的啦');
  return save({ sfx: false }, '好，我不出声了');
}
function loud() {
  if (cur().sfx !== false) return done('本来就有声呀');
  return save({ sfx: true }, '又有声啦');
}
/* 「别动了」关的是待机自主动作（idle_rotate）：她仍然会呼吸待机，
   只是不再自己伸懒腰、哼歌、踱步，也不打哈欠睡觉 / 切回来时东张西望。
   点她照样有反应。 */
function still() {
  if (cur().idle_rotate === false) return done('已经老实待着了');
  return save({ idle_rotate: false }, '好，我老实待着');
}
function lively() {
  if (cur().idle_rotate !== false) return done('一直动着呢');
  return save({ idle_rotate: true }, '那我活动活动');
}

/* ---------------- 显隐 ----------------
   隐藏会连这个吩咐框一起 display:none（.pet.is-off），所以先让回执在气泡里
   停 1.2s 再落库；否则她「啪」地消失，用户连一句「我躲起来了」都看不到。
   找回只有一条路：设置 → 桌宠 → 显示桌宠（这段话得在回执里说清楚）。 */
function hide() {
  if (cur().enabled === false) return done('我已经躲起来啦');
  setTimeout(function () {
    const p = api();
    if (p) p.set({ enabled: false }).catch(function () {});
  }, 1200);
  return done('那我躲起来啦，想找我去设置 → 桌宠里叫我');
}
function show() {
  if (cur().enabled !== false) return done('我一直在这儿呀');
  return save({ enabled: true }, '出来啦');
}

/* ---------------- 尺寸（50–150，步长 10，与设置页滑块同范围） ---------------- */
function bigger() {
  const now = Number(cur().size) || 100;
  if (now >= 150) return done('已经最大啦，再大就撑出框了');
  const next = Math.min(150, now + 10);
  return save({ size: next }, '长大了一点（' + next + '%）');
}
function smaller() {
  const now = Number(cur().size) || 100;
  if (now <= 50) return done('已经最小啦，再小就看不见了');
  const next = Math.max(50, now - 10);
  return save({ size: next }, '缩小了一点（' + next + '%）');
}
/* 精确尺寸：管理面板的滑块用（整词表只有 ±10 的 bigger/smaller，没法一次设到 130）。
   和上面两句共用同一份 save → prefs.set 落库，面板不自己写第二份。范围交给
   prefs.set 的 clamp 兜底，这里先夹一遍只为回话里的数字不越界、值没变就别落库。 */
function setSize(n) {
  const next = Math.min(150, Math.max(50, Math.round(Number(n) || 100)));
  if (next === (Number(cur().size) || 100)) return done('尺寸还是 ' + next + '%');
  return save({ size: next }, '尺寸调到 ' + next + '%');
}
/* 「变到最大 / 调到最小」是绝对目标，不是再大一点：走精确 setSize，
   不要复用 bigger / smaller（那两个一次只挪 10%）。 */
function maxSize() { return setSize(150); }
function minSize() { return setSize(50); }

/* ---------------- 回原位 ----------------
   走 pet-react.toIdle(false)：清计时器 → curState=idle → phase=none →
   place(homeDest) → 复位原生朝向 → 播待机。这才是应用内「回待机位」的唯一口径
   （自己 place 一下但不收状态的话，甩出/敲窗的 rAF 会继续把她拽走）。
   AI 窗开着时她正骑在抽屉边待命，这时候回角落会把停靠链路断掉 —— 如实说、
   但不演失败（这不是办砸，是场合不对）。 */
function corner() {
  if (G.pet.react && G.pet.react.panelOpen && G.pet.react.panelOpen()) {
    return done('窗还开着，我先守在这儿');
  }
  if (!G.pet.react || !G.pet.react.toIdle) return nope('状态机还没就绪');
  if (G.pet.menu && G.pet.menu.isOpen && G.pet.menu.isOpen()) G.pet.menu.close();
  if (G.pet.throw && G.pet.throw.isFlying && G.pet.throw.isFlying()) G.pet.throw.cancel();
  /* 远距离不再瞬移（12-10 用户定，管理面板「回角落」同一句命令）：
     走召唤那套「小小魔法」传送，落地由 land 摆好位置，再交给 toIdle(true) 收状态。
     近处返回 false，仍走原来的「一帧落位」——90px 也播 1.3 秒施法反而怪。 */
  if (G.pet.teleport && G.pet.teleport.toHome(function () {
    G.pet.motion.setFace(G.pet.motion.NATIVE_FACE);
    G.pet.react.toIdle(true);
  })) return done('路有点远，我传送回去');
  G.pet.react.toIdle(false);
  return done('回原位了');
}

/* 说法 → 执行。只认整词（正则那边已经锚了 ^…$），不做模糊匹配：
   吩咐框里一句话办错事，比落到模型多等两秒糟糕得多。

   CANON 是给模型那条路用的：pet.self 的 value 是英文枚举（见
   `app/core/pet_persona.py::SELF_ACTIONS`），翻成整词表里已有的说法再走同一个 MAP。
   执行逻辑仍然只有一份，这里只是别名，别往里加新行为。 */
const CANON = {
  quiet: '安静点', loud: '开开音效', still: '别动了', lively: '动起来',
  hide: '藏起来', show: '出来吧', bigger: '变大一点', smaller: '缩小一点',
  max: '最大', min: '最小', corner: '回原位',
};
const MAP = {
  安静点: quiet, 安静一点: quiet, 小声点: quiet, 别出声: quiet, 别响了: quiet,
  静音: quiet, 关掉音效: quiet, 别说话: quiet, 少说两句: quiet,
  开开音效: loud, 恢复音效: loud, 出点声: loud, 有点声音: loud,

  别动了: still, 别动: still, 不许动: still, 站着别动: still, 别乱动: still,
  别做小动作: still, 老实待着: still, 安分点: still,
  动起来: lively, 可以动了: lively, 别老待着: lively, 活跃一点: lively, 活泼点: lively,

  藏起来: hide, 隐藏: hide, 隐藏桌宠: hide, 躲起来: hide, 消失一下: hide, 藏一下: hide,
  出来吧: show, 出来: show, 显示出来: show, 现身: show, 别藏了: show,

  变大一点: bigger, 大一点: bigger, 变大: bigger, 放大: bigger,
  长大一点: bigger, 长胖点: bigger,
  最大: maxSize, 最大号: maxSize, 最大尺寸: maxSize, 放到最大: maxSize,
  调到最大: maxSize, 变到最大: maxSize, 改到最大: maxSize, 撑到最大: maxSize,
  缩小一点: smaller, 小一点: smaller, 缩小: smaller, 变小: smaller,
  最小: minSize, 最小号: minSize, 最小尺寸: minSize, 放到最小: minSize,
  调到最小: minSize, 变到最小: minSize, 改到最小: minSize, 缩到最小: minSize,

  回原位: corner, 回到原位: corner, 回角落: corner, 回到角落: corner,
  回老地方: corner, 回到老地方: corner, 回待机位: corner, 回到待机位: corner,
  回右边: corner, 回到右边: corner, 回来吧: corner,
};

function run(word) {
  const key = String(word == null ? '' : word).trim();
  const fn = MAP[key] || MAP[CANON[key.toLowerCase()]];
  if (!fn) return nope('这个吩咐我暂时办不到');
  try { return fn(); }
  catch (e) { return nope('执行出错：' + ((e && e.message) || e)); }
}

G.petself = { run, setSize, MAP, CANON };
})(window.Garden);
