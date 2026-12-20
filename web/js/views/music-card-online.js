window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 在线曲目在音乐卡上的「下载到本地」链路（12-16）：把音乐库已有的入库逻辑
   （POST /api/music_online_import）挂到音乐卡，右键菜单的「下载到本地」走这里。
   · 在线 id（online_wy_<数字>）只是试听身份；下载成功后把播放队列里那条在线曲目
     原地换成返回的本地曲目（updateTrack），此后重命名 / 定位文件 / 删除等走回本地接口；
   · 去重：本次运行下载过的复用不再请求；后端发现目标文件夹已有同名曲目时返回
     duplicate=true，这里弹「已存在」提示，不再存出第二份 (2).mp3；
   · 收藏在线曲目不在这里：直接走收藏接口（后端收藏歌单允许在线 id + 元数据快照）；
   · 下载请求直接 fetch 而不走 G.api.call：bridge 的 WS / HTTP 超时是 15s，入库最慢可到
     120s，走 bridge 会把仍在进行的下载误判成失败（音乐库页面同样用 fetch）。 */

const P = () => G.musicPlayer;
const done = new Map();       // 在线 id → 本地曲目（本次运行已下载 / 已确认存在）
const pending = new Map();    // 在线 id → 进行中的下载 Promise

function toast(message, ms) {
  if (G.ui && G.ui.toast) G.ui.toast(message, ms);
}

function isOnlineId(id) {
  return /^online_/.test(String(id || ''));
}

function isOnline(track) {
  return !!(track && (track.online || isOnlineId(track.id)));
}

function isBusy(track) {
  return !!(track && pending.has(String(track.id || '')));
}

async function runImport(track) {
  const res = await fetch('/api/music_online_import', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ online_id: String(track.id), title: track.title || '', artist: track.artist || '' })
  });
  const payload = await res.json();
  if (!payload || payload.ok !== true) {
    const err = new Error((payload && payload.error && payload.error.message) || '下载失败，检查网络后重试');
    err.shown = true;
    throw err;
  }
  const local = payload.data && payload.data.track;
  if (!local || !local.id) throw new Error('文件已下载但曲库没收录，去音乐库重新扫描');
  return { track: local, duplicate: !!(payload.data && payload.data.duplicate) };
}

function reasonOf(err) {
  return (err && err.shown && err.message) || '下载失败，检查网络后重试';
}

/* 队列里那条在线曲目升级成本地曲目：id / rel 等字段整条换掉，清掉 online 标记。
   播放器不可达或曲目已被切走时静默失败（文件已下好，不受影响）。 */
function upgradeQueue(onlineId, local) {
  const p = P();
  if (!p || !p.updateTrack || !local) return Promise.resolve(false);
  const patch = Object.assign({}, local, { online: false, online_id: '' });
  try {
    return Promise.resolve(p.updateTrack(onlineId, patch)).then(Boolean, function () { return false; });
  } catch (err) {
    return Promise.resolve(false);
  }
}

/* 并发的同一首只发一次下载请求；返回 { track, duplicate } 或 null。 */
function importTrack(track) {
  const id = String(track.id || '');
  if (!id) return Promise.resolve(null);
  if (done.has(id)) {
    const have = done.get(id);
    return upgradeQueue(id, have).then(function () { return { track: have, duplicate: true }; });
  }
  if (pending.has(id)) return pending.get(id);
  toast('正在下载到本地：' + (track.title || '这首歌'), 8000);
  const task = runImport(track).then(function (result) {
    done.set(id, result.track);
    return upgradeQueue(id, result.track).then(function () { return result; });
  }).catch(function (err) {
    toast(reasonOf(err));
    return null;
  }).then(function (result) {
    pending.delete(id);
    return result;
  });
  pending.set(id, task);
  return task;
}

function download(track) {
  if (!isOnline(track)) return Promise.resolve(null);
  return importTrack(track).then(function (result) {
    if (!result) return null;
    const name = (result.track && result.track.title) || track.title || '这首歌';
    if (result.duplicate) toast('目标文件夹已有这首，无需重复下载：' + name);
    else toast('已下载到本地：' + name);
    return result.track;
  });
}

G.musicCardOnline = {
  isOnlineId: isOnlineId, isOnline: isOnline, isBusy: isBusy,
  localOf: function (id) { return done.get(String(id || '')) || null; },
  download: download
};
})(window.Garden);