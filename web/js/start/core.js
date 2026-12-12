/* 起始页脚本共用的小工具：统一的 /api 调用与信封检查。
   必须在 wallpaper.js / apps.js 之前加载。 */

window.DGStart = window.DGStart || {};

(function (G) {
  'use strict';

  G.check = function (res) {
    if (!res || res.ok !== true) {
      throw new Error((res && res.error && res.error.message) || '请求失败');
    }
    return res.data;
  };

  G.api = function (name, params) {
    return fetch('/api/' + name, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(params || {})
    }).then(function (r) { return r.json(); }).then(G.check);
  };
})(window.DGStart);
