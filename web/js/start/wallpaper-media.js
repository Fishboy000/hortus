/* 起始页壁纸的「画」这一层：把 state.wallpaper 落到媒体节点与 html 类上，
   顺带按画面亮度切深 / 浅字。与抽屉开合、列表、保存都无关，只有 wallpaper.js 调它。

   拆出来的理由：这条链只在「壁纸变了」时整串跑（apply → paint → blur → tone），
   和抽屉 / 列表的时机完全不同；混在一个文件里时长到 700 行，读的人分不清哪些
   代码会被一次点击带走。

   init(ctx)：{ state, els, normalize, play, reset }
   play / reset 留在 wallpaper.js —— 前者要看抽屉开没开（hidden 守卫），后者要管
   resumeBackground，那两样都是抽屉的状态，不属于「画壁纸」。

   状态放模块级、由 init 注入（而不是 create() 返回一份），是为了跟起始页其它模块
   同一套写法；顺带避免「整个模块被一个大函数包住」——那样任何行数 / 复杂度检查
   都只会看到那个外壳。 */

(function () {
  'use strict';

  /* 亮度阈值成对出现（进用 0.48 / 出用 0.36）是为了防抖：只在单点切会让画面
     在边界附近来回闪，中间这段是死区。 */
  var TONE_LIGHT = 0.48;
  var TONE_DARK = 0.36;
  var TONE_WATCH_MS = 2500;

  var state = null;
  var els = null;
  var normalize = null;
  var playBg = null;
  var resetBg = null;
  var lastLum = null;
  var toneTimer = 0;
  /* 宿主说「这块有人看」才放。起始页只活在浏览器标签里，页面分不清自己是被
     真的摆在前面、还是被别的标签 / 应用页 / 最小化盖住了（WebView2 不把「被盖住」
     当隐藏，visibilitychange 不会派发），所以默认先不播，等宿主 eval 一声。
     代价是：拿浏览器直接打开 start.html 时壁纸视频不会自己动，这是故意的。 */
  var awake = false;

  function init(ctx) {
    state = ctx.state;
    els = ctx.els;
    normalize = ctx.normalize;
    playBg = ctx.play;
    resetBg = ctx.reset;
  }

  function apply(wp) {
    state.wallpaper = normalize(wp);
    var has = !!state.wallpaper.file;
    document.documentElement.classList.toggle('has-wall', has);
    els.wall.hidden = !has;
    els.veil.hidden = !has;
    if (!has) {
      resetBg();
      lastLum = null;
      document.documentElement.classList.remove('wall-ink-dark');
      return;
    }
    els.veil.style.opacity = String(state.wallpaper.dim);
    paint();
    tone();
  }

  function paint() {
    lastLum = null;
    var src = '/wallpaper/' + encodeURIComponent(state.wallpaper.file);
    var isVideo = state.wallpaper.kind === 'video';
    els.img.hidden = isVideo;
    els.video.hidden = !isVideo;
    blur();
    if (isVideo) {
      if (els.video.getAttribute('src') !== src) els.video.src = src;
      playBg();
      watch();
      return;
    }
    stopWatch();
    els.video.pause();
    els.video.removeAttribute('src');
    els.video.load();
    if (els.img.getAttribute('src') !== src) els.img.src = src;
  }

  function blur() {
    var px = state.wallpaper.blur;
    [els.img, els.video].forEach(function (el) {
      el.style.filter = px ? 'blur(' + px + 'px)' : '';
      el.dataset.blurred = px ? '1' : '0';
    });
  }

  /* 缩到 24×14 再取样：只为判断「这画面算亮还是暗」，取中段一块避开上下黑边。
     canvas 被污染 / 视频还没有帧时抛错，返回 null 让调用方沿用上一次的值。 */
  function sample(el) {
    try {
      var W = 24, H = 14;
      var canvas = document.createElement('canvas');
      canvas.width = W;
      canvas.height = H;
      var c2d = canvas.getContext('2d', { willReadFrequently: true });
      c2d.drawImage(el, 0, 0, W, H);
      var data = c2d.getImageData(0, 0, W, H).data;
      var sum = 0, n = 0;
      for (var y = 4; y < 10; y++) {
        for (var x = 5; x < 19; x++) {
          var i = (y * W + x) * 4;
          if (data[i + 3] < 8) continue;
          sum += 0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2];
          n += 1;
        }
      }
      return n ? sum / n / 255 : null;
    } catch (e) {
      return null;
    }
  }

  /* ink 是用户手选的（light / dark），auto 才按画面亮度自己判：
     对比的是「亮度 × (1 - 暗度)」—— 压暗之后画面实际有多亮。 */
  function tone(lum) {
    if (typeof lum === 'number') lastLum = lum;
    var root = document.documentElement;
    if (state.wallpaper.ink === 'light') { root.classList.remove('wall-ink-dark'); return; }
    if (state.wallpaper.ink === 'dark') { root.classList.add('wall-ink-dark'); return; }
    var effective = lastLum == null ? 0 : lastLum * (1 - state.wallpaper.dim);
    var nowDark = root.classList.contains('wall-ink-dark');
    if (!nowDark && effective > TONE_LIGHT) root.classList.add('wall-ink-dark');
    else if (nowDark && effective < TONE_DARK) root.classList.remove('wall-ink-dark');
  }

  /* 视频每一帧都可能变亮变暗，只能定时抽帧看；图片有 load 事件，不用轮询
     （那条挂在 wallpaper.js 的 bind 里）。 */
  function watch() {
    stopWatch();
    if (state.wallpaper.kind !== 'video') return;
    toneTimer = setInterval(function () {
      if (document.hidden || els.video.paused || els.video.hidden) return;
      var lum = sample(els.video);
      if (lum != null) tone(lum);
    }, TONE_WATCH_MS);
  }

  function stopWatch() {
    if (!toneTimer) return;
    clearInterval(toneTimer);
    toneTimer = 0;
  }

  /* 宿主的「看不看得见」：不可见就当场停帧，可见再交回 playBg —— 抽屉开着 /
     减少动效这些守卫仍在 playBg 里，不会被这一下绕过去。 */
  function setAwake(on) {
    var want = on !== false;
    if (want === awake) return;
    awake = want;
    if (!want) {
      els.video.pause();
      return;
    }
    if (playBg) playBg();
  }

  function isAwake() { return awake; }

  window.DGStart = window.DGStart || {};
  window.DGStart.wallpaperMedia = {
    init: init, apply: apply, paint: paint, blur: blur,
    sample: sample, tone: tone, watch: watch, stopWatch: stopWatch,
    setAwake: setAwake, isAwake: isAwake
  };
})();
