window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐收藏状态（前端先行，后端待接）。卡片只负责画，这里负责「记」。
   后端契约先定死，接上后卡片一行都不用改：
     music_favorites    {}           → { ok:true, data:{ ids:['曲目 id', …] } }
     music_favorite_set { id, liked } → { ok:true, data:{ id, liked } }
   现在没有后端：先记在 ui_state（键 dg-music-favorites，走 G.persist，
   与 play 存档同一层）；接上后由音乐管理库调 G.musicFav.setApi({ load, save })
   注入真读写，本地缓存退化成兜底。 */

const KEY = 'dg-music-favorites';
const MAX = 800;                   // 本地缓存上限：超出丢最早的一条，防 ui_state 无界膨胀
const store = { ids: new Set(), api: null, loaded: false };

function load() {
  if (store.loaded) return;
  store.loaded = true;
  const saved = G.persist ? G.persist.readJSON(KEY, null) : null;
  const ids = saved && saved.ids;
  if (!ids || !ids.length) return;
  ids.forEach(function (id) { if (id) store.ids.add(String(id)); });
}

function persist() {
  if (!G.persist) return;
  let ids = Array.from(store.ids);
  if (ids.length > MAX) {
    ids = ids.slice(ids.length - MAX);
    store.ids = new Set(ids);
  }
  G.persist.set(KEY, { ids: ids });
}

/* 唯一写入口：先落本地，再交给（可能还不存在的）后端。
   后端写失败不回滚 —— 一次写丢不该让界面上的红心自己跳回去。 */
function set(id, liked) {
  const key = String(id || '');
  if (!key) return false;
  const on = !!liked;
  if (on) store.ids.add(key); else store.ids.delete(key);
  persist();
  if (store.api && store.api.save) {
    try {
      Promise.resolve(store.api.save(key, on)).catch(function () { /* 后端拒绝：本地先留着 */ });
    } catch (err) { /* 后端未接：忽略 */ }
  }
  return on;
}

function has(id) {
  return store.ids.has(String(id || ''));
}

function ids() {
  return Array.from(store.ids);
}

/* 后端接入点：load 一次拿全量 id（可选），save 每次收藏/取消回写。
   两者都可以缺，缺的时候只走本地缓存，界面表现完全一致。
   返回 Promise<boolean>：true 表示已用后端列表覆盖本地（调用方据此重画）。 */
function setApi(api) {
  store.api = api && typeof api === 'object' ? api : null;
  if (!store.api || !store.api.load) return Promise.resolve(false);
  return Promise.resolve().then(function () { return store.api.load(); }).then(function (list) {
    if (!Array.isArray(list)) return false;
    store.ids = new Set(list.map(String));
    return true;
  }).catch(function () { return false; });
}

G.musicFav = { load: load, ids: ids, has: has, set: set, setApi: setApi };
})(window.Garden);
