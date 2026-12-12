window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 正文读取失败的占位视图：与「真空笔记」必须分开。
// 早先 `api.detail()` 的失败被 `catch(() => null)` 吞成空串，界面看起来就是「这篇没内容」，
// 用户接着一打字（或自动保存补一轮），写入基线就是那串空正文——盘上的原文被静默覆盖。
// 所以这里锁掉编辑入口、不写正文缓存、只在正文区留一张重试卡。
// reopen 是 edit.js 的 openNode：重试成功后由它把正文正常载入。

const store = G.store;
const { clear, failCard } = G.ui;

let active = null;                        // 锁住的节点 id；null = 没有

function show(ctx, node, reopen) {
  active = node.id;
  ctx.editor.clear();                     // nodeId 置空：flush / beacon 都不会往这个节点写
  ctx.modeToggleEl.style.display = 'none';   // 没有可信的正文，就别放人去编辑
  ctx.bodyEl.classList.remove('editing');
  clear(ctx.bodyEl);
  ctx.bodyEl.appendChild(failCard({
    className: 'empty',
    text: '正文没读出来',
    hint: '为了不把你已有的内容覆盖成空白，这篇先锁住不给编辑。点重试，或过一会儿再打开。',
    onRetry: () => {
      store.clearContent(node.id);        // 旧版本可能缓存过空串，重试前先清掉
      return reopen(node);
    },
  }));
  const bits = [`节点 ${node.id}`];
  const kids = (node.children || []).length;
  if (kids) bits.push(`${kids} 个子项`);
  bits.push('正文读取失败');
  ctx.titleEl.textContent = node.name;
  ctx.metaEl.textContent = bits.join(' · ');
  G.rightpanel.renderToc('');
  G.rightpanel.renderBacklinks(node);
  G.rightpanel.renderOutlinks(node);
}

/* 正常载入一篇后就该收起：edit.js 在 ensureContent 成功的分支里调它。 */
function hide() {
  active = null;
}

function isActive() {
  return active !== null;
}

G.loadfailview = { show, hide, isActive };
})(window.Garden);
