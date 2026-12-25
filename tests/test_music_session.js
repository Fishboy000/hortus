/* 音乐播放器「在线会话快照 / 最近歌单 / 在线搜索队列」的存档契约（12-16 歌单面板 + 重启续播）：
   - 在线临时来源播过的队列 / 下标 / 进度 / 意图写进 SESSION_KEY；
   - 私有模式（localStorage 全新）重启后靠后端 ui_state 里的快照把在线歌单 / 在线搜索装回（暂停在原位）；
   - 切回本地来源立刻清掉快照；最近歌单只留 4 条、不重排、可移除；
   - 在线搜索队列单独记一份，切走再切回不丢。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const FAIL_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-fail.js'), 'utf8');
const ENGINE_SRC = FAIL_SRC + '\n' + fs.readFileSync(path.join(ROOT, 'web/js/views/music-engine.js'), 'utf8');
const PLAYER_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-player.js'), 'utf8');
const PREFS_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-prefs.js'), 'utf8');

class FakeAudio extends EventTarget {
  constructor() {
    super();
    this.paused = true;
    this.ended = false;
    this.currentTime = 0;
    this.duration = 180;
    this.volume = 0.64;
    this.readyState = 1;
    this.src = '';
  }
  play() { this.paused = false; this.dispatchEvent(new Event('play')); return Promise.resolve(); }
  pause() { if (!this.paused) { this.paused = true; this.dispatchEvent(new Event('pause')); } }
  load() { queueMicrotask(() => this.dispatchEvent(new Event('loadedmetadata'))); }
  removeAttribute(name) { if (name === 'src') this.src = ''; }
}

function makeStorage(seed) {
  const map = new Map(Object.entries(seed || {}));
  return {
    getItem: (key) => map.has(key) ? map.get(key) : null,
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
    clear: () => map.clear()
  };
}

function makeLocks() {
  let holder = null;
  return {
    request(name, options, callback) {
      if (options && options.ifAvailable && holder) return Promise.resolve(null);
      const token = {};
      holder = token;
      return Promise.resolve().then(() => callback(token)).then((value) => {
        if (holder === token) holder = null;
        return value;
      });
    }
  };
}

function makeDoc(storage, backend) {
  const audios = [];
  const document = {
    body: { children: [], appendChild(node) { this.children.push(node); return node; } },
    createElement(tag) {
      if (tag !== 'audio') throw new Error('unexpected element: ' + tag);
      const audio = new FakeAudio();
      audios.push(audio);
      return audio;
    }
  };
  const window = new EventTarget();
  const Garden = { ui: { toast() {} }, persist: {
    readJSON: (key, fallback) => {
      const raw = storage.getItem(key);
      if (raw === null) return fallback;
      try { return JSON.parse(raw); } catch { return fallback; }
    },
    set: (key, value) => storage.setItem(key, typeof value === 'string' ? value : JSON.stringify(value))
  } };
  window.Garden = Garden;
  window.navigator = { locks: makeLocks() };
  window.CustomEvent = class CustomEvent extends Event {
    constructor(type, init) { super(type); this.detail = init && init.detail; }
  };
  const fetchImpl = async (url, opts) => {
    const name = String(url).split('/api/')[1] || '';
    if (name === 'ui_state_get') return { json: async () => ({ ok: true, data: backend || {} }) };
    if (name === 'music_playlist_detail' || name === 'music_tracks') {
      const data = { tracks: (backend && backend.__tracks) || [] };
      if (name === 'music_playlist_detail' && backend && backend.__playlists) {
        let reqId = '';
        try { reqId = JSON.parse((opts && opts.body) || '{}').id || ''; } catch { /* 坏 body 当无 id */ }
        if (backend.__playlists[reqId]) data.playlist = backend.__playlists[reqId];
      }
      return { json: async () => ({ ok: true, data: data }) };
    }
    if (name === 'ui_state_set') {
      const patch = JSON.parse((opts && opts.body) || '{}').patch || {};
      Object.assign(backend || {}, patch);
    }
    return { json: async () => ({ ok: true, data: {} }) };
  };
  const sandbox = {
    window, document, navigator: window.navigator, localStorage: storage, Garden,
    CustomEvent: window.CustomEvent,
    fetch: fetchImpl, BroadcastChannel: undefined,
    setInterval, clearInterval, setTimeout, clearTimeout, queueMicrotask,
    Event, EventTarget, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite
  };
  vm.createContext(sandbox);
  vm.runInContext(ENGINE_SRC, sandbox);
  vm.runInContext(PREFS_SRC, sandbox);
  vm.runInContext(PLAYER_SRC, sandbox);
  return { window, storage, player: Garden.musicPlayer, prefs: Garden.musicPrefs };
}

function flush() { return new Promise((resolve) => setImmediate(resolve)); }
async function settle() { await flush(); await flush(); await flush(); }

function backendFrom(storage) {
  const out = {};
  ['dg-music-mode', 'dg-music-source', 'dg-music-volume', 'dg-music-playback',
    'dg-music-online-session-v1', 'dg-music-online-search-v1', 'dg-music-recent-v1'].forEach((key) => {
    const raw = storage.getItem(key);
    if (raw !== null) out[key] = raw;
  });
  return out;
}

const online = [
  { id: 'online_wy_1', title: '在线一', artist: '甲', duration: 100, online: true },
  { id: 'online_wy_2', title: '在线二', artist: '乙', duration: 120, online: true },
  { id: 'online_wy_3', title: '在线三', artist: '丙', duration: 140, online: true }
];

test('online playback writes a session snapshot with queue, index, position and intent', async (t) => {
  const storage = makeStorage({ 'dg-music-source': JSON.stringify({ id: 'pl1', name: '我的歌单' }) });
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await settle();
  await doc.player.playList(online, 1, { id: 'online', name: '在线搜索', temp: true });
  doc.player.seek(35);
  await settle();
  const snap = JSON.parse(storage.getItem('dg-music-online-session-v1'));
  assert.equal(snap.source.id, 'online');
  assert.equal(snap.source.temp, true);
  assert.equal(snap.queue.length, 3);
  assert.equal(snap.queue[1].id, 'online_wy_2');
  assert.equal(snap.queue[1].online, true);
  assert.equal('rel' in snap.queue[1], false, '快照只留播放要用的字段');
  assert.equal(snap.index, 1);
  assert.ok(Math.abs(snap.position - 35) <= 1, '进度写进快照');
  assert.equal(snap.intent, true);
  assert.equal(JSON.parse(storage.getItem('dg-music-source')).id, 'pl1', '本地来源不被顶替');
});

test('private-mode restart restores the online queue paused at the saved position', async (t) => {
  const storage = makeStorage({ 'dg-music-source': JSON.stringify({ id: 'pl1', name: '我的歌单' }) });
  const first = makeDoc(storage);
  first.player.init();
  await settle();
  await first.player.playList(online, 1, { id: 'online:88', name: '深夜歌单', temp: true });
  first.player.seek(52);
  await settle();
  first.player.destroy();
  const backend = backendFrom(storage);

  /* 私有模式：localStorage 全新，只剩后端 ui_state。 */
  const fresh = makeStorage();
  const second = makeDoc(fresh, backend);
  t.after(() => second.player.destroy());
  second.player.init();
  await settle();
  const snap = second.player.snapshot();
  assert.equal(second.player.source().id, 'online:88');
  assert.equal(second.player.source().name, '深夜歌单');
  assert.equal(second.player.source().temp, true);
  assert.equal(second.player.list().length, 3);
  assert.equal(snap.track.id, 'online_wy_2');
  assert.equal(snap.playing, false, '重启后先停着，等用户点播放');
  assert.ok(Math.abs(snap.time - 52) <= 1, '位置停在关软件那一刻');
  assert.equal(snap.position, 2);

  /* 点播放：从 52 秒接着放，不回到 0、不回本地来源。 */
  await second.player.toggle(true);
  await settle();
  assert.equal(second.player.snapshot().playing, true);
  assert.ok(Math.abs(second.player.snapshot().time - 52) <= 1);
  assert.equal(second.player.source().id, 'online:88');
  assert.equal(JSON.parse(fresh.getItem('dg-music-source')).id, 'pl1', '本地来源原封不动');
});

test('restore() uses the session snapshot instead of falling back to the local source', async (t) => {
  /* 启动时还没存档（队列空），之后 localStorage 里只剩后端回来的「在线 + 快照」：
     restore 要装回在线队列（不退回本地来源、不说「已切回本地」），并按 play 参数起播。 */
  const storage = makeStorage();
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await settle();
  const notices = [];
  doc.window.addEventListener('garden:music-notice', (e) => notices.push(e.detail && e.detail.message));
  const state = {
    source: { id: 'online', name: '在线搜索', temp: true }, trackId: 'online_wy_3',
    position: 20, intent: true, mode: 'shuffle', volume: 0.5
  };
  storage.setItem('dg-music-source', JSON.stringify({ id: 'pl1', name: '我的歌单' }));
  storage.setItem('dg-music-shared-state-v1', JSON.stringify(state));
  storage.setItem('dg-music-playback', JSON.stringify(state));
  storage.setItem('dg-music-online-session-v1', JSON.stringify({
    source: { id: 'online', name: '在线搜索', temp: true },
    queue: online, index: 2, position: 20, intent: true
  }));
  assert.equal(await doc.player.restore(true), true);
  await settle();
  const snap = doc.player.snapshot();
  assert.equal(doc.player.source().id, 'online');
  assert.equal(doc.player.source().temp, true);
  assert.equal(snap.track.id, 'online_wy_3');
  assert.equal(snap.playing, true);
  assert.ok(Math.abs(snap.time - 20) <= 1);
  assert.equal(notices.some((m) => m && m.indexOf('在线试听') >= 0), false, '有快照就不该提示「已回到本地」');
  assert.equal(JSON.parse(storage.getItem('dg-music-source')).id, 'pl1', '本地来源仍原封不动');
});

test('switching to a local source clears the online session snapshot', async (t) => {
  const storage = makeStorage();
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await settle();
  await doc.player.playList(online, 0, { id: 'online', name: '在线搜索', temp: true });
  assert.ok(JSON.parse(storage.getItem('dg-music-online-session-v1')).queue.length === 3);
  await doc.player.playList([{ id: 'a', title: 'A', artist: '本地', duration: 100 }], 0, { id: 'pl1', name: '我的歌单' });
  assert.equal(JSON.parse(storage.getItem('dg-music-online-session-v1')), null);
  assert.equal(JSON.parse(storage.getItem('dg-music-source')).id, 'pl1');
});

test('recents keep four tabs, never reorder an old one, and can be removed', async (t) => {
  const storage = makeStorage();
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await settle();
  for (const id of ['pl1', 'pl2', 'pl3', 'pl4', 'pl5']) {
    await doc.player.playList([{ id: 't' + id, title: id, artist: '', duration: 90 }], 0, { id: id, name: '歌单' + id });
  }
  let list = doc.prefs.recents();
  assert.deepEqual([...list.map((e) => e.id)], ['pl2', 'pl3', 'pl4', 'pl5'], '只留最近 4 条，挤掉最旧');
  await doc.player.playList([{ id: 'tp2', title: 'p2', artist: '', duration: 90 }], 0, { id: 'pl2', name: '歌单2' });
  list = doc.prefs.recents();
  assert.deepEqual([...list.map((e) => e.id)], ['pl2', 'pl3', 'pl4', 'pl5'], '点回旧歌单不把它的标签挪到最前');
  doc.prefs.removeRecent('pl3');
  assert.deepEqual([...doc.prefs.recents().map((e) => e.id)], ['pl2', 'pl4', 'pl5']);
  await doc.player.playList(online, 0, { id: 'online', name: '在线搜索', temp: true });
  list = doc.prefs.recents();
  assert.deepEqual([...list.map((e) => e.id)], ['pl2', 'pl4', 'pl5', 'online']);
  assert.equal(list[3].temp, true, '在线搜索记成临时来源');
  assert.equal(list[3].name, '在线搜索');
});

test('online search queue is remembered separately and survives switching away', async (t) => {
  const storage = makeStorage();
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await settle();
  doc.prefs.rememberSearch(online);
  await doc.player.playList(online, 0, { id: 'online', name: '在线搜索', temp: true });
  await doc.player.playList([{ id: 'a', title: 'A', artist: '', duration: 100 }], 0, { id: 'pl1', name: '我的歌单' });
  const saved = doc.prefs.readSearch();
  assert.equal(saved.length, 3);
  assert.equal(saved[1].id, 'online_wy_2');
  assert.equal(saved[1].online, true);
  assert.equal(JSON.parse(storage.getItem('dg-music-online-session-v1')), null, '切本地清会话快照，但不碰搜索队列');
  assert.ok(doc.prefs.recents().some((e) => e.id === 'online' && e.temp));
});

test('engine keeps the pending seek position in snapshots until metadata arrives', async () => {
  const audio = new FakeAudio();
  audio.readyState = 0;
  audio.load = function () { /* 元数据晚点才到 */ };
  const sandbox = { Math, Number, String, Object, Array, JSON, Date, isFinite, Set, isNaN, console };
  sandbox.window = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(ENGINE_SRC + '\nwindow.__Engine = window.Garden.MusicEngine;', sandbox);
  const engine = new sandbox.__Engine(audio);
  engine.load([{ id: 'x', title: 'X', duration: 180 }], 0, { id: 'online', name: '在线搜索', temp: true },
    { play: false, position: 42 });
  assert.equal(engine.snapshot().time, 42, '元数据没到前快照时间照要落的位置读，别先写成 0');
  audio.readyState = 1;
  audio.dispatchEvent(new Event('loadedmetadata'));
  await flush();
  assert.equal(audio.currentTime, 42);
  assert.equal(engine.snapshot().time, 42);
});

test('pinned online playlist counts as the default source and restores from its snapshot', async (t) => {
  const storage = makeStorage();
  storage.setItem('dg-music-recent-v1', JSON.stringify([
    { id: 'online:456', name: '固定歌单', temp: false },
    { id: 'online:789', name: '临时歌单', temp: true }
  ]));
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await settle();
  const rec = doc.prefs.recents();
  assert.equal(rec.find((e) => e.id === 'online:456').temp, false, '固定歌单不因 online: 前缀被当成临时');
  assert.equal(rec.find((e) => e.id === 'online:789').temp, true, '没固定的在线歌单仍是临时');

  await doc.player.playList(online, 1, { id: 'online:456', name: '固定歌单' });
  assert.equal(JSON.parse(storage.getItem('dg-music-source')).id, 'online:456',
    '固定在线歌单要写进默认来源');
  assert.equal(JSON.parse(storage.getItem('dg-music-source')).temp, undefined);
  assert.equal(JSON.parse(storage.getItem('dg-music-online-session-v1')), null,
    '默认来源不写临时会话快照');
  assert.equal(doc.prefs.recents().find((e) => e.id === 'online:456').temp, false);

  // 重启（私密模式，本地 localStorage 空）：只带着后端口径的存档，按快照歌单详情装回
  const backend = backendFrom(storage);
  const fresh = makeStorage();
  backend.__tracks = online.map((x) => ({ ...x }));
  const doc2 = makeDoc(fresh, backend);
  t.after(() => doc2.player.destroy());
  doc2.player.init();
  await settle();
  assert.equal(await doc2.player.restore(false), true);
  await settle();
  assert.equal(doc2.player.source().id, 'online:456');
  assert.equal(doc2.player.source().name, '固定歌单');
  assert.equal(doc2.player.source().temp, undefined);
  assert.equal(doc2.player.track().id, 'online_wy_2');
  assert.equal(doc2.player.list().length, 3);
});

test('corrupt or hostile saved session / search / recents data falls back safely', async (t) => {
  const storage = makeStorage({
    'dg-music-online-session-v1': '{bad json',
    'dg-music-online-search-v1': JSON.stringify({ name: '在线搜索', queue: 'not-an-array' }),
    'dg-music-recent-v1': JSON.stringify([null, 'x', { id: 5 }, { id: 'pl1', name: '歌单一' }, { id: 'pl1', name: '重复' }, { name: '没有 id' }])
  });
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  assert.equal(doc.prefs.readSession(), null, '坏 JSON 当没有快照');
  assert.deepEqual([...doc.prefs.readSearch()], [], '队列不是数组按空处理');
  assert.deepEqual([...doc.prefs.recents().map((e) => e.id)], ['pl1'], '脏条目 / 重复 id 过滤掉');

  const seed = (obj, raw) => storage.setItem('dg-music-online-session-v1', raw !== undefined ? raw : JSON.stringify(obj));
  seed({ source: { id: 'pl1', name: '本地歌单' }, queue: online, index: 1, position: 5 });
  assert.equal(doc.prefs.readSession(), null, '非临时来源不算在线会话');
  seed({ source: { id: 'online', name: '在线搜索', temp: true }, queue: [], index: 0, position: 0 });
  assert.equal(doc.prefs.readSession(), null, '空队列不装回');
  seed({ source: { id: 'online', name: '在线搜索', temp: true }, queue: [{ title: '缺 id' }], index: 0, position: 0 });
  assert.equal(doc.prefs.readSession(), null, '队列里全没有 id 也算空');
  seed({ source: { id: 'online', name: '在线搜索', temp: true }, queue: online, index: 99, position: -7 });
  const clamped = doc.prefs.readSession();
  assert.equal(clamped.index, 2, '越界下标夹回最后一首');
  assert.equal(clamped.position, 0, '负进度归零');
  assert.equal(clamped.queue.length, 3);

  doc.prefs.rememberSearch([null, { title: '缺 id' }, online[1]]);
  const search = doc.prefs.readSearch();
  assert.deepEqual([...search.map((x) => x.id)], ['online_wy_2'], '搜索队列只留有效且带 id 的曲目');
});

test('corrupt online snapshot at restart falls back to the local source and explains why', async (t) => {
  const backend = {
    'dg-music-source': JSON.stringify({ id: 'pl1', name: '我的歌单' }),
    'dg-music-shared-state-v1': JSON.stringify({
      source: { id: 'online', name: '在线搜索', temp: true }, trackId: 'online_wy_2',
      position: 30, intent: false, mode: 'order', volume: 0.6
    }),
    'dg-music-playback': JSON.stringify({
      source: { id: 'online', name: '在线搜索', temp: true }, trackId: 'online_wy_2',
      position: 30, intent: false, mode: 'order', volume: 0.6
    }),
    'dg-music-online-session-v1': JSON.stringify({ source: { id: 'online', temp: true }, queue: [], index: 0, position: 0 }),
    __tracks: [{ id: 'loc1', title: '本地一', artist: '甲', duration: 120 }]
  };
  const fresh = makeStorage();
  const doc = makeDoc(fresh, backend);
  t.after(() => doc.player.destroy());
  const notices = [];
  doc.window.addEventListener('garden:music-notice', (e) => notices.push(e.detail && e.detail.message));
  doc.player.init();
  await settle();
  assert.equal(await doc.player.restore(false), true, '坏快照仍能回到本地来源把曲目拉起来');
  await settle();
  assert.equal(doc.player.source().id, 'pl1', '回到用户原本选的本地歌单');
  assert.equal(doc.player.list().length, 1);
  assert.equal(doc.player.snapshot().playing, false);
  assert.ok(notices.some((m) => m && m.indexOf('已回到「我的歌单」') >= 0), '提示说清楚已回到本地来源');
  assert.equal(JSON.parse(fresh.getItem('dg-music-online-session-v1')), null, '坏快照被清成 null');
});

test('recents only treat strict boolean true as temp, and fixed online ids stay default', (t) => {
  const storage = makeStorage({
    'dg-music-recent-v1': JSON.stringify([
      { id: 'online:1', name: '固定一', temp: 'false' },
      { id: 'online:2', name: '固定二', temp: 1 },
      { id: 'online:3', name: '固定三', temp: false },
      { id: 'online', name: '在线搜索', temp: false }
    ])
  });
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  const rec = doc.prefs.recents();
  assert.deepEqual([...rec.map((e) => [e.id, e.temp])], [
    ['online:1', false], ['online:2', false], ['online:3', false], ['online', true]
  ]);
});

test('loadSource prefers the backend playlist name over a stale tab name', async (t) => {
  const storage = makeStorage();
  const backend = {
    __tracks: online.map((x) => ({ ...x })),
    __playlists: { 'online:456': { id: 'online:456', name: '改名后的固定歌单', online: true } }
  };
  const doc = makeDoc(storage, backend);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await settle();
  const n = await doc.player.loadSource('online:456', '旧标签名');
  await settle();
  assert.equal(n, 3);
  assert.equal(doc.player.source().id, 'online:456');
  assert.equal(doc.player.source().name, '改名后的固定歌单');
  assert.equal(doc.player.source().temp, undefined, '固定在线歌单按默认来源写入');
});

test('online playlist browser cache round-trips, caps at 8 and rejects bad data', () => {
  const storage = makeStorage();
  const doc = makeDoc(storage);
  const tracks = online.map((x, i) => ({ online_id: 'online_wy_' + (i + 1), title: x.title, artist: x.artist, duration: x.duration }));
  doc.prefs.saveOnlineCache('online:6781509488', '纯音乐', tracks);
  const hit = doc.prefs.readOnlineCache('online:6781509488');
  assert.equal(hit.name, '纯音乐');
  assert.equal(hit.tracks.length, 3);
  assert.equal(hit.tracks[0].id, 'online_wy_1');
  assert.equal(hit.tracks[0].online, true);
  assert.equal(doc.prefs.readOnlineCache('pl1'), null, '非在线 id 不读缓存');
  for (let i = 0; i < 10; i++) doc.prefs.saveOnlineCache('online:' + (100 + i), '歌单' + i, tracks);
  const all = JSON.parse(storage.getItem('dg-music-online-cache-v1'));
  assert.equal(Object.keys(all).length, 8, '最多保留 8 张歌单');
  assert.ok(all['online:109'], '同毫秒连续保存也保留最新一张');
  storage.setItem('dg-music-online-cache-v1', '{坏 json');
  assert.equal(doc.prefs.readOnlineCache('online:6781509488'), null);
});

test('browser online cache keeps long playlists and enforces size budget', () => {
  const storage = makeStorage();
  const doc = makeDoc(storage);
  const long = Array.from({ length: 1200 }, (_, i) => ({
    online_id: 'online_wy_' + i, title: '长歌单第' + i + '首', artist: '甲', duration: 180
  }));
  doc.prefs.saveOnlineCache('online:888', '超长歌单', long);
  assert.equal(doc.prefs.readOnlineCache('online:888').tracks.length, 1200, '超过 500 首不再截断');
  for (let i = 0; i < 16; i++) {
    const bulky = Array.from({ length: 500 }, (_, j) => ({
      online_id: 'online_wy_' + j, title: '大标题' + '字'.repeat(180) + i + '_' + j, artist: '乙', duration: 180
    }));
    doc.prefs.saveOnlineCache('online:' + (200 + i), '预算歌单' + i, bulky);
  }
  const raw = storage.getItem('dg-music-online-cache-v1') || '';
  assert.ok(raw.length <= 2 * 1024 * 1024, '总字符数压在 2MB 预算内');
  assert.ok(doc.prefs.readOnlineCache('online:215'), '最新写入的预算歌单仍在');
  assert.equal(doc.prefs.readOnlineCache('online:200'), null, '最旧的超预算歌单被淘汰');
});

test('existing online session snapshot prewarms a missing browser playlist cache', () => {
  const storage = makeStorage({
    'dg-music-online-session-v1': JSON.stringify({
      source: { id: 'online:6781509488', name: 'Pure｜纯音乐', temp: true },
      queue: online.map((x) => ({ ...x })), index: 1, position: 20, intent: false, at: 1
    })
  });
  const doc = makeDoc(storage);
  const warm = doc.prefs.readOnlineCache('online:6781509488');
  assert.ok(warm, '旧会话同来源时直接复用队列');
  assert.equal(warm.tracks.length, 3);
  assert.equal(warm.name, 'Pure｜纯音乐');
  assert.equal(warm.at, 0, '标记为待后台校验');
  assert.equal(doc.prefs.readOnlineCache('online:999'), null, '别的歌单不串用会话队列');
  doc.prefs.saveOnlineCache('online:6781509488', warm.name, warm.tracks);
  assert.ok(doc.prefs.readOnlineCache('online:6781509488').at > 0, '刷新写回后成为正式缓存');
});

test('clear() stops playback and wipes queue, state, session and playback snapshots', async (t) => {
  const storage = makeStorage({ 'dg-music-source': JSON.stringify({ id: 'pl1', name: '我的歌单' }) });
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await settle();
  await doc.player.playList(online, 1, { id: 'online:88', name: '深夜歌单', temp: true });
  doc.player.seek(42);
  await settle();
  assert.equal(doc.player.snapshot().playing, true);
  await doc.player.clear({ id: 'online:88', temp: true });
  await settle();
  assert.equal(doc.player.snapshot().track, null);
  assert.equal(doc.player.list().length, 0);
  assert.equal(doc.player.snapshot().playing, false);
  assert.equal(doc.player.wantsPlay(), false);
  assert.equal(doc.player.source().id, '');
  assert.equal(doc.player.source().name, '整个曲库');
  assert.equal(JSON.parse(storage.getItem('dg-music-shared-state-v1')), null);
  assert.equal(JSON.parse(storage.getItem('dg-music-playback')), null);
  assert.equal(JSON.parse(storage.getItem('dg-music-online-session-v1')), null);
  assert.equal(JSON.parse(storage.getItem('dg-music-shared-queue-v1')).queue.length, 0);
  assert.equal(JSON.parse(storage.getItem('dg-music-source')).id, 'pl1', '临时来源不顶替本地默认来源');
  assert.equal(await doc.player.restore(true), false, '清空后没有存档可恢复，不会自己播起来');
});

test('clear() of a live local playlist resets the saved default source', async (t) => {
  const storage = makeStorage();
  const doc = makeDoc(storage);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await settle();
  await doc.player.playList([{ id: 'a1', title: '本地歌', artist: '甲', duration: 100 }], 0,
    { id: 'pl9', name: '我的歌单' });
  await settle();
  assert.equal(JSON.parse(storage.getItem('dg-music-source')).id, 'pl9');
  await doc.player.clear({ id: 'pl9', temp: false });
  await settle();
  assert.equal(JSON.parse(storage.getItem('dg-music-source')).id, '');
  assert.equal(doc.prefs.localSource().id, '');
  assert.equal(doc.player.snapshot().track, null);
  assert.equal(JSON.parse(storage.getItem('dg-music-shared-state-v1')), null);
});