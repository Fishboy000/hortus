window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 移动完成后的统一收尾：拖拽（单个 / 整组）与右键批量都走这里。
// 「调接口 → 清多选 → 重拉树 → 重画 → toast」这五步写四遍必然漏一处，
// 漏了的表现是「数据搬了，界面还停在旧树」，最难查的那种。

const { api } = G.api;
const { toast } = G.ui;

/* ids 一个 = 单条接口，多个 = 批量接口。
   index 不带（undefined）= 追加到末尾，与右键「移动到…」的老口径一致。 */
function run(ids, parentId, index, message) {
  const list = (ids || []).filter((id) => id !== undefined && id !== null);
  if (!list.length) return Promise.resolve(false);
  const call = list.length > 1
    ? api.moveMany(list, parentId, index)
    : api.move(list[0], parentId, index);
  return call.then(async (res) => {
    if (!res) return false;                     // 失败已由 api 层 toast
    if (list.length > 1 && G.nodemulti) G.nodemulti.clear();
    await G.appdata.reloadTree();
    G.appside.renderTree();
    if (message) {
      if (G.moveundo) G.moveundo.notify(message);
      else toast(message);
    } else if (G.moveundo) {
      G.moveundo.refresh();
    }
    return true;
  });
}

G.movecommit = { run };
})(window.Garden);
