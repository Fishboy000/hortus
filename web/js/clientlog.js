/* 全局异常回传：把「点了没反应」变成 garden.log 里的一条记录。
 *
 * 窗口模式下没有控制台，运行时崩溃与 Promise 静默失败此前无处可查。
 * 这里装两个全局监听，经 POST /__client_log 落到后端日志（后端 60 秒去重）。
 * 必须排在所有业务脚本之前加载：后面任何脚本的解析/运行错误才抓得到。
 * error 用捕获阶段：script/link 加载失败不冒泡，但会经过捕获——这正是
 * 「135 个脚本顺序契约」断掉时的第一现场。图片等运行时资源失败不回传
 * （附件 404 属常态，回传只会刷屏）。
 */
(function () {
  'use strict';

  var WINDOW_MS = 60000;
  var seen = new Map();

  function clip(value, n) {
    return String(value == null ? '' : value).slice(0, n);
  }

  function report(kind, message, source, line, col, stack) {
    message = clip(message, 500);
    if (!message) return;
    var key = kind + '|' + message + '|' + clip(source, 300) + '|' + line;
    var now = Date.now();
    var last = seen.get(key);
    if (last && now - last < WINDOW_MS) return;   // 循环报错只报第一声
    seen.set(key, now);
    if (seen.size > 256) {
      seen.forEach(function (t, k) { if (now - t >= WINDOW_MS) seen.delete(k); });
    }
    var body = JSON.stringify({
      kind: kind, message: message, source: clip(source, 300),
      line: line | 0, col: col | 0, stack: clip(stack, 2000),
    });
    try {
      if (navigator.sendBeacon &&
          navigator.sendBeacon('/__client_log', new Blob([body], { type: 'application/json' }))) {
        return;
      }
    } catch (e) { /* 落到 fetch 兜底 */ }
    fetch('/__client_log', {
      method: 'POST', body: body, keepalive: true,
      headers: { 'Content-Type': 'application/json' },
    }).catch(function () { /* 服务已经没了，忽略 */ });
  }

  window.addEventListener('error', function (event) {
    var t = event.target;
    if (t && t !== window && (t.tagName === 'SCRIPT' || t.tagName === 'LINK')) {
      var url = t.src || t.href || '';
      report('resource', '资源加载失败: ' + url, url, 0, 0, '');
      return;
    }
    report('error', event.message, event.filename, event.lineno, event.colno,
           event.error && event.error.stack);
  }, true);

  window.addEventListener('unhandledrejection', function (event) {
    var r = event.reason;
    report('rejection', r && r.message ? r.message : String(r), '', 0, 0,
           r && r.stack);
  });

  // 启动自检（bootcheck.js）等非异常场景也走这条通道
  window.__clientLog = report;
})();