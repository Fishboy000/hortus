window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 桌宠「焦点」：最近几轮她在替哪个域干活（11-25）。

   为什么需要：一句裸「收藏」同时属于音乐（收藏当前这首）和界面（侧栏收藏页），
   裸「静音」同时属于音乐和桌宠音效。以前靠各域自己的整句规则抢，谁排在前面谁赢，
   跟用户当下在干什么无关。焦点把「最近在使唤谁」记下来，歧义时归最近那个域。

   口径（用户 11-25 拍板）：近 3 轮 + 5 分钟双阈值，任一过期就回落；只算桌宠自己
   执行过的 op，不接界面点击（那要改音乐卡和 shell，会和并行窗口冲突）。
   没有焦点、或焦点域不认这句裸词，一律退回原来的规则顺序，行为零变化。

   核心只提供记账和裁决机制；每个域自己 register 认哪些裸词，音乐那张表在
   ext/music/pet-bridge.js，此处只放核心自带的 ui / pet.self 两域。 */

const KEEP = 3;              // 近几轮
const TTL = 5 * 60 * 1000;   // 5 分钟
const MERGE_MS = 1000;       // 同一轮里连着 dispatch 多个 op 只算一笔

let recent = [];             // [{domain, at}]
const table = {};            // domain -> [{re, act}]

/* 裸词才进裁决：允许几个语气尾巴，但不许带限定词。
   「收藏这首歌」「切到收藏」「桌宠静音」都被这句挡在外面，走各自的明确规则。 */
const T = '(?:吧|呀|啊|嘛|呗|了|一下)?[。！!～~\\s]*';
const bare = (body) => new RegExp('^(?:' + body + ')' + T + '$');

function register(domain, terms) {
  if (!domain || !Array.isArray(terms)) return;
  const rows = table[domain] || (table[domain] = []);
  terms.forEach(function (t) {
    if (t && t.re) rows.push(t);
  });
}

function domainOf(op) {
  const name = String(op || '');
  if (name.indexOf('music.') === 0) return 'music';
  if (name.indexOf('ui.') === 0) return 'ui';
  if (name === 'pet.self') return 'self';
  return '';
}

function note(op) {
  const domain = domainOf(op);
  if (!domain) return;
  const now = Date.now();
  const last = recent[recent.length - 1];
  if (last && last.domain === domain && now - last.at < MERGE_MS) {
    last.at = now;
    return;
  }
  recent.push({ domain: domain, at: now });
  if (recent.length > KEEP) recent.shift();
}

function active() {
  const now = Date.now();
  const live = recent.filter(function (r) { return now - r.at < TTL; });
  if (live.length !== recent.length) recent = live;
  if (!recent.length) return null;
  /* 一笔就是一个最近的动作；同域的相邻两笔只在 1 秒内合并（同一轮里连着
     dispatch 多个 op）。平手时取最近一笔的域，不按计数硬判。 */
  let best = null, bestAt = -1;
  recent.forEach(function (r, i) {
    /* >= 而非 >：同一毫秒连续记的两笔，以后一笔为准（它就是更晚的动作）。 */
    if (r.at >= bestAt) { best = r.domain; bestAt = r.at; }
  });
  return best;
}

function state() {
  const domain = active();
  if (!domain) return null;
  const last = recent[recent.length - 1];
  return { domain: domain, turns: recent.length, ageMs: Date.now() - last.at };
}

function resolve(q) {
  const domain = active();
  if (!domain || !table[domain]) return null;
  const line = String(q || '').trim();
  for (const term of table[domain]) {
    if (!term.re.test(line)) continue;
    const act = term.act;
    return act.value === undefined ? { op: act.op } : { op: act.op, value: act.value };
  }
  return null;
}

function clear() { recent = []; }

/* 核心自带的两域。音乐那域由 pet-bridge.js 自己注册，核心不写 music.*。 */
register('ui', [
  { re: bare('收藏|我的收藏|收藏一下|收藏起来'), act: { op: 'ui.sideView', value: 'fav' } },
  { re: bare('关掉|关闭|停掉|关了'), act: { op: 'ui.close' } },
  { re: bare('回来|回来吧'), act: { op: 'ui.back' } }
]);
register('self', [
  { re: bare('静音|安静点|小声点|别出声|别响了'), act: { op: 'pet.self', value: '安静点' } },
  { re: bare('声音小点|音量小点|声音小|音量小'), act: { op: 'pet.self', value: '安静点' } },
  { re: bare('声音大点|音量大点|声音大|音量大'), act: { op: 'pet.self', value: '开开音效' } },
  { re: bare('回来|回来吧|回原位'), act: { op: 'pet.self', value: '回原位' } }
]);

G.petfocus = { register, note, active, state, resolve, clear,
  KEEP: KEEP, TTL: TTL, domainOf: domainOf };
})(window.Garden);
