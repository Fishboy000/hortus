/* 浏览历史的纯口径：按天分组、搜索过滤、标题与副标题、时间格式。

   照 bm/model.js 的老规矩单独成层：注入到网页的 panel 与应用页各算一遍会漂，所以
   分组与过滤只有这一份实现，UMD 尾巴挂 module.exports 供测试直接 require。

   ⛔ 不在这里做「保留几天 / 最多几条」的裁剪——那是后端 `app/core/browser_history.py`
   的事。这里只按条目已有的 `last` 分组，凡是推下来的就是该显示的。 */
(function (root, factory) {
  var pure = factory();
  if (typeof module !== 'undefined' && module.exports) { module.exports = pure; }
  root.DGhistory = root.DGhistory || {};
  root.DGhistory.model = pure;
})(typeof window !== 'undefined' ? window : globalThis, function () {
  'use strict';

  var WEEK = '\u65e5\u4e00\u4e8c\u4e09\u56db\u4e94\u516d';

  function pad(n) { return n < 10 ? '0' + n : '' + n; }

  /* 本地日期键：分组必须按用户看到的「今天」切，不能按 UTC——重庆的凌晨 1 点
     在 UTC 还是昨天，那样历史会平白多出一组「昨天」还有今天的条目。 */
  function dayKey(ms) {
    var d = new Date(Number(ms) || 0);
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  }

  function dayLabel(ms, now) {
    var key = dayKey(ms);
    if (key === dayKey(now)) { return '\u4eca\u5929'; }
    if (key === dayKey(now - 86400000)) { return '\u6628\u5929'; }
    var d = new Date(Number(ms) || 0);
    return pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' \u5468' + WEEK.charAt(d.getDay());
  }

  function fmtTime(ms) {
    var d = new Date(Number(ms) || 0);
    return pad(d.getHours()) + ':' + pad(d.getMinutes());
  }

  function hostOf(url) {
    try { return new URL(url).hostname.replace(/^www\./, ''); } catch (e) { return String(url || ''); }
  }

  function isSearch(item) { return (item && item.kind) === 'search'; }

  function titleOf(item) {
    if (!item) { return ''; }
    if (isSearch(item)) { return item.query || ''; }
    return item.title || item.url || '';
  }

  function metaOf(item) {
    if (!item) { return ''; }
    var visits = Number(item.visits) || 1;
    var again = visits > 1 ? ' \u00b7 ' + visits + ' \u6b21' : '';
    if (isSearch(item)) { return '\u641c\u7d22' + again; }
    return (item.host || hostOf(item.url)) + again;
  }

  function filterItems(items, keyword) {
    var q = String(keyword || '').trim().toLowerCase();
    if (!q) { return (items || []).slice(); }
    return (items || []).filter(function (item) {
      return String(titleOf(item)).toLowerCase().indexOf(q) >= 0
        || String(item.url || '').toLowerCase().indexOf(q) >= 0
        || String(item.query || '').toLowerCase().indexOf(q) >= 0
        || String(item.host || '').toLowerCase().indexOf(q) >= 0;
    });
  }

  /* 按天分组，组内按 last 倒序。服务端已经倒序排过；这里再排一次是因为过滤后
     顺序不该依赖调用方传得对不对。 */
  function groups(items, now) {
    var rows = (items || []).slice().sort(function (a, b) {
      return (Number(b.last) || 0) - (Number(a.last) || 0);
    });
    var out = [], last = '';
    rows.forEach(function (item) {
      var key = dayKey(item.last);
      if (key !== last) {
        last = key;
        out.push({ key: key, label: dayLabel(item.last, now), items: [] });
      }
      out[out.length - 1].items.push(item);
    });
    return out;
  }

  function subtitle(total, limits) {
    var days = (limits && limits.days) || 30;
    var max = (limits && limits.max) || 200;
    return '\u5171 ' + (Number(total) || 0) + ' \u6761 \u00b7 \u6700\u8fd1 ' + days
      + ' \u5929 \u00b7 \u6700\u591a ' + max + ' \u6761';
  }

  function emptyText(limits) {
    var days = (limits && limits.days) || 30;
    var max = (limits && limits.max) || 200;
    return '\u6700\u8fd1 ' + days + ' \u5929\u7684\u8bbf\u95ee\u4f1a\u51fa\u73b0\u5728\u8fd9\u91cc\uff0c'
      + '\u6700\u591a ' + max + ' \u6761';
  }

  return {
    dayKey: dayKey, dayLabel: dayLabel, fmtTime: fmtTime, hostOf: hostOf,
    isSearch: isSearch, titleOf: titleOf, metaOf: metaOf,
    filterItems: filterItems, groups: groups,
    subtitle: subtitle, emptyText: emptyText
  };
});
