/* 起始页背景列表的视频缩略图：离屏解码抽一帧，压成 JPEG dataURL 缓存。
   单独成文件是因为时机与「列表变了」不同——这是「一张新视频要封面」的异步活，
   而且截完必须立刻放掉解码器：背景视频 + 预览已经在解码，不能让列表常驻 N 个。

   靠 /wallpaper/<file>#t=0.1 的片段参数 seek 到 0.1s（后端 send_file 支持 Range，
   Chromium 才认 seekable）。loadeddata / seeked 都可能先到，grab 幂等，谁先有画面谁抽。 */
(function () {
  'use strict';

  var cache = Object.create(null);      /* file -> dataURL，重画列表不再截 */
  var pending = Object.create(null);    /* file -> [回调]，同一张只开一个解码器 */

  function get(file) { return cache[file] || null; }

  function shoot(file, done) {
    if (pending[file]) { pending[file].push(done); return; }
    pending[file] = [done];
    var v = document.createElement('video');
    v.muted = true;
    v.playsInline = true;
    v.preload = 'metadata';             /* none 不解码，拿不到画面 */
    var finished = false;
    var timer = 0;

    function finish(url) {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      v.removeAttribute('src');
      v.load();                         /* 立刻松掉解码器，别占着 */
      var cbs = pending[file];
      delete pending[file];
      if (url) cache[file] = url;
      for (var i = 0; i < cbs.length; i++) cbs[i](url || null);
    }

    function grab() {
      if (!v.videoWidth) return;        /* 只有音轨 / 编码解不出 */
      try {
        var c = document.createElement('canvas');
        c.width = 66;
        c.height = 44;
        c.getContext('2d').drawImage(v, 0, 0, c.width, c.height);
        finish(c.toDataURL('image/jpeg', 0.82));
      } catch (e) {
        finish(null);                   /* 视频被污染时 drawImage 会抛，留空槽兜底 */
      }
    }

    timer = setTimeout(function () { finish(null); }, 9000);
    v.addEventListener('error', function () { finish(null); });
    v.addEventListener('loadeddata', grab);
    v.addEventListener('seeked', grab);
    v.src = '/wallpaper/' + encodeURIComponent(file) + '#t=0.1';
  }

  window.DGStart = window.DGStart || {};
  window.DGStart.wallpaperThumb = { get: get, shoot: shoot };
})();
