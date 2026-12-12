/* 桌宠 · 参数层 —— 设置 → 桌宠 分页怎么落到运行时
   出厂默认（帧号标定、手感参数）在 pet-timing.js，那是纯常量、带取证出处；
   这里只放「用户改过什么」，以及改完怎么生效：
     · 读库：复用 app-shell 的 loadSettings()（一次请求，两个消费者）；
     · 生效：enabled/sfx 音量在这里直接改 DOM / 音频；手感类（互动时长、随机动作间隔、
       工作态开关）各模块读 G.pet.prefs.get()，不复制值；
     · 写库：settings_set 的 `pet` 键，后端 settings_service.PET_DEFAULTS 与这里
       的 DEFAULTS 一一对应，范围改了要两边一起改。
   花瓣动作注册表 G.pet.petals 也挂在这里：它是「可绑定到槽位的动作」清单，
   与绑定值 petals 同源；菜单只按 id 取形状、按 id 调 run，不认识任何具体扩展。

   存储走库不走 localStorage 的原因：python.exe 手跑与 pythonw.exe 快捷方式是
   两份 WebView2 profile，localStorage 会分裂（「设置怎么没了」的旧坑），库不会。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

/* 与后端 PET_DEFAULTS / settings-pet.js 控件范围一致 */
const DEFAULTS = {
  enabled: true,        // 显示桌宠（关掉 = 整个隐藏，可随时找回）
  sfx: true,            // 点击音效
  volume: 70,           // 音量 0–100（后端校验范围，前端除回 0–1）
  react_len: 'long',    // 单击互动时长：short≈3s / normal≈6s / long≈9s（=现状）
  idle_rotate: true,    // 待机自主动作（掷骰链 + 睡眠 / 切回张望；关掉只保留基础呼吸待机）
  rotate_sec: 40,       // 待机小动作密度（反推概率：10s≈原版 40%，越大越稀）
  size: 100,            // 桌宠显示尺寸（百分比 50–150，100=原始 52×66 盒子）
  work: true,           // AI 忙时是否变工作态
  perch: true,          // 工作让位：写正文 / 操作画布时她去左栏，空闲时自由游荡
  quick_nodes: [],      // 快速跳转节点 id（有序，拖拽调序；有效性由树判断）
  petals: ['music', 'quick', 'star'],  // 三个可自定义花瓣槽位（固定三瓣不写在这里）
};

const QUICK_MAX = 50;   // 与后端 settings_service.PET_QUICK_MAX 一致

const REACT_FACTOR = { short: 0.34, normal: 0.68, long: 1 };  // × CLICK_END 收尾帧

/* ---------------- 花瓣注册表（G.pet.petals）----------------
   核心只按 id 办事：菜单按 id 取 label / d / c、按 id 调 run()，不出现任何扩展名。
   固定三瓣与 quick 在核心注册；外部扩展自己 register，摘掉脚本就少一个动作。
   star（收藏）是历史遗留的展示形状：只有图标没有 run，不进注册表，
   所以设置里不会把它列成可选项，但默认槽位仍绑定它（菜单照常画这一瓣）。 */
const FIXED_PETALS = ['chat', 'manage', 'setting'];
const SLOT_COUNT = 3;
const PETAL_ID_RE = /^[A-Za-z0-9_-]{1,32}$/;
const REG = new Map();
const LEGACY_SHAPES = {
  star: { id: 'star', label: '收藏', d: 'M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6-5.4-3-5.4 3 1.2-6-4.5-4.2 6.1-.7z' },
};
const petalWatchers = [];
let petalSig = '';

function petalChange() {
  for (const fn of petalWatchers.slice()) {
    try { fn(); } catch (e) { /* 一个监听者炸了不影响菜单重画 */ }
  }
}
function register(def) {
  if (!def || typeof def.id !== 'string' || !PETAL_ID_RE.test(def.id)) return false;
  REG.set(def.id, def);
  petalChange();
  return true;
}
function petalShape(id) { return REG.get(id) || LEGACY_SHAPES[id] || null; }
function petalList() { return Array.from(REG.values()); }
function petalIds() {
  const bound = (Array.isArray(P.petals) ? P.petals : DEFAULTS.petals).slice(0, SLOT_COUNT);
  return FIXED_PETALS.concat(bound);
}
function runPetal(id) {
  const def = REG.get(id);
  if (!def || typeof def.run !== 'function') return false;
  try { def.run(); } catch (e) { G.pet.log('✿ 花瓣 ' + id + ' 执行失败：' + (e && e.message || e)); }
  return true;
}
function onPetalChange(fn) { petalWatchers.push(fn); }

register({ id: 'chat', label: '吩咐', d: 'M21 12a8 8 0 0 1-8 8H7l-4 3v-4.4A8 8 0 1 1 21 12z',
  run: function () { if (G.pet.order && G.pet.order.open) G.pet.order.open(); else G.pet.say('吩咐还没就绪', 1100); } });
register({ id: 'manage', label: '管理', d: 'M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zm8-3.5l-2-.5a6 6 0 0 0-.7-1.7l1-1.8-1.6-1.6-1.8 1a6 6 0 0 0-1.7-.7L13 4h-2l-.5 2.2a6 6 0 0 0-1.7.7l-1.8-1-1.6 1.6 1 1.8a6 6 0 0 0-.7 1.7L4 11v2l2.2.5a6 6 0 0 0 .7 1.7l-1 1.8 1.6 1.6 1.8-1a6 6 0 0 0 1.7.7L11 20h2l.5-2.2a6 6 0 0 0 1.7-.7l1.8 1 1.6-1.6-1-1.8a6 6 0 0 0 .7-1.7L20 13v-2z',
  run: function () { if (G.pet.manage && G.pet.manage.open) G.pet.manage.open(); else G.pet.say('管理还没就绪', 1100); } });
register({ id: 'quick', label: '快速跳转', d: 'M6 3h12a1 1 0 0 1 1 1v17l-7-4-7 4V4a1 1 0 0 1 1-1z',
  run: function () { if (G.pet.quick && G.pet.quick.open) G.pet.quick.open(); else G.pet.say('快速跳转还没就绪', 1100); } });
register({ id: 'setting', label: '设置', d: 'M4 7h9M17 7h3M4 17h3M11 17h9', c: '<circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  run: function () { if (G.settings && G.settings.open) G.settings.open('pet'); else G.pet.say('设置还没就绪', 1100); } });

G.pet.petals = {
  register, FIXED: FIXED_PETALS, SLOT_COUNT,
  list: petalList, shape: petalShape, run: runPetal, ids: petalIds, onChange: onPetalChange,
};

let P = Object.assign({}, DEFAULTS);
let readyPromise = null;
const listeners = [];

function get() { return P; }

function clamp(patch) {
  const out = {};
  for (const key of Object.keys(patch)) {
    if (!(key in DEFAULTS)) continue;
    const val = patch[key];
    if (key === 'volume') out[key] = Math.min(100, Math.max(0, Math.round(Number(val) || 0)));
    else if (key === 'rotate_sec') out[key] = Math.min(180, Math.max(10, Math.round(Number(val) || 40)));
    else if (key === 'size') out[key] = Math.min(150, Math.max(50, Math.round(Number(val) || 100)));
    else if (key === 'react_len') out[key] = REACT_FACTOR[val] ? val : 'long';
    else if (key === 'quick_nodes') {
      // 正整数、去重、保序、夹上限（与后端 _pet_quick_nodes 同口径）
      const ids = [];
      if (Array.isArray(val)) {
        for (const id of val) {
          if (Number.isInteger(id) && id > 0 && ids.indexOf(id) < 0) ids.push(id);
        }
      }
      out[key] = ids.slice(0, QUICK_MAX);
    }
    else if (key === 'petals') {
      // 三个槽位、每个是 id 字符串（空串 = 空槽）；与后端 _pet_petals 同口径。
      const slots = [];
      const raw = Array.isArray(val) ? val.slice(0, SLOT_COUNT) : DEFAULTS.petals;
      for (const id of raw) slots.push(typeof id === 'string' && PETAL_ID_RE.test(id) ? id : '');
      while (slots.length < SLOT_COUNT) slots.push('');
      out[key] = slots;
    }
    else out[key] = !!val;
  }
  return out;
}

function onChange(fn) { listeners.push(fn); }

function emit() {
  for (const fn of listeners.slice()) {
    try { fn(P); } catch (e) { /* 一个监听者炸了别拖累其它 */ }
  }
  /* 花瓣槽位变了要重画花盘：注册新动作也让菜单重取一次形状 */
  const sig = petalIds().join('|');
  if (sig !== petalSig) { petalSig = sig; petalChange(); }
}

function merge(stored) {
  const src = (stored && typeof stored === 'object') ? stored : {};
  P = Object.assign({}, DEFAULTS);
  for (const key of Object.keys(DEFAULTS)) {
    // 库里的花瓣值也过一遍夹取，脏数据不该让菜单长出奇怪的东西
    if (src[key] !== undefined) {
      P[key] = key === 'petals' ? clamp({ petals: src[key] }).petals : src[key];
    }
  }
}

/* 立刻可见的三项：显隐、音量、尺寸。其余（互动时长/轮换/工作态）是「用时才读」 */
function apply() {
  const el = G.pet.el && G.pet.el();
  if (el) el.classList.toggle('is-off', !P.enabled);
  if (G.pet.motion && G.pet.motion.setSfx) {
    G.pet.motion.setSfx(P.sfx ? P.volume / 100 : 0);
  }
  if (G.pet.setScale) G.pet.setScale(P.size);   // 等比缩放 + 重算贴边；pet 未挂载时只存值
}

function load() {
  if (readyPromise) return readyPromise;
  const stored = (G.shell && G.shell.loadSettings)
    ? G.shell.loadSettings()
    : Promise.resolve({});
  readyPromise = Promise.resolve(stored)
    .then((data) => {
      merge(data && data.pet);
      apply();
      emit();
      G.pet.log('桌宠设置已载入：' + JSON.stringify(P));
      return P;
    })
    .catch((e) => {
      G.pet.log('桌宠设置读取失败，先用默认值：' + (e && e.message || e));
      return P;
    });
  return readyPromise;
}

/* 改值：本地先生效（不等网络），写库失败只报错不回滚 —— 下次启动会读回旧值 */
function set(patch) {
  const clean = clamp(patch);
  if (!Object.keys(clean).length) return Promise.resolve(P);
  P = Object.assign({}, P, clean);
  apply();
  emit();
  if (!(G.api && G.api.api && G.api.api.settingsSet)) return Promise.resolve(P);
  return G.api.api.settingsSet({ pet: P })
    .then(() => P)
    .catch((e) => {
      if (G.ui && G.ui.toast) G.ui.toast('桌宠设置保存失败：' + (e && e.message || e));
      throw e;
    });
}

function reset() { return set(Object.assign({}, DEFAULTS)); }

/* 单击互动播到哪一帧收尾：pet-react 的 toReact 用，替代裸读 CLICK_END */
function reactEnd(base) { return Math.round(base * (REACT_FACTOR[P.react_len] || 1)); }

G.pet.prefs = { DEFAULTS, QUICK_MAX, get, set, reset, load, ready: load, onChange, reactEnd };

})(window.Garden);
