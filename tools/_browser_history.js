/* 浏览历史的假环境冒烟：口径层（history-model.js）与记录侧（browser-history.js）。

   跑：node tools/_browser_history.js
   断言 20 条左右，覆盖：
   - 分组按本地日期、组内倒序、搜索词过滤；
   - 加载中的标签不记、内部页 / about: 不记；
   - 地址在 1 秒驻留期内再变，前一条作废（重定向 / SPA 连跳的核心防线）；
   - 搜索词立即记、网址输入不误记成搜索；
   - 面板动作（open / search / remove / clear）转成 hostGo / API 调用。
*/
'use strict';
const assert = require('assert');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const calls = { add: [], get: 0, remove: [], clear: [], go: [], pushes: [] };
let openedFlag = null;

global.window = {
  Garden: {
    /* 与 web/js/api.js 的真实形状一致：G.api 是模块，里面再挂一个 api 门面 */
    api: {
      api: {
        browserHistoryAdd: (params) => { calls.add.push(params); return Promise.resolve({ ok: true }); },
        browserHistoryGet: () => { calls.get += 1; return Promise.resolve({ entries: [], total: 0, limits: { days: 30, max: 200 } }); },
        browserHistoryRemove: (id) => { calls.remove.push(id); return Promise.resolve({ removed: true }); },
        browserHistoryClear: (range) => { calls.clear.push(range); return Promise.resolve({ removed: 0 }); },
      },
    },
    ui: { toast: () => {} },
  },
  hostHistory: (on, data) => { openedFlag = on; calls.pushes.push({ on: on, data: data }); },
  hostGo: (url) => { calls.go.push(url); },
};
global.location = { origin: 'http://127.0.0.1:8866' };

require(path.join(ROOT, 'web/js/bm/history-model.js'));
require(path.join(ROOT, 'web/js/components/browser-history.js'));

const M = window.DGhistory.model;
const H = window.Garden.browserhistory;
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

/* ---------- 口径层 ---------- */

const now = new Date(2026, 11, 2, 15, 0, 0).getTime();
const yesterday = new Date(2026, 11, 1, 9, 30, 0).getTime();
const older = new Date(2026, 10, 28, 20, 0, 0).getTime();
const items = [
  { id: 'h1', kind: 'page', title: '今天看的', url: 'https://a.example.com/x', host: 'a.example.com', last: now, visits: 3 },
  { id: 'h2', kind: 'search', query: '重庆 天气', last: now - 3600000, visits: 2 },
  { id: 'h3', kind: 'page', title: '昨天的', url: 'https://b.example.com/', host: 'b.example.com', last: yesterday, visits: 1 },
  { id: 'h4', kind: 'page', title: '上周的', url: 'https://c.example.com/', host: 'c.example.com', last: older, visits: 1 },
];

const groups = M.groups(items, now);
assert.strictEqual(groups.length, 3, '应分成 今天 / 昨天 / 更早 三组');
assert.strictEqual(groups[0].label, '今天');
assert.strictEqual(groups[1].label, '昨天');
assert.strictEqual(groups[0].items.length, 2, '今天两条（网页 + 搜索词）');
assert.strictEqual(groups[2].items[0].title, '上周的');

assert.strictEqual(M.filterItems(items, '重庆').length, 1, '搜索词可被关键词命中');
assert.strictEqual(M.filterItems(items, 'b.example').length, 1, '域名可被命中');
assert.strictEqual(M.filterItems(items, '  ').length, 4, '空搜索回全部');
assert.strictEqual(M.titleOf(items[1]), '重庆 天气');
assert.strictEqual(M.metaOf(items[1]), '搜索 · 2 次');
assert.ok(M.fmtTime(now).match(/^\d{2}:\d{2}$/), '时间格为 HH:MM');
assert.ok(M.emptyText({ days: 30, max: 200 }).indexOf('30 天') >= 0);

/* ---------- 记录侧 ---------- */

(async () => {
  /* 加载中：不排定时器 */
  H.observe({ tabs: [{ id: 1, url: 'https://a.example.com/', name: 'A' }], loading: [1] });
  await sleep(1100);
  assert.strictEqual(calls.add.length, 0, '加载中的标签不该被记');

  /* 加载完成：驻留 1 秒后记一条 page */
  H.observe({ tabs: [{ id: 1, url: 'https://a.example.com/', name: 'A' }], loading: [] });
  await sleep(1100);
  assert.strictEqual(calls.add.length, 1, '加载完成后应记一条');
  assert.strictEqual(calls.add[0].kind, 'page');
  assert.strictEqual(calls.add[0].url, 'https://a.example.com/');
  assert.strictEqual(calls.add[0].typed, false, '没手敲过就不是 typed');

  /* 同一个地址再来一次状态推送：不重复记 */
  H.observe({ tabs: [{ id: 1, url: 'https://a.example.com/', name: 'A' }], loading: [] });
  await sleep(1100);
  assert.strictEqual(calls.add.length, 1, '同一地址不该记第二次');

  /* 地址在驻留期内先变：前一条作废，只记最后落地的 */
  calls.add.length = 0;
  H.observe({ tabs: [{ id: 2, url: 'https://one.example.com/', name: 'One' }], loading: [] });
  await sleep(200);
  H.observe({ tabs: [{ id: 2, url: 'https://two.example.com/', name: 'Two' }], loading: [] });
  await sleep(1100);
  assert.strictEqual(calls.add.length, 1, '跳转中的中间地址应该被丢弃');
  assert.strictEqual(calls.add[0].url, 'https://two.example.com/');

  /* 内部页 / about: 不记 */
  calls.add.length = 0;
  H.observe({ tabs: [
    { id: 3, url: 'http://127.0.0.1:8866/preview?p=x', name: '预览' },
    { id: 4, url: 'about:blank', name: '空白' },
  ], loading: [] });
  await sleep(1100);
  assert.strictEqual(calls.add.length, 0, '内部页与 about: 不该进历史');

  /* 搜索词立刻记；看起来像网址的输入不记成搜索 */
  calls.add.length = 0;
  H.noteInput('重庆 天气');
  assert.strictEqual(calls.add.length, 1, '搜索词应立刻记');
  assert.strictEqual(calls.add[0].kind, 'search');
  H.noteInput('b.example.com');
  assert.strictEqual(calls.add.length, 1, '网址输入不该记成搜索词');

  /* 手敲落地：typed = true，并带 input 供输入历史 */
  calls.add.length = 0;
  H.noteInput('b.example.com');
  H.observe({ tabs: [{ id: 5, url: 'https://b.example.com/', name: 'B' }], loading: [] });
  await sleep(1100);
  assert.strictEqual(calls.add[0].typed, true, '手敲的地址应标 typed');
  assert.strictEqual(calls.add[0].input, 'b.example.com');

  /* 面板动作 */
  H.open();
  assert.strictEqual(openedFlag, true, 'open 应通知宿主亮面板');
  H.onHostAction(JSON.stringify({ act: 'search', query: '重庆 天气' }));
  assert.deepStrictEqual(calls.go, ['重庆 天气'], '搜索条目应回原关键词走搜索');
  H.onHostAction(JSON.stringify({ act: 'open', url: 'https://c.example.com/' }));
  assert.strictEqual(calls.go[1], 'https://c.example.com/');
  H.onHostAction(JSON.stringify({ act: 'remove', id: 'h1' }));
  await sleep(80);
  assert.deepStrictEqual(calls.remove, ['h1']);
  H.onHostAction(JSON.stringify({ act: 'clear', range: 'week' }));
  await sleep(80);
  assert.deepStrictEqual(calls.clear, ['week']);
  H.onHostAction(JSON.stringify({ act: 'close' }));
  assert.strictEqual(H.isOpen(), false, '面板发 close 只对齐状态');

  console.log('browser history: 全部断言通过');
})().catch((err) => {
  console.error(err && err.stack || err);
  process.exit(1);
});
