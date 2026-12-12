window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 播放模式接进桌宠：独立文件，避免把已贴 400 行红线的 pet-bridge.js 撑破。
   删掉这个文件，桌宠就退回没有「随机 / 循环 / 顺序播放」的旧行为。 */

const cap = G.petcaps && G.petcaps.music;
if (!cap) return;

const P = () => G.musicPlayer;
const MODES = ['order', 'shuffle', 'loop'];
const LABEL = { order: '顺序播放', shuffle: '随机播放', loop: '循环播放' };
const LEAD = '(?:(?:帮我|给我|请|快|先|再|就|你|能不能|可以|麻烦)\\s*)?';
const TAIL = '(?:吧|呀|啊|嘛|呗|哦|啦|了)?[。！!～~\\s]*';
const rx = (body) => new RegExp('^' + LEAD + body + TAIL + '$');

const SET_PREFIX = '(?:切成|切到|切|换成|换到|换|改成|设为|设置成|用|开)?\\s*';
const SET_MODE = {
  shuffle: rx(SET_PREFIX + '(?:随机|乱序|打乱)(?:播放|模式|顺序)?'),
  loop: rx(SET_PREFIX + '(?:循环|列表循环)(?:播放|模式)?'),
  order: rx(SET_PREFIX + '(?:顺序|按列表|按(?:照)?顺序)(?:播放|模式|顺序)?')
};
const CYCLE = rx('(?:切换|换|切)(?:一下)?(?:播放)?模式|(?:播放)?模式(?:切换|换|切)(?:一下)?');
const MODE_HINT = /播放模式|随机播放|循环播放|顺序播放|乱序播放|打乱播放|列表循环|切播放模式|换播放模式/;

function held(value) {
  return MODES.indexOf(value) >= 0;
}

/* 挂起时才接管：没在听歌时说「随机」多半是在说漫游，不抢。 */
const baseMatch = cap.match;
cap.match = function (q) {
  const s = String(q || '').trim();
  if (cap.suspended && cap.suspended()) {
    for (const value of MODES) {
      if (SET_MODE[value].test(s)) return { op: 'music.setMode', value: value };
    }
    if (CYCLE.test(s)) return { op: 'music.cycleMode' };
  }
  return baseMatch ? baseMatch(q) : null;
};

const baseHint = cap.hint;
cap.hint = function (q) {
  return !!(baseHint && baseHint(q)) || MODE_HINT.test(String(q || ''));
};

/* 当前模式也进状态行：模型接「换成别的模式」时才知道该给什么值。 */
const baseState = cap.state;
cap.state = function () {
  const st = baseState ? baseState() : null;
  if (!st || !P() || !P().mode) return st;
  return Object.assign({}, st, { mode: P().mode() });
};

const baseExec = cap.EXEC || {};
cap.EXEC = Object.assign({}, baseExec, {
  'music.setMode': function (value) {
    if (!P() || !P().setMode) return { ok: false, text: '音乐还没就绪' };
    const mode = String(value || '');
    if (!held(mode)) return { ok: false, text: '没认出这个播放模式' };
    P().setMode(mode);
    return { ok: true, text: '已切到' + (LABEL[mode] || mode) + '啦' };
  },
  'music.cycleMode': function () {
    if (!P() || !P().cycleMode || !P().mode) return { ok: false, text: '音乐还没就绪' };
    P().cycleMode();
    return { ok: true, text: '换到' + (LABEL[P().mode()] || P().mode()) + '啦' };
  }
});

if (G.petfocus && G.petfocus.register) {
  const bare = (body) => new RegExp('^(?:' + body + ')(?:吧|呀|啊|嘛|呗|了|一下)?[。！!～~\\s]*$');
  G.petfocus.register('music', [
    { re: bare('随机播放|随机模式|乱序播放|打乱播放|随机'), act: { op: 'music.setMode', value: 'shuffle' } },
    { re: bare('循环播放|循环模式|列表循环|循环'), act: { op: 'music.setMode', value: 'loop' } },
    { re: bare('顺序播放|顺序模式|顺序'), act: { op: 'music.setMode', value: 'order' } },
    { re: bare('切换播放模式|换播放模式|切播放模式|换模式'), act: { op: 'music.cycleMode' } }
  ]);
}
})(window.Garden);
