/* 在线曲目在音乐卡上的链路（12-16）：
   - music-card-online.js：下载复用 /api/music_online_import，成功后把队列里的在线条目升级为本地曲目；
     目标文件夹已有同名曲目（后端 duplicate=true 或本次运行已下过）只弹提示不再重复下载；并发同一首只发一次请求；
   - 收藏不再自动下载：红心 / 菜单「收藏歌曲」对在线 id 照常走 musicFav → music_favorite_set；
   - music-fav-api.js：在线 id 收藏时附带 track 元数据，后端存进 online_tracks；
   - music-card-menu.js：在线曲目的右键菜单多「下载到本地」、本地专属项置灰，收藏照常可点。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const ONLINE_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-card-online.js'), 'utf8');
const LIKE_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-card-like.js'), 'utf8');
const MENU_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-card-menu.js'), 'utf8');
const FAV_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-fav.js'), 'utf8');
const FAV_API_SRC = fs.readFileSync(path.join(ROOT, 'web/js/views/music-fav-api.js'), 'utf8');

const ONLINE = { id: 'online_wy_123', title: '在线歌', artist: '甲', album: '专辑', duration: 120, online: true };
const LOCAL = {
  id: 'a1b2c3d4e5f60718', title: '在线歌', artist: '甲', album: '专辑', duration: 120,
  dir: 'D:/Music', rel: '甲 - 在线歌.mp3', playable: true
};

function deferred() {
  let resolve;
  const promise = new Promise((r) => { resolve = r; });
  return { promise, resolve };
}

function clone(value) { return JSON.parse(JSON.stringify(value)); }

function loadOnline(opts) {
  const o = opts || {};
  const queue = o.queue || [clone(ONLINE)];
  const calls = { fetch: [], toasts: [], updateTrack: [] };
  const G = {
    ui: { toast: (m, ms) => calls.toasts.push({ m, ms }) },
    musicPlayer: {
      list: () => queue.slice(),
      updateTrack: o.updateTrack || function (id, patch) {
        calls.updateTrack.push({ id, patch });
        const i = queue.findIndex((t) => String(t.id) === String(id));
        if (i >= 0) queue[i] = Object.assign({}, queue[i], patch);
        return Promise.resolve(i >= 0);
      }
    }
  };
  const fetchImpl = o.fetch || (async () => ({ json: async () => ({ ok: true, data: { track: LOCAL, duplicate: false } }) }));
  const sandbox = {
    window: { Garden: G }, console,
    fetch: (url, init) => {
      calls.fetch.push({ url, body: init && init.body ? JSON.parse(init.body) : null });
      return fetchImpl(url, init);
    }
  };
  vm.createContext(sandbox);
  vm.runInContext(ONLINE_SRC, sandbox);
  return { G, online: G.musicCardOnline, calls, queue };
}

test('isOnline / isOnlineId：在线标记与 online_ 前缀都认，本地曲目不算', () => {
  const { online } = loadOnline();
  assert.equal(online.isOnline(ONLINE), true);
  assert.equal(online.isOnline({ id: 'online_wy_9', title: '只有 id' }), true);
  assert.equal(online.isOnline(LOCAL), false);
  assert.equal(online.isOnline(null), false);
  assert.equal(online.isOnlineId('online_wy_1'), true);
  assert.equal(online.isOnlineId(LOCAL.id), false);
  assert.equal(online.isOnlineId(''), false);
});

test('download：走 music_online_import，成功后把队列那条在线曲目升级为本地曲目', async () => {
  const { online, calls, queue } = loadOnline();
  const local = await online.download(ONLINE);
  assert.equal(local.id, LOCAL.id);
  assert.equal(calls.fetch.length, 1);
  assert.equal(calls.fetch[0].url, '/api/music_online_import');
  assert.deepEqual(calls.fetch[0].body, { online_id: 'online_wy_123', title: '在线歌', artist: '甲' });
  assert.equal(calls.updateTrack.length, 1);
  assert.equal(calls.updateTrack[0].id, 'online_wy_123');
  assert.equal(calls.updateTrack[0].patch.id, LOCAL.id);
  assert.equal(calls.updateTrack[0].patch.online, false);
  assert.equal(calls.updateTrack[0].patch.online_id, '');
  assert.equal(queue[0].id, LOCAL.id);
  assert.equal(calls.toasts[0].m, '正在下载到本地：在线歌');
  assert.equal(calls.toasts[0].ms, 8000);
  assert.equal(calls.toasts[calls.toasts.length - 1].m, '已下载到本地：在线歌');
  assert.equal(online.localOf('online_wy_123').id, LOCAL.id);
  assert.equal(online.isBusy(ONLINE), false);
});

test('download：本次运行已下载过的在线曲目再点只弹提示、不再请求后端', async () => {
  const { online, calls, queue } = loadOnline();
  await online.download(ONLINE);
  queue[0] = clone(ONLINE);              // 重新从在线歌单起播，队列里又是在线 id
  calls.toasts.length = 0;
  const again = await online.download(ONLINE);
  assert.equal(again.id, LOCAL.id);
  assert.equal(calls.fetch.length, 1);
  assert.equal(calls.updateTrack.length, 2);
  assert.equal(calls.toasts[calls.toasts.length - 1].m, '目标文件夹已有这首，无需重复下载：在线歌');
});

test('download：后端发现目标文件夹已有同名曲目（duplicate=true）弹提示不重复下载', async () => {
  const fetchImpl = async () => ({ json: async () => ({ ok: true, data: { track: LOCAL, duplicate: true } }) });
  const { online, calls, queue } = loadOnline({ fetch: fetchImpl });
  const local = await online.download(ONLINE);
  assert.equal(local.id, LOCAL.id);
  assert.equal(queue[0].id, LOCAL.id);
  assert.equal(calls.toasts[calls.toasts.length - 1].m, '目标文件夹已有这首，无需重复下载：在线歌');
  assert.equal(calls.toasts.some((t) => t.m.indexOf('已下载到本地') === 0), false);
});

test('下载并发去重：同一首同时在下载只发一次请求，两边拿到同一结果', async () => {
  const gate = deferred();
  const { online, calls } = loadOnline({ fetch: () => gate.promise });
  const p1 = online.download(ONLINE);
  const p2 = online.download(ONLINE);
  assert.equal(online.isBusy(ONLINE), true);
  assert.equal(calls.fetch.length, 1);
  gate.resolve({ json: async () => ({ ok: true, data: { track: LOCAL, duplicate: false } }) });
  const [a, b] = await Promise.all([p1, p2]);
  assert.equal(a.id, LOCAL.id);
  assert.equal(b.id, LOCAL.id);
  assert.equal(calls.fetch.length, 1);
  assert.equal(online.isBusy(ONLINE), false);
});

test('下载失败：提示后端原因、不动队列、不记完成、可以重试', async () => {
  let n = 0;
  const fetchImpl = async () => {
    n += 1;
    if (n === 1) {
      return { json: async () => ({ ok: false, error: { code: 'ONLINE_UNAVAILABLE', message: '这首歌版权受限，上游没给音频，换一首试试' } }) };
    }
    return { json: async () => ({ ok: true, data: { track: LOCAL, duplicate: false } }) };
  };
  const { online, calls, queue } = loadOnline({ fetch: fetchImpl });
  const first = await online.download(ONLINE);
  assert.equal(first, null);
  assert.equal(calls.updateTrack.length, 0);
  assert.equal(queue[0].id, 'online_wy_123');
  assert.equal(calls.toasts[calls.toasts.length - 1].m, '这首歌版权受限，上游没给音频，换一首试试');
  assert.equal(online.localOf('online_wy_123'), null);
  assert.equal(online.isBusy(ONLINE), false);
  const second = await online.download(ONLINE);
  assert.equal(second.id, LOCAL.id);
  assert.equal(n, 2);
});

test('下载失败：网络异常给统一话术', async () => {
  const { online, calls } = loadOnline({ fetch: async () => { throw new TypeError('Failed to fetch'); } });
  assert.equal(await online.download(ONLINE), null);
  assert.equal(calls.toasts[calls.toasts.length - 1].m, '下载失败，检查网络后重试');
});

test('队列更新失败（播放器未响应）不影响下载结果', async () => {
  const { online, calls } = loadOnline({
    updateTrack: () => Promise.reject(new Error('播放器未响应'))
  });
  const local = await online.download(ONLINE);
  assert.equal(local.id, LOCAL.id);
  assert.equal(online.localOf('online_wy_123').id, LOCAL.id);
  assert.equal(calls.toasts[calls.toasts.length - 1].m, '已下载到本地：在线歌');
});

/* ---------------- 红心（music-card-like.js）+ 收藏状态 ---------------- */

function loadLike(opts) {
  const o = opts || {};
  const queue = o.queue || [clone(ONLINE)];
  const calls = { favHas: [], favSet: [] };
  const attrs = {};
  const st = { likeBtn: { dataset: {}, setAttribute: (k, v) => { attrs[k] = v; }, attrs }, likeGlyph: null, likeRaf: 0 };
  const G = {
    musicPlayer: { track: () => queue[0] },
    musicFav: {
      has: (id) => { calls.favHas.push(id); return o.favHas === undefined ? false : o.favHas; },
      ids: () => [], set: (id, liked) => { calls.favSet.push([id, liked]); return !!liked; },
      setApi: () => Promise.resolve(false)
    }
  };
  const sandbox = { window: { Garden: G }, console };
  vm.createContext(sandbox);
  vm.runInContext(LIKE_SRC, sandbox);
  return { G, like: G.musicCardLike, calls, st, queue };
}

test('红心：在线曲目也能收藏，toggle 走原来的本地收藏写入口（不触发下载）', () => {
  const { like, calls, st } = loadLike({ favHas: false });
  assert.equal(like.has('online_wy_123'), false);
  like.toggle(st);
  assert.deepEqual(calls.favSet, [['online_wy_123', true]]);
  assert.equal(st.likeBtn.dataset.liked, 'true');
});

test('红心：已收藏的在线曲目再点取消收藏', () => {
  const { like, calls, st } = loadLike({ favHas: true });
  assert.equal(like.has('online_wy_123'), true);
  like.toggle(st);
  assert.deepEqual(calls.favSet, [['online_wy_123', false]]);
  assert.equal(st.likeBtn.dataset.liked, 'false');
});

test('红心 set：在线 id 直接走 fav.set，可按 liked 收藏 / 取消', () => {
  const { like, calls, st } = loadLike();
  assert.equal(like.set('online_wy_123', true, st), true);
  assert.equal(like.set('online_wy_123', false, st), false);
  assert.deepEqual(calls.favSet, [['online_wy_123', true], ['online_wy_123', false]]);
  assert.equal(st.likeBtn.dataset.liked, 'false');
});

/* ---------------- 收藏缓存 / 后端接线 ---------------- */

test('musicFav.load：在线收藏 id 与本地 id 一起保留（都能收藏）', () => {
  const G = { persist: { readJSON: () => ({ ids: ['online_wy_123', 'a1b2c3d4e5f60718'] }), set() {} } };
  const sandbox = { window: { Garden: G }, console };
  vm.createContext(sandbox);
  vm.runInContext(FAV_SRC, sandbox);
  G.musicFav.load();
  assert.deepEqual(Array.from(G.musicFav.ids()), ['online_wy_123', 'a1b2c3d4e5f60718']);
  assert.equal(G.musicFav.has('online_wy_123'), true);
});

test('music-fav-api：收藏在线 id 时附带 track 元数据，本地 id 不带', async () => {
  const apiCalls = [];
  let wired = null;
  const G = {
    api: { call: (name, params) => { apiCalls.push([name, params]); return Promise.resolve({ id: params.id, liked: params.liked }); } },
    bridge: { ready: (cb) => cb(true) },
    musicFav: { load() {} },
    musicCard: { setFavoriteApi: (api) => { wired = api; } },
    musicPlayer: {
      list: () => [clone(ONLINE)],
      track: () => clone(ONLINE)
    }
  };
  const sandbox = {
    window: { Garden: G, addEventListener() {} },
    localStorage: { setItem() {} }, console, Promise
  };
  vm.createContext(sandbox);
  vm.runInContext(FAV_API_SRC, sandbox);
  assert.ok(wired);
  await wired.save('online_wy_123', true);
  assert.equal(apiCalls[0][0], 'music_favorite_set');
  assert.deepEqual(JSON.parse(JSON.stringify(apiCalls[0][1])), {
    id: 'online_wy_123', liked: true,
    track: { id: 'online_wy_123', title: '在线歌', artist: '甲', album: '专辑', duration: 120, fee: 0 }
  });
  await wired.save('a1b2c3d4e5f60718', true);
  assert.deepEqual(JSON.parse(JSON.stringify(apiCalls[1][1])), { id: 'a1b2c3d4e5f60718', liked: true });
  await wired.save('online_wy_123', false);
  assert.deepEqual(JSON.parse(JSON.stringify(apiCalls[2][1])), {
    id: 'online_wy_123', liked: false,
    track: { id: 'online_wy_123', title: '在线歌', artist: '甲', album: '专辑', duration: 120, fee: 0 }
  });
});

/* ---------------- 右键菜单（music-card-menu.js） ---------------- */

function loadMenu(opts) {
  const o = opts || {};
  const track = o.track === undefined ? clone(ONLINE) : o.track;
  const calls = { download: [], toast: [], fav: null };
  let captured = null;
  const G = {
    api: { call: () => Promise.resolve(null) },
    ui: {
      el: (tag, cls, text) => ({ tag, cls, text, children: [], appendChild() {}, setAttribute() {},
        classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } } }),
      toast: (m) => calls.toast.push(m)
    },
    icons: { fill() {} },
    ctxmenu: { bind: (target, build) => { captured = build; }, close() {}, isOpen: () => false },
    ctxmenuDialog: { open: () => ({ close() {}, okBtn: { classList: { add() {} } } }) },
    musicPlayer: {
      track: () => track,
      list: () => (track ? [track] : []),
      source: () => ({ id: '', name: '整个曲库' }),
      subscribe: () => () => {},
      updateTrack: () => Promise.resolve(true)
    },
    musicCard: {
      isFavorite: (id) => !!o.liked && String(id) === String(track && track.id),
      setFavorite: (id, liked) => { calls.fav = [id, liked]; return liked; }
    },
    musicCardOnline: {
      isOnline: (t) => !!(t && (t.online || /^online_/.test(String(t.id || '')))),
      isBusy: (t) => !!(o.busy && t && String(t.id) === 'online_wy_123'),
      download: (t) => { calls.download.push(t); return Promise.resolve(null); }
    }
  };
  const sandbox = { window: { Garden: G }, console };
  vm.createContext(sandbox);
  vm.runInContext(MENU_SRC, sandbox);
  G.musicCardMenu.bind({});
  const items = () => captured({}).items.filter((x) => !x.sep);
  const find = (label) => items().filter((x) => x.label === label)[0];
  return { G, calls, items, find };
}

test('菜单：在线曲目多「下载到本地」，收藏照常可点走收藏写入口，本地专属项置灰', () => {
  const { calls, items, find } = loadMenu();
  const labels = items().map((x) => x.label);
  assert.ok(labels.indexOf('下载到本地') >= 0);
  assert.ok(labels.indexOf('收藏歌曲') >= 0);
  assert.equal(labels.indexOf('收藏歌曲（下载到本地）'), -1);
  const dl = find('下载到本地');
  assert.equal(dl.icon, 'download');
  assert.equal(dl.disabled, false);
  dl.run();
  assert.equal(calls.download.length, 1);
  assert.equal(calls.download[0].id, 'online_wy_123');
  const fav = find('收藏歌曲');
  assert.equal(fav.disabled, false);
  fav.run();
  assert.deepEqual(calls.fav, ['online_wy_123', true]);
  assert.equal(calls.toast[calls.toast.length - 1], '已收藏到「收藏」歌单');
  ['移动到歌单…', '重命名（同步本地文件）', '在文件管理器中打开', '删除歌曲（同步删除本地文件）'].forEach((label) => {
    const it = find(label);
    assert.equal(it.disabled, true, label + ' 应置灰');
    assert.match(it.why, /下载到本地/);
  });
});

test('菜单：已收藏的在线曲目显示「取消收藏歌曲」并可取消', () => {
  const { calls, find } = loadMenu({ liked: true });
  const fav = find('取消收藏歌曲');
  assert.ok(fav);
  assert.equal(fav.disabled, false);
  fav.run();
  assert.deepEqual(calls.fav, ['online_wy_123', false]);
  assert.equal(calls.toast[calls.toast.length - 1], '已取消收藏');
});

test('菜单：在线曲目下载中「下载到本地」置灰防重复点', () => {
  const { find } = loadMenu({ busy: true });
  const busy = find('正在下载到本地…');
  assert.ok(busy);
  assert.equal(busy.disabled, true);
  assert.equal(find('下载到本地'), undefined);
});

test('菜单：本地曲目没有下载项，收藏走原写入口并可按当前收藏态显示取消', () => {
  const local = { id: 'a1b2c3d4e5f60718', title: '本地歌', artist: '乙', duration: 90 };
  const { calls, items, find } = loadMenu({ track: clone(local), liked: false });
  assert.equal(items().filter((x) => String(x.label).indexOf('下载到本地') >= 0).length, 0);
  const fav = find('收藏歌曲');
  assert.equal(fav.disabled, false);
  fav.run();
  assert.deepEqual(calls.fav, [local.id, true]);
  assert.equal(calls.toast[calls.toast.length - 1], '已收藏到「收藏」歌单');
  const likedMenu = loadMenu({ track: clone(local), liked: true });
  assert.ok(likedMenu.find('取消收藏歌曲'));
  likedMenu.find('取消收藏歌曲').run();
  assert.deepEqual(likedMenu.calls.fav, [local.id, false]);
  assert.equal(likedMenu.calls.toast[likedMenu.calls.toast.length - 1], '已取消收藏');
});

test('菜单：没有在放的歌时没有下载项，单曲操作保持置灰', () => {
  const { items, find } = loadMenu({ track: null });
  assert.equal(items().filter((x) => x.label === '下载到本地').length, 0);
  ['收藏歌曲', '移动到歌单…', '重命名（同步本地文件）', '在文件管理器中打开', '删除歌曲（同步删除本地文件）'].forEach((label) => {
    const it = find(label);
    assert.equal(it.disabled, true, label + ' 应置灰');
    assert.equal(it.why, '还没有在放的歌');
  });
});