// 工具栏「收藏夹」应用页侧的契约测试（面板本身画在网页里，见 _bm_panel_probe.py）。
//
// 这里只钉「数据怎么推下去、动作怎么执行」：
//   A. open → hostBm(true, 骨架) + 读完数据再推一份带 items/groups 的
//   B. close → hostBm(false)
//   C. 面板动作 onHostAction：move / remove / update / group_add 的 payload 走地址口径
//   D. 写完必须重读（再推一次数据）并拉平星标缓存
//   E. saving 闸门：写请求挂着时，连点不重发
//   F. 网页导航后 onHostGone 复位；没有宿主桥时只 toast、不静默
//   G. model 纯口径顺带钉一遍（分组名单 / 作用域回落 / urlsOf 地址换算）
//
// 用法：node tools/_browser_bm.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const SRC = [
  'web/js/bm/model.js',
  'web/js/components/browser-bm.js',
].map((rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8')).join('\n');

const ITEMS = [
  { id: 'b1', name: 'MDN', url: 'https://developer.mozilla.org/docs', group: '前端', at: 300 },
  { id: 'b2', name: 'React', url: 'https://react.dev/', group: '前端', at: 200 },
  { id: 'b3', name: '菜谱', url: 'https://cook.example.com/a', group: '生活', at: 100 },
  { id: 'b4', name: '旧站', url: 'https://old.example.com/', group: '', at: 400 },
];
const GROUPS = ['前端', '生活'];

function makeWorld(opts) {
  const opt = opts || {};
  const state = {
    bookmarks: JSON.parse(JSON.stringify(opt.items || ITEMS)),
    groups: (opt.groups || GROUPS).slice(),
  };
  const hold = {};                 // hold.write = true → 写请求挂着
  const batchCalls = [];
  const updateCalls = [];
  const pushes = [];               // hostBm(on, data) 记录
  const opens = [];                // hostOpen(url) 记录
  const toasts = [];
  let favRefreshed = 0;
  const timers = [];

  const api = {
    startpageBookmarks: () => Promise.resolve({
      bookmarkRows: JSON.parse(JSON.stringify(state.bookmarks)),
      groups: state.groups.slice(),
    }),
    startpageBookmarkBatch: (params) => {
      batchCalls.push(params);
      if (hold.write) return new Promise(() => {});
      applyBatch(params);
      return Promise.resolve({});
    },
    startpageBookmarkUpdate: (url, patch) => {
      updateCalls.push({ url, patch });
      if (hold.write) return new Promise(() => {});
      const row = state.bookmarks.find((b) => b.url === url);
      if (row) {
        if (patch.name) row.name = patch.name;
        if ('group' in patch) row.group = patch.group;
      }
      return Promise.resolve({ updated: true });
    },
  };

  function applyBatch(p) {
    const urls = new Set(p.urls || []);
    if (p.op === 'move') {
      state.bookmarks.forEach((b) => { if (urls.has(b.url)) b.group = p.group || ''; });
    } else if (p.op === 'remove') {
      state.bookmarks = state.bookmarks.filter((b) => !urls.has(b.url));
    } else if (p.op === 'group_add' && state.groups.indexOf(p.group) < 0) {
      state.groups.push(p.group);
    }
  }

  const Garden = {
    api: { api },
    ui: {
      toast(t, bad) { toasts.push([t, !!bad]); },
    },
    browserfav: { refresh() { favRefreshed += 1; } },
  };

  const win = {
    Garden,
    DGbm: {},
    hostBm(on, data) { pushes.push([on, data]); },
    hostOpen(url) { opens.push(url); },
    /* 90s 的写超时不许真挂住进程：只收下面板自己的短定时器（flush 用的 0ms 走真的） */
    setTimeout(fn, ms) {
      if (Number(ms) > 1000) { timers.push(fn); return -1; }
      return realSetTimeout(fn, ms);
    },
    clearTimeout() {},
  };
  if (opt.noHost) { delete win.hostBm; }
  const world = { state, hold, batchCalls, updateCalls, pushes, opens, toasts, Garden, win,
    favCount: () => favRefreshed };
  /* 每个世界都要自己跑一遍源文件（都往各自的 window 上挂 Garden），
     eval 在模块作用域里跑会读到上一个世界的全局，所以统一走 new Function。 */
  const loader = new Function('W', `
    global.window = W.win;
    global.setTimeout = W.win.setTimeout;
    global.clearTimeout = W.win.clearTimeout;
    ${SRC};
  `);
  world.load = () => loader(world);
  return world;
}

const realSetTimeout = setTimeout;
const flush = () => new Promise((r) => realSetTimeout(r, 0));
const last = (list) => list[list.length - 1] || {};
const dataOf = (entry) => {
  try { return JSON.parse((entry && entry[1]) || '{}'); } catch (e) { return {}; }
};

(async () => {
  let pass = 0;
  let fail = 0;
  const check = (label, ok, extra) => {
    if (ok) { pass += 1; console.log(`  ok  ${label}`); }
    else { fail += 1; console.log(`FAIL  ${label}${extra ? ' — ' + extra : ''}`); }
  };

  /* ---- A/B. 开合与数据推送 ---- */
  const w = makeWorld();
  w.load();
  const B = w.win.Garden.browserbm;
  B.open();
  check('开窗先亮骨架（不等数据）', w.pushes.length === 1
    && w.pushes[0][0] === true && dataOf(w.pushes[0]).items === undefined,
    JSON.stringify(w.pushes));
  check('isOpen 立刻为真', B.isOpen() === true);
  await flush();
  const pushed = dataOf(last(w.pushes));
  check('读完数据再推一份', w.pushes.length === 2 && pushed.items.length === 4,
    JSON.stringify(w.pushes.map((p) => (dataOf(p).items || []).length)));
  check('推下去的分组名单完整', JSON.stringify(pushed.groups) === JSON.stringify(GROUPS),
    JSON.stringify(pushed.groups));

  /* ---- C. 面板动作 → 写请求 ---- */
  B.onHostAction(JSON.stringify({ act: 'move', url: 'https://react.dev/', group: '生活' }));
  await flush();
  check('move payload 走地址口径',
    JSON.stringify(last(w.batchCalls)) === JSON.stringify(
      { op: 'move', urls: ['https://react.dev/'], group: '生活' }),
    JSON.stringify(last(w.batchCalls)));
  check('移动后重读并重推', w.pushes.length === 3
    && dataOf(last(w.pushes)).items.find((b) => b.id === 'b2').group === '生活');

  B.onHostAction({ act: 'group_add', group: '新组' });
  await flush();
  check('group_add payload', JSON.stringify(last(w.batchCalls))
    === JSON.stringify({ op: 'group_add', group: '新组' }), JSON.stringify(last(w.batchCalls)));
  check('新组进了推送名单', dataOf(last(w.pushes)).groups.indexOf('新组') >= 0,
    JSON.stringify(dataOf(last(w.pushes)).groups));

  B.onHostAction({ act: 'update', url: 'https://old.example.com/', name: '改名了', group: '' });
  await flush();
  check('update payload（名称 + 分组）',
    last(w.updateCalls).url === 'https://old.example.com/'
    && last(w.updateCalls).patch.name === '改名了'
    && last(w.updateCalls).patch.group === '',
    JSON.stringify(last(w.updateCalls)));

  B.onHostAction({ act: 'remove', url: 'https://cook.example.com/a' });
  await flush();
  check('remove payload', JSON.stringify(last(w.batchCalls))
    === JSON.stringify({ op: 'remove', urls: ['https://cook.example.com/a'] }),
    JSON.stringify(last(w.batchCalls)));
  check('删完推送里少一条', dataOf(last(w.pushes)).items.length === 3,
    String(dataOf(last(w.pushes)).items.length));
  check('写完拉平星标缓存', w.favCount() > 0, String(w.favCount()));

  B.onHostAction({ act: 'open', url: 'https://developer.mozilla.org/docs' });
  check('open 交给宿主开内置标签', last(w.opens) === 'https://developer.mozilla.org/docs',
    JSON.stringify(w.opens));

  B.onHostAction({ act: 'toast', text: '链接已复制' });
  check('复制成功的提示走应用页 toast', last(w.toasts)[0] === '链接已复制',
    JSON.stringify(last(w.toasts)));

  /* ---- D. 面板自己收起 / 网页导航 ---- */
  B.onHostAction({ act: 'close' });
  check('面板自己关掉后状态复位', B.isOpen() === false);
  B.open();
  await flush();
  B.onHostGone();
  check('网页导航后复位', B.isOpen() === false);

  /* ---- E. saving 闸门 ---- */
  const w2 = makeWorld();
  w2.load();
  const B2 = w2.win.Garden.browserbm;
  B2.open();
  await flush();
  w2.hold.write = true;
  B2.onHostAction({ act: 'move', url: 'https://react.dev/', group: '生活' });
  await flush();
  B2.onHostAction({ act: 'move', url: 'https://react.dev/', group: '前端' });
  await flush();
  check('写挂着时连点不重发', w2.batchCalls.length === 1, JSON.stringify(w2.batchCalls));
  check('窗仍开着（写失败静默）', B2.isOpen() === true);

  /* ---- F. 没有宿主桥 ---- */
  const w3 = makeWorld({ noHost: true });
  w3.load();
  const B3 = w3.win.Garden.browserbm;
  B3.open();
  check('无宿主桥：不打开、只提示', B3.isOpen() === false
    && last(w3.toasts)[0].indexOf('桌面') >= 0, JSON.stringify(w3.toasts));

  /* ---- G. model 纯口径 ---- */
  const m = w.win.DGbm.model;
  check('model：组不存在时作用域退回全部',
    m.resolveScope(['生活'], ITEMS, { mode: 'group', name: '不存在' }).mode === 'all');
  check('model：页签行含全部 / 未分组 / 两组',
    m.sideRows(GROUPS, ITEMS).length === 4);
  check('model：urlsOf 按 id 取地址',
    JSON.stringify(m.urlsOf(ITEMS, ['b1', 'b3']))
      === JSON.stringify(['https://developer.mozilla.org/docs', 'https://cook.example.com/a']));

  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})().catch((err) => { console.error(err); process.exit(1); });
