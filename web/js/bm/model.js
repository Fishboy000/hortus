/* 收藏管理页的纯口径：分组名单、作用域、过滤、排序、批量落点。

   单独一层是老规矩（与 start/bmgroup.js 同一条理由）：视图与接线都可能为体量
   红线挪来挪去，规则得有个钉得住的家。这里全是纯函数，UMD 尾巴挂 module.exports
   供 tests/test_bm_model_js.py 直接 require，浏览器里挂 window.DGbm.model。

   身份口径：**条目用 id**（选择集、拖拽载荷都是 id），**写接口用地址**（后端以
   `_url_key` 认地址，地址是身份）。两边换算的桥在 `byId` / `urlsOf`。
   分组名单 = 顶层 groups（实体，管顺序与空组）∪ 条目里出现但没登记的组。
*/
(function (root, factory) {
  var pure = factory();
  if (typeof module !== 'undefined' && module.exports) { module.exports = pure; }
  root.DGbm = root.DGbm || {};
  root.DGbm.model = pure;
})(typeof window !== 'undefined' ? window : globalThis, function () {
  'use strict';

  var GROUP_MAX = 24;

  function groupOf(item) {
    return String((item && item.group) || '').trim().slice(0, GROUP_MAX);
  }

  function normGroups(groups) {
    var out = [];
    (groups || []).forEach(function (name) {
      name = String(name || '').trim().slice(0, GROUP_MAX);
      if (name && out.indexOf(name) < 0) out.push(name);
    });
    return out;
  }

  /* 分组名单：声明过的顺序在前，条目里冒出来的补在末尾（导入旧配置、星标收进新组） */
  function groupNames(groups, items) {
    var out = normGroups(groups);
    (items || []).forEach(function (item) {
      var name = groupOf(item);
      if (name && out.indexOf(name) < 0) out.push(name);
    });
    return out;
  }

  function inScope(item, scope) {
    var group = groupOf(item);
    if (scope.mode === 'none') return !group;
    if (scope.mode === 'group') return group === scope.name;
    return true;
  }

  function countIn(items, scope) {
    return (items || []).filter(function (item) { return inScope(item, scope); }).length;
  }

  /* 侧栏行：全部 / 未分组（常驻）/ 各分组。分组 0 条也留着——空分组是实体 */
  function sideRows(groups, items) {
    var list = items || [];
    var rows = [
      { mode: 'all', name: '', label: '全部收藏', count: list.length },
      { mode: 'none', name: '', label: '未分组', count: countIn(list, { mode: 'none' }) }
    ];
    groupNames(groups, list).forEach(function (name) {
      rows.push({ mode: 'group', name: name, label: name,
        count: countIn(list, { mode: 'group', name: name }) });
    });
    return rows;
  }

  function filterItems(items, scope, keyword) {
    var key = String(keyword || '').trim().toLowerCase();
    return (items || []).filter(function (item) {
      if (!inScope(item, scope)) return false;
      if (!key) return true;
      return (String(item.name || '') + ' ' + String(item.url || ''))
        .toLowerCase().indexOf(key) >= 0;
    });
  }

  function sortItems(items, mode) {
    var out = (items || []).slice();
    if (mode === 'name') {
      out.sort(function (a, b) {
        return String(a.name || '').localeCompare(String(b.name || ''), 'zh');
      });
    } else if (mode === 'recent') {
      out.sort(function (a, b) { return (b.at || 0) - (a.at || 0); });
    }
    return out;                        // manual = 原数组顺序（全局重排的结果）
  }

  function visible(items, scope, keyword, sort) {
    return sortItems(filterItems(items, scope, keyword), sort);
  }

  function scopeTitle(scope, fallbackName) {
    if (scope.mode === 'all') return '全部收藏';
    if (scope.mode === 'none') return '未分组';
    return scope.name || fallbackName || '收藏';
  }

  /* 作用域失效（分组被删、导入清空）退回全部，别停在一个不存在的组上 */
  function resolveScope(groups, items, scope) {
    if (scope.mode === 'all' || scope.mode === 'none') return scope;
    var alive = groupNames(groups, items).indexOf(scope.name) >= 0;
    return alive ? scope : { mode: 'all', name: '' };
  }

  // ---------------- 选择集 ----------------

  function selToggle(selected, id, on) {
    var out = new Set(selected);
    if (on) out.add(id); else out.delete(id);
    return out;
  }

  function selRange(shown, fromId, toId) {
    var at = shown.map(function (item) { return item.id; });
    var a = at.indexOf(fromId), b = at.indexOf(toId);
    if (a < 0 || b < 0) return new Set([toId]);
    var out = new Set();
    var lo = Math.min(a, b), hi = Math.max(a, b);
    for (var i = lo; i <= hi; i++) out.add(at[i]);
    return out;
  }

  // ---------------- 批量落点（本地乐观值，写请求仍以后端为准） ----------------

  function urlsOf(items, ids) {
    var want = new Set(ids || []);
    return (items || []).filter(function (item) { return want.has(item.id); })
      .map(function (item) { return item.url; });
  }

  function moveKeys(items, ids, group) {
    var want = new Set(ids || []);
    return (items || []).map(function (item) {
      return want.has(item.id) ? Object.assign({}, item, { group: group }) : item;
    });
  }

  function removeKeys(items, ids) {
    var want = new Set(ids || []);
    return (items || []).filter(function (item) { return !want.has(item.id); });
  }

  /* 把当前显示的条目按 `order` 摆回全局数组：没显示的条目占着原来的坑不动。
     `order` 必须是 `shown` 的一个排列，否则返回 null（调用方当作放弃）。 */
  function applyDisplayOrder(items, shown, order) {
    var shownKeys = shown.map(function (item) { return item.id; });
    var ok = order.length === shownKeys.length &&
      order.every(function (id) { return shownKeys.indexOf(id) >= 0; });
    if (!ok) return null;
    var slots = [];
    (items || []).forEach(function (item, i) {
      if (shownKeys.indexOf(item.id) >= 0) slots.push(i);
    });
    var byId = {};
    (items || []).forEach(function (item) { byId[item.id] = item; });
    var out = (items || []).slice();
    order.forEach(function (id, i) { out[slots[i]] = byId[id]; });
    return out;
  }

  function groupRenameItems(items, from, to) {
    return (items || []).map(function (item) {
      return groupOf(item) === from ? Object.assign({}, item, { group: to }) : item;
    });
  }

  function groupRemoveItems(items, name) {
    return (items || []).map(function (item) {
      return groupOf(item) === name ? Object.assign({}, item, { group: '' }) : item;
    });
  }

  function byId(items, id) {
    return (items || []).filter(function (item) { return item.id === id; })[0] || null;
  }

  /* 拖拽的新显示顺序：把被拖的 id 挪到 `atIndex`（按下「未拖条目」的数组算的落点） */
  function orderAfterDrop(shown, dragIds, atIndex) {
    var drag = new Set(dragIds || []);
    var rest = shown.filter(function (item) { return !drag.has(item.id); })
      .map(function (item) { return item.id; });
    var picked = shown.filter(function (item) { return drag.has(item.id); })
      .map(function (item) { return item.id; });
    var at = Math.max(0, Math.min(atIndex, rest.length));
    return rest.slice(0, at).concat(picked, rest.slice(at));
  }

  /* 收藏身份键：必须与后端 `_url_key`（core/bookmark_rules.py::url_key）同口径，
     否则「后端说是同一条、前端却显示未收藏」。忽略协议、主机大小写、默认端口、
     末尾斜杠与 #锚点；query 保留。畸形地址按原串比（与 Python 侧 ValueError 同）。 */
  function urlKey(raw) {
    var text = String(raw || '');
    var u;
    try {
      u = new URL(text);
    } catch (e) {
      return text;
    }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return text;
    var host = String(u.hostname || '').toLowerCase();
    var port = u.port || '';
    var netloc = port && port !== '80' && port !== '443' ? host + ':' + port : host;
    var path = String(u.pathname || '').replace(/\/+$/, '') || '/';
    return '//' + netloc + path + (u.search || '');
  }

  /* 站点名 / 内部页判定：起始页、收藏夹、本地预览这类同源页面不进收藏夹
     （与 Edge 不收 chrome:// 同理）。 */
  function hostOf(value) {
    try { return new URL(value).hostname.replace(/^www\./, ''); } catch (e) { return ''; }
  }

  function isInternal(value, pageHost) {
    try { return new URL(value).host === pageHost; } catch (e) { return false; }
  }

  /* 分组名单：未分组固定第一，其余按首次出现顺序（字典序会让新建的组跳到中间） */
  function folderRows(list) {
    var rows = [{ group: '', count: 0 }];
    var index = { '': rows[0] };
    (list || []).forEach(function (item) {
      var name = String((item && item.group) || '').trim().slice(0, GROUP_MAX);
      if (!index[name]) { index[name] = { group: name, count: 0 }; rows.push(index[name]); }
      index[name].count += 1;
    });
    return rows;
  }

  /* 「收藏至」面板的落点。★ 两套坐标系：按钮矩形量在应用页视口里，面板却画在**网页**里
     （原生 WebView2，左上角就是网页那块 stage 的左上角）。拿按钮矩形直接当页面坐标，
     工具栏那一条会被再算一遍——面板整块掉到页面中间（用户报的「收藏框不贴按钮」）。
     所以以 stage 为原点，再把顶边夹在页面内。纯函数，node 侧可直接钉。 */
  function panelSpot(btn, stage, innerWidth, gap) {
    var pad = gap == null ? 8 : gap;
    if (!btn) { return { top: pad, right: 16 }; }
    var live = !!(stage && stage.width > 0 && stage.height > 0);   // 收起时矩形是 0
    var down = btn.bottom - (live ? stage.top : 0);
    var fromRight = (live ? stage.right : innerWidth) - btn.right;
    return { top: Math.max(pad, Math.round(down + pad)),
      right: Math.max(pad, Math.round(fromRight)) };
  }

  return {
    GROUP_MAX: GROUP_MAX, groupOf: groupOf, groupNames: groupNames,
    sideRows: sideRows, inScope: inScope, countIn: countIn,
    filterItems: filterItems, sortItems: sortItems, visible: visible,
    scopeTitle: scopeTitle, resolveScope: resolveScope,
    selToggle: selToggle, selRange: selRange,
    urlsOf: urlsOf, moveKeys: moveKeys, removeKeys: removeKeys,
    applyDisplayOrder: applyDisplayOrder, orderAfterDrop: orderAfterDrop,
    groupRenameItems: groupRenameItems, groupRemoveItems: groupRemoveItems,
    byId: byId, urlKey: urlKey, hostOf: hostOf, isInternal: isInternal,
    folderRows: folderRows, panelSpot: panelSpot
  };
});
