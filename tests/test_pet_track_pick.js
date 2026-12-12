const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const SRC = fs.readFileSync(path.join(ROOT, 'web/ext/music/pet-track-pick.js'), 'utf8');

function makePlayer(options) {
  const state = {
    queue: (options.queue || []).slice(),
    source: options.source || { id: '', name: '整个曲库' },
    played: [],
    loads: []
  };
  const player = {
    state,
    list: () => state.queue.slice(),
    source: () => state.source,
    playAt: (i) => { state.played.push(i); },
    loadSource: (id, name) => {
      state.loads.push([id, name]);
      if (options.nextQueue) state.queue = options.nextQueue.slice();
      return Promise.resolve(options.nextCount === undefined ? 1 : options.nextCount);
    }
  };
  return player;
}

function mount(player, warm) {
  const cap = { EXEC: { 'music.playTrack': () => ({ ok: true, text: 'old' }) }, warm };
  const Garden = { musicPlayer: player, petcaps: { music: cap } };
  const sandbox = { window: { Garden }, Promise, String, Array, Object, Math };
  vm.createContext(sandbox);
  vm.runInContext(SRC, sandbox);
  return cap;
}

test('track already in the current queue plays in place, source untouched', async () => {
  const player = makePlayer({ queue: [{ id: 'a', title: '夜曲' }, { id: 'b', title: '晴天' }] });
  const cap = mount(player, () => Promise.resolve(null));
  const res = await cap.EXEC['music.playTrack']('夜曲');
  assert.equal(res.ok, true);
  assert.deepEqual(player.state.played, [0]);
  assert.deepEqual(player.state.loads, []);
});

test('track outside the queue loads the playlist that contains it', async () => {
  const player = makePlayer({ queue: [] });
  const cap = mount(player, () => Promise.resolve({
    tracks: [{ id: 't1', title: '夜曲' }],
    playlists: [{ id: 'pl', name: '纯音乐', tracks: ['t2', 't1'] }]
  }));
  const res = await cap.EXEC['music.playTrack']('夜曲');
  assert.equal(res.ok, true);
  assert.deepEqual(player.state.loads, [['pl', '纯音乐']]);
  /* 队列还没广播回来时按歌单顺序兜底：t1 在第二位 */
  assert.deepEqual(player.state.played, [1]);
});

test('falls back to the whole library only when no playlist holds the track', async () => {
  const player = makePlayer({ queue: [], nextQueue: [{ id: 't1', title: '夜曲' }] });
  const cap = mount(player, () => Promise.resolve({
    tracks: [{ id: 't1', title: '夜曲' }],
    playlists: [{ id: 'pl', name: '纯音乐', tracks: ['t2'] }]
  }));
  const res = await cap.EXEC['music.playTrack']('夜曲');
  assert.equal(res.ok, true);
  assert.deepEqual(player.state.loads, [['', '整个曲库']]);
  assert.deepEqual(player.state.played, [0]);
});

test('prefers the playlist currently playing among the ones containing the track', async () => {
  const player = makePlayer({ queue: [], source: { id: 'pl2', name: '夜间电台' } });
  const cap = mount(player, () => Promise.resolve({
    tracks: [{ id: 't1', title: '夜曲' }],
    playlists: [
      { id: 'pl1', name: '短歌单', tracks: ['t1', 't9'] },
      { id: 'pl2', name: '夜间电台', tracks: ['t3', 't1'] }
    ]
  }));
  await cap.EXEC['music.playTrack']('夜曲');
  assert.deepEqual(player.state.loads, [['pl2', '夜间电台']]);
  assert.deepEqual(player.state.played, [1]);
});

test('unknown track reports instead of rebuilding a queue', async () => {
  const player = makePlayer({ queue: [] });
  const cap = mount(player, () => Promise.resolve({ tracks: [], playlists: [] }));
  const res = await cap.EXEC['music.playTrack']('不存在的歌');
  assert.equal(res.ok, false);
  assert.deepEqual(player.state.loads, []);
});
