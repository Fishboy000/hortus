window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 歌单面板「载入歌单」这一路：只把歌单曲目读给面板展示，不替换播放队列、不暂停/起播、
   不改当前播放歌曲。只有用户在面板里点某首曲目或「播放全部」时，music-switch.js 才用
   读到的曲目主动起播。
   · 本地来源（整个曲库 / 本地歌单）：music_playlist_detail / music_tracks 现拉；
     歌单已经被删 → 从最近里移除并说清楚（不卡在永远读不到的歌单上）；
   · 在线来源是临时队列（不顶替本地来源）：
     - 在线歌单按 playlist_id 走 music_online_playlist_detail 或本地快照；
     - 在线搜索读 Prefs.readSearch() 记下的上次搜索结果队列；
       对不上了就提示失效并保持原样（不弹假成功）。
   面板 UI 在 music-switch.js：它传一个 changed 回调进来，loading / 完成时请它重画。 */

const { call, callQuiet } = G.api;
const Prefs = () => G.musicPrefs;

let loadingId = null;   // 正在读取的来源 id（读取中面板显示转圈、忽略连点）
let seq = 0;            // 切换序号：连点两个标签只认最后一次
const ONLINE_CACHE_TTL_MS = 10 * 60 * 1000;

function errMsg(err) { return (err && err.message) ? err.message : '未知错误'; }
function toast(text) { if (G.ui && G.ui.toast) G.ui.toast(text); }

function mapOnline(raw) {
  return (raw || []).map(function (x) {
    return { id: x.online_id, title: x.title, artist: x.artist, album: x.album, duration: x.duration, online: true };
  }).filter(function (t) { return !!t.id; });
}

/* 已固定的在线歌单本地有快照：先静默读快照，命中就直接用，不再回上游拉整单。
   未固定返回 null（不弹错误 toast），交给后面的在线详情接口。 */
async function fetchPinnedSnapshot(entry) {
  if (!entry || String(entry.id).indexOf('online:') !== 0) return null;
  const snap = await callQuiet('music_playlist_detail', { id: entry.id }, null);
  if (!snap || !snap.playlist || snap.playlist.online !== true) return null;
  return { tracks: mapOnline(snap.tracks), pinned: true, name: snap.playlist.name || entry.name };
}

/* 临时来源没有可重拉的曲库：在线歌单按 id 现查；在线搜索读上次结果队列（没有返回 null）。
   在线歌单若已经被 ☆ 固定（接口回 pinned），这趟按「默认来源」展示，不再标成临时队列。 */
async function fetchTempTracks(entry) {
  if (entry.id === 'online') {
    const q = Prefs().readSearch ? Prefs().readSearch() : [];
    return q.length ? { tracks: q, pinned: false, name: entry.name } : null;
  }
  const pid = entry.id.slice('online:'.length);
  if (!pid) throw new Error('歌单地址不完整');
  const data = await call('music_online_playlist_detail', { playlist_id: pid });
  return { tracks: mapOnline(data && data.tracks), pinned: !!(data && data.pinned),
    name: (data && data.pinned_name) || entry.name };
}

function revalidateOnline(entry) {
  const pid = String(entry.id).slice('online:'.length);
  if (!pid) return;
  callQuiet('music_online_playlist_detail', { playlist_id: pid, refresh: true }, null).then(function (data) {
    if (!data || data.stale || !Array.isArray(data.tracks) || !data.tracks.length) return;
    const name = (data.playlist && data.playlist.name) || entry.name;
    if (Prefs().saveOnlineCache) Prefs().saveOnlineCache(entry.id, name, data.tracks);
  });
}

async function snapshotForTemp(entry) {
  const pinned = await fetchPinnedSnapshot(entry);
  if (pinned) return { got: pinned, at: 0, fromCache: false };
  if (String(entry.id).indexOf('online:') !== 0 || !Prefs().readOnlineCache) {
    return { got: null, at: 0, fromCache: false };
  }
  const cached = Prefs().readOnlineCache(entry.id);
  if (!cached || !cached.tracks.length) return { got: null, at: 0, fromCache: false };
  return { got: { tracks: cached.tracks, pinned: false, name: cached.name || entry.name },
    at: cached.at, fromCache: true };
}

function saveTempAfterLoad(entry, online, got, snap, name, tracks) {
  if (!online || got.pinned) return;
  if (snap.fromCache) {
    if (!snap.at || Date.now() - snap.at >= ONLINE_CACHE_TTL_MS) revalidateOnline(entry);
  } else if (Prefs().saveOnlineCache) {
    Prefs().saveOnlineCache(entry.id, name, tracks);
  }
}

async function loadTemp(entry, changed) {
  const seqNo = ++seq;
  const online = String(entry.id).indexOf('online:') === 0;
  const snap = await snapshotForTemp(entry);
  if (seqNo !== seq) return null;
  let got = snap.got;
  if (!got) {
    loadingId = entry.id;
    changed();
    try { got = await fetchTempTracks(entry); }
    catch (err) {
      if (seqNo !== seq) return null;
      loadingId = null;
      changed();
      toast('歌单读取失败：' + errMsg(err));
      return null;
    }
    if (seqNo !== seq) return null;
    loadingId = null;
  }
  if (got === null) {
    changed();
    toast('上次的在线搜索已失效，请到音乐库的在线页重新搜索');
    return null;
  }
  const tracks = got.tracks;
  if (!tracks.length) {
    changed();
    toast('这个歌单没有可播放的曲目');
    return null;
  }
  const name = got.name || entry.name;
  saveTempAfterLoad(entry, online, got, snap, name, tracks);
  return { id: entry.id, name: name, temp: !got.pinned, tracks: tracks };
}

async function loadLocal(entry, changed) {
  const seqNo = ++seq;
  loadingId = entry.id || null;
  changed();
  try {
    const data = entry.id
      ? await call('music_playlist_detail', { id: entry.id })
      : await call('music_tracks', { limit: 5000 });
    if (seqNo !== seq) return null;
    loadingId = null;
    const name = (data && data.playlist && data.playlist.name)
      || entry.name || (entry.id ? '歌单' : '整个曲库');
    const tracks = (data && data.tracks) || [];
    if (!tracks.length) {
      toast(entry.id ? '这个歌单还没有曲目' : '曲库里还没有曲目，先去拓展工具里加目录');
      changed();
      return null;
    }
    return { id: entry.id || '', name: name, temp: false, tracks: tracks };
  } catch (err) {
    if (seqNo !== seq) return null;
    loadingId = null;
    const msg = errMsg(err);
    if (entry.id && /歌单不存在/.test(msg)) {
      Prefs().removeRecent(entry.id);
      toast('原歌单已不存在，已从最近移除');
    } else toast('曲目读取失败：' + msg);
    changed();
    return null;
  }
}

function switchTo(entry, changed) {
  if (!entry || loadingId) return Promise.resolve(null);
  const cb = typeof changed === 'function' ? changed : function () {};
  if (entry.temp) return loadTemp(entry, cb);
  return loadLocal(entry, cb);
}

G.musicSwitchSource = {
  switchTo: switchTo,
  loading: function () { return loadingId; }
};
})(window.Garden);