/* 起始页配置导出 / 导入。

   导出只写配置 JSON（壁纸是文件名、不含原件），纯前端 Blob 下载；
   导入仍走 startpage_set，多带 importing: true，形状校验与「壁纸原件不在
   就回落纯色」都在后端 StartPageService.import_config 里做，不靠猜错误文案。

   成功后 reload：图标盘 / 收藏夹 / 壁纸三个模块都是启动时各读一次
   startpage_get，且没暴露公共 refresh，reload 是唯一能保证三块同时刷新的办法。
   提示先存 sessionStorage，下一帧再弹出来。

   纯函数同时挂到 module.exports，Node 里可以直接 require 做单测。 */

(function (G, isNode) {
  'use strict';

  var VERSION = 1;
  var HINT_KEY = 'dg-start-config-hint';

  function badWallpaper(raw) {
    if (!('wallpaper' in raw)) return false;
    var w = raw.wallpaper;
    return !w || typeof w !== 'object' || Array.isArray(w);
  }

  function badBackgrounds(raw) {
    if (!('backgrounds' in raw)) return false;
    return !Array.isArray(raw.backgrounds);
  }

  function badRotation(raw) {
    if (!('rotation' in raw)) return false;
    var r = raw.rotation;
    return !r || typeof r !== 'object' || Array.isArray(r);
  }

  function shape(raw) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return '配置文件不是对象';
    if ('apps' in raw && !Array.isArray(raw.apps)) return '图标列表必须是数组';
    if ('bookmarks' in raw && !Array.isArray(raw.bookmarks)) return '收藏列表必须是数组';
    if (badWallpaper(raw)) return '壁纸配置必须是对象';
    if (badBackgrounds(raw)) return '背景列表必须是数组';
    if (badRotation(raw)) return '轮换设置必须是对象';
    if (!('apps' in raw) && !('bookmarks' in raw)) return '配置里没有图标或收藏列表';
    return '';
  }

  function exportPayload(data) {
    var w = (data && data.wallpaper) || {};
    return {
      version: VERSION,
      wallpaper: {
        file: String(w.file || ''),
        kind: w.kind || 'none',
        dim: w.dim,
        blur: w.blur,
        ink: w.ink || 'auto'
      },
      backgrounds: (data && data.backgrounds) || [],
      rotation: (data && data.rotation) || {enabled: false, mode: 'sequence', cursor: -1},
      apps: (data && data.apps) || [],
      bookmarks: (data && data.bookmarks) || []
    };
  }

  function importPatch(raw) {
    var patch = {};
    if ('wallpaper' in raw) patch.wallpaper = raw.wallpaper;
    if ('backgrounds' in raw) patch.backgrounds = raw.backgrounds;
    if ('rotation' in raw) patch.rotation = raw.rotation;
    if ('apps' in raw) patch.apps = raw.apps;
    if ('bookmarks' in raw) patch.bookmarks = raw.bookmarks;
    return patch;
  }

  function fileName(date) {
    var d = date || new Date();
    function pad(n) { return n < 10 ? '0' + n : String(n); }
    return 'startpage-config-' + d.getFullYear() + pad(d.getMonth() + 1)
      + pad(d.getDate()) + '.json';
  }

  function summary(data) {
    var got = (data && data.imported) || {};
    return '已导入 ' + (got.apps || 0) + ' 个图标 / '
      + (got.bookmarks || 0) + ' 条收藏 / '
      + (got.backgrounds || 0) + ' 个背景';
  }

  var pure = {
    VERSION: VERSION, HINT_KEY: HINT_KEY, shape: shape,
    exportPayload: exportPayload, importPatch: importPatch,
    fileName: fileName, summary: summary
  };

  if (isNode) { module.exports = pure; }
  if (G) { G.DGStart = G.DGStart || {}; G.DGStart.config = pure; }
  if (!G) { return; }

  /* ---------------- 以下只在浏览器里跑 ---------------- */

  function $(id) { return document.getElementById(id); }

  function toast(text) {
    var el = $('cfg-toast');
    if (!el) return;
    el.textContent = text;
    el.hidden = false;
    setTimeout(function () { el.hidden = true; }, 3200);
  }

  function hintLater(text) {
    try { sessionStorage.setItem(HINT_KEY, text); } catch (e) { /* 隐私模式：只丢提示 */ }
    location.reload();
  }

  function exportNow() {
    return G.DGStart.api('startpage_get', {}).then(function (data) {
      var payload = exportPayload(data);
      var blob = new Blob([JSON.stringify(payload, null, 2)],
                          { type: 'application/json' });
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = fileName();
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      return payload;
    }).catch(function (err) {
      toast('导出失败：' + ((err && err.message) || err));
    });
  }

  function importNow(text) {
    var raw;
    try { raw = JSON.parse(text); }
    catch (e) { toast('不是有效的 JSON 文件'); return Promise.resolve(null); }
    var bad = shape(raw);
    if (bad) { toast(bad); return Promise.resolve(null); }
    return G.DGStart.api('startpage_set', {
      patch: importPatch(raw), importing: true
    }).then(function (data) {
      var msg = summary(data);
      if (data && data.missing_wallpaper) msg += '；壁纸原件不在，已回退纯色背景';
      hintLater(msg);
      return data;
    }).catch(function (err) {
      toast('导入失败：' + ((err && err.message) || err));
    });
  }

  function bind() {
    var exp = $('cfg-export');
    var imp = $('cfg-import');
    var file = $('cfg-file');
    if (!exp || !imp || !file) return;
    exp.addEventListener('click', function () { exportNow(); });
    imp.addEventListener('click', function () { file.value = ''; file.click(); });
    file.addEventListener('change', function () {
      var picked = file.files && file.files[0];
      if (!picked) return;
      var reader = new FileReader();
      reader.onload = function () { importNow(String(reader.result || '')); };
      reader.onerror = function () { toast('文件读取失败'); };
      reader.readAsText(picked, 'utf-8');
    });
    try {
      var pending = sessionStorage.getItem(HINT_KEY);
      if (pending) {
        sessionStorage.removeItem(HINT_KEY);
        toast(pending);
      }
    } catch (e) { /* 隐私模式：没有提示 */ }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bind);
  } else {
    bind();
  }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
