/* 后端调用封装：统一信封 + 失败降级。
   接口清单显式列在 api 对象里 —— 拼错方法名会立刻变成 undefined 调用，不做动态查表。
   失败一律返回 fallback（默认 null），永不抛：界面先渲染出来，比白屏好。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { toast } = G.ui;
const bridge = G.bridge;

class ApiError extends Error {
  constructor({ code, message, detail }) {
    super(message || '请求失败');
    this.name = 'ApiError';
    this.code = code || 'UNKNOWN';
    this.detail = detail || '';
  }
}

let _offlineNotified = false;

function _notifyOffline() {
  if (_offlineNotified) return;
  _offlineNotified = true;
  toast('后端未连接，界面可能不完整');
}

/* 统一调用：bridge 不可用 → fallback；业务错误 → toast + fallback。 */
async function call(name, params, fallback = null) {
  const res = await bridge.call(name, params);
  if (res === null) {
    if (!bridge.isReady()) _notifyOffline();
    return fallback;
  }
  if (res.ok !== true) {
    const err = res.error || { code: 'NO_RESPONSE', message: '后端无响应' };
    if (window.console && console.warn) console.warn('[api]', name, err);
    toast(err.message || '请求失败');
    throw new ApiError(err);
  }
  return res.data;
}

/* 静默调用：失败一律返回 fallback，不弹 toast、不抛。
   窗口控制类接口（win_*）必须走这里——浏览器模式下它们恒定返回 NO_WINDOW，
   若用 call() 每次都会弹一次「当前不在独立窗口模式」，拖动时更是每帧弹一次。 */
async function callQuiet(name, params, fallback = null) {
  const res = await bridge.call(name, params);
  if (res === null || res.ok !== true) return fallback;
  return res.data;
}

/* 独立 HTTP 线程的 JSON 调用（不走 WebSocket 请求队列）：云端同步这类长网络请求用。
   失败抛 ApiError，由调用方决定是否 toast。 */
async function _postApiJson(urlPath, body, timeoutMs) {
  const ctrl = window.AbortController ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs || 60000) : 0;
  try {
    const r = await fetch(urlPath, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}), signal: ctrl ? ctrl.signal : undefined,
    });
    const res = await r.json().catch(() => null);
    if (!res || res.ok !== true) {
      throw new ApiError((res && res.error) || { code: 'NO_RESPONSE', message: '请求失败' });
    }
    return res.data;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    throw new ApiError({ code: 'NO_RESPONSE', message: '请求未完成（网络超时或后端未响应）' });
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/* 拖入的文件走裸字节上传：File 拿不到真实路径，没法复用 attachments_import。
   不在这里 toast——多文件导入由调用方汇总一次，避免每拖一个文件弹一条。 */
async function uploadAttachment(nodeId, file) {
  const query = `?node_id=${encodeURIComponent(nodeId)}`
    + `&name=${encodeURIComponent(file.name || '')}`;
  let res = null;
  try {
    res = await fetch(`/upload/attachment${query}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: file,
    }).then((response) => response.json());
  } catch (err) {
    if (window.console && console.warn) console.warn('[api] attachments_import_upload', err);
    return null;
  }
  if (!res || res.ok !== true) {
    const err = (res && res.error) || { code: 'NO_RESPONSE', message: '后端无响应' };
    if (window.console && console.warn) console.warn('[api] attachments_import_upload', err);
    throw new ApiError(err);
  }
  return res.data;
}

/* 登录背景图走专用上传通道：文件字节给后端落盘，再把绝对路径交给 auth_set_background。
   与起始页壁纸分开，避免被它的 keep 淘汰清掉。 */
async function uploadLoginBackground(file) {
  const query = `?name=${encodeURIComponent(file.name || '')}`;
  let res = null;
  try {
    res = await fetch(`/upload/login-background${query}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: file,
    }).then((response) => response.json());
  } catch (err) {
    if (window.console && console.warn) console.warn('[api] auth_background_upload', err);
    throw new ApiError({ code: 'UPLOAD_FAILED', message: '上传失败' });
  }
  if (!res || res.ok !== true) {
    const err = (res && res.error) || { code: 'NO_RESPONSE', message: '后端无响应' };
    throw new ApiError(err);
  }
  return res.data;
}

const api = {
  // 读列表的接口一律不给空值兜底：null = 没拿到（调用方要保留上一次结果或明说失败），
  // [] = 后端真的返回空。少了这层区分，失败就会被画成「确实没有」。
  tree: () => call('nodes_get_tree', {}),
  detail: (id) => call('nodes_get', { id }),
  stats: () => call('nodes_stats', {}, null),
  recent: (limit) => call('nodes_recent', { limit }),
  touchRecent: (id) => call('nodes_touch_recent', { id }, null),
  create: (name, parentId, type) =>
    call('nodes_create', { name, parent_id: parentId, type }),
  rename: (id, name) => call('nodes_update', { id, patch: { name } }),
  save: (id, content) => call('nodes_save_content', { id, content }),
  remove: (id) => call('nodes_delete', { id }),
  star: (id, starred) => call('nodes_star', { id, starred }),
  // index：拖拽插位用，新父级显示序列里的第几位（不传 = 追加末尾）
  move: (id, parentId, index) => call('nodes_move', { id, parent_id: parentId, index }),
  setTags: (id, tags) => call('nodes_set_tags', { id, tags }),
  // 批量：一次事务、一次落盘。别改成前端循环调单条——每个 id 都是一次整库原子写。
  moveMany: (ids, parentId, index) =>
    call('nodes_move_many', { ids, parent_id: parentId, index }),
  removeMany: (ids) => call('nodes_delete_many', { ids }),
  starMany: (ids, starred) => call('nodes_star_many', { ids, starred }),
  // 移动类撤销 / 重做：会话级短栈，和正文历史（history_*）是两套
  moveUndoState: () => callQuiet('move_undo_state', {}, null),
  // 撤销 / 重做失败要让用户看见原因（文件撞名、节点已被删）：不能走 callQuiet
  moveUndo: () => call('move_undo', {}, null),
  moveRedo: () => call('move_redo', {}, null),
  attachmentsOf: (id) => call('attachments_of', { id }),
  attachmentsResolve: (ref) => callQuiet('attachments_resolve', { ref }, null),
  attachmentsResolveMany: (refs, nodeId) =>
    callQuiet('attachments_resolve_many', { refs, node_id: nodeId }, { items: {} }),
  attachmentsTextRefs: (id) => call('attachments_text_refs', { id }, { items: [] }),
  attachmentsRenamePreview: (id, name) =>
    call('attachments_rename_preview', { id, name }, null),
  attachmentsCounts: () => callQuiet('attachments_counts', {}, { counts: {} }),
  attachmentsList: (id, recursive, keyword, kind) =>
    call('attachments_list', { id, recursive, keyword, kind }),
  attachmentsAudit: () => call('attachments_audit', {}),
  attachmentsRebuild: () => call('attachments_rebuild', {}, null),
  attachmentsApply: (proposals) => call('attachments_apply', { proposals }, null),
  // inApp：我这边有没有内置浏览器（窗口模式）。网页类附件据此回 web_url 另开标签，
  // 而不是拉起一个外部浏览器窗口。见 components/attopen.js。
  attachmentsOpen: (ref, inApp) => call('attachments_open', { ref, in_app: inApp === true }, null),
  // 正文 .md-filelink 里非网页后缀的本地文件：交系统默认程序（不经过附件库）
  openPath: (path, inApp) => call('open_path', { path, in_app: inApp === true }, null),
  attachmentsReveal: (ref) => call('attachments_reveal', { ref }, null),
  // from_node_id = 这次移动是从哪一层发起的（树内附件组 / 正文卡片 / 左栏总览）。
  // 后端据此把那一层的引用摘掉；不带的话，只靠记录里的主归属推断，老数据会漏。
  attachmentsMove: (id, nodeId, mode, fromNodeId) =>
    call('attachments_move', { id, node_id: nodeId, mode, from_node_id: fromNodeId }, null),
  // 引用改挂：后端一次落盘（先加后摘），失败不会留下两份
  attachmentsRehang: (id, fromNodeId, nodeId) =>
    call('attachments_rehang',
      { id, from_node_id: fromNodeId, node_id: nodeId }, null),
  // 一批附件一次提交：后端串行搬、记一条撤销；失败时已搬的那几条也会留下可撤销记录
  attachmentsMoveMany: (items) =>
    call('attachments_move_many', { items }, null),
  attachmentsAddRef: (id, nodeId) =>
    call('attachments_add_ref', { id, node_id: nodeId }, null),
  attachmentsRemoveRef: (id, nodeId) =>
    call('attachments_remove_ref', { id, node_id: nodeId }, null),
  // 删除前查它被哪些节点引用，供确认页列出位置
  attachmentsReferences: (id) => call('attachments_references', { id }, null),
  attachmentsDelete: (id) => call('attachments_delete', { id }, null),
  attachmentsImport: (nodeId, source) =>
    call('attachments_import', { node_id: nodeId, source }, null),
  // 白板 .canvas：读原文 / 写回 / 新建（与传统附件不同，是整文件文本读写）
  attachmentsCanvasRead: (id) => call('attachments_canvas_read', { id }, null),
  attachmentsCanvasWrite: (id, content) =>
    call('attachments_canvas_write', { id, content }, null),
  attachmentsCanvasCreate: (nodeId, name) =>
    call('attachments_canvas_create', { node_id: nodeId, name }, null),
  attachmentsUpload: (nodeId, file) => uploadAttachment(nodeId, file),
  attachmentsRename: (id, name, sync) =>
    call('attachments_rename', { id, name, sync }, null),
  // 兜底用 null 而不是 []：请求失败与「真的没搜到」要能分开，否则下拉一消失
  // 用户就以为库里没这条（2026-11-28 体检 P2-20）。调用方见 components/gssearch.js 的 hitsOf。
  /* limit 交给后端截：下拉最多要 8~20 条，没必要每次把 50 条连片段一起背过来 */
  search: (q, limit) => call('search_query', limit ? { q, limit } : { q }, null),
  tagTree: () => call('tags_tree', {}),
  tagCounts: () => callQuiet('tags_counts', {}, {}),
  tagFilter: (tags) => call('tags_filter', { tags }),
  tagRename: (from, to, merge) => call('tags_rename', { from, to, merge: !!merge }),
  tagDelete: (path) => call('tags_delete', { path }),
  tagDeleteMany: (paths) => call('tags_delete_many', { paths }),
  trashList: (opts) => call('trash_list', opts || {}),
  trashDetail: (index) => call('trash_detail', { index }),
  trashRestore: (index) => call('trash_restore', { index }),
  trashPurge: (index) => call('trash_purge', { index }),
  // 失败兜底是 null 而不是 {count:0}：桥断了与「真的清空 0 项」必须能分开，
  // 否则传输失败也会被 UI 报成「已清空回收站」（2026-11-28 体检 P2-21）。
  trashEmpty: () => call('trash_empty', {}, null),
  // 附件回收站：key 是系统回收站里 $I 的文件名，不是下标——两次点击之间
  // 回收站可能被资源管理器改动，下标会指到别的文件上。
  trashAttachmentRestore: (key) => call('trash_attachment_restore', { key }),
  trashAttachmentPurge: (key) => call('trash_attachment_purge', { key }),
  trashAttachmentEmpty: () => call('trash_attachment_empty', {}),
  graphData: (opts) => call('graph_data', opts || {}, { nodes: [], links: [], stats: {} }),
  refBacklinks: (id) => call('ref_backlinks', { id }),
  refOutlinks: (id) => call('ref_outlinks', { id }),
  refAdd: (sourceId, targetId) => call('ref_add', { source_id: sourceId, target_id: targetId }, null),
  refRemove: (sourceId, targetId) =>
    call('ref_remove', { source_id: sourceId, target_id: targetId }, null),
  authStatus: () => call('auth_status', {}, null),
  authBackground: () => call('auth_background', {}, { uri: '' }),
  authChangePassword: (oldPassword, newPassword) =>
    call('auth_change_password', { old_password: oldPassword, new_password: newPassword }),
  authSetBackground: (path) => call('auth_set_background', { path }),
  authSetDisabled: (disabled) => call('auth_set_disabled', { disabled }),
  uploadLoginBackground: (file) => uploadLoginBackground(file),
  settingsGet: () => call('settings_get', {}, null),
  settingsSet: (patch) => call('settings_set', { patch }, null),
  // 外部 agent 接入管理器：范围/开关走 settings.agent；口令单独一枚文件。
  agentAccessGet: () => call('agent_access_get', {}, null),
  agentAccessSave: (patch) => call('agent_access_save', { patch }, null),
  agentTokenGet: () => call('agent_token_get', {}, null),
  agentTokenReset: () => call('agent_token_reset', {}, null),
  historyStats: () => callQuiet('history_stats', {}, null),
  historyNodes: () => call('history_nodes', {}, { items: [] }),
  historyVersions: (id) => call('history_versions', { id }, { items: [] }),
  historyContent: (id, seq) => call('history_content', { id, seq }, null),
  historyFlush: (id) => callQuiet('history_flush', { id }, null),
  historyRestore: (id, seq) => call('history_restore', { id, seq }, null),
  historyDelete: (id, seq) => call('history_delete', { id, seq }, null),
  historyClear: (id) => call('history_clear', id === undefined ? {} : { id }, null),
  backupStats: () => callQuiet('backup_stats', {}, null),
  backupRecords: () => callQuiet('backup_records', {}, { items: [] }),
  backupOpenDir: () => call('backup_open_dir', {}, null),
  backupCreate: (kind) => call('backup_create', { kind }, null),
  backupDelete: (name, cascade) => call('backup_delete', { name, cascade }, null),
backupFold: (name) => call('backup_fold', { name }, null),
  backupRestore: (name) => call('backup_restore', { name }, null),
  backupImport: (name) => call('backup_import', { name }, null),
  backupSnapshots: () => callQuiet('backup_snapshots', {}, { items: [] }),
  backupSnapshotInspect: (stamp) => call('backup_snapshot_inspect', { stamp }, null),
  backupSnapshotRestore: (stamp) => call('backup_snapshot_restore', { stamp }, null),
  // 手机 ↔ 电脑互联同步（局域网直连；实际 HTTP 请求在 Python 侧发起）
  syncStatus: () => callQuiet('sync_status', {}, null),
  syncEnable: (on) => call('sync_enable', { on }, null),
  syncNewCode: () => call('sync_new_code', {}, null),
  syncPull: (address, code) => call('sync_pull', { address, code }, null),
  syncAuto: (force) => call('sync_auto', { force: !!force }, null),
  // 自动同步走独立 HTTP 线程：不占 WebSocket 请求队列，同步进行时编辑器保存照常响应
  syncAutoHttp: async (force) => {
    const ctrl = window.AbortController ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), 30000) : 0;
    try {
      const r = await fetch('/api/sync_auto', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force: !!force }), signal: ctrl ? ctrl.signal : undefined,
      });
      const res = await r.json().catch(() => null);
      if (!res || res.ok !== true) {
        throw new ApiError((res && res.error) || { code: 'NO_RESPONSE', message: '同步失败' });
      }
      return res.data;
    } catch (err) {
      if (err instanceof ApiError) throw err;
      throw new ApiError({ code: 'NO_RESPONSE', message: '同步请求未完成' });
    } finally {
      if (timer) clearTimeout(timer);
    }
  },
  // 云端同步（WebDAV 加密中转）：配置、状态与同步。网络请求可能较慢，同步同样走独立 HTTP 线程。
  cloudStatus: () => callQuiet('cloud_status', {}, null),
  cloudConfigure: (cfg) => call('cloud_configure', cfg || {}, null),
  cloudSetDelay: (minutes) => call('cloud_set_delay', { minutes }, null),
  cloudSyncHttp: async () => _postApiJson('/api/cloud_sync', {}, 120000),
  cloudAutoHttp: async (force) => _postApiJson('/api/cloud_auto', { force: !!force }, 120000),
  cloudCheckHttp: async () => _postApiJson('/api/cloud_check', {}, 60000),
  // 右键导出：节点写 md、附件复制原件；目标目录由 export_pick_dir 选。
  // 选目录与打开目录不占整库锁（后端 bridge 对这两个方法单独放行）。
  exportNodes: (ids, dest) => call('export_nodes', { ids, dest }, null),
  exportAttachments: (ids, dest) => call('export_attachments', { ids, dest }, null),
  exportPickDir: (title, initial) => call('export_pick_dir', { title, initial }, null),
  exportOpenDir: (path) => call('export_open_dir', { path }, null),
  uiStateGet: () => call('ui_state_get', {}, {}),
  uiStateSet: (patch) => call('ui_state_set', { patch }, null),
  wanderNext: () => call('wander_next', {}, null),
  wanderScope: () => call('wander_scope', {}, null),
  wanderScopeSet: (ids) => call('wander_scope_set', { ids }, null),
  quickNoteOpen: () => call('quicknote_open', {}),
  quickNoteTemplates: () => call('quicknote_templates', {}),
  quickNoteSubmit: (payload) => call('quicknote_submit', payload),
  quickNoteTemplateSave: (template) => call('quicknote_template_save', { template }),
  quickNoteTemplateSetTarget: (id, targetNodeId) => call('quicknote_template_set_target', { id, target_node_id: targetNodeId }),
  quickNoteTemplateDelete: (id) => call('quicknote_template_delete', { id }, null),
  encryptionStatus: () => callQuiet('encryption_status', {}, null),
  encryptionSetup: (password, recovery = true) =>
    call('encryption_setup', { password, recovery: !!recovery }),
  encryptionUnlock: (password) => call('encryption_unlock', { password }),
  encryptionUnlockRecovery: (code) =>
    call('encryption_unlock_recovery', { code }),
  encryptionReset: (newPassword) =>
    call('encryption_reset', { new: newPassword }),
  encryptionNewRecovery: () => call('encryption_new_recovery', {}), encryptionDiscardUnused: () => call('encryption_discard_unused', {}),
  encryptionLock: () => call('encryption_lock', {}, null),
  encryptionChange: (oldPassword, newPassword) =>
    call('encryption_change', { old: oldPassword, new: newPassword }),
  encryptionEncryptNode: (id) => call('encryption_encrypt_node', { id }),
  encryptionDecryptNode: (id) => call('encryption_decrypt_node', { id }),
  // 内置浏览器工具栏「收藏当前页」：判重、上限、id 生成都在后端，
  // 前端只传名称 / 地址 / 目标文件夹（见 components/browser-fav.js）。
  startpageBookmarkAdd: (name, url, group) =>
    call('startpage_bookmark_add', { name, url, group }, null),
  // 星标状态要按地址查本地缓存，冷启动 / 回到浏览器视图时整份拉一次；
  // 走 callQuiet：读失败不该在界面上弹红字（星标先按「未收藏」画，点下去后端会判重）。
  startpageBookmarks: () => callQuiet('startpage_get', {}, null),
  startpageBookmarkUpdate: (url, patch) =>
    call('startpage_bookmark_update', Object.assign({ url }, patch || {}), null),
  startpageBookmarkRemove: (url) =>
    call('startpage_bookmark_remove', { url }, null),
  // 收藏夹小窗（components/browser-bm.js）的批量写：移动 / 删除 / 分组增删改名，
  // 一次读一次写，返回落盘后的完整列表——前端拿回来直接重画，不整份回写。
  startpageBookmarkBatch: (params) =>
    call('startpage_bookmark_batch', params || {}, null),
  // 浏览历史：面板一次读全量（上限 200 条），过滤 / 分组在前端做。
  // 上报走 callQuiet 的重载版——导航时静默失败不该弹红字，下一页照样能记。
  browserHistoryGet: () => callQuiet('browser_history_get', {}, null),
  browserHistoryAdd: (params) => callQuiet('browser_history_add', params || {}, null),
  browserHistoryRemove: (id) =>
    call('browser_history_remove', { id }, null),
  browserHistoryClear: (range) =>
    call('browser_history_clear', { range }, null),
  winGetRect: () => callQuiet('win_get_rect', {}, null),
  winMove: (x, y) => callQuiet('win_move', { x, y }, null),
  winSetRect: (x, y, w, h) => callQuiet('win_set_rect', { x, y, w, h }, null),
  winMinimize: () => callQuiet('win_minimize', {}, null),
  winToggleMax: () => callQuiet('win_toggle_max', {}, null),
  winClose: () => callQuiet('win_close', {}, null),
};

G.api = { ApiError, api, call, callQuiet, ready: () => bridge.isReady() };
})(window.Garden);
