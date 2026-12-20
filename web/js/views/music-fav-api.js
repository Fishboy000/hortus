window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 收藏真读写接线：把音乐卡的收藏从本地缓存切到后端。
   契约见 views/music-fav.js：
     music_favorites     {}            → { ids:[…] }
     music_favorite_set  { id, liked, track? } → { id, liked }
   后端存储就是内置「收藏」歌单（音乐管理库维护），两边口径一致。
   在线曲目（online_wy_…）不入曲库，收藏时多带一份 track 元数据（标题 / 歌手 / 专辑 /
   时长 / fee），后端存在 music.json 的 online_tracks 里，收藏歌单详情靠它展示与播放。
   桥接未就绪时音乐卡继续用本地缓存兜底，就绪后再补一次加载。

   跨窗口实时同步：音乐管理库是独立文档（内置浏览器标签），两边靠同源 localStorage
   的 storage 事件互通——这个事件只在「别的文档」里触发，天然不会自己回声。 */

const SYNC_KEY = 'dg-music-fav-sync';

function loadFavorites() {
  return G.api.call('music_favorites', {}).then(function (data) {
    // 桥接未就绪时 call 返回 null：抛出让 setApi 放弃覆盖，保住本地缓存
    if (!data || !Array.isArray(data.ids)) throw new Error('收藏列表暂时读不到');
    return data.ids;
  });
}

function broadcast() {
  try { localStorage.setItem(SYNC_KEY, Date.now() + ':' + Math.random()); }
  catch (err) { /* 没有 localStorage 就退回下次启动时同步 */ }
}

/* 当前播放器队列里找在线曲目的元数据（队列可能已切走；找不到返回 null，后端存最小壳）。 */
function onlineMeta(id) {
  const p = G.musicPlayer;
  if (!p) return null;
  const list = (p.list ? p.list() : []).filter(function (t) { return t && String(t.id) === String(id); });
  const hit = list[0] || (p.track && p.track() && String(p.track().id) === String(id) ? p.track() : null);
  if (!hit) return null;
  return { id: String(id), title: hit.title || '', artist: hit.artist || '',
    album: hit.album || '', duration: Number(hit.duration) || 0, fee: Number(hit.fee) || 0 };
}

function saveFavorite(id, liked) {
  const params = { id: id, liked: !!liked };
  if (/^online_/.test(String(id || ''))) {
    const meta = onlineMeta(id);
    if (meta) params.track = meta;
  }
  return G.api.call('music_favorite_set', params)
    .then(function (res) { broadcast(); return res; });
}

function wire() {
  if (!G.musicCard || !G.musicCard.setFavoriteApi) return;
  // 先把本地缓存读进内存，随后 setApi 用后端列表整体替换——顺序反了会把旧缓存
  // 里的条目又并回来（musicFav.load 是 add 语义，不是覆盖）。
  if (G.musicFav && G.musicFav.load) {
    try { G.musicFav.load(); } catch (err) { /* 缓存坏值不影响后端接线 */ }
  }
  G.musicCard.setFavoriteApi({ load: loadFavorites, save: saveFavorite });
}

if (G.bridge && G.bridge.ready) G.bridge.ready(function (ok) { if (ok) wire(); });
else wire();

// 音乐管理库那边收藏变化：重新拉一次并重画当前曲目的红心
window.addEventListener('storage', function (e) {
  if (e.key !== SYNC_KEY) return;
  wire();
});
})(window.Garden);
