window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 首页音乐卡：reactbits ElasticSlider demo 播放器形态的原生复刻。
   11-24 接真实播放：音频走 views/music-player.js（GET /music/<id>），本文件只管卡片 UI。
   12-16 起三点 = 歌单面板入口（views/music-switch.js）；播放模式是操作排里的小方块
   （views/music-menu.js，两箭头变形）。欢迎页负责挂载，卡片默认收起；桌宠或共享播放起播时展开。 */

const P = () => G.musicPlayer;
const SVG_PLAY = '<svg viewBox="0 0 24 24" width="24" height="24" fill="currentColor"><path d="M7 5.2v13.6L18 12z"/></svg>';
const SVG_PAUSE = '<svg viewBox="0 0 24 24" width="24" height="24" fill="currentColor"><rect x="6.5" y="5" width="4" height="14" rx="1.1"/><rect x="13.5" y="5" width="4" height="14" rx="1.1"/></svg>';
const SVG_PREV = '<svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor"><path d="M6 5h2v14H6zM19 5v14L9 12z"/></svg>';
const SVG_NEXT = '<svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor"><path d="M16 5h2v14h-2zM5 5v14l10-7z"/></svg>';
/* 收藏：空心描边 / 实心由 [data-liked] 控制，路径取 Feather heart（描边与填色都干净）。 */
const SVG_HEART = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" '
  + 'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
  + '<path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/>'
  + '</svg>';
const SVG_VOL_LOW = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/></svg>';
const SVG_VOL_HIGH = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15 9a4 4 0 0 1 0 6"/><path d="M18 6a8 8 0 0 1 0 12"/></svg>';
const SVG_CLOSE = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6 6 18"/></svg>';
const SVG_MORE = '<svg viewBox="0 0 20 20" width="18" height="18" fill="currentColor"><circle cx="10" cy="4" r="1.6"/><circle cx="10" cy="10" r="1.6"/><circle cx="10" cy="16" r="1.6"/></svg>';
const COVERS = ['assets/music/night-sky.webp', 'assets/music/day-sky.webp'];

let state = null;
let closed = true;            // 默认收起：桌宠花瓣或共享播放启动时展开
let changeHandler = null;
let sharedUnsubscribe = null;
let sharedPlaying = false;

function mmss(value) {
  const sec = Math.max(0, Math.floor(value || 0));
  return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
}

/* 曲库里没有封面字段，按 id 稳定挑一张内置图，同一首歌不会每次换脸。 */
function coverOf(track) {
  const s = String(track.id || track.title || '');
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return COVERS[Math.abs(h) % COVERS.length];
}

/* 收藏：状态的「记」在 views/music-fav.js（本地缓存 + 后端接入点），
   「画与动效」在 views/music-card-like.js（PulseHeart 那条曲线）。
   本文件只留一个转发口；模块缺席（脚本漏挂）时按未收藏走，卡片照样能放歌。 */
function like() {
  return G.musicCardLike || {
    has: function () { return false; },
    ids: function () { return []; },
    set: function (id, liked) { return !!liked; },
    setApi: function () { return Promise.resolve(false); },
    paint: function () {}, toggle: function () {}, cancel: function () {}
  };
}

/* 收藏的唯一写入口：菜单与红心都从这里改，卡片正放着这首就顺手重画红心。 */
function setFavorite(id, liked) {
  return like().set(id, liked, state);
}

function shell() {
  const wrap = document.createElement('div');
  wrap.className = 'music-card-slot';
  wrap.innerHTML =
    '<div class="mcard">' +
      '<button type="button" class="mcard-close" aria-label="关闭音乐卡">' + SVG_CLOSE + '</button>' +
      '<button type="button" class="mcard-more" aria-label="歌单（播放列表）" aria-haspopup="dialog" aria-expanded="false">' + SVG_MORE + '</button>' +
      '<img class="mcard-art" alt="" draggable="false">' +
      '<div class="mcard-info">' +
        '<div class="mcard-meta"><strong></strong><span></span></div>' +
        '<div class="mcard-seek"><div class="mcard-slider" id="mcardSlider"></div>' +
          '<div class="mcard-times"><span id="mcardTime"></span><span id="mcardRemain"></span></div>' +
        '</div>' +
        '<div class="mcard-bottom">' +
          '<div class="mcard-transport">' +
            '<button type="button" class="mcard-iconbtn mcard-like" data-act="like" data-liked="false" aria-label="收藏" aria-pressed="false">' +
              '<span class="mcard-like__glyph">' + SVG_HEART + '</span>' +
            '</button>' +
            '<button type="button" class="mcard-iconbtn mcard-iconbtn--soft" data-act="prev" aria-label="上一首">' + SVG_PREV + '</button>' +
            '<button type="button" class="mcard-iconbtn mcard-iconbtn--raised" data-act="toggle" data-playing="false" aria-label="播放">' +
              '<span class="mcard-ico mcard-ico--play">' + SVG_PLAY + '</span>' +
              '<span class="mcard-ico mcard-ico--pause">' + SVG_PAUSE + '</span>' +
            '</button>' +
            '<button type="button" class="mcard-iconbtn mcard-iconbtn--soft" data-act="next" aria-label="下一首">' + SVG_NEXT + '</button>' +
          '</div>' +
          '<div class="mcard-volume" id="mcardVolume"></div>' +
        '</div>' +
      '</div>' +
    '</div>';
  return wrap;
}

function showTimes(st, snap) {
  const at = snap.time !== undefined ? snap.time : st.seek.value();
  const total = snap.duration || st.duration || 0;
  st.timeEl.textContent = mmss(at);
  st.remainEl.textContent = '−' + mmss(total - at);
}

function rebuildSeek(st, duration) {
  st.duration = Math.max(1, duration || 0);
  if (st.seek) st.seek.destroy();
  st.seek = G.elasticSlider.mount(st.seekHost, {
    min: 0, max: st.duration, value: 0, valuePosition: 'none',
    leftIcon: null, rightIcon: null, thickness: 5, activeThickness: 9,
    format: mmss,
    // 拖动中 onChange 每帧都来：只刷时间文字，别逐帧 seek（跨进程 + 音频引擎反复定位）。
    // 真正的定位放到松手那一下的 onChangeEnd；键盘调节/单击也走同一条，只定位一次。
    onChange: function (v) {
      showTimes(st, { time: v });
    },
    onChangeEnd: function (v) {
      if (!st.syncing && P()) P().seek(v);
    }
  });
}

/* 播放/暂停图标是两个常驻节点，只切 data-playing 换显示，**不重写 innerHTML**。
   原因是那个「暂停键偶尔点不动」：render 跟着 timeupdate 每秒跑四次，一重写就把
   图标 svg 换成新节点；指针正好压在图标上按下、这期间赶上一次重写，mouseup 落在
   新节点上，浏览器算不出共同祖先 → click 根本不派发（实测只剩 pointerdown/up 与
   mousedown/up 四条，没有 click）。图标不吃指针（css 里 pointer-events:none），
   命中永远落在按钮本身，按钮节点又从不重建，这一击就再也丢不了。 */
function paintToggle(st, playing) {
  if (!st || !st.toggleBtn) return;
  const on = !!playing;
  if (st.playing === on) return;
  st.playing = on;
  st.toggleBtn.dataset.playing = on ? 'true' : 'false';
  st.toggleBtn.setAttribute('aria-label', on ? '暂停' : '播放');
}

/* 播放器的唯一出口：所有音频状态变化都从这里落到卡片。 */
function render(st, snap) {
  /* 队列空了（删掉最后一首 / 换到空歌单）：标题不能继续挂着上一首，
     否则歌早已删掉、卡片还写着它的名字。 */
  if (!snap.track) {
    paintToggle(st, false);
    if (st.lastId !== '') {
      st.lastId = '';
      st.lastMeta = '';
      st.titleEl.textContent = '播放列表是空的';
      st.artistEl.textContent = P().source().name;
      if (G.musicSwitch) G.musicSwitch.syncMore(st.card);
    }
    return;
  }
  /* 标题与副标题单独比对：右键「重命名」只换队列里那份标题、不改 id，
     只看 id 变没变会把旧名字一直留在卡片上。 */
  const meta = [snap.track.title, snap.track.artist, snap.track.album].join('\u0001');
  if (st.lastId !== snap.track.id) {
    st.lastId = snap.track.id;
    st.artEl.src = coverOf(snap.track);
    rebuildSeek(st, snap.duration);
  }
  if (st.lastMeta !== meta) {
    st.lastMeta = meta;
    st.titleEl.textContent = snap.track.title || '未知曲目';
    st.artistEl.textContent = [snap.track.artist, snap.track.album].filter(Boolean).join(' · ');
  }
  like().paint(st, like().has(snap.track.id));
  paintToggle(st, snap.playing);
  if (!st.syncing) {
    st.syncing = true;
    st.seek.setValue(snap.time || 0);
    st.syncing = false;
  }
  showTimes(st, snap);
  if (!st.volSyncing) {
    st.volSyncing = true;
    st.volume.setValue((snap.volume === undefined ? 0.64 : snap.volume) * 100);
    st.volSyncing = false;
  }
  if (G.musicSwitch) G.musicSwitch.syncMore(st.card);
}

function syncClosed(st) {
  st.wrap.dataset.closed = closed ? 'true' : 'false';
}

function notifyChange() {
  if (changeHandler) changeHandler(!closed);
}

function openCard() {
  closed = false;
  if (state) syncClosed(state);
  notifyChange();
}

/* 关掉卡片：音频停下来，但「本来在放」这个意图留在播放器里 ——
   再打开时照它恢复（在放就接着放，是暂停就停在原处），状态跟关之前一模一样。 */
function closeCard() {
  closed = true;
  if (state) {
    if (G.musicSwitch) G.musicSwitch.close();
    if (G.musicCardMenu) G.musicCardMenu.closeQueue();
    /* 右键菜单是对着这张卡开的，卡一收就得跟着收 —— 否则屏幕上剩一个
       悬空菜单，点下去作用在已隐藏的节点上。 */
    if (G.ctxmenu) G.ctxmenu.close();
    P().softPause();
    syncClosed(state);
    notifyChange();
  }
}

/* 来源变化：先拉曲目再起播；空曲库不假装播放。 */
async function pickSource(id, name) {
  try {
    const n = await P().loadSource(id, name);
    if (!n) { G.ui.toast(id ? '这个歌单还没有曲目' : '曲库里还没有曲目，先去拓展工具里加目录'); return; }
    if (state) state.sourceName = name;
    P().toggle(true);
  } catch (err) {
    const msg = (err && err.message) ? err.message : '未知错误';
    /* 来源被删 / 存档里留着旧来源时，别让用户卡在一个永远读不到的歌单上。 */
    if (id && /歌单不存在/.test(msg)) {
      G.ui.toast('原歌单已不存在，已切回整个曲库');
      return pickSource('', '整个曲库');
    }
    G.ui.toast('曲目读取失败：' + msg);
  }
}

/* 存档恢复失败不能把入口动作变成未处理 rejection；返回 false 交给来源兜底。 */
async function tryRestore(play) {
  try { return P().restore ? await P().restore(play) : false; }
  catch (err) { return false; }
}

/* 桌宠「音乐」花瓣：唤出卡片就起播 —— 点这个入口本身就是「我要听歌」，
   不再沿用关闭卡片时留下的暂停意图（12-15 用户定：唤出即播）。
   队列已经在放就只展开、不重装；本次运行装过曲就原地接着放；
   没有队列才按存档恢复并起播，存档也没有再从上次来源重拉。 */
async function startFromPet() {
  if (state) openCard();
  if (P().snapshot().playing) return;              // 已经在放，别重新装曲打断
  if (P().track()) {                               // 本次运行装过曲：直接接着放
    P().toggle(true);
    return;
  }
  const resumed = await tryRestore(true);          // 有存档就恢复并起播
  if (!resumed) {
    const src = P().source();
    await pickSource(src.id, src.name);
  }
}

/* 桌宠 / 外部统一入口：play 打开或恢复播放，stop 暂停并收起卡片。
   两者都沿用持久化的播放模式与上次来源，不重置用户选择。 */
function isMounted() {
  return !!(state && state.wrap && state.wrap.isConnected);
}

async function play() {
  if (!isMounted()) {
    await startFromPet();
  } else {
    openCard();
    if (!P().track()) {
      const resumed = await tryRestore(true);
      if (!resumed) {
        const src = P().source();
        await pickSource(src.id, src.name);
      }
    } else if (!P().snapshot().playing) {
      P().toggle(true);
    }
  }
  return !!(P() && P().track());
}

/* 桌宠的「停止音乐」指令：跟点 × 收起不一样 —— 这是明确要它停，
   顺手把「本来在放」的意图也清掉，下次打开不会自己又响起来。 */
function stop() {
  closeCard();
  if (P()) P().toggle(false);
}

function isPlaying() {
  const snap = P() && P().snapshot();
  return !!(snap && snap.playing);
}

function wire(st) {
  st.card.querySelector('.mcard-close').onclick = closeCard;
  st.card.querySelector('.mcard-more').onclick = function () {
    if (G.musicSwitch) G.musicSwitch.toggle(st.card);      // 歌单面板入口（再点收起）
  };
  /* 右键菜单：单曲操作 + 卡片自己的两项，条目见 views/music-card-menu.js。 */
  if (G.musicCardMenu) G.musicCardMenu.bind(st.card);
  st.card.querySelectorAll('.mcard-transport [data-act]').forEach(function (btn) {
    btn.onclick = function () {
      const act = btn.dataset.act;
      if (act === 'toggle') P().toggle();
      else if (act === 'next') P().next();
      else if (act === 'like') like().toggle(st);
      else P().prev();
    };
  });
}

function mount(host, onChange) {
  destroy();
  if (!host || !G.elasticSlider || !P()) return;
  changeHandler = typeof onChange === 'function' ? onChange : null;
  const wrap = shell();
  host.appendChild(wrap);
  const st = {
    wrap: wrap, card: wrap.querySelector('.mcard'),
    artEl: wrap.querySelector('.mcard-art'),
    titleEl: wrap.querySelector('.mcard-meta strong'), artistEl: wrap.querySelector('.mcard-meta span'),
    timeEl: wrap.querySelector('#mcardTime'), remainEl: wrap.querySelector('#mcardRemain'),
    toggleBtn: wrap.querySelector('[data-act="toggle"]'),
    likeBtn: wrap.querySelector('.mcard-like'),
    likeGlyph: wrap.querySelector('.mcard-like__glyph'),
    seekHost: wrap.querySelector('#mcardSlider'),
    sourceName: '整个曲库', lastId: '', lastMeta: '', playing: null,
    syncing: false, volSyncing: false, likeRaf: 0
  };
  P().init();
  if (G.musicFav) G.musicFav.load();
  like().paint(st, false);
  /* 音量滑块先按记住的音量摆好，再订阅：订阅会立刻推一次快照，
     render 要用的 st.seek / st.volume 必须都已经在位，缺一个就是整段装配抛错。 */
  const vol = P().snapshot().volume;
  st.volume = G.elasticSlider.mount(wrap.querySelector('#mcardVolume'), {
    min: 0, max: 100, value: Math.round((isFinite(vol) ? vol : 0.64) * 100), valuePosition: 'none',
    leftIcon: SVG_VOL_LOW, rightIcon: SVG_VOL_HIGH, thickness: 6, activeThickness: 12,
    maxStretch: 50, bounce: 0.5, growOnHover: true,
    onChange: function (v) {
      if (!st.volSyncing && P()) P().setVolume(v / 100);
    }
  });
  rebuildSeek(st, 1);
  state = st;
  st.unsubscribe = P().subscribe(function (snap) { if (state === st) render(st, snap); });
  /* 已经有曲目（从别的视图切回来 / 关掉卡片又重开）就直接按曲目画，
     占位文案只在真的没有曲目时出现，否则「同一个状态」会显示成没在放。 */
  if (!P().track()) {
    showTimes(st, { time: 0, duration: 1 });
    st.titleEl.textContent = '点桌宠的「笔记」花瓣开始播放';
    st.artistEl.textContent = P().source().name;
  }
  syncClosed(st);
  wire(st);
  if (G.musicMode) G.musicMode.mount(st.card);      // 操作排右边的小方块：播放模式
}

function destroy() {
  if (!state) return;
  like().cancel(state);
  if (state.unsubscribe) state.unsubscribe();
  if (G.musicMode) G.musicMode.unmount();
  if (G.musicSwitch) G.musicSwitch.close();
  if (G.musicCardMenu) G.musicCardMenu.closeQueue();
  if (G.ctxmenu) G.ctxmenu.close();   // 卡片 DOM 都要拆了，右键菜单不能留在屏幕上
  /* 卸卡片不再暂停：切节点 / 漫游 / 返回欢迎页都会重建卡片，暂停会打断歌；音频挂在 body 上。 */
  if (state.seek) state.seek.destroy();
  if (state.volume) state.volume.destroy();
  if (state.wrap.parentNode) state.wrap.parentNode.removeChild(state.wrap);
  state = null;
  changeHandler = null;
}

G.musicCard = {
  mount: mount, destroy: destroy, open: openCard, close: closeCard,
  startFromPet: startFromPet, pickSource: pickSource,
  play: play, stop: stop, isPlaying: isPlaying,
  isClosed: function () { return closed; },
  /* 收藏：前端先行，「记」在 views/music-fav.js（本地缓存 + 后端接入点）。
     接上后端后 setFavoriteApi({ load, save }) 注入即换成真读写，其余 API 不变。 */
  favorites: function () { return like().ids(); },
  isFavorite: function (id) { return like().has(id); },
  setFavorite: setFavorite,
  setFavoriteApi: function (api) {
    return like().setApi(api).then(function (applied) {
      if (applied && state && P() && P().track()) like().paint(state, like().has(P().track().id));
      return applied;
    });
  }
};

/* 卡片拆掉后订阅仍保留：在笔记页听到音乐库起播，只记下展开状态，回到欢迎页再挂出。 */
function watchSharedPlayback() {
  const player = P();
  if (!player || sharedUnsubscribe) return;
  sharedPlaying = !!player.snapshot().playing;
  player.init();
  sharedUnsubscribe = player.subscribe(function (snap) {
    const started = !!snap.playing && !sharedPlaying;
    sharedPlaying = !!snap.playing;
    if (started) openCard();
  });
}

watchSharedPlayback();
})(window.Garden);
