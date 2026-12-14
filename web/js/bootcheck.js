/* 启动自检：index.html 里脚本的顺序就是模块依赖图，谁缺了在这里点名。
 *
 * 顺序契约断掉（文件 404、排错位置、模块体抛错）时，症状往往是很久之后
 * 某次调用拿到 undefined 被 try/catch 吞掉。这里在所有脚本加载完后清点
 * 关键命名空间，缺哪个就报出对应文件，经 clientlog.js 落进 garden.log。
 * 只查启动装配真正依赖的核心面，不查全部 G.*：可选组件缺席不是故障。
 */
(function () {
  'use strict';

  var REQUIRED = {
    textstat: 'js/textstat.js',
    ui: 'js/ui.js',
    bus: 'js/bus.js',
    store: 'js/store.js',
    bridge: 'js/bridge.js',
    api: 'js/api.js',
    markdown: 'js/markdown.js',
    icons: 'js/icons.js',
    features: 'js/features.js',
    keys: 'js/keys-map.js',
    persist: 'js/components/persist.js',
    editor: 'js/components/editor.js',
    headcount: 'js/components/headcount.js',
    focustrap: 'js/components/focustrap.js',
    titlebar: 'js/components/titlebar.js',
    shell: 'js/app-shell.js',
    appdata: 'js/app-data.js',
    appwire: 'js/app-wire.js',
    apprail: 'js/app-rail.js',
    appside: 'js/app-side.js',
    appnav: 'js/app-nav.js',
    apptab: 'js/app-tab.js',
    appbind: 'js/app-bind.js',
    appkeys: 'js/app-keys.js',
    app: 'js/app.js',
  };

  var G = window.Garden || {};
  var missing = Object.keys(REQUIRED).filter(function (k) { return !G[k]; });
  if (!missing.length) return;

  var detail = missing.map(function (k) {
    return 'G.' + k + '（' + REQUIRED[k] + '）';
  }).join('、');
  var message = '启动自检：缺失命名空间 ' + detail;
  console.error('[garden] ' + message);
  if (window.__clientLog) {
    window.__clientLog('boot', message, 'js/bootcheck.js', 0, 0, '');
  }
  if (G.ui && G.ui.toast) G.ui.toast('启动异常：缺 ' + missing.length + ' 个组件，详见日志');
})();