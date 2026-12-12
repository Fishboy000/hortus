// 星标「收藏当前页」应用页侧的契约测试（面板本身画在网页里，见 _bm_panel_probe.py）。
//
// 收集面板已改成注入网页内部（web/js/bm/save-panel.js + browser_bm_page.py）：
// 应用页这边**不再建 DOM**，只剩三件事——把状态推下去（hostFav）、把面板发来的
// 动作执行掉（reportFav → onHostAction）、网页导航后复位（onHostGone）。所以这个
// 探针钉的是「数据怎么推、动作怎么落、失败怎么退」，DOM 观感交给真 Chromium 探针。
//
// 仍然钉着那条老约束：内置网页是铺在 stage 上的原生 WebView2，网页里的东西盖不过
// 应用层，反过来应用层的弹层也盖不过网页——所以面板只能画在网页里面，而收藏结果
// 必须落在**工具栏里的星与提示条**上（`#bFav` / `#bFavNote`）。
//
// 覆盖：
//   A. 星标同步：收藏里的地址点亮（协议 / 主机大小写 / 末尾斜杠 / #锚点算同一页）
//   B. 点星 → hostFav(true, {...})：地址 / 名称 / 分组名单 / 位置
//   C. 已收藏用**存下来的名字**开头，不是页面标题（否则一点保存就把收藏名覆盖了）
//   D. 保存 → add（带 group）+ 星立刻点亮 + 粒子 + 提示；名称留空沿用原值
//   E. 已收藏换组改名 → update；什么都没改就不发请求
//   F. 移除 → remove + 星立刻灭；失败回滚；duplicate 换一句话
//   G. 连点都推、保存只发一条 / 切标签复位 dlg / 面板推不下去要能自愈
//   H. 宿主不在 / 非 http 页面：不开面板、给一句解释
//   I. 慢一轮的刷新不许覆盖新的一轮
//   J. 切回浏览器视图重读收藏；网页导航后 onHostGone 复位
//   K. 「收藏夹…」转管理页
//   L. 点应用页别处收起面板（browser-fav-away.js）：靠 isOpen() 闸门，星自己不算「别处」
// 用法：node tools/_browser_fav.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const realSetTimeout = setTimeout;
const ROOT = path.join(__dirname, '..');
const SRC = [
  fs.readFileSync(path.join(ROOT, 'web/js/bm/model.js'), 'utf8'),
  fs.readFileSync(path.join(ROOT, 'web/js/components/browser-fav.js'), 'utf8'),
  fs.readFileSync(path.join(ROOT, 'web/js/components/browser-fav-away.js'), 'utf8'),
].join('\n');

/* ---------------- 假 DOM ---------------- */
function makeEl(tag) {
  const matches = (el, sel) => {
    const m = /^([a-zA-Z]*)((?:[.#][\w-]+)*)$/.exec(sel);
    if (!m) return false;
    if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
    const own = el.className.split(/\s+/).filter(Boolean);
    return (m[2].match(/[.#][\w-]+/g) || []).every((p) => (p[0] === '.'
      ? own.includes(p.slice(1))
      : el.id === p.slice(1)));
  };
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    id: '', className: '', textContent: '', innerHTML: '', value: '', title: '',
    style: {}, dataset: {}, attrs: {}, children: [], parentNode: null,
    disabled: false, hidden: false, listeners: {},
    get classList() {
      const self = node;
      const set = () => new Set(self.className.split(/\s+/).filter(Boolean));
      return {
        add(...n) { const s = set(); n.forEach((x) => s.add(x)); self.className = [...s].join(' '); },
        remove(...n) { const s = set(); n.forEach((x) => s.delete(x)); self.className = [...s].join(' '); },
        contains(n) { return set().has(n); },
        toggle(n, on) {
          const s = set();
          if (on) s.add(n); else s.delete(n);
          self.className = [...s].join(' ');
        },
      };
    },
    get firstChild() { return node.children[0] || null; },
    appendChild(c) {
      if (c.parentNode) c.parentNode.removeChild(c);
      c.parentNode = node;
      node.children.push(c);
      return c;
    },
    removeChild(c) {
      const at = node.children.indexOf(c);
      if (at >= 0) node.children.splice(at, 1);
      c.parentNode = null;
      return c;
    },
    remove() { if (node.parentNode) node.parentNode.removeChild(node); },
    setAttribute(k, v) { node.attrs[k] = String(v); },
    getAttribute(k) { return node.attrs[k] === undefined ? null : node.attrs[k]; },
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    removeEventListener(type, fn) {
      const list = node.listeners[type] || [];
      const at = list.indexOf(fn);
      if (at >= 0) list.splice(at, 1);
    },
    querySelector(sel) {
      const walk = (n) => {
        for (const c of n.children) {
          if (matches(c, sel)) return c;
          const hit = walk(c);
          if (hit) return hit;
        }
        return null;
      };
      return walk(node);
    },
    querySelectorAll() { return []; },
    closest(sel) {
      let cur = node;
      while (cur) {
        if (matches(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === node) return true;
        cur = cur.parentNode;
      }
      return false;
    },
    focus() {},
    /* 星标在工具栏右上：窗口宽 1000、按钮右沿 830 → 面板 right=170、top=38 */
    getBoundingClientRect() { return { left: 800, top: 10, right: 830, bottom: 30, width: 30, height: 20 }; },
  };
  return node;
}

const flush = () => new Promise((r) => realSetTimeout(r, 0));

const BOOKMARKS = [
  { id: 'b1', name: 'MDN', url: 'https://developer.mozilla.org/docs', group: '前端' },
  { id: 'b2', name: 'React', url: 'https://react.dev/', group: '前端' },
  { id: 'b3', name: '菜谱', url: 'https://cook.example.com/a', group: '生活' },
  { id: 'b4', name: '旧收藏', url: 'https://old.example.com/', group: '' },
];

function deferred() {
  let resolve;
  const promise = new Promise((res) => { resolve = res; });
  return { promise, resolve };
}

/* ---------------- 造一个独立世界 ---------------- */
function makeWorld(opts) {
  const opt = opts || {};
  const state = { bookmarks: JSON.parse(JSON.stringify(opt.bookmarks || BOOKMARKS)) };

  const ids = {};
  ['bFav', 'bFavNote', 'bAddr', 'view-browser', 'bTabList'].forEach((id) => {
    const node = makeEl('div');
    node.id = id;
    ids[id] = node;
  });
  ids.bFav.className = 'bnav';
  const ico = makeEl('span');
  ico.className = 'star-ico';
  ids.bFav.appendChild(ico);
  ids.bFavNote.hidden = true;
  ids['view-browser'].style.display = 'none';

  const tab = makeEl('div');
  tab.className = 'btab active';
  tab.title = '示例页\nhttps://example.com/a';
  const tabName = makeEl('span');
  tabName.className = 'btab-name';
  tabName.textContent = '示例页';
  tab.appendChild(tabName);
  ids.bTabList.appendChild(tab);

  /* 网页那块原生 WebView2 的矩形（面板的坐标原点）。不给就按 stage 不存在走兜底。 */
  if (opt.stage) {
    const stage = makeEl('div');
    stage.id = 'browserStage';
    stage.getBoundingClientRect = () => opt.stage;
    ids.browserStage = stage;
  }

  const docListeners = {};             // document.addEventListener 的登记（「点别处」靠它）
  const calls = [];
  const hold = {};                     // hold.add = true → 请求挂着，测试自己放行
  const fail = {};                     // fail.add = true → 请求失败（回 null）
  const pushes = [];                   // hostFav(on, json)
  const toasts = [];
  const burst = [];
  const icons = [];
  const managed = [];
  const timers = [];                   // 提示条的 2400ms，tick() 手动到点

  /* 后端口径：has 判断按地址串严格比（真实后端走 _url_key，前端缓存也按 urlKey 归并） */
  function defaultData(name, args) {
    if (name === 'startpageBookmarks') {
      const list = JSON.parse(JSON.stringify(state.bookmarks));
      return { bookmarkRows: list, bookmarks: list };
    }
    if (name === 'startpageBookmarkAdd') {
      const exists = state.bookmarks.some((b) => b.url === args.url);
      if (!exists) {
        state.bookmarks.push({ id: 'bnew', name: args.name, url: args.url, group: args.group || '' });
      }
      return { added: !exists, duplicate: exists, total: state.bookmarks.length };
    }
    if (name === 'startpageBookmarkUpdate') {
      const hit = state.bookmarks.filter((b) => b.url === args.url)[0];
      if (hit) { hit.name = args.name || hit.name; hit.group = args.group || ''; }
      return { updated: !!hit, item: hit || null, total: state.bookmarks.length };
    }
    if (name === 'startpageBookmarkRemove') {
      const keep = state.bookmarks.filter((b) => b.url !== args.url);
      const removed = keep.length !== state.bookmarks.length;
      state.bookmarks = keep;
      return { removed, total: keep.length };
    }
    return {};
  }

  function apiCall(name, args) {
    const d = deferred();
    calls.push({ name, args, d });
    if (hold[name]) return d.promise;
    if (fail[name]) { d.resolve(null); return d.promise; }
    d.resolve(defaultData(name, args));
    return d.promise;
  }

  const doc = {
    readyState: 'complete',
    hidden: false,
    addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
    removeEventListener() {},
    getElementById: (id) => ids[id] || null,
    querySelector(sel) { return sel === '#bTabList .btab.active' ? tab : null; },
  };

  const Garden = {
    api: { api: {
      startpageBookmarks: () => apiCall('startpageBookmarks', {}),
      startpageBookmarkAdd: (name, url, group) =>
        apiCall('startpageBookmarkAdd', { name, url, group }),
      startpageBookmarkUpdate: (url, patch) =>
        apiCall('startpageBookmarkUpdate', Object.assign({ url }, patch || {})),
      startpageBookmarkRemove: (url) => apiCall('startpageBookmarkRemove', { url }),
    } },
    ui: { toast: (msg) => toasts.push(msg) },
    icons: {
      fill: (node, key, size, options) => {
        icons.push({ node, key, bold: !!(options && options.bold) });
        node.innerHTML = `<svg data-icon="${key}"></svg>`;
      },
    },
    starfx: { burst: (btn) => burst.push(btn) },
    browserbm: { open: () => managed.push('open') },
  };

  const world = {
    doc, ids, tab, calls, state, hold, fail, pushes, toasts, burst, managed, Garden,
    btn: ids.bFav,
    note: ids.bFavNote,
    starFill: () => icons.filter((c) => c.node === ico).slice(-1)[0],
    fillCount: () => icons.filter((c) => c.node === ico).length,
    tick() { timers.forEach((fn, i) => { if (fn) { timers[i] = null; fn(); } }); },
    click(node) { (node.listeners.click || []).forEach((fn) => fn({ target: node })); },
    /* 往 document 上派一个事件（「点应用页别处」那条路挂在那里） */
    fire(type, target) {
      (docListeners[type] || []).forEach((fn) => fn({ type, target, preventDefault() {} }));
    },
    setView(on) {
      ids['view-browser'].style.display = on ? '' : 'none';
      if (world.mo) world.mo.cb();
    },
    last(name) { return calls.filter((c) => c.name === name).slice(-1)[0]; },
    count(name) { return calls.filter((c) => c.name === name).length; },
  };

  const win = {
    Garden,
    innerWidth: 1000,
    addEventListener() {},
    hostTabs() {},
    hostFav(on, data) { pushes.push([on, data]); },
    setTimeout(fn) { timers.push(fn); return timers.length; },
    clearTimeout(id) { if (id) timers[id - 1] = null; },
  };
  if (opt.noHost) delete win.hostTabs;
  if (opt.noFav) delete win.hostFav;
  win.window = win;
  Object.keys(ids).forEach((k) => { ids[k].__world = doc; });
  world.win = win;
  world.fav = () => Garden.browserfav;

  const MO = function (cb) { this.cb = cb; this.observe = () => { world.mo = this; }; };
  world.MO = MO;
  /* 每个世界自己跑一遍源文件：eval 在模块作用域里跑会读到上一个世界的 window */
  const loader = new Function('W', `
    global.window = W.win;
    global.document = W.doc;
    global.location = W.loc;
    global.MutationObserver = W.MO;
    global.setTimeout = W.win.setTimeout;
    global.clearTimeout = W.win.clearTimeout;
    ${SRC};
  `);
  world.loc = { href: 'http://127.0.0.1/index.html', host: '127.0.0.1' };
  world.load = () => loader(world);
  return world;
}

let pass = 0;
let fail = 0;
function check(label, ok, extra) {
  if (ok) { pass += 1; console.log(`  ok  ${label}`); return; }
  fail += 1;
  console.log(`FAIL  ${label}${extra === undefined ? '' : ` — ${extra}`}`);
}

function dataOf(entry) {
  try { return JSON.parse((entry && entry[1]) || '{}'); } catch (err) { return {}; }
}

/* 开一个读完收藏的世界：init() 在装载时自己跑，refresh 是异步的 */
async function warm(opts) {
  const w = makeWorld(opts);
  w.load();
  await flush(); await flush();
  return w;
}

(async () => {
  /* ---------------- A. 星标同步 ---------------- */
  {
    const w = await warm();
    const F = w.fav();
    check('启动时星是空心（当前页没收藏）', !w.btn.classList.contains('on'), w.btn.className);

    F.onUrl('https://developer.mozilla.org/docs');
    check('收藏里的地址 → 星实心', w.btn.classList.contains('on'), w.btn.className);
    /* 空/实心不换图标：实心是 CSS `.bnav.on .ic{fill:currentColor}` 给的，图标只画一次
       （换图标就会在按压中间重写子节点 → 那一下的 click 被吞）。 */
    check('图标只画一次（实心靠 .on 类）', w.fillCount() === 1, String(w.fillCount()));
    check('title 标出文件夹', /前端/.test(w.btn.title), w.btn.title);

    F.onUrl('http://DEVELOPER.mozilla.org/docs/#top');
    check('协议 / 主机大小写 / #锚点算同一页', w.btn.classList.contains('on'), w.btn.title);

    F.onUrl('https://developer.mozilla.org/docs?q=1');
    check('query 不同算另一页', !w.btn.classList.contains('on'), w.btn.className);

    F.onUrl('');
    check('没有页面时按钮显示为不可用', w.btn.classList.contains('off'), w.btn.className);
    check('不可用但不设 disabled', w.btn.disabled === false);

    F.onUrl('https://example.com/a');
    check('有页面时按钮可用', !w.btn.classList.contains('off'), w.btn.className);

    F.onUrl('file:///C:/x/start.html');
    w.click(w.btn);
    check('非 http 页面不推面板', w.pushes.length === 0, String(w.pushes.length));
    check('非 http 页面不发请求', w.count('startpageBookmarkAdd') === 0);
    check('非 http 页面给一句提示', /不能收藏/.test(w.note.textContent), w.note.textContent);
  }

  /* ---------------- B. 点星把面板推到网页里 ---------------- */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);

    check('点星推一次 hostFav(true, …)', w.pushes.length === 1 && w.pushes[0][0] === true,
      JSON.stringify(w.pushes));
    const d = dataOf(w.pushes[0]);
    check('推下去的地址就是当前页', d.url === 'https://example.com/a', d.url);
    check('名称先取页面标题', d.name === '示例页', d.name);
    check('没收藏时 hit=false', d.hit === false, String(d.hit));
    check('分组名单「未分组」固定第一',
      d.folders[0].group === '' && d.folders[0].count === 1, JSON.stringify(d.folders));
    check('其余按首次出现排（不是字典序）',
      d.folders.map((f) => f.group).join('|') === '|前端|生活',
      d.folders.map((f) => f.group).join('|'));
    check('文件夹带条数', d.folders[1].count === 2, String(d.folders[1].count));
    check('面板位置跟着星标按钮', d.top === 38 && d.right === 170, `${d.top}/${d.right}`);
  }

  /* ---------------- B2. 面板坐标以网页视口（stage）为原点 ----------------
     按钮的矩形在应用页视口里，面板画在网页里，网页的左上角是 stage 的左上角。
     不减掉 stage 顶边就是把工具栏算两遍 —— 用户报的「收藏框跑到页面中间」。 */
  {
    // stage 顶边 20：按钮下沿 30 → 30-20+8=18
    const w = await warm({ stage: { left: 0, top: 20, right: 1000, bottom: 800,
      width: 1000, height: 780 } });
    w.fav().onUrl('https://example.com/a');
    w.click(w.btn);
    const d = dataOf(w.pushes.slice(-1)[0]);
    check('面板顶边 = 按钮下沿 - stage 顶边 + 8', d.top === 18, `top=${d.top}`);
    check('面板右边按 stage 右沿算', d.right === 170, `right=${d.right}`);
  }
  {
    // stage 顶边比按钮下沿还低（按钮在工具栏里）：不能出负坐标，贴住页面顶边
    const w = await warm({ stage: { left: 0, top: 40, right: 1000, bottom: 800,
      width: 1000, height: 760 } });
    w.fav().onUrl('https://example.com/a');
    w.click(w.btn);
    const d = dataOf(w.pushes.slice(-1)[0]);
    check('按钮在网页上方时面板贴在页面顶边', d.top === 8, `top=${d.top}`);
  }

  /* ---------------- B3. 重画必须幂等：按下与松开之间不许重写图标 ----------------
     图标子树在按压中间被重写 → 浏览器算不出共同祖先 → click 不派发（第一下没反应）。 */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    const before = w.fillCount();
    F.paint(); F.paint();
    check('同一状态重复重画不碰图标', w.fillCount() === before,
      `${before} → ${w.fillCount()}`);

    F.onUrl('https://example.com/a');      // 宿主重复推同一个地址
    check('重复推同一地址也不重画', w.fillCount() === before, String(w.fillCount()));

    const w2 = await warm();
    const F2 = w2.fav();
    F2.onUrl('https://example.com/a');
    const n = w2.fillCount();
    F2.onUrl('https://other.example/x');   // 地址变了、收藏状态没变（两页都没收藏）
    check('换页但收藏状态不变，图标也不重画', w2.fillCount() === n,
      `${n} → ${w2.fillCount()}`);
    F2.onUrl('https://other.example/x#top');
    check('地址只多了锚点不重画', w2.fillCount() === n, String(w2.fillCount()));
  }

  /* ---------------- C. 已收藏：用存下来的名字 ---------------- */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://react.dev/');
    w.click(w.btn);
    const d = dataOf(w.pushes[0]);
    check('已收藏时 hit=true', d.hit === true, String(d.hit));
    check('名称用存下来的那条，不用页面标题', d.name === 'React', d.name);
    check('分组带出当前所在文件夹', d.group === '前端', d.group);
  }

  /* ---------------- D. 保存 → add ---------------- */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);
    w.hold.startpageBookmarkAdd = true;
    F.onHostAction({ act: 'save', name: '示例页', group: '前端' });

    check('只发一条 add 且带 group', w.count('startpageBookmarkAdd') === 1
      && w.last('startpageBookmarkAdd').args.group === '前端',
    JSON.stringify(w.last('startpageBookmarkAdd').args));
    check('请求还没回来，星已经亮了', w.btn.classList.contains('on'), w.btn.className);
    check('收藏动作放了粒子', w.burst.length === 1, String(w.burst.length));
    check('工具栏提示写清文件夹', /已收藏至「前端」/.test(w.note.textContent), w.note.textContent);
    check('提示条可见', w.note.hidden === false);
    w.tick();
    check('提示条会自己收掉', w.note.hidden === true);

    w.last('startpageBookmarkAdd').d.resolve({ added: true, duplicate: false, total: 5 });
    await flush(); await flush();
    check('成功后再拉一次列表拿 id', w.count('startpageBookmarks') >= 2,
      String(w.count('startpageBookmarks')));
  }

  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/n');
    w.click(w.btn);
    F.onHostAction(JSON.stringify({ act: 'save', name: '  ', group: '' }));
    check('名称留空沿用原值（后端同口径）',
      w.last('startpageBookmarkAdd').args.name === '示例页',
      w.last('startpageBookmarkAdd').args.name);
    check('没选文件夹就落「未分组」',
      w.last('startpageBookmarkAdd').args.group === '',
      JSON.stringify(w.last('startpageBookmarkAdd').args));
    check('提示写「未分组」', /已收藏至「未分组」/.test(w.note.textContent), w.note.textContent);
  }

  /* ---------------- E. 已收藏换组改名 → update ---------------- */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://react.dev/');
    w.click(w.btn);
    F.onHostAction({ act: 'save', name: 'React 文档', group: '生活' });
    const upd = w.last('startpageBookmarkUpdate');
    check('换组只发一条 update', w.count('startpageBookmarkUpdate') === 1
      && upd.args.url === 'https://react.dev/'
      && upd.args.name === 'React 文档' && upd.args.group === '生活', JSON.stringify(upd.args));
    check('改名后星仍亮', w.btn.classList.contains('on'));
    check('换文件夹不庆祝（不放粒子）', w.burst.length === 0, String(w.burst.length));
  }

  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://react.dev/');
    w.click(w.btn);
    F.onHostAction({ act: 'save', name: 'React', group: '前端' });
    check('什么都没改不发请求', w.count('startpageBookmarkUpdate') === 0
      && w.count('startpageBookmarkAdd') === 0,
    `${w.count('startpageBookmarkUpdate')}/${w.count('startpageBookmarkAdd')}`);
  }

  /* ---------------- F. 移除 / 回滚 / duplicate ---------------- */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://react.dev');
    w.click(w.btn);
    F.onHostAction({ act: 'remove' });
    check('移除只发一条 remove', w.count('startpageBookmarkRemove') === 1,
      String(w.count('startpageBookmarkRemove')));
    /* 删的是收藏里存的那条地址（`https://react.dev/`），不是用户当前地址
       （`https://react.dev`）——差一个斜杠后端就删不掉，星灭了、库里还在。 */
    check('移除用收藏里存的那条地址', w.last('startpageBookmarkRemove').args.url
      === 'https://react.dev/', w.last('startpageBookmarkRemove').args.url);
    check('移除后星立刻灭', !w.btn.classList.contains('on'), w.btn.className);
    check('移除提示', /已取消收藏/.test(w.note.textContent), w.note.textContent);
    check('移除不放粒子', w.burst.length === 0, String(w.burst.length));
  }

  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/x');
    w.fail.startpageBookmarkAdd = true;
    w.click(w.btn);
    F.onHostAction({ act: 'save', name: 'X', group: '' });
    check('add 失败先把星点亮（乐观）', w.btn.classList.contains('on'));
    await flush(); await flush();
    check('add 失败要把星撤回', !w.btn.classList.contains('on'), w.btn.className);
    check('add 失败有提示', /收藏失败/.test(w.note.textContent), w.note.textContent);
  }

  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://react.dev');
    w.fail.startpageBookmarkRemove = true;
    w.click(w.btn);
    F.onHostAction({ act: 'remove' });
    check('remove 失败先把星灭掉（乐观）', !w.btn.classList.contains('on'));
    await flush(); await flush();
    check('remove 失败要把星点回来', w.btn.classList.contains('on'), w.btn.className);
    check('remove 失败有提示', /取消收藏失败/.test(w.note.textContent), w.note.textContent);
  }

  {
    const w = await warm({ bookmarks: [] });
    const F = w.fav();
    F.onUrl('https://react.dev/');
    w.hold.startpageBookmarkAdd = true;
    w.click(w.btn);
    F.onHostAction({ act: 'save', name: 'React', group: '前端' });
    /* 后端那边其实已经有这一页了：另一窗口刚收过，这一侧的缓存还没读到 */
    w.state.bookmarks.push({ id: 'bx', name: 'React', url: 'https://react.dev', group: '前端' });
    w.last('startpageBookmarkAdd').d.resolve({ added: false, duplicate: true, total: 1 });
    await flush(); await flush();
    check('duplicate 后星仍亮', w.btn.classList.contains('on'), w.btn.className);
    check('duplicate 换一句话', /已经在收藏夹/.test(w.note.textContent), w.note.textContent);
  }

  /* ---------------- G. 连点 / 闸门 / 推不下去 ---------------- */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);
    w.click(w.btn);                       // 每次都推数据开面板（开关逻辑已移除，避免 dlg 残留的 race）
    check('连点两下都推 hostFav(true)（不吞点击）',
      w.pushes.length === 2 && w.pushes[0][0] === true && w.pushes[1][0] === true,
      JSON.stringify(w.pushes));

    w.click(w.btn);                       // 第三下还是推开，继续验保存闸门
    w.hold.startpageBookmarkAdd = true;
    F.onHostAction({ act: 'save', name: 'A', group: '' });
    F.onHostAction({ act: 'save', name: 'A', group: '' });
    check('完成发两次只发一条', w.count('startpageBookmarkAdd') === 1,
      String(w.count('startpageBookmarkAdd')));
  }

  /* 切标签：面板留在旧标签的网页里，dlg 必须复位，否则新标签上点星没反应 */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);
    F.onTabSwitch();
    w.click(w.btn);
    check('切标签后点星能重开（dlg 已复位）', w.pushes.length === 2, String(w.pushes.length));
  }

  {
    const w = await warm({ noFav: true });
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);
    check('面板推不下去：不静默', /打不开/.test(w.note.textContent), w.note.textContent);
    w.win.hostFav = (on, data) => w.pushes.push([on, data]);   // 桥回来了
    w.click(w.btn);
    check('推失败后仍能再开（不许锁死）', w.pushes.length === 1, String(w.pushes.length));
  }

  /* ---------------- H. 宿主不在 ---------------- */
  {
    const w = await warm({ noHost: true });
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);
    check('宿主不在不推面板', w.pushes.length === 0, String(w.pushes.length));
    check('宿主不在要说清楚', /原生窗口/.test(w.note.textContent), w.note.textContent);
    check('宿主不在也要 toast 一次', w.toasts.some((m) => /原生窗口/.test(m)),
      JSON.stringify(w.toasts));
  }

  /* ---------------- I. 竞态：慢的刷新不许覆盖新的 ---------------- */
  {
    const w = await warm();
    const F = w.fav();
    w.hold.startpageBookmarks = true;
    F.refresh();                          // 这一轮挂着
    const slow = w.calls.filter((c) => c.name === 'startpageBookmarks').slice(-1)[0];
    w.hold.startpageBookmarks = false;
    w.state.bookmarks = [];               // 别处把收藏清空了
    await F.refresh();                    // 新的一轮：空列表
    slow.d.resolve({ bookmarkRows: BOOKMARKS });   // 慢的才回来，带着旧数据
    await flush(); await flush();
    F.onUrl('https://react.dev');
    check('慢一轮的刷新不许复活旧收藏', !w.btn.classList.contains('on'), w.btn.className);
  }

  /* ---------------- J. 切回视图 / 导航复位 ---------------- */
  {
    const w = await warm();
    const before = w.count('startpageBookmarks');
    w.setView(true);
    check('切回浏览器视图重读收藏', w.count('startpageBookmarks') === before + 1,
      `${before} -> ${w.count('startpageBookmarks')}`);
    w.setView(true);
    check('一直显示时不重复重读', w.count('startpageBookmarks') === before + 1,
      String(w.count('startpageBookmarks')));
  }

  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);
    check('先推出一层', w.pushes.length === 1, String(w.pushes.length));
    /* 网页导航：注入的那层随旧文档一起没了，宿主在 loaded 里叫一声 */
    F.onHostGone();
    w.click(w.btn);
    check('导航后能再推（dlg 已复位）', w.pushes.length === 2, String(w.pushes.length));
  }

  /* ---------------- K. 去管理页 ---------------- */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);
    F.onHostAction({ act: 'manage' });
    check('「收藏夹…」转到收藏夹面板', w.managed.length === 1, JSON.stringify(w.managed));
    F.onHostAction({ act: 'close' });
    w.click(w.btn);
    check('close 之后也能再开', w.pushes.length === 3 && w.pushes.slice(-1)[0][0] === true,
      JSON.stringify(w.pushes));
  }

  /* ---------------- L. 点应用页别处收起（工具栏 / 侧栏 / 标签条） ----------------
     面板画在网页里，看不到应用页的点击——不收这一条，用户点哪都关不掉。 */
  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    check('没开面板时 isOpen=false', F.isOpen() === false);

    w.click(w.btn);
    check('开面板后 isOpen=true', F.isOpen() === true, String(F.isOpen()));

    const elsewhere = makeEl('button');           // 工具栏上的别的按钮
    w.fire('pointerdown', elsewhere);
    check('点应用页别处 → 推 hostFav(false)',
      w.pushes.length === 2 && w.pushes[1][0] === false, JSON.stringify(w.pushes));
    check('收起后 isOpen=false', F.isOpen() === false, String(F.isOpen()));

    const n = w.pushes.length;
    w.fire('pointerdown', elsewhere);
    w.fire('mousedown', elsewhere);                // 同一次按下会来两条，也不许重复发
    check('已经收起时不再打扰宿主', w.pushes.length === n, String(w.pushes.length - n));

    w.click(w.btn);                                // 收掉之后照样能一键开
    check('收起后点星仍是一次就开', w.pushes.length === n + 1
      && w.pushes[n][0] === true, JSON.stringify(w.pushes.slice(n)));
  }

  {
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);
    const ico = w.btn.querySelector('.star-ico');
    w.fire('pointerdown', ico);                    // 按在星自己身上：那是「再点一次=收起」
    check('按在星标上不代它收面板', w.pushes.length === 1 && w.pushes[0][0] === true,
      JSON.stringify(w.pushes));
  }

  {
    /* 面板自己说关了（× / Esc / 点网页空白）→ 应用页这边的记账也要跟着落，
       并且顺手把宿主的开合复位；下一次点别处不该再发消息。 */
    const w = await warm();
    const F = w.fav();
    F.onUrl('https://example.com/a');
    w.click(w.btn);
    F.onHostAction({ act: 'close' });
    check('面板回报 close → isOpen=false', F.isOpen() === false, String(F.isOpen()));
    check('面板回报 close → 宿主也收到收起', w.pushes.slice(-1)[0][0] === false,
      JSON.stringify(w.pushes));
    const n = w.pushes.length;
    w.fire('pointerdown', makeEl('div'));
    check('已同步收起后点别处不再发消息', w.pushes.length === n, String(w.pushes.length - n));
  }

  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})().catch((err) => { console.error(err); process.exit(1); });
