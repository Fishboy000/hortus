window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐卡收藏红心：**画与动效**这一半（「记」在 views/music-fav.js：本地缓存 + 后端接入点）。
   照 PulseHeart 的曲线：收到 30% → 收得最小的那一刻翻色 → 过冲回弹落定；
   没有计数器和底盘，所以只动心形本体。

   从 music-card.js 拆出来只为不撞 400 行红线，拆的口子按链路切：收藏这条线
   只有「点红心 / render 每一帧问一句收没收藏 / 后端注入」三个入口，跟播放链路
   没有交叉。卡片那边拿 G.musicCardLike，模块缺席时按未收藏走，照样能放歌。 */

const P = () => G.musicPlayer;
const LIKE_MS = 560;         // 心形缩放总时长
const LIKE_OUT = 0.4;        // 收到最小、同时翻色的时刻（占全程比例）
const LIKE_DOT = 0.3;        // 最小缩到 30%
const LIKE_OVER = 1.7;       // 回弹过冲强度（越大弹得越狠）

/* 后半段的回弹曲线：1 + (c+1)u³ + c·u²，u 从 -1 到 0，中途越过 1 形成过冲。 */
function back(k, c) {
  const u = k - 1;
  return 1 + (c + 1) * u * u * u + c * u * u;
}
function swellOf(t, c) {
  if (t <= 0) return 0;
  if (t < LIKE_OUT) return 1 - Math.pow(1 - t / LIKE_OUT, 3);
  return 1 - back((t - LIKE_OUT) / (1 - LIKE_OUT), c);
}

function fav() {
  return G.musicFav || {
    has: function () { return false; },
    ids: function () { return []; },
    set: function (id, liked) { return !!liked; },
    setApi: function () { return Promise.resolve(false); }
  };
}

function paint(st, liked) {
  if (!st || !st.likeBtn) return;
  st.likeBtn.dataset.liked = liked ? 'true' : 'false';
  st.likeBtn.setAttribute('aria-pressed', liked ? 'true' : 'false');
  st.likeBtn.setAttribute('aria-label', liked ? '取消收藏' : '收藏');
}

function reduceMotion() {
  return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
}

function cancel(st) {
  if (!st) return;
  if (st.likeRaf) { cancelAnimationFrame(st.likeRaf); st.likeRaf = 0; }
  if (st.likeGlyph) st.likeGlyph.style.transform = '';
  if (st.likeBtn) delete st.likeBtn.dataset.running;
}

/* 收藏的唯一写入口：改状态，卡片正放着这首就把红心重画。
   右键菜单「收藏歌曲」也走这里，两处不会画出两个状态。
   在线曲目（online_wy_…）现在也能收藏：后端在「收藏」歌单里存它的在线 id 与元数据快照。 */
function set(id, liked, st) {
  const on = fav().set(id, liked);
  const track = P() && P().track();
  if (st && track && String(track.id) === String(id)) paint(st, on);
  return on;
}

/* 中途切歌就整段撤掉，别把红心画到下一首头上。 */
function run(st, id, nextLiked) {
  st.likeBtn.dataset.running = '';
  let prev = 0;
  let swapped = false;
  const t0 = performance.now();
  const tick = function (now) {
    const track = P() && P().track();
    if (!track || String(track.id) !== id) { cancel(st); return; }
    const t = Math.min(1, (now - t0) / LIKE_MS);
    const step = prev ? now - prev : 1000 / 60;
    prev = now;
    st.likeGlyph.style.transform = 'scale(' + (1 - (1 - LIKE_DOT) * swellOf(t, LIKE_OVER)).toFixed(4) + ')';
    if (!swapped && t + step / 2 / LIKE_MS >= LIKE_OUT) {
      swapped = true;
      set(id, nextLiked, st);
    }
    if (t < 1) { st.likeRaf = requestAnimationFrame(tick); return; }
    cancel(st);
  };
  st.likeRaf = requestAnimationFrame(tick);
}

function toggle(st) {
  const track = P() && P().track();
  if (!track || !track.id || st.likeRaf) return;      // 动画没跑完再点不排队，免状态翻两次
  const id = String(track.id);
  const next = !fav().has(id);
  if (reduceMotion() || !st.likeGlyph) { set(id, next, st); return; }
  run(st, id, next);
}

G.musicCardLike = {
  has: function (id) { return fav().has(String(id || '')); },
  ids: function () { return fav().ids(); },
  setApi: function (api) { return fav().setApi(api); },
  paint: paint, set: set, toggle: toggle, cancel: cancel
};
})(window.Garden);
