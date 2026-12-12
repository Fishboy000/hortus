window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐扩展 ↔ 桌宠的桥（11-25）。所有音乐词素、动作、候选打分都住在扩展目录，
   核心的 pet-order.js 只认一个通用能力对象 G.petcaps.music；这个脚本不加载，
   桌宠就退回只有 music.play / music.close 的旧行为。

   挂起口径（用户 11-25 定）：音乐卡「逻辑上没关」就算挂起 —— 暂停算，
   人跑到别的标签页 / 节点、卡片 DOM 都不在眼前了也算。判据只能是
   musicCard.isClosed()，不能看 isConnected / snapshot().playing。

   点歌分两级：本地能逐字 / 包含对上就直接做；对不上但相近的，把最多 6 个候选
   交模型从里面挑（后端只允许它抄候选原名）。整个桥不碰音乐模块源码，只用它们
   已经公开的 API。 */

const P = () => G.musicPlayer;
const C = () => G.musicCard;
const CACHE_MS = 60000;
const CAND_MAX = 6;
const CAND_MIN = 0.45;
const DIRECT_MIN = 0.9;

let cache = { playlists: [], tracks: [], at: 0 };

function done(text) { return { ok: true, text: text }; }
function nope(text) { return { ok: false, text: text }; }

/* ---------------- 挂起 / 状态 / 提示 ---------------- */

function suspended() {
  return !!(C() && typeof C().isClosed === 'function' && !C().isClosed());
}

function state() {
  if (!P() || !P().snapshot) return null;
  const snap = P().snapshot();
  if (!snap) return null;
  const src = (P().source && P().source()) || {};
  return {
    track: (snap.track && (snap.track.title || snap.track.rel)) || '',
    source: src.name || '',
    playing: !!snap.playing
  };
}

/* 只用来决定「这一轮要不要多压一段提示词」，宁宽勿窄：误命中只是多花几个 token，
   本地 RULES 那一层才是真动手的门槛。 */
const HINT = /音乐|歌单|曲目|歌曲|点歌|听歌|下一首|上一首|切歌|播放|放歌|放首|音量|声音|静音|收藏|暂停|继续|接着|恢复|重听|倒回|红心|曲子|曲|歌/;

function hint(q) {
  return suspended() || HINT.test(String(q || ''));
}

/* ---------------- 曲库候选 ---------------- */

function loadLists() {
  if (!G.api || !G.api.call) return Promise.resolve(cache);
  if (cache.at && Date.now() - cache.at < CACHE_MS) return Promise.resolve(cache);
  return Promise.all([
    G.api.call('music_playlists', {}),
    G.api.call('music_tracks', { limit: 5000 })
  ]).then(function (rows) {
    if (rows[0] && Array.isArray(rows[0].playlists)) cache.playlists = rows[0].playlists;
    if (rows[1] && Array.isArray(rows[1].tracks)) cache.tracks = rows[1].tracks;
    cache.at = Date.now();
    return cache;
  }).catch(function () { return cache; });
}

function normName(s) {
  return String(s || '').replace(/[\s\u3000·・,，、.。;；:：!！?？"'“”‘’()（）[\]【】《》<>「」『』~～\-—_]/g, '').toLowerCase();
}

function grams(s) {
  const text = normName(s);
  const out = new Set();
  if (!text) return out;
  if (text.length <= 2) { out.add(text); return out; }
  for (let i = 0; i < text.length - 1; i += 1) out.add(text.slice(i, i + 2));
  return out;
}

function shared(a, b) {
  let hit = 0;
  a.forEach(function (g) { if (b.has(g)) hit += 1; });
  return hit;
}

function scoreOf(q, qg, name, ng) {
  if (!name) return 0;
  if (name === q) return 1;
  if (name.indexOf(q) >= 0) return 0.95;
  if (name.length >= 2 && q.indexOf(name) >= 0) return 0.9;
  const hit = shared(qg, ng);
  if (!hit) return 0;
  const cover = (2 * hit) / Math.min(qg.size, ng.size);
  const dice = (2 * hit) / (qg.size + ng.size);
  return Math.max(dice, cover * 0.8);
}

/* 点歌闸门的负面清单。没有这两条时，Dice 的短侧覆盖度会把「别放夜曲」
   也算成 0.9 以上直接起播，裸说「收藏」还会撞上同名曲目 —— 这类误动作比
   不动作糟得多。只挡句首的否定 / 停播，歌名里带「别」的仍可点（「那首别再见」）。 */
const NEG_LEAD = /^(?:(?:帮我|给我|请|快|先|再|就|你|能不能|可以)\s*)?(?:别|不要|不用|不需|甭|暂停|停掉|停止|停播|关掉|关闭|关了|收起|收掉|静音)(?:再|先|给|一下)?/;
const ACTION_SENTENCE = /^(?:(?:帮我|给我|请|快|先|再|就|把|将|你)\s*)?(?:收藏|取消收藏|喜欢|点红心|点个赞|下一首|下首|下一曲|上一首|上首|上一曲|切歌|暂停|停一下|停播|静音|音量(?:加|减|大|小|调[大小高低]|关掉)|声音(?:大|小|关掉)|音乐卡|音乐|歌|曲子|播放音乐|放音乐|放歌|别放|别播)(?:(?:这|那)(?:首|张|个)?(?:歌|曲子|音乐)?|一下|一点|些|吧|呀|啊|嘛|呗|了)*[。！!～~\s]*$/;

/* 非点歌句：这些词一出现，哪怕剩下的字跟曲库同名也不是在点歌。
   「搜一下夜曲」要在搜索框搜，不是放歌；「你说说夜曲怎么样」是在聊天。
   Dice 的包含打分会让这两句拿到 0.9 直接起播——误动作比不动作糟得多。 */
const NON_PLAY = /(?:说说|讲讲|聊聊|怎么样|什么样|什么意思|介绍一下|评价|好不好|吗|呢|搜|搜索|查找|查一下|找一下|找找|打开|切到|设置|主题|首页|收藏页|视图)/;

/* 从一句话里摘「播放目标」。kind 只在句子明说「歌单 / 单曲」时定死，
   否则交给 candidates 拿两边的得分自己判——「放深夜电台」该命中歌单，
   「放夜曲」该命中单曲，不能靠有没有「歌单」两个字猜。 */
function extract(q) {
  const s = String(q || '').trim();
  const kind = /歌单|列表|清单/.test(s) ? 'playlist'
    : /^(?:.*)(?:一首|单曲|这首歌|那首歌)/.test(s) ? 'track' : '';
  let target = s
    .replace(/^(?:(?:帮我|给我|请|快|先|再|就|你|能不能|可以|麻烦)\s*)+/, '')
    /* 「把深夜电台放了」：先把它还原成「放深夜电台」，再走下面的前缀剥离 */
    .replace(/^(?:把|将)\s*(.+?)\s*(?:放了|播了|播放了|放一下|播一下)\s*$/, '$1')
    .replace(/^(?:帮我|给我)?(?:播放一下|播放|放一下|放首|放一张|放|听听|听一下|听|点播|点|来一首|来一张|来首|来|接着|继续)\s*/, '');
  /* 尾巴可能叠两层（「放夜曲这首歌」）：剥到不动为止，最多三轮 */
  for (let i = 0; i < 3; i += 1) {
    const next = target
      .replace(/(?:这|那)(?:首|张|个)(?:歌|曲子|歌曲|音乐|歌单)?\s*$/, '')
      .replace(/(?:这|那)(?:歌|曲子|音乐|歌单)\s*$/, '')
      .replace(/(?:吧|呀|啊|嘛|呗|了|一下|一首|首|张|的歌单|的歌曲|的曲子|的歌|歌单|歌曲|曲目|曲子|音乐|歌)\s*$/g, '');
    if (next === target) break;
    target = next;
  }
  target = target.trim();
  if (/^(?:那|这)(?:张|首|个)?$/.test(target)) target = '';
  return { target: target, kind: kind };
}

function candidates(q) {
  const line = String(q || '').trim();
  if (NEG_LEAD.test(line) || ACTION_SENTENCE.test(line) || NON_PLAY.test(line)) return null;
  const ex = extract(q);
  if (!ex.target) return null;
  const nq = normName(ex.target);
  const qg = grams(ex.target);
  const scored = [];
  const seen = new Set();
  const rank = function (a, b) {
    return b.score - a.score || a.item.name.length - b.item.name.length;
  };
  const add = function (item, kind) {
    const name = String(item.name || '');
    const nn = normName(name);
    if (!nn || seen.has(nn + '|' + kind)) return;
    const score = scoreOf(nq, qg, nn, grams(name));
    if (score < CAND_MIN) return;
    seen.add(nn + '|' + kind);
    scored.push({ item: item, kind: kind, score: score });
  };
  /* 「整个曲库」只有在明说歌单 / 全部歌曲时才作为候选，别让裸「放点东西」
     被它高分接住，从第一首乱播。 */
  if (ex.kind === 'playlist' || /整个曲库|全部歌曲|所有歌/.test(line)) {
    add({ id: '', name: '整个曲库' }, 'playlist');
  }
  (cache.playlists || []).forEach(function (p) { add({ id: p.id, name: p.name }, 'playlist'); });
  (cache.tracks || []).forEach(function (t) {
    add({ id: t.id, name: t.title || t.rel || '' }, 'track');
  });
  if (!scored.length) return null;
  const bestPl = scored.filter(function (r) { return r.kind === 'playlist'; }).sort(rank)[0];
  const bestTr = scored.filter(function (r) { return r.kind === 'track'; }).sort(rank)[0];
  /* 明说「单曲 / 这首歌」优先按单曲找；否则歌单与曲目谁更像听谁的，
     同分时给单曲（「放夜曲」比「放一张夜曲」常见得多）。 */
  let kind = ex.kind;
  if (!kind) kind = bestPl && (!bestTr || bestPl.score > bestTr.score + 0.05) ? 'playlist' : 'track';
  const top = scored.filter(function (r) { return r.kind === kind; }).sort(rank).slice(0, CAND_MAX);
  if (!top.length) return null;
  const map = {};
  top.forEach(function (row) { map[row.item.name] = row.item.id; });
  const best = top[0];
  return {
    kind: kind,
    fragment: ex.target,
    names: top.map(function (row) { return row.item.name; }),
    map: map,
    direct: best.score >= DIRECT_MIN ? {
      op: kind === 'playlist' ? 'music.playPlaylist' : 'music.playTrack',
      value: best.item.name
    } : null
  };
}

/* ---------------- 本地规则 ----------------
   控制类只在挂起时认：没挂起时「静音」「音量小点」是桌宠自己的音效（pet.self）。
   开关类任何时候都认；点歌类只有本地高分命中才直接做。 */

/* 说法矩阵（11-25）实测后重写：原来一整句一条正则，同一动作换个说法就漏。
   现在「前缀 + 动作 + 尾巴」拆开拼，覆盖「声音再小点 / 帮我调大点声音 /
   大点声 / 开大声点」这一类口语，同时仍然要求整句命中，不吞长句。 */
const LEAD = '(?:(?:帮我|给我|请|快|先|再|就|你|能不能|可以|麻烦|把|将)\\s*)?';
const TAIL = '(?:吧|呀|啊|嘛|呗|哦|啦|了)?[。！!～~\\s]*';
const rx = (body) => new RegExp('^' + LEAD + body + TAIL + '$');

const PLAY = rx('(?:打开|开|播放|播|放|来|听听|听|启动)?\\s*(?:一下|一点|一首|首|点|个)?\\s*(?:音乐|音乐卡|歌|曲子)?');
/* 续播与「先别放」各是一条独立语义：前者恢复播放（music.play 在 music-card
   里就是「打开或接着放」），后者只停声留卡。两者都要排在 CLOSE 之前，
   否则「先别放了」会被当成关卡、「接着听」会被点歌候选抢走。 */
const RESUME = rx('(?:继续|接着|恢复|重新)(?:播放|播|放|听|音乐|歌|曲子)');
const PAUSE_FIRST = rx('(?:先别放|先别播)(?:了|一下)?');
/* 「暂停」刻意不放进 CLOSE：暂停只是停声、卡片还挂着，归 music.pause；
   只有「关掉 / 停止 / 别播」才收卡。 */
const CLOSE = rx('(?:(?:关闭|关掉|关了|停止|停掉|停了|别放|别播|不要放|不要播)(?:一下)?(?:音乐卡|音乐|歌|歌声|播放|播放器)?|(?:音乐卡|音乐|歌|播放器|播放)(?:关了|关掉|停掉|停止))');
const NEXT = rx('(?:下一首|下首|下一曲|下曲|切下一首|换下一首|下一首歌|下一首音乐|换一首|换首歌|来首别的|跳过这首|跳过|切歌|走下一首)');
const PREV = rx('(?:上一首|上首|上一曲|上曲|上一首歌|切上一首|换上一首|回到上一首|切回上一首|重听上一首|倒回去|倒回上一首)');
const PAUSE = rx('(?:(?:暂停|暂停一下|暂停播放|先暂停|停一下|先停|先别放)(?:音乐|歌|播放)?|(?:音乐|歌|播放器)(?:先)?(?:停一下|暂停(?:一下)?|停播|停)|(?:暂停|停)(?:一下)?播放)');

/* 音量两种语序都要认：「音量大点」（名+方向）与「调大点声音」（动作+方向+名）。
   每条仍是整句正则，绝不拿「大 / 小」单字去猜。 */
const VL = '(?:(?:帮我|给我|请|能不能|可以|再|稍微|多|把|将)\\s*)?';
const VN = '(?:(?:音乐|歌|播放器)?\\s*(?:的)?\\s*)';
const VUP = [
  new RegExp('^' + VL + VN + '(?:音量|声音|声)\\s*(?:再|稍微|多|更)?\\s*(?:调|开|放|弄|拉|加|提)?\\s*(?:大|高|上)(?:一点|些|点|声)?' + TAIL + '$'),
  new RegExp('^' + VL + '(?:调|开|放|弄|拉|加|提)\\s*(?:大|高)\\s*(?:一)?\\s*点?\\s*(?:声音|音量|声)' + TAIL + '$'),
  new RegExp('^' + VL + '(?:开大|放大|调大|加大)\\s*声(?:音)?(?:一点|点)?' + TAIL + '$'),
  new RegExp('^' + VL + '(?:大|高)\\s*声(?:音)?(?:一点|点|些)?' + TAIL + '$'),
  new RegExp('^' + VL + '(?:大|高)\\s*(?:一)?\\s*点?\\s*声(?:音)?' + TAIL + '$'),
  new RegExp('^' + VL + '(?:音量|声音)\\s*\\+' + TAIL + '$'),
];
const VDOWN = [
  new RegExp('^' + VL + VN + '(?:音量|声音|声)\\s*(?:再|稍微|多|更)?\\s*(?:调|开|放|弄|拉|减|关)?\\s*(?:小|低|下|轻)(?:一点|些|点|声)?' + TAIL + '$'),
  new RegExp('^' + VL + '(?:调|开|放|弄|拉|减|关)\\s*(?:小|低)\\s*(?:一)?\\s*点?\\s*(?:声音|音量|声)' + TAIL + '$'),
  new RegExp('^' + VL + '(?:关小|调小|放小|减小)\\s*(?:声音|音量|声)?(?:一点|点)?' + TAIL + '$'),
  new RegExp('^' + VL + '(?:小|低)\\s*声(?:音)?(?:一点|点|些)?' + TAIL + '$'),
  new RegExp('^' + VL + '(?:小|低)\\s*(?:一)?\\s*点?\\s*声(?:音)?' + TAIL + '$'),
  new RegExp('^' + VL + '(?:音量|声音)\\s*-' + TAIL + '$'),
];
const MUTE = rx('(?:(?:把|将)?\\s*(?:音乐|歌|播放器)?\\s*(?:的)?(?:音量|声音|声)\\s*(?:关掉|关了|静音|关小|调到零)|(?:音乐|歌)?\\s*静音|别那么吵|太吵了)');
/* 裸「收藏 / 收藏一下」必须留给界面侧栏：音乐收藏要求指代当前曲目
   （这首 / 它 / 当前）或无歧义的同义说法（点红心 / 加个收藏 / 收藏起来）。 */
const LIKE = rx('(?:(?:收藏|喜欢)\\s*(?:这(?:首|首歌|歌)?|当前(?:这首|这首歌)|现在这首|它)(?:一下)?|点红心|点个赞|加个收藏|收藏起来|(?:把)?\\s*(?:这|当前)(?:首|首歌|歌)?\\s*收藏(?:了|起来)?|(?:把)?\\s*它\\s*收藏(?:了|起来)?)');
const UNLIKE = rx('(?:取消收藏|别收藏了|移除收藏|不收藏了|取消喜欢)\\s*(?:这(?:首|首歌|歌)?|当前(?:这首|这首歌))?');

function match(q) {
  const s = String(q || '').trim();
  const live = suspended();
  if (live && PAUSE_FIRST.test(s)) return { op: 'music.pause' };
  if (live && RESUME.test(s)) return { op: 'music.play' };
  if (PLAY.test(s)) return { op: 'music.play' };
  if (CLOSE.test(s)) return { op: 'music.close' };
  if (live) {
    if (NEXT.test(s)) return { op: 'music.next' };
    if (PREV.test(s)) return { op: 'music.prev' };
    if (PAUSE.test(s)) return { op: 'music.pause' };
    if (MUTE.test(s)) return { op: 'music.volume', value: 'mute' };
    if (VUP.some(function (r) { return r.test(s); })) return { op: 'music.volume', value: 'up' };
    if (VDOWN.some(function (r) { return r.test(s); })) return { op: 'music.volume', value: 'down' };
    /* 收藏是幂等的：本地明确说了「收藏 / 取消收藏」就带方向，别按当前状态翻转
       （已经收藏时再说「取消收藏」反而给它点上，是最膈应人的那类 bug）。 */
    if (UNLIKE.test(s)) return { op: 'music.like', value: 'off' };
    if (LIKE.test(s)) return { op: 'music.like', value: 'on' };
  }
  const hit = candidates(q);
  return hit && hit.direct ? hit.direct : null;
}

/* ---------------- 执行 ----------------
   卡片不在当前视图时 state.wrap 已经不在 DOM 里，但 audio / 队列还在播放器对象里，
   所以控制类直接操作 G.musicPlayer；点歌也走 headless 装曲，绝不 navigate 走人。 */

function playSource(id, name) {
  const host = document.getElementById('musicCardHost');
  if (host && C() && typeof C().pickSource === 'function') {
    if (typeof C().open === 'function') C().open();
    return Promise.resolve(C().pickSource(id, name)).then(function () {
      return done('放「' + name + '」啦');
    }).catch(function () { return nope('曲目读取失败'); });
  }
  if (!P() || !P().loadSource) return nope('音乐还没就绪');
  return Promise.resolve(P().loadSource(id || '', name)).then(function (n) {
    if (!n) return nope('这个歌单还没有曲目');
    P().toggle(true);
    return done('放「' + name + '」啦');
  }).catch(function () { return nope('曲目读取失败'); });
}

function playTrack(name) {
  if (!P() || !P().loadSource || !P().playAt) return nope('音乐还没就绪');
  const row = (cache.tracks || []).filter(function (t) {
    return (t.title || t.rel) === name || String(t.id) === String(name);
  })[0];
  if (!row) return nope('曲库里没找到「' + name + '」');
  return Promise.resolve(P().loadSource('', '整个曲库')).then(function (n) {
    if (!n) return nope('曲库里还没有曲目');
    const idx = (cache.tracks || []).findIndex(function (t) { return String(t.id) === String(row.id); });
    if (idx < 0) return nope('这首暂时放不了');
    P().playAt(idx);
    return done('放「' + (row.title || name) + '」啦');
  }).catch(function () { return nope('曲目读取失败'); });
}

const EXEC = {
  'music.play': function () {
    if (!C() || !C().play) return nope('音乐还没就绪');
    return Promise.resolve(C().play()).then(function (ok) {
      return ok ? done('音乐放起来啦') : nope('曲库里还没歌，先去拓展工具加点');
    });
  },
  'music.close': function () {
    if (!C() || !C().stop) return nope('音乐还没就绪');
    if (typeof C().isClosed === 'function' && C().isClosed()) return done('音乐已经关着呢');
    C().stop();
    return done('音乐关啦');
  },
  'music.next': function () {
    if (!P() || !P().next) return nope('音乐还没就绪');
    P().next();
    return done('换下一首啦');
  },
  'music.prev': function () {
    if (!P() || !P().prev) return nope('音乐还没就绪');
    P().prev();
    return done('回到上一首啦');
  },
  'music.pause': function () {
    if (!P() || !P().toggle) return nope('音乐还没就绪');
    P().toggle(false);
    return done('先暂停啦');
  },
  'music.volume': function (value) {
    if (!P() || !P().setVolume || !P().snapshot) return nope('音乐还没就绪');
    const now = Number(P().snapshot().volume);
    const base = isFinite(now) ? now : 0.64;
    if (value === 'mute') P().setVolume(0);
    else P().setVolume(Math.max(0, Math.min(1, base + (value === 'down' ? -0.1 : 0.1))));
    return done(value === 'mute' ? '静音啦' : (value === 'down' ? '音量小了一点' : '音量大了一点'));
  },
  'music.like': function (value) {
    if (!P() || !P().track || !P().track()) return nope('现在没有在放的歌');
    const id = String(P().track().id || '');
    if (!id) return nope('这首歌暂时收藏不了');
    /* 卡片自己的 isFavorite 是唯一权威（它连着后端收藏 API）；没有才退回音乐扩展。 */
    const has = C() && typeof C().isFavorite === 'function'
      ? C().isFavorite(id)
      : !!(G.musicFav && G.musicFav.has && G.musicFav.has(id));
    const on = value === 'on' || (value !== 'off' && !has);
    if (C() && C().setFavorite) C().setFavorite(id, on);
    else if (G.musicFav && G.musicFav.set) G.musicFav.set(id, on);
    else return nope('收藏还没就绪');
    return done(on ? '收藏啦' : '取消收藏啦');
  },
  'music.playPlaylist': function (name) {
    const label = String(name || '').trim();
    const r = label ? candidates('播放' + label + '歌单') : null;
    const id = r && r.direct && r.direct.value === label ? r.map[r.direct.value] : '';
    /* 名字对不上就别拿空 id 去装源——那会从默认「整个曲库」起播，
       用户说的是「小众歌单」，听到的却是随机序曲，比老实报错难收拾。 */
    const known = label === '整个曲库' || (cache.playlists || []).some(function (p) {
      return (p.name || '') === label;
    });
    if (!known) return nope('没找到「' + (label || '那张歌单') + '」');
    return playSource(id, label || '这个歌单');
  },
  'music.playTrack': function (name) {
    return playTrack(String(name || ''));
  },
};

G.petcaps = G.petcaps || {};
G.petcaps.music = {
  paramKey: 'music',
  suspended: suspended, state: state, hint: hint,
  match: match, candidates: candidates, EXEC: EXEC, HINT: HINT,
  warm: loadLists
};

/* 音乐域自己认领的裸词（11-25 焦点裁决）：只在焦点落在音乐上时生效。
   带限定词的说法（「收藏这首歌」「音乐静音」）走上面的明确规则，不进这里。 */
if (G.petfocus && G.petfocus.register) {
  const TAIL = '(?:吧|呀|啊|嘛|呗|了|一下)?[。！!～~\\s]*';
  const bare = (body) => new RegExp('^(?:' + body + ')' + TAIL + '$');
  G.petfocus.register('music', [
    { re: bare('收藏|我的收藏|收藏一下|收藏起来|点红心|加个收藏'), act: { op: 'music.like', value: 'on' } },
    { re: bare('取消收藏|别收藏了|移除收藏|不收藏了'), act: { op: 'music.like', value: 'off' } },
    { re: bare('静音|别那么吵|太吵了'), act: { op: 'music.volume', value: 'mute' } },
    { re: bare('音量小点|声音小点|声音小|音量小|小声点|小点声|声音轻一点|关小点|声音再小点'), act: { op: 'music.volume', value: 'down' } },
    { re: bare('音量大点|声音大点|声音大|音量大|大点声|大声一点|开大声点|声音再大点'), act: { op: 'music.volume', value: 'up' } },
    { re: bare('关掉|关闭|停掉|关了|别放了|别播了'), act: { op: 'music.close' } },
    { re: bare('下一首|下首|下一曲|切歌|换一首|下一首歌|下一首音乐|来首别的'), act: { op: 'music.next' } },
    { re: bare('上一首|上首|上一曲|倒回去|重听上一首'), act: { op: 'music.prev' } },
    { re: bare('暂停|暂停一下|停一下|先停|音乐停'), act: { op: 'music.pause' } },
    { re: bare('继续播|继续播放|接着放|继续放|恢复播放|接着听'), act: { op: 'music.play' } }
  ]);
}

if (G.bridge && G.bridge.ready) G.bridge.ready(function () { loadLists(); });
else loadLists();
})(window.Garden);
