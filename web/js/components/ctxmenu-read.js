window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 欢迎页 / 预览正文的只读右键菜单。
// 与树/节点菜单不同，这里不拦原生菜单的输入框与编辑态：编辑模式下继续走浏览器原生
// 复制/粘贴；附件链接、音乐卡等已有专属菜单的组件也直接放行，避免两层菜单叠在一起。
// 菜单只提供只读操作（复制、搜索、定位、打开、导出），不出现改名/删除等写操作。

const SEP = { sep: true };
const bound = new WeakSet();
const TOUCH_MS = 480;
const TOUCH_MOVE = 10;

function toast(text) {
  if (G.ui && G.ui.toast) G.ui.toast(text);
}

/* 复制任意文本：优先 Clipboard API，权限被拒就落到 textarea 兜底。 */
async function copy(text, tip) {
  if (!text) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      toast(tip || '已复制');
      return;
    }
  } catch (err) { /* 走兜底 */ }
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand('copy');
    toast(tip || '已复制');
  } catch (err) {
    toast('复制失败，请手动选取');
  }
  ta.remove();
}

function selectionText(bodyEl) {
  const sel = window.getSelection && window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) return '';
  const range = sel.getRangeAt(0);
  const node = range.commonAncestorContainer;
  const host = node && node.nodeType === 1 ? node : node && node.parentNode;
  if (!host || !bodyEl.contains(host)) return '';
  return String(sel.toString() || '');
}

function selectBody(bodyEl) {
  const target = bodyEl.querySelector('.md') || bodyEl;
  const range = document.createRange();
  range.selectNodeContents(target);
  const sel = window.getSelection && window.getSelection();
  if (!sel) return;
  sel.removeAllRanges();
  sel.addRange(range);
}

function searchSelected(text) {
  const input = G.shell && G.shell.dom && G.shell.dom.gsearch;
  if (!input) return;
  const q = String(text || '').replace(/\s+/g, ' ').trim();
  if (!q) return;
  input.value = q;
  input.dispatchEvent(new Event('input', { bubbles: true }));
  input.focus();
  try { input.setSelectionRange(q.length, q.length); } catch (err) { /* 只读输入框不挡 */ }
}

function openExternal(url) {
  if (!url) return;
  const native = window.HortusNative;
  if (native && typeof native.openUrl === 'function') {
    try { if (native.openUrl(url)) return; } catch (err) { /* 走后续兜底 */ }
  }
  if (typeof window.hostOpen === 'function') { window.hostOpen(url); return; }
  window.open(url, '_blank', 'noopener');
}

function openLink(a) {
  if (!a) return;
  if (a.classList.contains('wikilink')) {
    if (G.attachview && G.attachview.openWiki) {
      G.attachview.openWiki(a.dataset.wiki, G.appnav && G.appnav.jumpNote);
    }
    return;
  }
  if (a.classList.contains('anchor-link')) {
    if (G.attachview && G.attachview.jumpAnchor) G.attachview.jumpAnchor(a.getAttribute('href'));
    return;
  }
  if (a.classList.contains('md-filelink')) {
    if (G.attlinks && G.attlinks.openFile) G.attlinks.openFile(a);
    else a.click();
    return;
  }
  if (/^(https?:)?\/\//i.test(a.getAttribute('href') || '')) openExternal(a.href);
}

function copyLink(a) {
  if (!a) return;
  if (a.classList.contains('wikilink')) {
    return copy(`[[${a.dataset.wiki || ''}]]`, '已复制链接地址');
  }
  if (a.classList.contains('anchor-link')) {
    return copy(a.getAttribute('href') || '', '已复制链接地址');
  }
  if (a.classList.contains('md-filelink')) {
    return copy(a.dataset.file || '', '已复制路径');
  }
  return copy(a.href || '', '已复制链接地址');
}

function currentNode() {
  const id = G.editView && G.editView.openId ? G.editView.openId() : null;
  return id === null || id === undefined ? null : G.store.nodeOf(id);
}

function welcomeItems(event, bodyEl) {
  const row = event.target.closest('.welcome-recent-row');
  const id = row ? Number(row.dataset.welcomeNote) : null;
  const node = id ? G.store.nodeOf(id) : null;
  if (node) {
    return {
      items: [
        { id: 'open', icon: 'doc', label: '打开', run: () => G.appnav.jumpNote(node.id) },
        { id: 'locate', icon: 'tree', label: '在树中定位', run: () => G.appnav.revealInTree(node.id) },
        SEP,
        { id: 'copyPath', icon: 'path', label: '复制路径', run: () => copy(G.store.pathNames(node.id).join(' / '), '已复制路径') },
      ],
    };
  }
  return {
    items: [
      { id: 'newNote', icon: 'plus', label: '新建笔记', run: () => G.appnode && G.appnode.createNode() },
      { id: 'wander', icon: 'compass', label: '随机漫游', run: () => G.wander && G.wander.next() },
      SEP,
      { id: 'appearance', icon: 'gear', label: '外观设置…', run: () => G.settings && G.settings.open('look') },
    ],
  };
}

function linkItems(a) {
  const items = [{ id: 'openLink', icon: 'link', label: '打开链接', run: () => openLink(a) }];
  items.push({
    id: 'copyLink', icon: 'copy',
    label: a.classList.contains('md-filelink') ? '复制路径' : '复制链接地址',
    run: () => copyLink(a),
  });
  return items;
}

function imageItems(fig) {
  const img = fig && fig.querySelector('img');
  if (!img || !img.dataset.attid) return null;
  const item = { id: img.dataset.attid, name: img.dataset.ref || '' };
  const items = [];
  if (G.lightbox) {
    items.push({ id: 'viewImage', icon: 'image', label: '查看大图', run: () => {
      if (G.attlinks && G.attlinks.openImage && G.attlinks.openImage(fig)) return;
      img.click();
    } });
  }
  if (G.ctxmenuExport && G.ctxmenuExport.openAttachments) {
    items.push({ id: 'exportImage', icon: 'download', label: '导出附件…', run: () => G.ctxmenuExport.openAttachments([item]) });
  }
  return items.length ? items : null;
}

function previewItems(event, bodyEl) {
  const target = event.target;
  const fig = target.closest('.md-img');
  if (fig) {
    const imgs = imageItems(fig);
    if (imgs) return { items: imgs };
  }
  const a = target.closest('a');
  if (a && (a.classList.contains('wikilink') || a.classList.contains('anchor-link')
      || a.classList.contains('md-filelink') || /^(https?:)?\/\//i.test(a.getAttribute('href') || ''))) {
    return { items: linkItems(a) };
  }
  const selected = selectionText(bodyEl);
  const all = { id: 'selectAll', icon: 'expand', label: '全选', key: 'Ctrl+A', run: () => selectBody(bodyEl) };
  if (selected.trim()) {
    return {
      items: [
        { id: 'copy', icon: 'copy', label: '复制', key: 'Ctrl+C', run: () => copy(selected, '已复制选中文字') },
        { id: 'search', icon: 'search', label: '在笔记中搜索', run: () => searchSelected(selected) },
        SEP,
        all,
      ],
    };
  }
  const node = currentNode();
  const items = [all];
  if (node) {
    items.push(SEP);
    items.push({ id: 'copyRef', icon: 'link', label: '复制笔记引用', run: () => copy(`[[${node.name}]]`, '已复制笔记引用') });
    if (G.ctxActions && G.ctxActions.exportNode) {
      items.push({ id: 'export', icon: 'download', label: '导出当前笔记…', run: () => G.ctxActions.exportNode(node) });
    }
  }
  return { items };
}

function build(event, bodyEl) {
  if (bodyEl.classList.contains('welcome-body')) return welcomeItems(event, bodyEl);
  return previewItems(event, bodyEl);
}

function isEditable(target) {
  if (!target || !target.closest) return false;
  return !!target.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"], [contenteditable="plaintext-only"]');
}

function isMobileHost() {
  return document.documentElement && document.documentElement.dataset.host === 'mobile';
}

function blocked(target, bodyEl) {
  if (!target || !target.closest) return true;
  if (isEditable(target)) return true;
  if (bodyEl.classList.contains('editing') || bodyEl.classList.contains('wb-active')) return true;
  if (target.closest('.md-attlink, #musicCardHost, .ctx')) return true;
  if (G.settings && G.settings.isOpen && G.settings.isOpen()) return true;
  if (G.gardener && G.gardener.isOpen && G.gardener.isOpen()) return true;
  return false;
}

function openAt(bodyEl, target, x, y) {
  let res = null;
  try { res = build({ target }, bodyEl); } catch (err) { res = null; }
  if (!res || !res.items || !res.items.length) return false;
  G.ctxmenu.open(res.items, x, y, res.mark || null);
  return true;
}

function touchPoint(event) {
  const t = event.touches && event.touches[0];
  return t ? { x: t.clientX, y: t.clientY } : null;
}

function bindTouchStart(bodyEl, state) {
  const cancel = () => {
    if (state.press && state.press.timer) clearTimeout(state.press.timer);
    state.press = null;
  };
  bodyEl.addEventListener('touchstart', (event) => {
    state.suppress = false;
    if (!isMobileHost() || !event.touches || event.touches.length !== 1) return;
    const target = event.target;
    if (blocked(target, bodyEl)) return;
    const p = touchPoint(event);
    if (!p) return;
    cancel();
    const st = { target, sx: p.x, sy: p.y, timer: 0 };
    state.press = st;
    st.timer = setTimeout(() => {
      if (state.press !== st) return;
      state.press = null;
      if (openAt(bodyEl, target, p.x, p.y)) {
        state.suppress = true;
        state.last = Date.now();
      }
    }, TOUCH_MS);
  }, { passive: true });
  bodyEl.addEventListener('touchmove', (event) => {
    if (!state.press) return;
    const p = touchPoint(event);
    if (!p || Math.abs(p.x - state.press.sx) > TOUCH_MOVE
        || Math.abs(p.y - state.press.sy) > TOUCH_MOVE) cancel();
  }, { passive: true });
  bodyEl.addEventListener('touchend', (event) => {
    cancel();
    // 长按已弹菜单：抬手不能再补一套 mousedown/click，否则 ctxmenu 的「点外部关闭」会立刻收掉菜单。
    if (state.suppress && event.cancelable) event.preventDefault();
  }, { passive: false });
  bodyEl.addEventListener('touchcancel', cancel, { passive: true });
}

function bindTouchGuard(bodyEl, state) {
  bodyEl.addEventListener('click', (event) => {
    if (!state.suppress) return;
    state.suppress = false;
    event.preventDefault();
    event.stopPropagation();
  }, true);
  bodyEl.addEventListener('contextmenu', (event) => {
    if (!isMobileHost() || Date.now() - state.last > 900) return;
    event.preventDefault();
    event.stopPropagation();
  }, true);
}

/* 手机端没有鼠标右键：长按 480ms 弹同一套只读菜单（与手机树长按同口径），
   滑动 / 松手前超过 10px 就取消；触发后吞掉尾随 click 与系统补发的 contextmenu。 */
function bindTouch(bodyEl) {
  const state = { press: null, suppress: false, last: 0 };
  bindTouchStart(bodyEl, state);
  bindTouchGuard(bodyEl, state);
}

function bind(bodyEl) {
  if (!bodyEl || bound.has(bodyEl)) return;
  bound.add(bodyEl);
  if (isMobileHost()) bindTouch(bodyEl);
  bodyEl.addEventListener('contextmenu', (event) => {
    const target = event.target;
    if (!target || !target.closest) return;
    if (event.defaultPrevented) return;                 // 附件链接等已有专属菜单先接走了
    if (blocked(target, bodyEl)) return;
    if (!openAt(bodyEl, target, event.clientX, event.clientY)) return;
    event.preventDefault();
  });
}

G.ctxmenuRead = { bind, build, selectionText, selectBody, searchSelected };
})(window.Garden);