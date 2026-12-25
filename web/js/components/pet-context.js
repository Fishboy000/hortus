/* 桌宠 · 语境加权（点子池 #1，用户 23:58 点单）
   A 层：**不改事件结构，只改「选段概率」**。动作池里有一半自带强语义
   （中秋吃月饼 / 端午吃粽子 / 晨间刷牙 / 深夜打瞌睡），原来全按同一概率随机播，
   于是她会在十一月吃月饼、下午三点刷牙。

   这张表只做一件事：
     命中当前日期 / 小时 → 权重 × w
     明确不合时令（如十月的粽子）→ 压到 off（不登记的就是 1）
   选段时按权重抽样（`pickAct`）。**掷骰链一行没改**，所以总触发率不变 ——
   改的只是「这次刷出来的是哪一段」，不会让动作变多。

   农历节日的公历窗口是近似值（真节气会飘 ±1 天），对观感没有影响，
   所以不引农历库、不联网查表：宁可粗一档，也不要为了两天误差加依赖。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

/* 春节档：腊月廿三之后到正月十五（公历 1/20 ~ 2/20 覆盖绝大多数年份） */
function spring(o) { return (o.m === 1 && o.d >= 20) || (o.m === 2 && o.d <= 20); }
/* 深夜：23 点到次日 6 点 */
function night(o) { return o.h >= 23 || o.h < 6; }

const RULES = [
  /* —— 农历节日 —— */
  { key: '中秋赏月吃月饼', hit: (o) => (o.m === 9 && o.d >= 10) || (o.m === 10 && o.d <= 8), w: 8, off: 0.15 },
  { key: '吃粽子', hit: (o) => o.m === 6, w: 6, off: 0.2 },
  { key: '吃青团', hit: (o) => o.m === 4 && o.d <= 15, w: 6, off: 0.2 },
  { key: '穿针乞巧', hit: (o) => o.m === 8, w: 6, off: 0.2 },
  { key: '吃重阳糕', hit: (o) => o.m === 10, w: 6, off: 0.2 },
  { key: '插茱萸赏菊', hit: (o) => o.m === 10, w: 6, off: 0.2 },
  { key: '吃腊八粥', hit: (o) => o.m === 1 && o.d <= 20, w: 6, off: 0.2 },
  { key: '吃汤圆', hit: (o) => o.m === 2 && o.d <= 20, w: 5, off: 0.25 },
  { key: '吃饺子', hit: (o) => (o.m === 12 && o.d >= 15) || (o.m === 1 && o.d <= 10), w: 5, off: 0.3 },
  { key: '讨糖南瓜灯', hit: (o) => o.m === 10 && o.d >= 20, w: 7, off: 0.15 },
  { key: '装点圣诞树', hit: (o) => o.m === 12 && o.d >= 10, w: 7, off: 0.15 },
  { key: '拆礼物', hit: (o) => (o.m === 12 && o.d >= 24) || (o.m === 1 && o.d <= 5), w: 6, off: 0.2 },
  { key: '放河灯', hit: (o) => o.m === 8, w: 5, off: 0.2 },
  { key: '放孔明灯', hit: (o) => o.m === 2 && o.d <= 20, w: 5, off: 0.2 },
  /* —— 春节档 —— */
  { key: '写福字', hit: spring, w: 7, off: 0.15 },
  { key: '收红包', hit: spring, w: 7, off: 0.15 },
  { key: '舞狮头', hit: spring, w: 6, off: 0.15 },
  { key: '吃年糕', hit: spring, w: 6, off: 0.25 },
  { key: '放烟花', hit: spring, w: 6, off: 0.2 },
  /* —— 季节 —— */
  { key: '摇扇纳凉', hit: (o) => o.m >= 6 && o.m <= 8, w: 4, off: 0.15 },
  { key: '玩水枪', hit: (o) => o.m >= 6 && o.m <= 8, w: 3, off: 0.2 },
  { key: '吃西瓜', hit: (o) => o.m >= 6 && o.m <= 8, w: 3, off: 0.25 },
  { key: '堆雪人', hit: (o) => o.m === 12 || o.m <= 2, w: 4, off: 0.15 },
  { key: '涮火锅', hit: (o) => o.m === 12 || o.m <= 2, w: 3, off: 0.25 },
  { key: '吃糖葫芦', hit: (o) => o.m === 12 || o.m <= 2, w: 3, off: 0.25 },
  { key: '放风筝', hit: (o) => o.m >= 3 && o.m <= 5, w: 3, off: 0.2 },
  /* 荡秋千（12-23）：从随机池移出 → pet-swing.js 靠近顶部才虚拟入池，权重在 pet-timing::SWING */
  { key: '吃大闸蟹', hit: (o) => o.m >= 9 && o.m <= 11, w: 3, off: 0.25 },
  /* —— 钟点 —— */
  { key: '晨间刷牙', hit: (o) => o.h >= 6 && o.h < 9, w: 6, off: 0.1 },
  { key: '吃早餐', hit: (o) => o.h >= 6 && o.h < 9, w: 5, off: 0.12 },
  { key: '吃午餐', hit: (o) => o.h >= 11 && o.h < 13, w: 5, off: 0.12 },
  { key: '吃晚餐', hit: (o) => o.h >= 17 && o.h < 20, w: 5, off: 0.12 },
  { key: '哈欠连天', hit: night, w: 6, off: 0.15 },
  { key: '打瞌睡被惊醒', hit: night, w: 6, off: 0.15 },
  { key: '原地小憩沉眠', hit: night, w: 5, off: 0.25 },
];

const BY_KEY = {};
for (let i = 0; i < RULES.length; i++) BY_KEY[RULES[i].key] = RULES[i];

/* 扩展加权（12-22，音乐扩展用）：fn(key, o) 返回倍率（1 = 不变）。
   语境权重 × 扩展倍率 = 最终权重；没有扩展注册时行为与旧版完全一致。
   回调由调用方自己保证只在需要时返回 >1（如「音乐真的在播」才加权）。 */
const BOOSTS = [];
function addBoost(fn) { if (typeof fn === 'function') BOOSTS.push(fn); }
function boostOf(key, o) {
  let m = 1;
  for (let i = 0; i < BOOSTS.length; i++) {
    const v = Number(BOOSTS[i](key, o));
    if (isFinite(v) && v > 0) m *= v;
  }
  return m;
}

let lastPick = null;
let lastStamp = null;

/* 取一次「现在」：日期 + 小时。整轮选段只取一次，避免跨零点前后半程换表。 */
function stamp(now) {
  const d = now || new Date();
  return { m: d.getMonth() + 1, d: d.getDate(), h: d.getHours() };
}

function weightOf(key, o) {
  const r = BY_KEY[key];
  if (!r) return 1;                        // 没登记的段：原样权重
  return r.hit(o) ? r.w : (r.off === undefined ? 1 : r.off);
}

/* 加权抽样：先把 exclude（上一段）滤掉，再按权重走一轮。
   与 pet-react::pickExclude 同口径，但概率不是均分 —— 这就是本文件的全部作用。 */
function pickAct(pool, last) {
  const o = stamp();
  const keys = [], ws = [];
  let total = 0;
  for (let i = 0; i < pool.length; i++) {
    const k = pool[i];
    if (k === last && pool.length > 1) continue;
    const w = weightOf(k, o) * boostOf(k, o);
    if (w <= 0) continue;
    keys.push(k);
    ws.push(w);
    total += w;
  }
  if (!keys.length) return last;
  let x = Math.random() * total;
  let idx = keys.length - 1;
  for (let i = 0; i < keys.length; i++) {
    x -= ws[i];
    if (x <= 0) { idx = i; break; }
  }
  lastStamp = o;
  lastPick = { key: keys[idx], w: Math.round(ws[idx] * 100) / 100, total: Math.round(total * 100) / 100 };
  return keys[idx];
}

/* 给日志用：这次为什么是它 */
function describe() {
  if (!lastPick) return '';
  const o = lastStamp || { m: 0, d: 0, h: 0 };
  return lastPick.key + '（w=' + lastPick.w + '，' + o.m + '/' + o.d + ' ' + o.h + '时）';
}

G.pet.context = {
  RULES, weightOf, pickAct, describe, addBoost,
  /* 给探针：传一个假日期就能验权重表，不用等真到中秋 */
  _stamp: stamp,
  _pick: function (pool, at) {
    const o = at || stamp();
    return pool.map(function (k) { return { key: k, w: weightOf(k, o) }; });
  },
};

})(window.Garden);
