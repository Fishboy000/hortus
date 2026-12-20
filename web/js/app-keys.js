window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 键盘：标题就地编辑的绑定 + window 级全局快捷键（↑↓ 选择框、Esc 返回上一级）。
// 可改键动作的清单与组合键在 keys-map.js（设置 → 快捷键 同源）；这里只按 id 分派。

const store = G.store;
const shell = G.shell;

/* ---------------- 事件绑定 ---------------- */
function bindKeys() {
  const title = shell.dom.title;
  G.ui.on('title', 'dblclick', G.appnode.beginTitleEdit);
  G.ui.on('title', 'blur', G.appnode.commitTitle);
  G.ui.on('title', 'keydown', (event) => {
    // 只有真在就地改名时才接管按键：contenteditable 一摘掉，window 上的全局 Esc 就
    // 认不出「正在输入」了（isContentEditable 变 false），不拦住它会连「返回上一级」一起做掉。
    if (title.getAttribute('contenteditable') !== 'true') return;
    if (event.key === 'Enter') {
      event.preventDefault();
      G.appnode.commitTitle();
      return;
    }
    if (event.key === 'Escape') {
      const node = store.nodeOf(store.get().selectedId);
      if (node) title.textContent = node.name;
      title.removeAttribute('contenteditable');
      event.stopPropagation();
    }
  });
  window.addEventListener('keydown', onGlobalKey);
  subscribeHostKey();
}

/* 网页旁听来的组合键走宿主 ws 推送（`host:key`），不再从宿主主线程同步 eval 进来。
   eval 是同步 COM：应用页正在开图 / 重排时它会卡住 Tk 主线程（2026-12-11 卡死
   的现场就是主线程停在 WebView2 调用里，WER 记为跨进程 AppHang）。 */
function subscribeHostKey() {
  if (!G.bus || !G.bus.bus || subscribeHostKey.done) return;
  subscribeHostKey.done = true;
  G.bus.bus.on('host:key', (payload) => {
    if (payload && payload.combo) onHostKey(String(payload.combo));
  });
}

/* 白板开着时的 Esc：先存盘再退回正文（直接 unmount 会把没写盘的画布连同内存一起扔掉）。
   ★ 压着弹层时让给弹层：弹层的 Esc 逻辑发现焦点在输入框会**主动放手**（怕改名时误关），
   于是一路冒泡到这里——照旧退出白板的话，用户在附件搜索框或文本窗里按一下 Esc，
   收起来的是整块画布（还顺手存了盘）。 */
function boardEscape() {
  if (G.ctxmenuDialog && G.ctxmenuDialog.isOpen && G.ctxmenuDialog.isOpen()) return;
  Promise.resolve(G.whiteboard.leave()).then((ok) => {
    if (ok && G.editView) G.editView.reload();
  });
}

/* 全局快捷键（window 级）：可改键动作走 keys-map，固定的上下文键留在这里 */
function onGlobalKey(event) {
  /* Alt+Tab / Alt+Shift+Tab 是 Windows 切换窗口的系统组合。Tab 的默认动作是焦点
     切换，漏进页面就会一边切窗口、一边把焦点挪走；这两个组合永远不该由页面处理，
     这里只吃掉默认动作，不绑定任何功能。必须放在白板 / 录键的早退之前：
     白板开着或设置页正在录键时同样不能把 Tab 漏给浏览器。 */
  if (event.key === 'Tab' && event.altKey) {
    event.preventDefault();
    return;
  }
  if (G.whiteboard && G.whiteboard.isActive()) {
    if (event.key === 'Escape') { event.preventDefault(); boardEscape(); }
    return;                                      // 画布上的 Delete/Ctrl+A/N/D 不许触发笔记动作
  }
  if (G.keys && G.keys.isRecording()) return;   // 设置页正在录制新组合键，全让给它
  const target = event.target;
  const typing = target && (/^(INPUT|TEXTAREA)$/.test(target.tagName) || target.isContentEditable);

  /* 移动类撤销先于可改键动作：Ctrl+Z 落在正文编辑器里时 typing 为真，直接让给
     编辑器；树 / 附件行 / 页面空白处才归移动栈。没有可撤销的东西就不拦默认行为，
     否则会把浏览器的「撤销输入」也一起吃掉。 */
  if (moveUndoKey(event, target, typing)) return;

  const action = G.keys ? G.keys.find(event) : null;
  /* 长按产生的重复键不算「按了一次」：切标签是离散动作，重复键会把整条
     开图 / 收图 / 铺浏览器的链子连拉几十遍。 */
  if (action && action.id === 'tabswitch' && event.repeat) {
    event.preventDefault();
    return;
  }
  // 保存由 editor.js 的独立监听做，这里只放行不抢
  if (action && action.id !== 'save' && !(action.skipTyping && typing)) {
    event.preventDefault();
    return runAction(action.id, event);
  }
  /* 固定键只认裸键：Ctrl/Alt/Shift+Delete 是别的程序 / 输入法的组合，
     旧写法会在选中节点时照样删库（Ctrl+Delete 尤其容易误触）。 */
  return fixedKeys(event, target, typing);
}

/* 移动类撤销 / 重做：Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y。
   输入框、正文编辑器、弹层、白板都不抢（白板在本函数之前已 early return）。
   只在栈里真有东西时 preventDefault——空栈时 Ctrl+Z 该归浏览器 / 编辑器。 */
function moveUndoKey(event, target, typing) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return false;
  if (event.repeat || event.isComposing) return false;
  const key = String(event.key || '').toLowerCase();
  let redo;
  if (key === 'z') redo = event.shiftKey;
  else if (key === 'y' && !event.shiftKey) redo = true;
  else return false;
  if (typing || overlayOpen()) return false;
  if (target && target.closest
    && target.closest('#editor, .ProseMirror, .cm-editor, [contenteditable="true"]')) return false;
  const mod = G.moveundo;
  if (!mod) return false;
  if (redo ? !mod.canRedo() : !mod.canUndo()) return false;
  event.preventDefault();
  Promise.resolve(redo ? mod.redo() : mod.undo()).catch(() => {});
  return true;
}

/* 固定上下文键：Delete / ↑↓ / Esc。只认裸键；返回 true 表示已接管。 */
function fixedKeys(event, target, typing) {
  if (event.key === 'Delete' && !typing && !event.repeat && !event.defaultPrevented
    && !event.ctrlKey && !event.altKey && !event.shiftKey && !event.metaKey) {
    deleteCurrent(event);
    return true;
  }
  // ↑↓：焦点不在列表行上时也要能唤出选择框（点过正文/刚进程序都能直接按）
  if ((event.key === 'ArrowDown' || event.key === 'ArrowUp')
    && !event.ctrlKey && !event.altKey && !event.shiftKey && !event.metaKey) {
    if (typing || overlayOpen()) return false;
    // 树行 / 最近 / 收藏行自己有方向键处理，交给它们；附件行没有，别在这里拦下来——
    // 点过一行之后焦点就在行上，一拦就等于「点完再按 ↓ 没反应」。
    if (target && target.closest
      && target.closest('#tree .node, #recentList .side-row, #favList .side-row')) return false;
    if (pickRow(event.key === 'ArrowDown' ? 1 : -1)) event.preventDefault();
    return true;
  }
  /* 图谱里的 Esc 先逐层收（浮层 → 面板），收完了才轮到「返回上一级」。
     分派放这里而不是 graphkeys 自己挂监听：window 上只留一个 Esc 出口，谁先谁后一目了然。 */
  if (event.key === 'Escape' && !typing && !overlayOpen()
    && !event.ctrlKey && !event.altKey && !event.metaKey) {
    if (G.graphkeys && G.graphkeys.escapeLayer()) return true;
    escapeOut();
    return true;
  }
  return false;
}

/* 可改键动作的分派：新增动作时与 keys-map.js 的 ACTIONS 一起加 */
function runAction(id, event) {
  if (id === 'new') return G.appnode.createNode();
  if (id === 'quicknote') return G.quicknote && G.quicknote.open();
  if (id === 'search') {
    /* 图谱页上同一个键归顶栏全局搜索框（keys-map 里仍是「聚焦层级搜索」，改键一次两边同时生效）；
       图谱没开着才回左栏。返回 false 即未接管。 */
    if (G.graphzoom && G.graphzoom.focusSearch()) return;
    return focusBox('search');
  }
  if (id === 'gsearch') return focusBox('gsearch');
  if (id === 'delete') return deleteCurrent(event);
  /* F2 改「眼前高亮的那一个」：焦点在附件行就改附件，否则改当前节点标题。
     不能拿 attmulti 是否非空来判——节点与附件是两套独立选中集，点了节点之后
     附件选中集可能还留着，那样就把节点名改成附件名了。两处行都有 tabindex，
     点过之后焦点就落在那行上，↑↓ 导航也会 focus 过去，正好是「当前选中项」。 */
  if (id === 'rename') {
    let item = null;
    /* 焦点在节点行上时节点标题优先——不能拿 attmulti 非空来判，
       点过节点后附件选中集可能还留着，那样会把节点名改成附件名。 */
    const onNode = focusedNode();
    if (!onNode && G.attachmenu && G.attachmenu.selectedItem) {
      /* 焦点在附件行、或被空白 / 高亮重画带走（焦点回 BODY、行上还留着 .active），
         只要附件选中集非空、且那一行还在眼前，就改附件。selectedItem() 自己会校验
         可见性，所以这里不再要求 selectedId 为空——用户当前正停在某个节点上
         （树内附件组就挂在它下面）是常态，旧口径把这个场景误判成「改节点标题」。 */
      item = G.attachmenu.selectedItem();
    }
    if (item) return G.attachmenu.rename(item);
    return G.appnode.beginTitleEdit();
  }
  if (id === 'selectall') return selectAllInView();
  if (id === 'leftpanel') return toggleLeftPanel();
  if (id === 'rightpanel') return toggleRightPanel();
  if (id === 'gardener') return toggleGardener();
  if (id === 'tabswitch') return G.apptab && G.apptab.cycleTab();
  /* Ctrl+1：唤出桌宠的吩咐框（常驻气泡，不是助手抽屉那种开/收）。
     不做 toggle：open() 会 focus 输入框，而吩咐框自己的 input keydown 会
     stopPropagation，框内再按 Ctrl+1 根本到不了 window —— toggle 第二次必然失灵。
     收框仍走原有的点空白 / 点她本人 / Esc。框已开时再按 = 原地重置，清空上一句。 */
  if (id === 'petorder') return G.pet && G.pet.order && G.pet.order.open();
}

/* Ctrl+B：左侧栏（树状列表）收起 / 展开。折叠状态与顶栏轨道按钮是同一份存储
   （dg-rail，见 app-rail.js），这里收起、再点轨道按钮展开，两边不会打架。 */
function toggleLeftPanel() {
  if (!G.apprail || !shell.dom.sidebar) return;
  return G.apprail.toggleRail();
}

/* Ctrl+Shift+B：右侧栏收起 / 展开（状态与偏好沿用 rightpanel 自己的存储） */
function toggleRightPanel() {
  if (G.rightpanel) G.rightpanel.togglePanel();
}

/* Ctrl+I：园丁抽屉唤起 / 收纳 */
function toggleGardener() {
  if (!G.gardener) return;
  if (G.gardener.isOpen()) return G.gardener.close();
  return G.gardener.open();
}

/* Ctrl+A：左栏正在看附件就全选附件行，否则全选树上可见的节点行 */
function selectAllInView() {
  if (attView() && G.attmulti) return G.attmulti.selectAll();
  if (G.nodemulti) return G.nodemulti.selectAll();
  return 0;
}

/* 焦点是不是落在附件行上（左栏附件视图 / 树内附件组 / 「其余 N 个」行）。两处行都带
   tabindex，点过之后浏览器就把焦点给了它们；焦点在行内子元素（名字 / 缩略图）时
   closest 也能捞到行。正文里的附件卡片没有「选中再操作」的语义，不认。 */
function focusedAtt() {
  const focus = document.activeElement;
  if (!focus || !focus.closest) return null;
  return focus.closest('#attachList .att-row[data-id], .att-inline-row[data-attid], .att-more-row');
}

/* 焦点落在节点行上时才让节点标题优先；附件行有 data-attid，不能算节点行 */
function focusedNode() {
  const focus = document.activeElement;
  if (!focus || !focus.closest) return null;
  return focus.closest('#tree .node:not(.att-inline-row), #recentList .side-row, #favList .side-row');
}

/* 眼前可见的选中附件（与 Esc 同口径）：选中集只存 id，条目本体挂在可见行的 _attItem
   上；同一附件可能同时出现在左栏附件视图与树内附件组，按 id 去重。 */
function selectedAtts() {
  const out = [];
  const seen = new Set();
  if (!G.attmulti) return out;
  const rows = document.querySelectorAll('#attachList .att-row[data-id], .att-inline-row[data-attid]');
  for (const row of Array.from(rows)) {
    const raw = row.dataset.attid !== undefined ? row.dataset.attid : row.dataset.id;
    const id = String(raw);
    if (seen.has(id) || !row._attItem || row.offsetParent === null) continue;
    if (!G.attmulti.has(id)) continue;
    seen.add(id);
    out.push(row._attItem);
  }
  return out;
}

/* 多条同批量右键：只删原件（引用行批量只能逐条，菜单里也不给）；全是引用就明说。 */
function removeAtts(items) {
  const files = items.filter((it) => !it.is_ref);
  if (!files.length) return G.ui.toast('选中的都是引用，不能删原件');
  return G.attachmenu.removeMany(files);
}

/* Delete / Ctrl+D 的落点：附件有选中且在眼前就先删附件（与 Esc 先清附件选择同一口径），
   焦点明确落在节点行上仍删节点。这组判断必须有：节点与附件是两套互不清空的选中集，
   旧写法一律走节点删除，附件视图里按两下 Delete 删掉的是当前节点。
   弹层开着时：删除确认框（栈顶标了 acceptKey='delete'）→ 再按一次等于点确定；
   别的弹层 / 右键菜单压着时不抢；长按重复键不确认。 */
function deleteCurrent(event) {
  if (event && event.repeat) return;
  if (overlayOpen()) {
    if (G.ctxmenu && G.ctxmenu.isOpen && G.ctxmenu.isOpen()) return;
    if (G.ctxmenuDialog && G.ctxmenuDialog.acceptTop) G.ctxmenuDialog.acceptTop('delete');
    return;
  }
  if (!focusedNode()) {
    const items = selectedAtts();
    if (items.length === 1) return G.attachmenu.remove(items[0]);
    if (items.length > 1) return removeAtts(items);
    if (focusedAtt() || (G.attmulti && G.attmulti.size())) {
      return G.ui.toast('先选中要删除的附件');
    }
  }
  return G.appnode.deleteSelected();
}

/* Esc 也分场景：有附件选中就先取消选择（同资源管理器），再按一次才返回上一级。
   不能只看「左栏是不是附件视图」——树内附件组也认同一套选中集，在树里选中附件
   时按 Esc 也该先取消，否则会一脚退回上一层。用可见行判断：选中的东西在眼前才拦。 */
function escapeOut() {
  if (G.attmulti && G.attmulti.size()) {
    const shown = new Set(G.attmulti.visibleIds());
    if (G.attmulti.list().some((id) => shown.has(id))) return G.attmulti.clear();
  }
  /* 树上多选同样先取消再上跳：否则 Esc 离开这层后，选中集还留着上一层的行，
     再按两次 Delete 就把眼前看不见的节点删了。单项选择不算（每次普通点击都会
     有一个，拦下来 Esc 就再也退不出去了）。 */
  if (G.nodemulti && G.nodemulti.size() > 1) return G.nodemulti.clear();
  return goUp();
}

/* 左栏现在是不是附件视图 */
function attView() {
  return (store.get().sideView || 'tree') === 'attachments';
}

/* 当前显示的那个列表里的可见行（折叠起来的、隐藏的不算）。
   附件行也收进来了：它现在「点一下只选中」，不再一点就拉起外部程序，
   当初把它排除在 ↑↓ 之外的理由没了。 */
function visibleRows() {
  const view = store.get().sideView || 'tree';
  if (view === 'attachments') {
    const host = document.getElementById('attachList');
    if (!host) return [];
    return Array.from(host.querySelectorAll('.att-row[data-id]'))
      .filter((row) => row.offsetParent !== null);
  }
  const scope = view === 'fav' ? shell.dom.favList
    : view === 'recent' ? shell.dom.recentList : shell.dom.tree;
  if (!scope) return [];
  return Array.from(scope.querySelectorAll('.node, .side-row'))
    .filter((row) => row.offsetParent !== null);
}

/* ↑↓ 唤出/移动选择框：没选中就从第一行（↑ 则最后一行）开始，选中了就挪一格。
   节点行走 row.click() 复用现成的选中逻辑；附件行走 attmulti.only——直接 click 会
   撞上「第二次点击 = 打开」，方向键在选中行上多按一下就把文件开了。 */
function pickRow(delta) {
  const rows = visibleRows();
  if (!rows.length) return false;
  const atts = attView() && G.attmulti;
  const selected = atts ? G.attmulti.leadId() : store.get().selectedId;
  // 附件 id 是 att_xxx 字符串，不能过 Number()：一旦转数字就全是 NaN，选中集里
  // 存进一个 'NaN'，行上一个 class 都涂不上，而且永远匹配不到当前行（一直停在第 1 行）。
  const rowId = (row) => (atts ? String(row.dataset.id) : Number(row.dataset.id));
  let index = rows.findIndex((row) => rowId(row) === selected);
  if (index < 0) index = delta > 0 ? -1 : rows.length;
  const next = rows[index + delta];
  if (!next) return false;
  if (atts) G.attmulti.only(next.dataset.id);
  else next.click();
  next.focus();
  return true;
}

/* 聚焦某个搜索框（Ctrl+F / Ctrl+G 用） */
function focusBox(id) {
  const box = shell.dom[id];
  if (!box) return;
  box.focus();
  if (box.select) box.select();
}

/* 有没有弹层/面板盖在上面（Esc 要留给它们）。
   必须排除 [hidden]：快捷记录关掉后遮罩仍留在 DOM 里（hidden=true）复用，
   不排除的话用过一次，Esc 返回上一级和 Alt+← 都会被它永久挡住。 */
function overlayOpen() {
  if (document.querySelector('.ctx, .ctxdlg-mask:not([hidden])')) return true;
  if (document.querySelector('#historyMask:not([hidden])')) return true;   // 历史面板也是模态
  if (G.lightbox && G.lightbox.isOpen()) return true;
  if (G.attachaudit && G.attachaudit.isOpen()) return true;
  if (G.settings && G.settings.isOpen && G.settings.isOpen()) return true;
  if (G.trashpanel && G.trashpanel.isOpen && G.trashpanel.isOpen()) return true;
  return false;
}

/* 返回上一級：当前所在层的父级，根目录时不动 */
function goUp() {
  const state = store.get();
  const current = state.currentId;
  if (current === null || current === undefined) return;
  // 白板文件层级的上一级是它的归属节点（不是画布里的某张卡）
  if (state.wbLevel) {
    const owner = state.wbLevel.nodeId;
    return shell.view.navigate(owner === null || owner === undefined ? null : owner);
  }
  // 从「引用」组进入的节点把引用方当父级，返回上一级回到引用方而不是真实主归属
  const virtual = G.refinline ? G.refinline.navParentOf(current) : undefined;
  const parent = virtual !== undefined ? virtual : state.parentOf.get(current);
  shell.view.navigate(parent === undefined ? null : parent);
}

/* 网页旁听来的组合键（焦点在内置浏览器网页时，应用页 window 收不到键盘事件）。
   只放行切顶部标签：其余动作（新建 / 保存 / 删除…）在网页里按同名组合键本该归网页，
   放到这里会误触。改键口径仍走 keys-map 的 comboOf，网页侧零配置。 */
function onHostKey(combo) {
  if (!combo || !G.keys) return;
  if (G.keys.isRecording()) return;               // 设置页正在录键，全让给它
  const norm = G.keys.normalize(String(combo));  // 宿主串也走同一套归一化
  if (!norm) return;
  if (G.keys.reserved && G.keys.reserved(norm)) return;   // 系统键永不落到动作层
  if (G.keys.comboOf('tabswitch') !== norm) return;
  return G.apptab && G.apptab.cycleTab();
}

G.appkeys = { bindKeys, onGlobalKey, onHostKey, visibleRows, pickRow, focusBox, overlayOpen, goUp };
})(window.Garden);
