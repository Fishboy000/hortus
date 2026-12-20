window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件写动作（定位 / 重命名 / 删除 / 导入）。
// 从 views/attachments.js 拆出——菜单组装留在 attachments.js，对话框动作放这里，
// 避免那个文件顶破 300 红线。状态经 G.attachpanel 走：refresh / getViewNodeId。

const { api } = G.api;
const store = G.store;
const { el, toast } = G.ui;

function reveal(item) {
  api.attachmentsReveal(item.id).catch(() => null);
}

/* 「打开 / 在资源管理器里定位 / 复制附件链接 / 导出」四项——附件栏右键与正文里的
   附件链接右键 **共用这一份**，文案和顺序只维护一处。onOpen 由调用方给：附件栏要先判
   文件在不在、图片要进 lightbox；正文链接走 attlinks.open（它会按同一套规则分流）。
   引用 / 移动 / 改名 / 删除刻意不在这里：正文里只看得见一行链接，看不出「改的是原件」，
   点错就是把一篇笔记的图连带搬走或删掉。 */
function quickItems(item, onOpen) {
  return [
    { label: '打开', icon: '↗', run: onOpen },
    { label: '在资源管理器里定位', icon: '📂', run: () => reveal(item) },
    { label: '复制附件链接', icon: '🔗', run: () => copyLink(item) },
    { label: '导出…', icon: '⇩', run: () => exportOne(item) },
  ];
}

function exportOne(item) {
  if (!G.ctxmenuExport) return toast('导出组件还没加载');
  return G.ctxmenuExport.openAttachments([item]);
}

function exportMany(items) {
  if (!G.ctxmenuExport) return toast('导出组件还没加载');
  return G.ctxmenuExport.openAttachments(items);
}

/* 复制附件链接：默认 `[名字](名字)`；名字含 ) 时用 id 形式 `[名字](attachment://att_x)`，
   label 含 ] 时替换成 ) 防闭合。统一走 markdownMedia.linkText（与插入附件同口径）。 */
function copyLink(item) {
  return G.ctxActions.copy(G.markdownMedia.linkText(item.name, item.id));
}

/* F2 的附件入口：主选中 id 在 attmulti 里，条目本体挂在可见行上（左栏附件视图与
   树内附件组两处都挂了 _attItem），按 id 找回来即可，不再另建一份会过期的缓存。 */
function selectedItem() {
  const id = G.attmulti && G.attmulti.leadId();
  if (!id) return null;
  const rows = document.querySelectorAll(
    '#attachList .att-row[data-id], .att-inline-row[data-attid]');
  for (const row of Array.from(rows)) {
    const raw = row.dataset.attid !== undefined ? row.dataset.attid : row.dataset.id;
    if (String(raw) !== String(id) || !row._attItem || row.offsetParent === null) continue;
    return row._attItem;
  }
  return null;
}

/* 改名：先把「这个附件被哪些笔记引用」摆出来，再决定动不动。
   直接改文件名的话，正文里还写着旧名字，回到笔记就是一片「附件不存在」——
   所以有引用时必须让用户看见清单并确认（正文改写由后端 apply_sync 一并完成）。 */
function rename(item) {
  let input = null;
  // previewed = 用户看过清单时输入框里的原文；confirmed = 真要落盘的名字（后端消毒后）
  const state = { confirmed: '', previewed: '' };
  const dlg = G.ctxmenuDialog.open({
    title: item.is_ref ? '重命名原件' : '重命名附件',
    okText: '重命名',
    enterOk: true,          // 两阶段确认都能直接回车，不用再去点按钮
    hint: item.is_ref
      ? '改名同步所有引用；同名不覆盖'
      : '同名不覆盖',
    onOk: (close) => submitRename(item, dlg, input, state, close),
  });
  input = el('input', 'att-input');
  input.value = item.name || '';
  dlg.body.appendChild(input);
  input.focus();
  selectStem(input, input.value);
}

/* 默认只选中主名、不带后缀（资源管理器 F2 的手感）：最后一个点之后算后缀；
   开头那个点是隐藏文件（.gitignore），没有后缀就全选。 */
function selectStem(input, name) {
  const dot = String(name).lastIndexOf('.');
  const end = dot > 0 ? dot : name.length;
  if (typeof input.setSelectionRange === 'function') input.setSelectionRange(0, end);
  else input.select();
}

async function submitRename(item, dlg, input, state, close) {
  const typed = input ? input.value.trim() : '';
  // 看过引用清单之后又改了名字：按新名字重算一遍，别拿上一段的确认值悄悄改
  if (state.confirmed && typed !== state.previewed) state.confirmed = '';
  const name = state.confirmed || typed;
  if (!name) return toast('名字不能为空');
  if (!state.confirmed) {
    // 草稿还在编辑器里没落盘时后端扫不到它：先存，别让改名后的正文在草稿里失效
    const ed = G.shell && G.shell.editor;
    if (ed && ed.dirty && !(await ed.flush())) {
      return toast('当前笔记还有改动没保存上，先按 Ctrl+S 再改名');
    }
    const preview = await api.attachmentsRenamePreview(item.id, name).catch(() => null);
    const skipped = (preview && preview.skipped) || [];
    const taken = (preview && preview.name_taken) || 0;
    if (preview && (preview.total > 0 || skipped.length || taken)) {
      // 后端会消毒名字（`a:b.jpg` → `a_b.jpg`、去掉尾点）：确认页和第二次提交都用落盘的那个
      state.previewed = name;
      state.confirmed = preview.name || name;
      showRefs(dlg, item, state.confirmed, preview);
      return;                            // 不关框，等第二下确认
    }
  }
  close();
  const res = await api.attachmentsRename(item.id, name).catch(() => null);
  if (!res) return;
  const sync = res.sync || {};
  const n = sync.changed || 0;
  const final = res.name || name;
  const touched = (sync.affected || []).map((r) => r.node_id);
  toast(n ? `已重命名为「${final}」，同步更新了 ${n} 处引用` : `已重命名为「${final}」`);
  refresh();
  await repaintTouched(touched);
}

/* 被改写正文的不止「当前这篇」：正文缓存在内存里（store.contents），不清的话切过去
   还是旧引用、看着像没同步，只有重启才恢复。所以按 sync.affected 逐个作废，
   只有当被改写的里面包含屏幕上这一篇时才真正重读。 */
async function repaintTouched(touched) {
  if (!touched.length) return;
  touched.forEach((id) => store.clearContent(id));
  const open = G.editView && G.editView.openId ? G.editView.openId() : null;
  if (!touched.some((id) => String(id) === String(open))) return;
  if (G.editView && G.editView.reload) await G.editView.reload();
}

/* 第二段：引用清单。写清「哪几篇、各几处」，确定键改成「改名并同步」；
   有歧义 / 加密跳过的单独列出来——那部分不会自动改，得用户自己动手。 */
function showRefs(dlg, item, name, preview) {
  dlg.body.textContent = '';
  const list = el('ul', 'ctxdlg-reflist');
  for (const r of preview.affected || []) {
    const node = store.nodeOf(r.node_id);
    list.appendChild(el('li', '', `${(node && node.name) || '(已删除的笔记)'} · ${r.count} 处`));
  }
  if (list.childNodes.length) dlg.body.appendChild(list);
  const skipped = preview.skipped || [];
  const amb = skipped.filter((r) => r.reason !== 'encrypted');
  const enc = skipped.filter((r) => r.reason === 'encrypted');
  if (amb.length) {
    const n = amb.reduce((sum, r) => sum + (r.count || 0), 0);
    dlg.body.appendChild(el('div', 'ctxdlg-empty',
      `另有 ${amb.length} 篇（${n} 处）因同名歧义无法自动同步，改名后需要手动改。`));
  }
  if (preview.name_taken) {
    dlg.body.appendChild(el('div', 'ctxdlg-empty',
      `库里已有 ${preview.name_taken} 条同名附件：别的笔记里用「${name}」的旧引用会变成歧义，`
      + '这次只改指向这一个附件的引用。'));
  }
  // 加密笔记的正文解不开、扫不到引用：只能说「没检查」，不能编出「几处」
  if (enc.length) {
    dlg.body.appendChild(el('div', 'ctxdlg-empty',
      `另有 ${enc.length} 篇加密笔记，正文里的引用无法检查，改名后请自己确认一下。`));
  }
  const from = item.name || '原附件';
  dlg.hintEl.textContent = preview.total > 0
    ? `「${from}」→「${name}」：${preview.total} 处引用会被一并改写`
    : `「${from}」→「${name}」：引用无法自动同步，确认后请手动改正文`;
  dlg.okBtn.textContent = '改名并同步';
}

/* 统一刷新入口：列表 / 正文附件区 / 树徽标与树内附件组，一处变了三处都得跟着走 */
function refresh() {
  if (G.attachpanel && G.attachpanel.refreshAll) return G.attachpanel.refreshAll();
  if (G.attachpanel) G.attachpanel.refresh();
}

/* 引用方的显示名：普通节点说「节点」，白板说「白板名（挂在哪个节点下）」。
   白板里的引用只落在 .canvas 的附件记录上，后端现在也会把它列出来；
   只报节点名会让用户以为「板里那张图不算」，删完才发现白板里剩一张打不开的卡。 */
function whereName(r) {
  if (r.via === 'whiteboard') {
    const board = r.att_name || '白板';
    return r.node_name ? `白板「${board}」（挂在「${r.node_name}」下）` : `白板「${board}」`;
  }
  return `「${r.node_name || '(未命名节点)'}」`;
}

/* ctxNodeId：这一行挂在哪一层（树内附件组 / 正文卡片 / 左栏总览各自传入）。
   引用条目也能从这里删——但删的是**原件**，它所在的节点与其它引用会一起消失。
   删之前先查它被哪些节点引用，有引用就把清单列进确认页，别只给一句「其它节点也会受影响」。
   白板里的引用也算一处（`via='whiteboard'`），口径在 app/core/canvas_ref.py。 */
async function remove(item, ctxNodeId) {
  const res = await api.attachmentsReferences(item.id).catch(() => null);
  const where = (res && res.items) || [];
  const owner = item.node_name ? `「${item.node_name}」` : '别的节点';
  const dlg = G.ctxmenuDialog.open({
    title: item.is_ref ? '删除原件' : '删除附件',
    okText: '移入回收站',
    acceptKey: 'delete',            // 再按一次删除快捷键 = 点这个确定（app-keys）
    hint: where.length
      ? `以下 ${where.length} 处引用了它（含白板里的引用卡），删除后这些引用会一并消失：`
      : (item.is_ref
          ? `这是${owner}上的原件，删除后这一层与其它节点的引用会一并消失；只想去掉这一层，用「仅移除引用」。`
          : '文件会进系统回收站，可恢复。'),
    onOk: async (close) => {
      close();
      const resp = await api.attachmentsDelete(item.id).catch(() => null);
      if (resp) {
        const refs = resp.refs || [];
        if (refs.length) {
          const names = refs.map(whereName).join('、');
          toast(`已删除，并移除了 ${names} 的引用`);
        } else {
          toast(`已移入回收站（${(resp.removed || []).length} 条记录）`);
        }
        // 删除是全局性的：三处就地剔除这一条 + 树徽标重算，不重拉整个附件列表
        if (G.attachpanel && G.attachpanel.dropAfter) G.attachpanel.dropAfter(item.id);
        else refresh();
      }
    },
  });
  if (where.length) {
    const list = el('ul', 'ctxdlg-reflist');
    for (const r of where) list.appendChild(el('li', '', whereName(r)));
    dlg.body.appendChild(list);
  }
}

/* ---------------- 批量删除 ---------------- */
/* 后端只有单条接口，这里串行调，一条失败不挡后面（同 settings-data-actions 的取舍：
   异步写操作在前端编排，后端不加批量 API 也得能用）。与单条一致的道理——删原件是
   全局性的，被引用的地方会一并消失，所以先把「几个原件、几个只是被别人引用的」
   数清楚写进确认页，再动手。 */
async function removeMany(items, ctxNodeId) {
  const list = (items || []).filter(Boolean);
  if (!list.length) return;
  if (list.length === 1) return remove(list[0], ctxNodeId);   // 一件就走单条那条路
  const refs = list.filter((it) => it.is_ref), owned = list.filter((it) => !it.is_ref);
  const hint = (owned.length
    ? `${owned.length} 个原件的文件会进系统回收站（可恢复）` +
      (refs.length ? `；另外 ${refs.length} 个是别处引用的原件，删了连原件一起没` : '')
    : `${refs.length} 个都是别处引用的原件，删除会连原件一起删掉`) + '。它们在各节点的引用会一并消失。';
  G.ctxmenuDialog.open({
    title: `删除 ${list.length} 个附件`,
    okText: `移入回收站（${list.length} 个）`,
    acceptKey: 'delete',            // 再按一次删除快捷键 = 点这个确定（app-keys）
    hint,
    onOk: async (close) => {
      close();
      const res = await deleteEach(list);
      if (!res.done) return toast('一个也没删掉，请看控制台');
      const tail = res.failed ? `，${res.failed} 个没删掉` : '';
      const where = res.where.length ? `，并移除了「${res.where.join('、')}」上的引用` : '';
      toast(`已移入回收站 ${res.done} 个${tail}${where}`);
      if (G.attmulti) G.attmulti.clear();          // 删完这些行就没了，别留着空选择集
      if (G.attachpanel && G.attachpanel.refreshAll) G.attachpanel.refreshAll();
      if (G.attachinline && G.attachinline.refresh) G.attachinline.refresh();
    },
  });
}

/* ---------------- 多选右键菜单 ---------------- */
/* pool = 这一栏能看到的全部条目（附件视图是整个列表，树内附件组是它那一组）。
   选中集可能跨两处；pool 里解析不到的条目绝不能假装能批量——宁可置灰说清楚，
   也不能把「选 3 个」做成「删 1 个」。 */
function bulkMenu(pool, event, ctx) {
  // 同一份附件可能出现两次（归属行 + 引用行，id 相同）：按 id 去重，否则「选 3 个」会数成 4 个
  const picked = [...new Map((pool || []).filter((it) => G.attmulti.has(it.id)).map((it) => [String(it.id), it])).values()];
  const total = G.attmulti.size();
  if (picked.length < total) {
    const miss = total - picked.length;
    G.ctxmenu.open([{ label: `已选 ${total} 项，其中 ${miss} 项不在当前列表里`, disabled: true,
      why: '回附件总览（或展开它们所在的节点）再批量操作' }], event.clientX, event.clientY);
    return;
  }
  const files = picked.filter((it) => !it.is_ref);      // 原件：能搬能删
  const off = (label, why) => ({ label, icon: '', disabled: true, why });
  const here = G.attachscope.hereTarget(ctx);
  G.ctxmenu.open([
    { label: `已选 ${picked.length} 项`, disabled: true, why: '在选区外单击一下即可回到单选' },
    { sep: true },
    off('打开', '多选时只能打开一个'),
    off('在资源管理器里定位', '多选时只能定位一个'),
    { label: `导出（${picked.length} 项）`, icon: '⇩', run: () => exportMany(picked) },
    { label: '添加到其他节点引用…', icon: '⛓', run: () => G.refpicker.openAttachmentRefs(picked) },
    hereBulkItem(files, here, ctx, off),
    files.length
      ? { label: `移动到…（${files.length} 个）`, icon: '📁',
          run: () => G.ctxmenuMove.openAttachments(files, ctx) }
      : off('移动到…', '选中的都是引用，只能逐条改挂'),
    off('重命名…', '多选时只能改一个名字'),
    { sep: true },
    files.length
      ? { label: `删除（${files.length} 个，进回收站）`, icon: '🗑', danger: true,
          run: () => removeMany(files, ctx) }
      : off('删除（进回收站）', '选中的都是引用，不能删原件'),
  ], event.clientX, event.clientY);
}

/* 批量的一键入口：只搬原件里「还不归这个节点」的那些，已归属的不发无意义请求；
   无归属（node_id 为空）的老记录照样算，搬过来正好把引用认领成归属。 */
function hereBulkItem(files, here, ctx, off) {
  if (!files.length) return off('移动到该节点下', '选中的都是引用，只能逐条改挂');
  if (!here) return off('移动到该节点下', '先在左树选中一个节点，或用「移动到…」挑目标');
  const todo = files.filter((it) => String(it.node_id) !== String(here.id));
  if (!todo.length) return off('移动到该节点下', '选中的附件都已归属这个节点');
  return { label: `移动到该节点下（${todo.length} 个）`, icon: '⤵', key: `→ ${here.short}`,
    run: () => G.ctxmenuMove.moveAttachmentsHere(todo, here.id, ctx) };
}

async function deleteEach(list) {
  let done = 0, failed = 0;
  const where = new Set();
  for (const item of list) {
    const res = await api.attachmentsDelete(item.id).catch(() => null);
    if (!res) { failed += 1; continue; }
    done += 1;
    for (const r of res.refs || []) if (r.node_name) where.add(r.node_name);
  }
  return { done, failed, where: [...where] };
}

/* 拖拽之外的第二条导入路径：系统文件选择框。
   两条路覆盖的是不同场景——拖拽管「文件就在手边」，选择框管「得去磁盘里翻」；
   落点是同一个：都走 attachmentsUpload 的裸字节通道（File 拿不到真实路径，
   按路径导入的 attachments_import 在这条路上用不上）。汇总提示直接复用
   attachdrop.importFiles，部分失败怎么说、要不要刷新，只维护一份。 */
function importFile() {
  const nodeId = importTarget();
  if (nodeId === null || nodeId === undefined) return toast('先在树里选中一个节点，再导入');
  const node = store.nodeOf(nodeId);
  pickFiles().then((files) => {
    if (!files.length) return undefined;
    return G.attachdrop.importFiles(
      files, { id: nodeId, name: (node && node.name) || '当前层级' }, {});
  });
}

/* 导入目标必须和眼睛看到的一致：先认这一栏正在看的节点；
   全库视图没有具体节点，退回层级判定（当前选中 > 左栏所在层）。 */
function importTarget() {
  const view = G.attachpanel ? G.attachpanel.getViewNodeId() : null;
  if (view !== undefined && view !== null) return view;
  return G.attachscope ? G.attachscope.levelId() : null;
}

/* 一个常驻的隐藏 input，而不是每次新建：用户点「取消」时不会触发 change，
   新建的那种就永远留在 body 里——点十次取消就攒十个隐藏节点，谁也看不见。
   复用同一个只需要在弹框前清空 value，否则选同一个文件第二次不触发 change。 */
let picker = null;
let pendingPick = null;

function pickFiles() {
  if (!picker) {
    picker = el('input');
    picker.type = 'file';
    picker.multiple = true;
    picker.style.display = 'none';
    picker.addEventListener('change', () => {
      const files = Array.prototype.slice.call(picker.files || []);
      const done = pendingPick;
      pendingPick = null;
      picker.value = '';                // 下一次选同一个文件仍要能触发
      if (done) done(files);
    });
    document.body.appendChild(picker);
  }
  return new Promise((resolve) => {
    pendingPick = resolve;              // 连点两次只认最后一次，前一个静默作废
    picker.value = '';
    picker.click();
  });
}

G.attachmenu = { reveal, quickItems, selectedItem, rename, remove, removeMany, bulkMenu, importFile, copyLink };
})(window.Garden);
