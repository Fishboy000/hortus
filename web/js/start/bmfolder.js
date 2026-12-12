/* 起始页收藏树的纯口径：当前文件夹、面包屑、跨文件夹搜索、移动目标。

   面板在 bookmarks.js，这一层只把树算成「界面要画的东西」：
   1. 根层 = 树本身；文件夹内 = 该节点的 children。视图用文件夹 id 表示，
      文件夹被删 / 导入别的配置后 `resolveView` 把视图退回根层；
   2. 搜索跨所有层，结果带 `path`（`工作 / 前端 / MDN`）与 `folderId`；
   3. 移动目标包含根目录与所有文件夹，当前所在文件夹标记 disabled
      （与 Howdz 的 MoveDialog 同口径：根目录 + 文件夹单选）。
   纯函数，挂 module.exports 供 Node 单测；浏览器里挂在 DGStart.bmfolder。 */

(function (G, isNode) {
  'use strict';

  var NAME_MAX = 24;               // 与后端 bookmark_tree.FOLDER_MAX 对齐
  var DEPTH_MAX = 3;               // 与后端 bookmark_tree.DEPTH_MAX 对齐

  function isFolder(node) {
    return !!node && node.type === 'folder';
  }

  /* 深度优先遍历；trail 是祖先文件夹节点数组（不含当前节点）。 */
  function walk(nodes, trail, visit) {
    (nodes || []).forEach(function (node) {
      visit(node, trail);
      if (isFolder(node)) walk(node.children || [], trail.concat([node]), visit);
    });
  }

  function folderOf(tree, id) {
    var want = String(id || '');
    var hit = null;
    if (!want) return null;
    walk(tree || [], [], function (node) {
      if (!hit && isFolder(node) && node.id === want) hit = node;
    });
    return hit;
  }

  /* 按 id / 名字 / 完整路径找文件夹：后端兼容 group 名，界面一律用 id。 */
  function findFolder(tree, ref) {
    var want = String(ref || '').trim();
    var hit = null;
    if (!want) return null;
    walk(tree || [], [], function (node, trail) {
      if (hit || !isFolder(node)) return;
      var path = trail.map(function (one) { return one.name; }).concat([node.name]).join(' / ');
      if (node.id === want || node.name === want || path === want) hit = node;
    });
    return hit;
  }

  function childrenOf(tree, view) {
    if (!view) return tree || [];
    var node = folderOf(tree, view);
    return node ? (node.children || []) : [];
  }

  /* 根 → 当前文件夹的祖先链；根层返回空数组。 */
  function breadcrumb(tree, view) {
    var out = [];
    if (!view) return out;
    walk(tree || [], [], function (node, trail) {
      if (out.length || !isFolder(node) || node.id !== view) return;
      out = trail.concat([node]).map(function (one) {
        return { id: one.id, name: one.name };
      });
    });
    return out;
  }

  function resolveView(tree, view) {
    return view && folderOf(tree, view) ? String(view) : '';
  }

  /* 跨文件夹搜索：空关键词回空数组（面板据关键词决定画不画结果）。 */
  function search(tree, keyword) {
    var key = String(keyword || '').trim().toLowerCase();
    var out = [];
    if (!key) return out;
    walk(tree || [], [], function (node, trail) {
      if (isFolder(node)) return;
      var hay = (String(node.name || '') + ' ' + String(node.url || '')).toLowerCase();
      if (hay.indexOf(key) < 0) return;
      var last = trail[trail.length - 1];
      out.push({
        id: node.id, name: node.name, url: node.url, at: node.at || 0,
        folderId: last ? last.id : '',
        path: trail.map(function (one) { return one.name; })
          .concat([node.name]).join(' / ')
      });
    });
    return out;
  }

  /* 文件夹里的站点总数（含子文件夹）。 */
  function count(node) {
    return (node.children || []).reduce(function (total, child) {
      return total + (isFolder(child) ? count(child) : 1);
    }, 0);
  }

  /* 移动对话框的选项：根目录 + 所有文件夹；当前所在文件夹不可选。 */
  function moveTargets(tree, currentId) {
    var here = String(currentId || '');
    return folderOptions(tree).map(function (row) {
      return { id: row.id, name: row.name, path: row.path, depth: row.depth,
        disabled: row.id === here };
    });
  }

  /* 新建 / 编辑表单的落点选项：没有任何禁用项。 */
  function folderOptions(tree) {
    var out = [{ id: '', name: '根目录', path: '根目录', depth: 0 }];
    walk(tree || [], [], function (node, trail) {
      if (!isFolder(node)) return;
      var path = trail.map(function (one) { return one.name; })
        .concat([node.name]).join(' / ');
      out.push({ id: node.id, name: node.name, path: path, depth: trail.length + 1 });
    });
    return out;
  }

  /* 文件夹「移动到…」的目标：根目录 + 所有文件夹，以下标 disabled。
     与后端 _op_folder_move 同口径：不能移进自己/后代（成环）、不能超 DEPTH_MAX，
     也不能留在当前父层（那是无改动）。folderId 是源文件夹，parentId 是它当前
     所在的父文件夹 id（根层为 ''）——由调用方从面包屑取。 */
  function folderMoveTargets(tree, folderId, parentId) {
    var opts = folderOptions(tree);
    var src = opts.filter(function (row) { return row.id === folderId; })[0];
    if (!src) return opts.map(function (row) {
      return withDisabled(row, true);
    });
    var prefix = src.path + ' / ';
    var height = 1;
    opts.forEach(function (row) {
      if (row.path.indexOf(prefix) === 0) {
        height = Math.max(height, row.depth - src.depth + 1);
      }
    });
    return opts.map(function (row) {
      if (row.id === folderId || row.id === (parentId || '')) return withDisabled(row, true);
      if (row.id && row.path.indexOf(prefix) === 0) return withDisabled(row, true);  // 自己的后代
      if (row.depth + height > DEPTH_MAX) return withDisabled(row, true);            // 会超深
      return withDisabled(row, false);
    });
  }

  function withDisabled(row, disabled) {
    return { id: row.id, name: row.name, path: row.path, depth: row.depth,
             disabled: !!disabled };
  }

  /* 文件夹名：去首尾空格、斜杠换全角（` / ` 是路径分隔符，半角会把路径读岔）。 */
  function folderName(raw) {
    return String(raw || '').trim().replace(/\s+/g, ' ')
      .replace(/\//g, '／').slice(0, NAME_MAX);
  }

  var pure = {
    NAME_MAX: NAME_MAX, isFolder: isFolder, folderOf: folderOf,
    findFolder: findFolder, childrenOf: childrenOf, breadcrumb: breadcrumb,
    resolveView: resolveView, search: search, count: count,
    moveTargets: moveTargets, folderOptions: folderOptions,
    folderMoveTargets: folderMoveTargets, folderName: folderName
  };

  if (isNode) { module.exports = pure; }
  if (G) {
    G.DGStart = G.DGStart || {};
    G.DGStart.bmfolder = pure;
  }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
