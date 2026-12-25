window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 引用选择器与引用写操作（节点 / 附件共用）。
// 复用「移动到…」的选择器外壳（G.ctxmenuMove.openTarget：吸顶搜索 + 可折叠树），
// 区别只在标题、okText 与提交的动作——「引用」不改位置，只把 id 挂进目标节点的清单。
// 单独成文件，避免把 ctxmenu-move.js 与 attachments.js 顶破 300 红线。

const { api } = G.api;
const store = G.store;
const { toast } = G.ui;

/* 通用引用选择器：opts 给 title/hint/okText/banned/current/currentText/foldersOnly/onPick */
function openRefTarget(opts) {
  const conf = opts || {};
  const move = G.ctxmenuMove;
  if (!move || !move.openTarget) return;
  move.openTarget({
    title: conf.title || '添加引用到…',
    hint: conf.hint || '',
    okText: conf.okText || '添加引用',        // 批量入口会传「添加引用（N 个）」，别吞掉
    banned: new Set(conf.banned || []),
    current: conf.current,
    currentText: conf.currentText || '已在此处',
    allowRoot: false,                       // 引用必须挂在一个节点上
    foldersOnly: conf.foldersOnly || false,
    onPick: (pickId, close) => conf.onPick(pickId, close),
  });
}

/* 节点引用：把 node 作为「引用」挂到选中的目标节点（source=本节点, target=目标） */
function openNodeRef(node) {
  openRefTarget({
    title: `把「${node.name}」引用到…`,
    hint: '',
    banned: new Set([node.id]),
    current: store.get().parentOf.get(node.id),
    currentText: '已在此处',
    onPick: async (pickId, close) => {
      const res = await api.refAdd(node.id, pickId).catch(() => null);
      if (!res) return;
      close();
      toast(res.changed ? `已引用到「${res.target_name}」` : '这条引用已经存在');
      if (res.changed && G.refinline) G.refinline.add(pickId, node.id);   // 左树「🔗 引用」组跟上
      if (G.graphview) G.graphview.invalidate();   // 引用边变了，图谱要重算
    },
  });
}

/* 附件主归属只有一处：node_id 优先，只有老记录（node_id 空）才退回 source_node_id
   —— 与后端 attachment_service.py::_brief / attachment_refs.py::_owns 同口径。
   不能两个都禁：移动过的老记录 source_node_id 还留在旧节点上，
   把旧节点也当主归属会把「引用回原节点」误判成引用自己。 */
function ownerIdOf(item) {
  const raw = item.node_id !== undefined && item.node_id !== null && item.node_id !== ''
    ? item.node_id : item.source_node_id;
  return raw === undefined || raw === null || raw === '' ? null : raw;
}

/* 附件引用：把附件作为「引用」挂到目标节点，文件与主归属都不动。
   after(targetId)：成功后回调，把目标节点传进去，让调用方只刷受影响的节点视图。 */
function openAttachmentRef(item, after) {
  // 自己的主归属不能当选目标：加进去后端只会回一句「它本来就归在这儿」。
  const owner = ownerIdOf(item);
  openRefTarget({
    title: `把「${item.name || '附件'}」引用到…`,
    hint: '',
    banned: owner === null ? new Set() : new Set([owner]),
    current: owner, currentText: '当前归属',
    onPick: async (pickId, close) => {
      const res = await api.attachmentsAddRef(item.id, pickId).catch(() => null);
      if (!res) return;
      close();
      toast(sayChanged(res, '已添加引用'));
      if (after) after(pickId);
    },
  });
}

/* 附件批量引用：一批附件挂到同一个目标节点。后端只有单条接口，这里串行调，
   一条失败不挡后面（同批量删除 / 批量移动的取舍）。目标节点恰是某几个的主归属时
   后端回 reason="owner"，那是「不用加」而不是失败，报账时分开数。 */
function openAttachmentRefs(items, after) {
  const list = (items || []).filter(Boolean);
  if (!list.length) return;
  if (list.length === 1) return openAttachmentRef(list[0], after);
  openRefTarget({
    title: `把 ${list.length} 个附件引用到…`,
    hint: '',
    okText: `添加引用（${list.length} 个）`,
    onPick: async (pickId, close) => {
      close();
      const res = await refEach(list, pickId);
      toast(refSummary(res, pickId));
      if (after) after(pickId);
      else if (G.attachpanel && G.attachpanel.addRefAfter) G.attachpanel.addRefAfter(pickId);
    },
  });
}

async function refEach(list, pickId) {
  const out = { added: 0, owner: 0, exists: 0, failed: 0 };
  for (const item of list) {
    const res = await api.attachmentsAddRef(item.id, pickId).catch(() => null);
    if (!res) { out.failed += 1; continue; }
    if (res.changed) out.added += 1;
    else if (res.reason === 'owner') out.owner += 1;
    else out.exists += 1;
  }
  return out;
}

function refSummary(res, pickId) {
  const to = G.ctxmenuMove && G.ctxmenuMove.nameOf ? G.ctxmenuMove.nameOf(pickId) : '目标节点';
  const parts = [];
  if (res.added) parts.push(`已把 ${res.added} 个附件引用到「${to}」`);
  if (res.owner) parts.push(`${res.owner} 个本来就归在这里`);
  if (res.exists) parts.push(`${res.exists} 个已经有这条引用`);
  if (res.failed) parts.push(`${res.failed} 个没加上`);
  return parts.join('，') || '没有变化';
}

/* 后端的 reason 要翻译成人话，别把「本来就在」说成「已经存在」 */
function sayChanged(res, ok) {
  if (res.changed) return ok;
  if (res.reason === 'owner') return '它本来就归在这个节点下，不用再加引用';
  if (res.reason === 'absent') return '这个节点上本来就没有这条引用';
  if (res.reason === 'exists') return '这条引用已经存在';
  return '没有变化';
}

/* 引用的「改挂」：从这一层摘掉、挂到目标节点。文件、主归属都不动。
   后端一次落盘（rehang），不会出现「加成功、摘失败」留两份的中间态。 */
async function rehangTo(item, fromNodeId, targetId) {
  return api.attachmentsRehang(item.id, fromNodeId, targetId).catch(() => null);
}

/* 引用条目上的「改挂到…」：和「移动到…」不是一回事——那个会搬文件、改主归属。
   after(targetId)：成功后回调，把目标节点传进去，让调用方只刷受影响的节点视图。 */
function rehangAttachmentRef(item, fromNodeId, after) {
  if (fromNodeId === undefined || fromNodeId === null) {
    return toast('这里看不出它挂在哪一层，先在树里选中那个节点再改挂');
  }
  const owner = ownerIdOf(item);
  const banned = new Set([fromNodeId]);
  if (owner !== null) banned.add(owner);
  openRefTarget({
    title: `把「${item.name || '附件'}」的引用改挂到…`,
    hint: '',
    okText: '改挂到这里',
    banned,
    onPick: async (pickId, close) => {
      const res = await rehangTo(item, fromNodeId, pickId);
      if (!res) return;
      close();
      const message = `已改挂到「${G.ctxmenuMove && G.ctxmenuMove.nameOf
        ? G.ctxmenuMove.nameOf(pickId) : '目标节点'}」`;
      if (G.moveundo) G.moveundo.notify(message);
      else toast(message);
      if (after) after(pickId);
    },
  });
}

/* 附件「仅移除引用」：从**这一行所属的节点**清单里摘掉它，物理文件与记录都保留。
   nodeId 由调用方显式传入（树内附件组 / 正文卡片 / 左栏总览各自知道自己挂在哪一层）；
   没传时才退回左栏总览的 scope，再没有就明说，绝不拿 selectedId 去猜——
   猜错节点会把引用从别处摘掉，或者把 null 传进后端换来一句「缺少参数 node_id」。 */
function removeAttachmentRef(item, after, nodeId) {
  let ctx = nodeId;
  if (ctx === undefined || ctx === null) {
    ctx = G.attachpanel && G.attachpanel.getViewNodeId
      ? G.attachpanel.getViewNodeId() : null;
  }
  if (ctx === undefined || ctx === null) {
    return toast('这里看不出它挂在哪一层，先在树里选中那个节点再移除引用');
  }
  const from = store.nodeOf(ctx);
  G.ctxmenuDialog.open({
    title: '移除引用',
    okText: '移除引用',
    hint: `从「${from ? from.name : '当前节点'}」的引用清单移除「${item.name || '附件'}」？原件与其它引用不受影响。`,
    onOk: async (close) => {
      close();
      const res = await api.attachmentsRemoveRef(item.id, ctx).catch(() => null);
      if (res) {
        toast(sayChanged(res, '已移除引用'));
        if (after) after();
      }
    },
  });
}

G.refpicker = { openRefTarget, openNodeRef, openAttachmentRef, openAttachmentRefs,
                removeAttachmentRef, rehangAttachmentRef, rehangTo };
})(window.Garden);
