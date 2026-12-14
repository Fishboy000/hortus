window.Garden = window.Garden || {};
(function (G) {
'use strict';
const { debounce, esc, toast } = G.ui;

// 关窗前的草稿槽。同一时刻只打开一个节点，单键就够。
// 用 localStorage 而不是只发请求：它是同步 API，在 pagehide 里能真正写完，
// 而 fetch / sendBeacon 都可能被卸载打断（beacon 还有 64KiB 上限，长篇必然超）。
const DRAFT_KEY = 'garden.editor.draft';
const BEACON_MAX_BYTES = 60 * 1024;

function readStash() {
  try {
    return JSON.parse(window.localStorage.getItem(DRAFT_KEY) || 'null');
  } catch (err) {
    return null;                     // 隐私模式 / 存了坏 JSON：当作没有草稿
  }
}

function writeStash(id, text) {
  try {
    window.localStorage.setItem(DRAFT_KEY, JSON.stringify({ id, text, at: Date.now() }));
    return true;
  } catch (err) {
    console.warn('[editor] 草稿暂存失败（配额满？）', err);
    return false;
  }
}

function clearStash() {
  try {
    window.localStorage.removeItem(DRAFT_KEY);
  } catch (err) {
    // 删不掉也不要紧：内容与盘上一致时 _recoverStash 会自己忽略
  }
}

// 编辑 / 预览两态：同一块 #body 里换内容，切换时按「标题锚点优先、滚动比例兜底」还原位置。
// 与 demo 的 setMode 行为一致，额外加了自动保存（demo 无持久化）。

class Editor {
  constructor({ bodyEl, onSave, onStatus, onSelect, renderPreview, delay = 800 }) {
    this.body = bodyEl;
    this.onSave = onSave;
    this.onStatus = onStatus || (() => {});
    this.onSelect = onSelect || (() => {});
    this.renderPreview = renderPreview || (() => {});
    this.nodeId = null;
    this.raw = '';
    this.draft = null;
    this.mode = 'preview';
    this.dirty = false;
    this.saving = false;
    this.locked = false;                  // 加密笔记未解锁：正文区只画占位，不允许编辑
    // 当前节点是不是加密笔记。加密正文**绝不进 localStorage**——本地草稿槽是明文的，
    // 落进去就等于「锁定之后盘上还留着一份明文」，与 store.clearContents() 同一口径。
    // beacon 仍然可以发：它到后端会被重新加密再写盘。
    this.encrypted = false;
    this._autosave = debounce(() => this.flush(), delay);
    // 关窗 / 刷新只给一瞬间：800ms 的防抖通常还差着，fetch 会被卸载打断。
    // 兜底见 beaconFlush（localStorage 同步落草稿 + 小正文再打一枪 beacon）；
    // 后端收到 bye 后还有 BYE_GRACE(2.5s) 宽限才停服务，够把 beacon 那笔写进盘。
    // 监听挂在实例上（全局只有一个 editor）。
    window.addEventListener('pagehide', () => this.beaconFlush());
  }

  get text() {
    return this.draft !== null ? this.draft : this.raw;
  }

  get editing() {
    return this.mode === 'edit';
  }

  load(nodeId, text) {
    this.nodeId = nodeId;
    this.raw = text || '';
    this.draft = null;
    this.dirty = false;
    if (!this.encrypted) this._recoverStash(nodeId);
    // 不再因为"没有正文"强制弹回预览：空节点也要能保持编辑态
  }

  /* 上次关窗前没写进盘的那一版：先塞回编辑区（dirty=true，下一次 flush 写回），
     内容与盘上一致就只清掉痕迹。只有一个草稿槽，因为同一时刻只有一个打开的节点。 */
  _recoverStash(nodeId) {
    const stash = readStash();
    if (!stash || stash.id !== nodeId || typeof stash.text !== 'string') return;
    if (stash.text === this.raw) {          // beacon 已经写成功了，草稿只是同一份的副本
      clearStash();
      return;
    }
    this.draft = stash.text;
    this.dirty = true;
    clearStash();
    toast('已恢复上次关闭前没保存的草稿');
    // 立刻安排一次落盘：正文区已是草稿，标题字数也按这份算（2026-12-14 起实时刷新），
    // 目录要等存回去才齐；这一笔本来就是「上次没写完的那一版」，不是新改动。
    this._autosave();
  }

  render() {
    if (this.mode === 'edit') {
      this.body.classList.add('editing');
      this.body.innerHTML = `<textarea class="editor" spellcheck="false" placeholder="在此编辑 Markdown...">${esc(this.text)}</textarea>`;
      this._bindTextarea(this.body.querySelector('.editor'));
      return;
    }
    this.body.classList.remove('editing');
    this.renderPreview();
  }

  _bindTextarea(ta) {
    ta.addEventListener('input', () => {
      this.draft = ta.value;
      this.dirty = true;
      this.onStatus('typing');
      this._autosave();
    });
    // 选中 / 移动光标时标题下的「选中 N 字」要跟着变：textarea 的选区不触发
    // document.selectionchange，只能在这里补一条
    const pingSelect = () => this.onSelect();
    ta.addEventListener('select', pingSelect);
    ta.addEventListener('keyup', pingSelect);
    ta.addEventListener('mouseup', pingSelect);
    ta.addEventListener('blur', pingSelect);
    ta.addEventListener('keydown', (event) => {
      // 带 Ctrl / Alt 的 Tab 留给顶层快捷键（Ctrl+Tab 切标签页），这里不再缩进
      if (event.key === 'Tab' && !event.ctrlKey && !event.metaKey && !event.altKey) {
        insertIndent(event, ta, this);
      }
      // Ctrl+S 只在 bindSaveShortcut 里处理一处（会冒泡到 window），这里不再dup，否则会重复 flush
    });
    if (G.attinsert) G.attinsert.bind(ta, this);   // 编辑器右键「插入附件」
  }

  /* 在光标处插入文本（插入附件用）：选区被替换，光标落在插入串之后，接着触发自动保存。
     只在编辑态生效；正文没进编辑态就没有 textarea，返回 false 让调用方提示。 */
  insert(text) {
    if (this.mode !== 'edit') return false;
    const ta = this.body.querySelector('.editor');
    if (!ta) return false;
    const start = ta.selectionStart;
    const end = ta.selectionEnd;
    ta.value = ta.value.slice(0, start) + text + ta.value.slice(end);
    const caret = start + text.length;
    ta.selectionStart = ta.selectionEnd = caret;
    this.draft = ta.value;
    this.dirty = true;
    this._autosave();
    ta.focus();
    return true;
  }

  /* 程序化改正文（预览态勾选复选框这类「不敲键盘的编辑」）：不碰 textarea，
     只把新文本记成草稿、走同一条防抖落盘，切换节点前 canLeave 照样能兜住。
     文本没变返回 false，别白置一次脏。 */
  applyText(text) {
    if (typeof text !== 'string' || text === this.text) return false;
    this.draft = text;
    this.dirty = true;
    this.onStatus('typing');
    this._autosave();
    return true;
  }

  setMode(mode) {
    if (mode === this.mode) return;
    // 空正文也要能进编辑态（2026-10-28 修）：否则新建/空节点永远写不进字
    const body = this.body;
    if (mode === 'edit') switchToEdit(this, body);
    else switchToPreview(this, body);
  }

  async flush() {
    // 返回值给调用方判断真实结果：true = 正文在盘上（含「本就没改动」），false = 这次没写成功。
    // 切换节点前会 await 它，别再靠 toast 猜。
    if (this.nodeId === null) return true;          // 没有目标节点，无事可做（Ctrl+S 那边单独提示）
    if (!this.dirty) return true;                   // 无改动
    if (this.saving) return false;                  // 上一批还在写盘，别插队
    this.saving = true;
    this.dirty = false;
    const id = this.nodeId;
    const text = this.text;
    try {
      await this.onSave(id, text);
      this.raw = text;
      clearStash();                   // 已经落盘，草稿槽里那份不再是唯一副本
      this.onStatus('saved');
      // 保存期间又敲了字：这时的 dirty 是新的，而 debounce 已经在本次 flush 里用掉，
      // 不会再自动触发——不补这一轮，这段字要等到下次输入或切节点才落盘。
      if (this.dirty) this._autosave();
      return true;
    } catch (err) {
      this.dirty = true;
      this.onStatus('error');
      console.warn('[editor] 保存失败', err);
      return false;
    } finally {
      this.saving = false;
    }
  }

  /* 页面卸载前的最后一笔。两层兜底，缺一不可：

     1. localStorage 同步落一份草稿——它没有大小限制（5MB 级），几万字的长篇也留得住；
     2. sendBeacon 顺手打一枪 /api/nodes_save_content，**只在小消息时尝试**：
        Chromium 对 beacon 的体积上限是 64KiB，长篇必然超过，硬发只会白丢。

     beacon 只保证「请求已交给浏览器」、拿不到响应，所以既不 await 也不改 raw；
     真正保命的是第 1 层，下次打开该节点时由 `_recoverStash` 捡回来。 */
  beaconFlush() {
    // 判据是「还不在盘上」，不是「有没有脏标记」：flush() 一进 await onSave 就把 dirty
    // 置成 false，那段时间正文只在内存里；此时关窗，未完成的 fetch 会被卸载掐掉，
    // 而按 dirty 判会当成「无改动」直接跳过 —— 静默丢字。saving 为真时必须照发。
    if (this.nodeId === null || this.locked || !(this.dirty || this.saving)) return false;
    const text = this.text;
    if (!this.encrypted) writeStash(this.nodeId, text);   // 加密正文不留本地明文
    if (typeof navigator === 'undefined' || !navigator.sendBeacon) return false;
    if (typeof Blob === 'undefined') return false;
    const body = JSON.stringify({ id: this.nodeId, content: text });
    try {
      const blob = new Blob([body], { type: 'application/json' });
      if (blob.size > BEACON_MAX_BYTES) return false;    // 超限硬发只会白丢
      return navigator.sendBeacon('/api/nodes_save_content', blob);
    } catch (err) {
      console.warn('[editor] 关窗前保存失败', err);
      return false;
    }
  }

  clear() {
    this.nodeId = null;
    this.raw = '';
    this.draft = null;
    this.dirty = false;
    this.locked = false;
    this.encrypted = false;
    this.body.innerHTML = '';
  }
}

function insertIndent(event, ta, editor) {
  event.preventDefault();
  const start = ta.selectionStart;
  const end = ta.selectionEnd;
  ta.value = `${ta.value.slice(0, start)}  ${ta.value.slice(end)}`;
  ta.selectionStart = ta.selectionEnd = start + 2;
  editor.draft = ta.value;
  editor.dirty = true;
  editor._autosave();
}

function switchToEdit(editor, body) {
  const anchor = previewAnchor(body);
  const range = body.scrollHeight - body.clientHeight;
  const ratio = range > 0 ? body.scrollTop / range : 0;
  editor.mode = 'edit';
  editor.render();
  const ta = body.querySelector('.editor');
  if (!ta) return;
  if (!(anchor && scrollEditorToAnchor(ta, anchor))) {
    const span = Math.max(0, ta.scrollHeight - ta.clientHeight);
    ta.scrollTop = ratio * span;
  }
  // 光标先落到可视行再聚焦：focus 会把光标滚进视野，光标停在 0 就把刚同步的位置拉回开头
  placeCaretAtView(ta);
  ta.focus({ preventScroll: true });
}

function switchToPreview(editor, body) {
  const ta = body.querySelector('.editor');
  if (ta) editor.draft = ta.value;
  const anchor = editorAnchor(ta);
  const span = ta ? Math.max(1, ta.scrollHeight - ta.clientHeight) : 1;
  const ratio = ta ? ta.scrollTop / span : 0;
  editor.mode = 'preview';
  editor.render();
  if (!(anchor && scrollPreviewToAnchor(body, anchor))) {
    const range = Math.max(0, body.scrollHeight - body.clientHeight);
    body.scrollTop = ratio * range;
  }
}

/* ---- 位置同步工具 ---- */
function previewAnchor(body) {
  const line = body.getBoundingClientRect().top + 120;
  let anchor = null;
  body.querySelectorAll('.md h1,.md h2,.md h3').forEach((head) => {
    if (head.getBoundingClientRect().top <= line) anchor = head.textContent;
  });
  return anchor;
}

function scrollPreviewToAnchor(body, anchor) {
  if (!anchor) return false;
  const heads = body.querySelectorAll('.md h1,.md h2,.md h3');
  for (const head of heads) {
    if (head.textContent === anchor) {
      body.scrollTop = head.getBoundingClientRect().top
        - body.getBoundingClientRect().top + body.scrollTop;
      return true;
    }
  }
  return false;
}

function editorAnchor(ta) {
  if (!ta) return null;
  const lineHeight = parseFloat(getComputedStyle(ta).lineHeight) || 24;
  const lineNo = Math.floor(ta.scrollTop / lineHeight);
  const lines = ta.value.split('\n');
  for (let i = Math.min(lineNo, lines.length - 1); i >= 0; i -= 1) {
    const line = lines[i].trim();
    if (/^#{1,3}\s/.test(line)) return line.replace(/^#{1,3}\s+/, '');
    if (i < lineNo - 25) break;
  }
  return null;
}

function scrollEditorToAnchor(ta, anchor) {
  if (!ta || !anchor) return false;
  const idx = ta.value.indexOf(anchor);
  if (idx < 0) return false;
  const lineNo = ta.value.slice(0, idx).split('\n').length - 1;
  const lineHeight = parseFloat(getComputedStyle(ta).lineHeight) || 24;
  ta.scrollTop = lineNo * lineHeight;
  return true;
}

function placeCaretAtView(ta) {
  const lineHeight = parseFloat(getComputedStyle(ta).lineHeight) || 24;
  const lineNo = Math.round(ta.scrollTop / lineHeight);
  const lines = ta.value.split('\n');
  let idx = 0;
  for (let i = 0; i < lineNo && i < lines.length; i += 1) idx += lines[i].length + 1;
  ta.setSelectionRange(idx, idx);
}

function bindSaveShortcut(editor) {
  // 只有一个保存入口（原来 textarea 里还dup一份，会让窗级这里判成「无改动」）。
  // 组合键走 keys-map，改键后这里自动跟着变。
  window.addEventListener('keydown', async (event) => {
    if (!G.keys || !G.keys.matches(event, 'save')) return;
    event.preventDefault();
    if (G.whiteboard && G.whiteboard.isActive()) {
      const ok = await G.whiteboard.save();
      return toast(ok ? '白板已保存' : '白板保存失败');
    }
    if (editor.nodeId === null) return toast('先选中一篇笔记再保存');
    if (editor.saving) return toast('正在写入…');
    // 自动保存（停手约 800ms）通常已经写过了，这里只是「补一发」，别让文案读成"没保存"。
    if (!editor.dirty) return toast('已是最新（自动保存已写入）');
    const ok = await editor.flush();
    toast(ok ? '已保存' : '保存失败，请查看后端日志');
  });
}

G.editor = { Editor, bindSaveShortcut };
})(window.Garden);
