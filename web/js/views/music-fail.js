window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐播放失败策略（从 music-engine.js 拆出）：连续播不出来就熔断，停止自动跳歌。
   之前只有「整张队列每一首都失败」才停：379 首的在线歌单离线时，会把整张单
   一首首自动划过去（几百次切歌）才停，看起来就像一直在自动切下一首。
   口径：连续 FAIL_LIMIT 次播放错误即熔断 —— 停歌、清播放意图、只发一条汇总提示；
   断网（navigator.onLine === false）时在线歌第一次失败就直接熔断，不再空跳。
   单首读不出来仍按原口径自动跳下一首（在线歌带 id，页面据此把该行标灰）；
   一次真正出声（playing / timeupdate）或换队列（load）后熔断清零。 */

const FAIL_LIMIT = 3;

function clear(engine) {
  if (!engine.failStreak && !engine.tripped) return;
  engine.failStreak = 0;
  engine.tripped = false;
}

/* 停下并把播放意图清掉；playToken 前移，在途 play() 的 reject 不再改状态 */
function stop(engine, message, id) {
  engine.playToken += 1;
  if (engine.audio) engine.audio.pause();
  engine.intent = false;
  engine.onEvent({ type: 'notice', message: message, id: id || '' });
  engine.emit('change');
  engine.emit('save');
}

function isOffline() {
  return typeof navigator !== 'undefined' && navigator.onLine === false;
}

function tripMessage(online, streak, offline) {
  if (!online) return '连续 ' + streak + ' 首歌都读不到，已停止自动跳下一首';
  if (offline) return '现在没有联网，在线歌播放不了，已停止自动跳下一首';
  return '连续 ' + streak + ' 首在线歌都拿不到音频，已停止自动跳下一首';
}

function onError(engine) {
  const cur = engine.track();
  if (!cur) return;
  const id = String(cur.id);
  if (engine.failedIds.has(id)) return;
  engine.failedIds.add(id);
  const online = !!cur.online;
  const total = engine.queue.length;
  const offline = online && isOffline();
  engine.failStreak = (engine.failStreak || 0) + 1;
  if (engine.failedIds.size >= total || offline) {
    engine.tripped = true;
    const message = offline ? tripMessage(true, engine.failStreak, true)
      : (online ? '这一页在线歌都拿不到音频，换个关键词或试试翻唱版'
        : '歌曲都读不到，可能换了位置或没有权限，去音乐库重新扫描吧');
    stop(engine, message, online ? id : '');
    return;
  }
  if (engine.tripped || engine.failStreak >= FAIL_LIMIT) {
    engine.tripped = true;
    stop(engine, tripMessage(online, engine.failStreak, false), online ? id : '');
    return;
  }
  /* 队列里还有别的歌就自动跳过。在线搜索里原版大多拿不到音频，
     让用户对着停住的那一首反复点，是最差的体验。 */
  if (online) {
    engine.onEvent({ type: 'notice', message: '这首拿不到音频（版权限制），已跳到下一首', id: id });
    engine.next();
    return;
  }
  engine.onEvent({ type: 'notice', message: '这首歌读不到，跳到下一首' });
  engine.next();
}

G.MusicFail = { FAIL_LIMIT: FAIL_LIMIT, clear: clear, onError: onError };
})(window.Garden);