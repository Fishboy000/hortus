/* 窗口存活心跳：让后端知道界面还在。
 *
 * 为什么需要：关窗口是浏览器自己的事，后端收不到任何回调；而"盯浏览器进程"
 * 又不可靠 —— Edge 的 --app 进程会在启动几秒后把窗口交给别的进程或常驻，
 * 进程死活和窗口存亡对不上（实测关窗后服务还在跑）。
 * 所以由页面自己报活：每 4 秒一次心跳，关窗/刷新前用 sendBeacon 发一个 bye。
 * 刷新会在 2.5 秒内重新打心跳，后端据此撤销退出，不会刷一下就死。
 */
(function () {
  'use strict';

  var ALIVE_MS = 4000;

  function alive() {
    // keepalive 让请求在页面卸载过程中也能发出去
    fetch('/__alive', { method: 'POST', body: '{}', keepalive: true })
      .catch(function () { /* 服务已经没了，忽略 */ });
  }

  alive();
  setInterval(alive, ALIVE_MS);

  window.addEventListener('pagehide', function () {
    try {
      navigator.sendBeacon('/__bye', '{}');
    } catch (e) {
      // 没有 sendBeacon 时就靠心跳超时兜底
    }
  });
})();
