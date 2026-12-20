/* 手机端树状栏触控（web/js/mobile-tree.js）：单击有子节点进入并保持抽屉、
   叶子打开正文但抽屉不收起（M14：手动左滑/点空白关闭）、手机端双击被吃掉、长按选中高亮弹节点菜单、位移取消。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const TREE_SRC = fs.readFileSync(path.join(ROOT, 'web/js/mobile-tree.js'), 'utf8');
const PANELS_CSS = fs.readFileSync(path.join(ROOT, 'web/css/mobile-panels.css'), 'utf8');
const CTX_SRC = fs.readFileSync(path.join(ROOT, 'web/js/components/ctxmenu.js'), 'utf8');

function classListOf(el) {
  const set = () => new Set(el.className.split(/\s+/).filter(Boolean));
  const write = (s) => { el.className = Array.from(s).join(' '); };
  return {
    contains: (c) => set().has(c),
    add: (c) => { const s = set(); s.add(c); write(s); },
    remove: (c) => { const s = set(); s.delete(c); write(s); },
    toggle: (c, on) => { const s = set(); const want = on === undefined ? !s.has(c) : !!on; if (want) s.add(c); else s.delete(c); write(s); },
  };
}

function tokenMatch(el, token) {
  if (token.startsWith('.')) return el.className.split(/\s+/).includes(token.slice(1));
  return el.tagName.toLowerCase() === token;
}

function closestMatch(el, selectorList) {
  for (let node = el; node; node = node.parentNode) {
    for (const part of selectorList.split(',')) {
      const tokens = part.trim().split(/\s+/);
      let at = node;
      if (!tokenMatch(at, tokens[tokens.length - 1])) continue;
      let ok = true;
      for (let i = tokens.length - 2; i >= 0; i--) {
        at = at.parentNode;
        while (at && !tokenMatch(at, tokens[i])) at = at.parentNode;
        if (!at) { ok = false; break; }
      }
      if (ok) return node;
    }
  }
  return null;
}

function makeEl(tag, cls) {
  const el = {
    tagName: tag.toUpperCase(), className: cls || '', dataset: {}, children: [], parentNode: null, style: {},
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
    closest(sel) { return closestMatch(this, sel); },
  };
  el.classList = classListOf(el);
  return el;
}

function makeEnv() {
  const html = makeEl('html'); html.dataset.host = 'mobile';
  const sidebar = makeEl('aside', 'sidebar'); sidebar.id = 'sidebar'; html.appendChild(sidebar);
  const row = makeEl('div', 'node'); row.dataset.id = '5'; sidebar.appendChild(row);
  const listeners = {};
  const document = {
    documentElement: html,
    addEventListener: (type, fn, opts) => {
      (listeners[type] = listeners[type] || []).push({ fn, capture: !!(opts && (opts === true || opts.capture)) });
    },
    querySelector: (sel) => (sel.startsWith('.sidebar .node[data-id=') ? row : null),
    querySelectorAll: (sel) => (sel === '.sidebar .node' ? [row] : []),
  };
  const timers = new Map();
  let seq = 0;
  const ctx = {
    window: {}, document, console,
    setTimeout: (fn) => { const id = ++seq; timers.set(id, fn); return id; },
    clearTimeout: (id) => { timers.delete(id); },
  };
  vm.runInNewContext(TREE_SRC, ctx);
  const G = ctx.window.Garden;
  const fire = (type, event) => {
    let stopped = false;
    const origStop = event.stopPropagation;
    event.preventDefault = event.preventDefault || (() => {});
    event.stopPropagation = () => { stopped = true; if (origStop) origStop(); };
    const list = (listeners[type] || []).slice().sort((a, b) => Number(b.capture) - Number(a.capture));
    for (const h of list) { if (stopped) break; h.fn(event); }
  };
  const flushTimers = () => { const list = [...timers.values()]; timers.clear(); list.forEach((fn) => fn()); };
  return { G, html, row, document, fire, flushTimers, listenerCount: (t) => (listeners[t] || []).length };
}

function setupEnv() {
  const env = makeEnv();
  const folder = { id: 5, name: '文件夹', children: [{ id: 6, name: '子' }] };
  const leaf = { id: 9, name: '叶子', children: [] };
  const nodes = new Map([[5, folder], [9, leaf]]);
  const calls = [];
  env.menu = null;
  env.armCalls = [];
  env.G.store = { nodeOf: (id) => nodes.get(id), setSelected: (id) => calls.push('sel:' + id) };
  env.G.nodemulti = {
    size: () => 0, has: () => false, nodes: () => [],
    only: (id) => calls.push('only:' + id),
    clear: () => calls.push('clear'),
  };
  env.G.ctxmenuNode = { items: (n) => [{ id: 'rename', label: '重命名' + n.name }] };
  env.G.ctxmenu = { open: (items, x, y, mark) => { env.menu = { items, x, y, mark }; } };
  env.G.treedrag = { arm: (row, node, x, y) => { env.armCalls.push({ row, node, x, y }); return true; } };
  env.G.shell = { view: {
    navigate: (id) => calls.push('navigate:' + id),
    select: (n) => calls.push('select:' + n.id),
    refreshActive: () => calls.push('refresh'),
  } };
  env.G.mobile = {
    closeDrawer: () => { calls.push('closeDrawer'); env.html.classList.remove('mdrawer-open'); },
    cancelDrag: () => calls.push('cancelDrag'),
  };
  env.calls = calls;
  // 模拟 mobile.js 冒泡阶段的 onClick：点树行会收起抽屉（依赖 capture 阶段拦住它）
  env.document.addEventListener('click', (ev) => {
    if (ev.target.closest && ev.target.closest('.sidebar .node')) env.html.classList.remove('mdrawer-open');
  });
  env.G.mobileTree.init();
  env.html.classList.add('mdrawer-open');
  return env;
}

test('mobile-tree：有子节点单击进入并保持抽屉，叶子单击打开正文且抽屉保持不收起', () => {
  const env = setupEnv();
  env.row.dataset.id = '5';
  env.fire('click', { target: env.row });
  assert.deepEqual(env.calls, ['clear', 'navigate:5']);
  assert.equal(env.html.classList.contains('mdrawer-open'), true);

  env.row.dataset.id = '9';
  env.fire('click', { target: env.row });
  assert.deepEqual(env.calls, ['clear', 'navigate:5', 'select:9']);
  assert.equal(env.html.classList.contains('mdrawer-open'), true);
});

test('mobile-tree：手机端双击被吃掉；桌面端不挂任何监听', () => {
  const env = setupEnv();
  let stopped = 0;
  env.fire('dblclick', { target: env.row, stopPropagation() { stopped += 1; } });
  assert.equal(stopped, 1);

  const desk = makeEnv();
  desk.html.dataset.host = 'desktop';
  desk.G.mobileTree.init();
  assert.equal(desk.listenerCount('click'), 0);
  assert.equal(desk.listenerCount('touchstart'), 0);
});

test('mobile-tree：长按选中高亮弹节点菜单，尾随 click 被吞，位移取消长按', () => {
  const env = setupEnv();
  env.row.dataset.id = '5';
  const target = env.row;
  const touch = (x, y) => ({ touches: [{ clientX: x, clientY: y }], changedTouches: [{ clientX: x, clientY: y }],
    target, cancelable: true, preventDefault() {} });

  env.fire('touchstart', touch(80, 200));
  assert.equal(env.menu, null, '未到长按时长不弹菜单');
  env.flushTimers();
  assert.ok(env.menu, '长按到点应弹出菜单');
  assert.equal(env.menu.x, 80);
  assert.equal(env.menu.y, 200);
  assert.equal(env.menu.items[0].label, '重命名文件夹');
  assert.equal(env.menu.mark.dataset.id, '5');
  assert.deepEqual(env.calls, ['cancelDrag', 'only:5', 'sel:5', 'refresh']);
  assert.equal(env.html.classList.contains('mdrawer-open'), true);
  assert.equal(env.armCalls.length, 1, '长按弹菜单后应把这一行交给 treedrag 待命（继续移动才拖）');
  assert.equal(env.armCalls[0].node.id, 5);
  assert.equal(env.armCalls[0].x, 80);
  assert.equal(env.armCalls[0].y, 200);
  env.fire('touchend', touch(80, 200));

  // 长按抬手后的尾随 click：吞掉，不会再进入节点
  env.fire('click', { target: env.row });
  assert.deepEqual(env.calls, ['cancelDrag', 'only:5', 'sel:5', 'refresh']);

  // 手指位移超过阈值：取消长按
  const env2 = setupEnv();
  env2.row.dataset.id = '5';
  env2.G.ctxmenu = { open: () => { throw new Error('不应弹菜单'); } };
  const target2 = env2.row;
  const touch2 = (x, y) => ({ touches: [{ clientX: x, clientY: y }], target: target2, cancelable: true, preventDefault() {} });
  env2.fire('touchstart', touch2(80, 200));
  env2.fire('touchmove', touch2(80, 230));
  env2.flushTimers();
  assert.equal(env2.menu, null);
});

test('长按空白处弹菜单不选中侧栏文字：整条 sidebar 禁选，输入框放开；打开菜单清选区', () => {
  assert.match(PANELS_CSS, /html\[data-host="mobile"\] \.sidebar \{[^}]*user-select:\s*none/);
  assert.match(PANELS_CSS, /html\[data-host="mobile"\] \.sidebar input,[\s\S]*?user-select:\s*text/);
  assert.match(PANELS_CSS, /html\[data-host="mobile"\] \.sidebar \{[^}]*webkit-touch-callout:\s*none/);
  assert.ok(CTX_SRC.includes('clearMobileSelection') && CTX_SRC.includes('removeAllRanges'));
  assert.ok(CTX_SRC.includes("dataset.host !== 'mobile'"));
});
