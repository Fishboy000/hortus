/* 音乐卡歌单面板标签条（12-16，views/music-switch-tabs.js）：
   - 每个标签（含正在播放 / 当前高亮那个）都带 ×；
   - 关掉正在播放的来源标签：调用 player.clear（停播 + 清队列 / 存档），再移出最近列表；
     只是预览或没在播的标签只移出最近列表；
   - 播放器 clear 失败（无响应）时标签保留，不假装关掉。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const TABS_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-switch-tabs.js'), 'utf8');
const SWITCH_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-switch.js'), 'utf8');

class FakeNode {
  constructor(tag) { this.tag = tag; this.children = []; this.dataset = {}; this.attrs = {}; this.className = ''; this._text = ''; }
  set textContent(v) { this._text = v; if (v === '') this.children = []; }
  get textContent() { return this._text; }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute(k, v) { this.attrs[k] = v; }
}

function loadTabs(opts) {
  const o = opts || {};
  const calls = { clear: [], removeRecent: [], toasts: [], removed: [] };
  const G = {
    ui: { toast: (m) => calls.toasts.push(m) },
    musicPlayer: {
      source: () => o.source || { id: '', name: '整个曲库' },
      track: () => (o.track === undefined ? null : o.track),
      clear: (src) => {
        calls.clear.push(src);
        if (o.clearFails) return Promise.reject(new Error('播放器未响应'));
        return Promise.resolve(true);
      }
    },
    musicPrefs: {
      removeRecent: (id) => calls.removeRecent.push(id)
    }
  };
  const sandbox = {
    window: { Garden: G }, console, Promise,
    document: { createElement: (tag) => new FakeNode(tag) }
  };
  vm.createContext(sandbox);
  vm.runInContext(TABS_SRC, sandbox);
  return { G, tabs: G.musicSwitchTabs, calls };
}

test('tabEl：正在播放 / 高亮的标签也有 ×，标题与删除标记按是否在播区分', () => {
  const { tabs } = loadTabs();
  const live = tabs.tabEl({ id: 'online:88', name: '深夜歌单', temp: true }, true, true);
  assert.equal(live.className, 'sw-tab is-active');
  const xs = live.children.filter((c) => c.className === 'sw-x');
  assert.equal(xs.length, 1, '当前激活标签也带 ×');
  assert.equal(xs[0].dataset.remove, 'online:88');
  assert.equal(xs[0].title, '关闭标签并停止播放');
  assert.equal(xs[0].attrs['role'], 'button');
  assert.ok(live.children.some((c) => c.className === 'sw-tag' && c.textContent === '在线'));
  const idle = tabs.tabEl({ id: 'pl1', name: '本地歌单', temp: false }, false, false);
  const ix = idle.children.filter((c) => c.className === 'sw-x')[0];
  assert.equal(ix.dataset.remove, 'pl1');
  assert.equal(ix.title, '从最近列表移除');
  const activeIdle = tabs.tabEl({ id: 'pl1', name: '本地歌单', temp: false }, true, false);
  assert.equal(activeIdle.children.filter((c) => c.className === 'sw-x').length, 1, '高亮但未在播也带 ×');
});

test('remove：正在播放的来源被叉掉 → 先停播清队列再移出最近列表', async () => {
  const entry = { id: 'online:88', name: '深夜歌单', temp: true };
  const { tabs, calls } = loadTabs({ source: { id: 'online:88', name: '深夜歌单', temp: true }, track: { id: 'online_wy_1' } });
  let removedHook = '';
  await tabs.remove(entry, { onRemoved: (id) => { removedHook = id; } });
  assert.deepEqual(JSON.parse(JSON.stringify(calls.clear)), [{ id: 'online:88', temp: true }]);
  assert.deepEqual(JSON.parse(JSON.stringify(calls.removeRecent)), ['online:88']);
  assert.equal(removedHook, 'online:88');
  assert.equal(calls.toasts[calls.toasts.length - 1], '已关闭标签并停止播放');
});

test('remove：非当前来源 / 队列已空 / 只是预览的标签只移出最近列表，不停播', async () => {
  const { tabs, calls } = loadTabs({ source: { id: 'pl2', name: '正在放' }, track: { id: 't2' } });
  await tabs.remove({ id: 'pl1', name: '别的歌单' }, { onRemoved: () => {} });
  assert.equal(calls.clear.length, 0);
  assert.deepEqual(JSON.parse(JSON.stringify(calls.removeRecent)), ['pl1']);
  assert.equal(calls.toasts[calls.toasts.length - 1], '已从最近列表移除（不影响正在播放）');
  const empty = loadTabs({ source: { id: 'pl1', name: '放完了' }, track: null });
  await empty.tabs.remove({ id: 'pl1', name: '放完了' }, {});
  assert.equal(empty.calls.clear.length, 0, '队列已经空了不算在播');
  assert.deepEqual(JSON.parse(JSON.stringify(empty.calls.removeRecent)), ['pl1']);
});

test('remove：播放器 clear 无响应时保留标签并提示失败', async () => {
  const { tabs, calls } = loadTabs({ source: { id: 'pl1', name: '本地歌单' }, track: { id: 't1' }, clearFails: true });
  let hookCalled = false;
  await tabs.remove({ id: 'pl1', name: '本地歌单' }, { onRemoved: () => { hookCalled = true; } });
  assert.deepEqual(JSON.parse(JSON.stringify(calls.clear)), [{ id: 'pl1', temp: false }]);
  assert.equal(calls.removeRecent.length, 0);
  assert.equal(hookCalled, false);
  assert.equal(calls.toasts[calls.toasts.length - 1], '播放器未响应，标签先留着');
});

test('music-switch 接线：标签条模块缺席不崩，面板仍能加载', () => {
  let captured = null;
  const G = {
    api: { call: () => Promise.resolve(null) },
    ui: { toast() {} },
    musicPlayer: { source: () => ({ id: '', name: '整个曲库' }), track: () => null, list: () => [], subscribe: () => () => {} },
    musicPrefs: { recents: () => [], RECENT_LIMIT: 4 },
    musicSwitchSource: { switchTo: () => Promise.resolve(null), loading: () => null },
    musicCardMenu: { closeQueue() {} },
    musicTrackSearch: null
  };
  const sandbox = { window: { Garden: G }, document: {}, console };
  vm.createContext(sandbox);
  vm.runInContext(SWITCH_SRC, sandbox);
  assert.equal(typeof G.musicSwitch.toggle, 'function');
  assert.equal(typeof G.musicSwitch.syncMore, 'function');
  assert.equal(captured, null);
});