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

function makeStorage() {
  const map = new Map();
  return {
    getItem: (key) => map.has(key) ? map.get(key) : null,
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
    clear: () => map.clear()
  };
}

function makeBus() {
  const channels = new Set();
  class Channel {
    constructor(name) { this.name = name; channels.add(this); }
    postMessage(message) {
      queueMicrotask(() => {
        channels.forEach((channel) => {
          if (channel !== this) channel.onmessage && channel.onmessage({ data: structuredClone(message) });
        });
      });
    }
    close() { channels.delete(this); }
  }
  return Channel;
}

function makeLocks() {
  let holder = null;
  return {
    holder: () => holder,
    request(name, options, callback) {
      if (options && options.ifAvailable && holder) return Promise.resolve(null);
      const token = {};
      holder = token;
      const result = Promise.resolve().then(() => callback(token));
      return result.then((value) => {
        if (holder === token) holder = null;
        return value;
      });
    }
  };
}

function makeDocument() {
  const audios = [];
  const body = { children: [], appendChild(node) { this.children.push(node); return node; } };
  return {
    body,
    audios,
    createElement(tag) {
      if (tag !== 'audio') throw new Error('unexpected element: ' + tag);
      const audio = new FakeAudio();
      audios.push(audio);
      return audio;
    }
  };
}

function makeFetch(backend, tracks) {
  return async (url) => {
    const name = String(url).split('/api/')[1] || '';
    const data = name === 'music_tracks' ? { tracks: tracks || [] } : (name === 'ui_state_get' ? backend : null);
    return { json: async () => ({ ok: true, data: data }) };
  };
}

function makeDoc(storage, Channel, locks, fetchImpl) {
  const document = makeDocument();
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
  window.BroadcastChannel = Channel;
  window.navigator = { locks };
  window.CustomEvent = class CustomEvent extends Event {
    constructor(type, init) { super(type); this.detail = init && init.detail; }
  };
  const sandbox = {
    window, document, navigator: window.navigator, BroadcastChannel: Channel,
    CustomEvent: window.CustomEvent, localStorage: storage, Garden,
    fetch: fetchImpl || (async () => ({ json: async () => ({ ok: true, data: {} }) })),
    setInterval, clearInterval, setTimeout, clearTimeout, queueMicrotask,
    Event, EventTarget, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite
  };
  vm.createContext(sandbox);
  vm.runInContext(ENGINE_SRC, sandbox);
  vm.runInContext(PREFS_SRC, sandbox);
  vm.runInContext(PLAYER_SRC, sandbox);
  return { window, document, player: Garden.musicPlayer };
}

function flush() { return new Promise((resolve) => setImmediate(resolve)); }
const tracks = [
  { id: 'a', title: 'A', artist: 'Artist', duration: 100 },
  { id: 'b', title: 'B', artist: 'Artist', duration: 120 },
  { id: 'c', title: 'C', artist: 'Artist', duration: 140 }
];

test('engine keeps order, loop and shuffle semantics', async () => {
  const audio = new FakeAudio();
  const engine = new (require('node:vm').runInNewContext(
    ENGINE_SRC + ';window.Garden.MusicEngine', { window: { Garden: {} }, EventTarget, Event, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite }
  ))(audio, () => {});
  engine.load(tracks, 0, { id: '', name: 'test' }, { play: true });
  engine.next();
  assert.equal(engine.track().id, 'b');
  engine.next();
  assert.equal(engine.track().id, 'c');
  engine.next();
  assert.equal(engine.track().id, 'c');
  assert.equal(engine.snapshot().playing, false);
  engine.setMode('loop');
  engine.next();
  assert.equal(engine.track().id, 'a');
  engine.setMode('shuffle');
  engine.playAt(0);
  engine.next();
  assert.notEqual(engine.track().id, 'a');
  engine.destroy();
});

test('engine drops current track without deleting source data', async () => {
  const audio = new FakeAudio();
  const Engine = require('node:vm').runInNewContext(
    ENGINE_SRC + ';window.Garden.MusicEngine', { window: { Garden: {} }, EventTarget, Event, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite }
  );
  const engine = new Engine(audio, () => {});
  engine.load(tracks, 1, { id: '', name: 'test' }, { play: true });
  assert.equal(engine.dropTrack('b'), true);
  assert.deepEqual(engine.list().map((t) => t.id), ['a', 'c']);
  assert.equal(engine.track().id, 'c');
  assert.equal(tracks.length, 3);
  engine.destroy();
});

test('engine removes one-shot seek callback after metadata arrives', async () => {
  class SlowAudio extends FakeAudio {
    constructor() { super(); this.readyState = 0; this.playCalls = 0; }
    load() {}
    play() { this.playCalls += 1; return super.play(); }
  }
  const audio = new SlowAudio();
  const Engine = require('node:vm').runInNewContext(
    ENGINE_SRC + ';window.Garden.MusicEngine', { window: { Garden: {} }, EventTarget, Event, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite }
  );
  const engine = new Engine(audio, () => {});
  engine.load(tracks, 0, { id: '', name: 'test' }, { play: false });
  engine.seekAfterLoad(10, () => engine.startPlay());
  audio.dispatchEvent(new Event('loadedmetadata'));
  assert.equal(audio.playCalls, 1);
  engine.seekAfterLoad(20);
  audio.dispatchEvent(new Event('loadedmetadata'));
  assert.equal(audio.playCalls, 1);
  engine.destroy();
});

test('engine saves the next track after ended advances the queue', async () => {
  const audio = new FakeAudio();
  const events = [];
  const Engine = require('node:vm').runInNewContext(
    ENGINE_SRC + ';window.Garden.MusicEngine', { window: { Garden: {} }, EventTarget, Event, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite }
  );
  const engine = new Engine(audio, (event) => events.push(event));
  engine.load(tracks, 0, { id: '', name: 'test' }, { play: false });
  events.length = 0;
  audio.dispatchEvent(new Event('ended'));
  assert.equal(engine.track().id, 'b');
  assert.equal(events[events.length - 1].type, 'save');
  assert.equal(events[events.length - 1].snapshot.track.id, 'b');
  engine.destroy();
});

test('engine ignores stale play rejection after switching tracks', async () => {
  class RejectingAudio extends FakeAudio {
    constructor() { super(); this.calls = []; }
    play() {
      this.paused = false;
      return new Promise((resolve, reject) => this.calls.push({ resolve, reject }));
    }
  }
  const audio = new RejectingAudio();
  const Engine = require('node:vm').runInNewContext(
    ENGINE_SRC + ';window.Garden.MusicEngine', { window: { Garden: {} }, EventTarget, Event, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite }
  );
  const engine = new Engine(audio, () => {});
  engine.load(tracks, 0, { id: '', name: 'test' }, { play: true });
  engine.next();
  audio.calls[0].reject(new Error('aborted'));
  await flush();
  assert.equal(engine.track().id, 'b');
  assert.equal(engine.wantsPlay(), true);
  assert.equal(engine.snapshot().playing, true);
  engine.destroy();
});

test('a track whose source is dead does not stop the next one from playing', async () => {
  /* 用户实测的边界：刚打开音乐库、还没播过任何东西，第一首点开就没版权。
     源坏时 play() 会立刻 reject，紧接着 error 事件到 —— 跳过去的那首必须自己播，
     不能停在暂停状态。 */
  class BrokenFirst extends FakeAudio {
    constructor() { super(); this.calls = 0; }
    play() {
      this.calls += 1;
      this.paused = false;
      if (this.calls > 1) return Promise.resolve();
      queueMicrotask(() => this.dispatchEvent(new Event('error')));
      return Promise.reject(Object.assign(new Error('no supported source'), { name: 'NotSupportedError' }));
    }
  }
  const audio = new BrokenFirst();
  const Engine = vm.runInNewContext(
    ENGINE_SRC + ';window.Garden.MusicEngine',
    { window: { Garden: {} }, EventTarget, Event, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite }
  );
  const engine = new Engine(audio, () => {});
  const online = tracks.map((t) => Object.assign({}, t, { online: true }));
  engine.load(online, 0, { id: 'online', name: '在线搜索' }, { play: true, intent: true });
  await flush();
  assert.equal(engine.track().id, 'b');
  assert.equal(engine.wantsPlay(), true, '跳过坏歌后仍应保持播放意图');
  assert.equal(engine.snapshot().playing, true, '下一首应该自动播，不是停在暂停');
  assert.equal(audio.paused, false);
  engine.destroy();
});

test('a blocked autoplay keeps the intent and asks for one click', async () => {
  /* 点播在 A 窗口、真正持有 audio 的 leader 在 B 窗口时，手势传不过去，
     浏览器会拒掉 play()。这时不能把播放意图清掉，也不能闷着不吭声。 */
  class BlockedAudio extends FakeAudio {
    constructor() { super(); this.calls = 0; }
    play() {
      this.calls += 1;
      return Promise.reject(Object.assign(new Error('blocked'), { name: 'NotAllowedError' }));
    }
  }
  const audio = new BlockedAudio();
  const events = [];
  const Engine = vm.runInNewContext(
    ENGINE_SRC + ';window.Garden.MusicEngine',
    { window: { Garden: {} }, EventTarget, Event, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite }
  );
  const engine = new Engine(audio, (event) => events.push(event));
  engine.load(tracks, 0, { id: '', name: 'test' }, { play: true, intent: true });
  await flush();
  assert.equal(engine.wantsPlay(), true, '被浏览器拦下不该清掉播放意图');
  const note = events.filter((event) => event.type === 'notice').pop();
  assert.ok(note && note.message.indexOf('点一下') >= 0, '要告诉用户点一下继续');
  engine.destroy();
});

test('pet summon resumes from where it stopped, even after a manual pause', async () => {
  /* 用户的真实路径：手动暂停 → 收起卡片（softPause 只停音频、不动位置）
     → 点桌宠花瓣，应该原地接着放，而不是回到 0 或干脆不动（12-15 唤出即播）。 */
  const audio = new FakeAudio();
  const Engine = vm.runInNewContext(
    ENGINE_SRC + ';window.Garden.MusicEngine',
    { window: { Garden: {} }, EventTarget, Event, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite }
  );
  const engine = new Engine(audio, () => {});
  engine.load(tracks, 1, { id: '', name: 'test' }, { play: true, intent: true });
  await flush();
  audio.currentTime = 42;
  engine.toggle(false);                       // 手动暂停：意图跟着清掉
  await flush();
  assert.equal(engine.wantsPlay(), false);
  engine.softPause();                         // 收起卡片：不再改意图、不动位置
  assert.equal(engine.track().id, tracks[1].id, '收起卡片不许动队列');
  assert.equal(audio.currentTime, 42, '收起卡片不许改位置');
  engine.toggle(true);                        // 桌宠唤出
  await flush();
  assert.equal(engine.wantsPlay(), true, '唤出起播要重新立起意图');
  assert.equal(engine.snapshot().playing, true);
  assert.equal(audio.currentTime, 42, '要从停下的位置接着放');
  engine.destroy();
});

test('documents without Web Locks fail closed instead of creating duplicate audio', async (t) => {
  t.after(() => { a.player.destroy(); b.player.destroy(); });
  const storage = makeStorage();
  const Channel = makeBus();
  const a = makeDoc(storage, Channel, null);
  const b = makeDoc(storage, Channel, null);
  a.player.init();
  b.player.init();
  await flush();
  assert.equal(a.player.isLeader(), false);
  assert.equal(b.player.isLeader(), false);
  assert.equal(a.document.audios.length + b.document.audios.length, 0);
});

test('two documents share one audio, queue and transport', async (t) => {
  t.after(() => { a.player.destroy(); b.player.destroy(); });
  const storage = makeStorage();
  const Channel = makeBus();
  const locks = makeLocks();
  const a = makeDoc(storage, Channel, locks);
  const b = makeDoc(storage, Channel, locks);
  a.player.init();
  b.player.init();
  await flush();
  assert.equal(a.player.isLeader() !== b.player.isLeader(), true);
  assert.equal(a.document.audios.length + b.document.audios.length, 1);

  const count = await b.player.playList(tracks, 1, { id: '', name: 'test' });
  await flush();
  assert.equal(count, 3);
  assert.equal(a.player.track().id, 'b');
  assert.equal(b.player.track().id, 'b');
  assert.equal(a.player.snapshot().playing, true);
  assert.equal(b.player.snapshot().playing, true);

  await a.player.next();
  await flush();
  assert.equal(a.player.track().id, 'c');
  assert.equal(b.player.track().id, 'c');

  await b.player.setVolume(0.3);
  await flush();
  assert.equal(a.player.snapshot().volume, 0.3);
  assert.equal(b.player.snapshot().volume, 0.3);

  storage.setItem('dg-music-shared-state-v1', JSON.stringify({
    source: { id: '', name: 'test' }, trackId: 'a', position: 0,
    intent: false, mode: 'order', volume: 0.3
  }));
  const staleStorage = new Event('storage');
  staleStorage.key = 'dg-music-shared-state-v1';
  staleStorage.newValue = storage.getItem('dg-music-shared-state-v1');
  b.window.dispatchEvent(staleStorage);
  assert.equal(b.player.track().id, 'c');

  a.player.destroy();
  await flush();
  await new Promise((resolve) => setTimeout(resolve, 2600));
  assert.equal(b.player.isLeader(), true);
  assert.equal(b.player.track().id, 'c');
  assert.equal(b.player.snapshot().playing, true);
  assert.equal(b.document.audios.length, 1);
  b.player.destroy();
});

test('restart keeps mode, volume and the archived track position', async (t) => {
  /* 私有模式下重启 = localStorage 全空，只剩后端 ui_state 里的存档。 */
  const storage = makeStorage();
  const backend = {
    'dg-music-playback': {
      source: { id: '', name: '整个曲库' }, trackId: 'c', position: 42,
      intent: false, mode: 'loop', volume: 0.4
    }
  };
  const doc = makeDoc(storage, makeBus(), makeLocks(), makeFetch(backend, tracks));
  t.after(() => doc.player.destroy());
  doc.player.init();
  await flush();
  await flush();
  assert.equal(doc.player.mode(), 'loop');
  assert.equal(doc.player.snapshot().volume, 0.4);
  assert.equal(JSON.parse(storage.getItem('dg-music-playback')).trackId, 'c');

  assert.equal(await doc.player.restore(), true);
  assert.equal(doc.player.track().id, 'c');
  assert.equal(doc.player.snapshot().time, 42);
  assert.equal(doc.player.snapshot().playing, false);
  /* 关软件（leader 退位）也不许把存档写成空。 */
  doc.player.destroy();
  assert.equal(JSON.parse(storage.getItem('dg-music-playback')).trackId, 'c');
});

test('restore falls back to the whole library when the archived playlist is gone', async (t) => {
  const storage = makeStorage();
  storage.setItem('dg-music-shared-state-v1', JSON.stringify({
    source: { id: 'online', name: '在线' }, trackId: 'b', position: 12,
    intent: false, mode: 'order', volume: 0.64
  }));
  const calls = [];
  const fetchImpl = async (url) => {
    const name = String(url).split('/api/')[1] || '';
    calls.push(name);
    if (name === 'music_playlist_detail') {
      return { json: async () => ({ ok: false, error: { message: '歌单不存在：online' } }) };
    }
    if (name === 'music_tracks') {
      return { json: async () => ({ ok: true, data: { tracks } }) };
    }
    return { json: async () => ({ ok: true, data: {} }) };
  };
  const doc = makeDoc(storage, makeBus(), makeLocks(), fetchImpl);
  t.after(() => doc.player.destroy());
  doc.player.init();
  await flush();
  await flush();

  assert.equal(await doc.player.restore(), true);
  assert.equal(doc.player.track().id, 'b');
  assert.equal(doc.player.source().id, '');
  assert.equal(doc.player.snapshot().time, 12);
  assert.deepEqual(calls.filter((name) => name.indexOf('music_') === 0),
    ['music_playlist_detail', 'music_tracks']);
});

test('an online queue never overwrites the local source key', async (t) => {
  /* 用户实测的路径：先在「我的歌单」听，再去在线搜一首。在线队列只是当次会话的，
     不能把「用户选的来源」改成一个搜出来的东西 —— 否则重启后来源就变味了。 */
  const storage = makeStorage();
  storage.setItem('dg-music-source', JSON.stringify({ id: 'pl1', name: '我的歌单' }));
  const doc = makeDoc(storage, makeBus(), makeLocks());
  t.after(() => doc.player.destroy());
  doc.player.init();
  await flush();
  await flush();

  await doc.player.playList(
    [{ id: 'online_wy_1', title: '在线歌', artist: '某人', duration: 100, online: true }],
    0, { id: 'online', name: '在线搜索', temp: true });
  await flush();

  assert.equal(doc.player.source().name, '在线搜索');
  assert.equal(JSON.parse(storage.getItem('dg-music-source')).id, 'pl1',
    '在线试听不许顶替用户选的本地来源');
  assert.equal(JSON.parse(storage.getItem('dg-music-shared-state-v1')).source.temp, true,
    '播放存档要如实记下当次是在线队列');
});

test('restarting on an online temp source returns to the library source, not the default', async (t) => {
  /* 队列丢了（私有模式），存档停在在线试听：按 SOURCE_KEY 回「我的歌单」，
     并明确提示，而不是拿 online 去查歌单、失败后悄悄起播整个曲库。 */
  const storage = makeStorage();
  storage.setItem('dg-music-source', JSON.stringify({ id: 'pl1', name: '我的歌单' }));
  storage.setItem('dg-music-shared-state-v1', JSON.stringify({
    source: { id: 'online', name: '在线搜索', temp: true }, trackId: 'online_wy_1',
    position: 30, intent: true, mode: 'order', volume: 0.5
  }));
  const calls = [];
  const fetchImpl = async (url) => {
    const name = String(url).split('/api/')[1] || '';
    calls.push(name);
    if (name === 'music_playlist_detail') {
      return { json: async () => ({ ok: true, data: { tracks } }) };
    }
    return { json: async () => ({ ok: true, data: {} }) };
  };
  const doc = makeDoc(storage, makeBus(), makeLocks(), fetchImpl);
  t.after(() => doc.player.destroy());
  const notices = [];
  doc.window.addEventListener('garden:music-notice', (e) => notices.push(e.detail && e.detail.message));
  doc.player.init();
  await flush();
  await flush();

  assert.equal(await doc.player.restore(), true);
  assert.equal(doc.player.source().id, 'pl1');
  assert.equal(doc.player.source().name, '我的歌单');
  assert.equal(doc.player.track().id, 'a');
  assert.deepEqual(calls.filter((name) => name.indexOf('music_') === 0),
    ['music_playlist_detail'], '在线 id 不该再拿去查歌单');
  assert.ok(notices.some((m) => m && m.indexOf('在线试听') >= 0), '换回本地来源要说清楚');
});

class BrokenAudio extends FakeAudio {
  constructor() { super(); this.plays = 0; }
  play() {
    this.plays += 1; this.paused = false;
    this.dispatchEvent(new Event('play'));
    queueMicrotask(() => this.dispatchEvent(new Event('error')));
    return Promise.resolve();
  }
}

function onlineQueue(n) {
  return Array.from({ length: n }, (_, i) => ({
    id: 'online_wy_' + i, title: '在线 ' + i, artist: 'x', duration: 100, online: true
  }));
}

function makeEngine(audio, events, navigator) {
  const sandbox = { window: { Garden: {} }, EventTarget, Event, Promise, Math, Number, String, Object, Array, JSON, Date, isFinite };
  if (navigator) sandbox.navigator = navigator;
  const Engine = vm.runInNewContext(ENGINE_SRC + ';window.Garden.MusicEngine', sandbox);
  return new Engine(audio, (event) => events.push(event));
}

test('online playlist trips after 3 consecutive failures instead of skipping all 5', async () => {
  const audio = new BrokenAudio();
  const events = [];
  const engine = makeEngine(audio, events);
  engine.load(onlineQueue(5), 0, { id: 'online:1', name: '在线歌单' }, { play: true, intent: true });
  await flush();
  assert.equal(audio.plays, 3, '连跳两首后第三首失败就该熔断，不再试第四首');
  assert.equal(engine.track().id, 'online_wy_2');
  assert.equal(engine.wantsPlay(), false);
  assert.equal(audio.paused, true);
  const notes = events.filter((e) => e.type === 'notice').map((e) => e.message);
  assert.ok(notes[notes.length - 1].indexOf('连续 3 首在线歌') >= 0, notes.join('|'));
  audio.dispatchEvent(new Event('playing'));
  assert.equal(engine.tripped, false, '真正出声后熔断状态清零');
  assert.equal(engine.failStreak, 0);
  engine.destroy();
});

test('offline navigator trips an online failure on the first error', async () => {
  const audio = new BrokenAudio();
  const events = [];
  const engine = makeEngine(audio, events, { onLine: false });
  engine.load(onlineQueue(5), 0, { id: 'online:1', name: '在线歌单' }, { play: true, intent: true });
  await flush();
  assert.equal(audio.plays, 1, '断网时第一首失败就停，不切下一首');
  assert.equal(engine.track().id, 'online_wy_0');
  assert.equal(engine.wantsPlay(), false);
  const last = events.filter((e) => e.type === 'notice').pop();
  assert.ok(last && last.message.indexOf('没有联网') >= 0, last && last.message);
  engine.destroy();
});

test('a short online queue still stops once every track has failed', async () => {
  const audio = new BrokenAudio();
  const events = [];
  const engine = makeEngine(audio, events);
  engine.load(onlineQueue(2), 0, { id: 'online:1', name: '在线歌单' }, { play: true, intent: true });
  await flush();
  assert.equal(engine.track().id, 'online_wy_1');
  assert.equal(engine.wantsPlay(), false);
  const last = events.filter((e) => e.type === 'notice').pop();
  assert.ok(last && last.message.indexOf('这一页在线歌都拿不到音频') >= 0, last && last.message);
  engine.destroy();
});
