window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 桌宠「扩展能力」的通用接线（11-25）：核心只认 G.petcaps 里注册的能力对象，
   不写死音乐、不 import 任何扩展逻辑。能力对象可以提供 match / candidates /
   EXEC / hint / state / paramKey；没有能力时下面三个函数都退化成原样转发。

   放独立文件是为了守住 pet-order.js 的 400 行红线，也让以后第二个扩展不必再改
   吩咐框本体。paramKey 决定往 pet_chat_start 里塞哪组布尔 + 环境字段（当前是 music）。 */

function all() {
  if (!G.petcaps) return [];
  return Object.keys(G.petcaps).map(function (k) { return G.petcaps[k]; });
}

function has(obj, key) {
  return Object.prototype.hasOwnProperty.call(obj, key);
}

/* 执行成功记一笔焦点（11-25）：只记「桌宠自己办成的那个域」，不接界面点击。
   Promise 的异步结果不在这里等——记在派发时刻就够表达「用户刚使唤了谁」。 */
function noteFocus(op) {
  if (G.petfocus && G.petfocus.note) G.petfocus.note(op);
}

/* 扩展执行器优先；抛错只给一句回执，不让气泡整块崩掉。 */
function dispatch(op, arg, fallback) {
  const caps = all();
  for (const cap of caps) {
    if (!cap.EXEC || !has(cap.EXEC, op)) continue;
    noteFocus(op);
    try { return cap.EXEC[op](arg); }
    catch (e) { return { ok: false, text: '扩展动作出了点小状况' }; }
  }
  noteFocus(op);
  return fallback(op, arg);
}

/* 扩展的明确规则 → 焦点歧义裁决 → 核心 RULES → 模型复判。
   焦点插在核心 RULES 前面，是因为「收藏」这类裸词原本会被核心抢走；
   但只在焦点域确实认这句裸词时才改判，其余情况一律退回原顺序。 */
function match(q, coreMatch) {
  const caps = all();
  let hit = null;
  for (const cap of caps) {
    if (!cap.match) continue;
    hit = cap.match(q);
    if (hit) break;
  }
  if (!hit && G.petfocus && G.petfocus.resolve) hit = G.petfocus.resolve(q);
  if (!hit) hit = coreMatch(q);
  if (hit) return { hit: hit, mctx: null };
  for (const cap of caps) {
    if (!cap.candidates) continue;
    const mctx = cap.candidates(q);
    if (mctx) {
      mctx.paramKey = cap.paramKey || 'music';
      return { hit: null, mctx: mctx };
    }
  }
  return { hit: null, mctx: null };
}

/* 只塞布尔与环境信息；op 名与白名单永远不从前端来。 */
function decorate(q, params, mctx) {
  for (const cap of all()) {
    const key = cap.paramKey || 'music';
    /* 有候选就一定要注入：歌名可能只是「夜曲」两个字，HINT 没命中也不能
       把本地筛好的候选丢掉，否则模型这轮既没提示词也没白名单。 */
    const wanted = (cap.hint && cap.hint(q)) || (mctx && mctx.paramKey === key);
    if (!wanted) continue;
    params[key] = true;
    const st = cap.state && cap.state();
    if (st) params[key + '_state'] = st;
    /* 焦点只给当前这个域：模型收到 turns / ageMs，知道「最近几轮都在弄它」。 */
    if (G.petfocus && G.petfocus.state) {
      const focus = G.petfocus.state();
      if (focus && focus.domain === key) {
        params[key + '_focus'] = { turns: focus.turns, ageMs: focus.ageMs };
      }
    }
    if (mctx && mctx.paramKey === key) {
      params[key + '_candidates'] = (mctx.names || []).slice(0, 6);
      params[key + '_kind'] = mctx.kind;
      if (mctx.fragment) params[key + '_fragment'] = mctx.fragment;
    }
  }
  return params;
}

G.petcapbridge = { dispatch: dispatch, match: match, decorate: decorate };
})(window.Garden);
