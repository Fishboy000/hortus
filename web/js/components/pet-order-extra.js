window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 吩咐的「补充动作」——纯界面里那些应用本来就有入口、只是词表没认的操作：
   刷新目录 / 全部展开 / 全部收起 / 清空搜索 / 编辑预览切换 / 回收站 / 正文滚到顶底。

   为什么单独一个文件：pet-order-acts.js 已经贴着 400 行红线（规则 + 节点名比对 +
   执行器三块都在里面）。这里只放执行器，词表（正则）仍留在 acts —— 规则顺序
   有意义，拆出去容易让「回到角落」被 navigate 兜底抢走。

   接线：acts 加载时把本文件导出的 EXEC 合并进自己那张表，`G.petorder.EXEC`
   对外依旧是完整的一张，调用方无感。所以 index.html 里本文件必须在 acts 之前。 */

function done(text) { return { ok: true, text: text }; }
function nope(text) { return { ok: false, text: text }; }

const EXEC = {
  /* 「刷新」刷新的是目录树，不是网页：网页刷新会丢掉还没落盘的编辑态。
     reloadTree 只改 store、不重画（全项目的惯例是调用方自己 renderTree），
     少了这一步屏幕上什么都不会变 —— 那就成了谎报。 */
  'ui.reload': () => {
    if (!G.appdata || !G.appdata.reloadTree) return nope('目录还没就绪');
    return Promise.resolve(G.appdata.reloadTree()).then((ok) => {
      if (G.appside && G.appside.renderTree) G.appside.renderTree();
      return ok === false ? nope('没拿到最新目录，先留着旧的') : done('刷新好了');
    }, (e) => nope('刷新失败：' + ((e && e.message) || e)));
  },
  'ui.expandAll': () => {
    if (!G.sidebar || !G.sidebar.expandAll) return nope('导航树还没就绪');
    G.sidebar.expandAll();                       // 只改展开集合
    if (G.appside && G.appside.renderTree) G.appside.renderTree();   // 必须重画才看得见
    return done('都展开了');
  },
  'ui.collapseAll': () => {
    if (!G.sidebar || !G.sidebar.collapseAll) return nope('导航树还没就绪');
    G.sidebar.collapseAll();
    if (G.appside && G.appside.renderTree) G.appside.renderTree();
    return done('都收起来了');
  },
  /* 清两份状态：顶部全局搜索框有值才清值（再派 input 让她自己重搜一次空词），
     左栏层级筛选是另一份（app-nav.clearLevelFilter）。只清一个会出现
     「输入框空了、树还只显一层」。 */
  'ui.clearSearch': () => {
    const el = G.shell && G.shell.dom && G.shell.dom.gsearch;
    if (el && el.value) {
      el.value = '';
      el.dispatchEvent(new Event('input', { bubbles: true }));
    }
    if (G.appnav && G.appnav.clearLevelFilter) G.appnav.clearLevelFilter();
    return done('搜索清空了');
  },
  /* want 空 = 翻转。切完再读一次 editing 判成败：加密笔记会被 setMode 拦下
     （只弹 toast、不切），不复查就会谎报「切到编辑了」。 */
  'ui.mode': (want) => {
    const ed = G.shell && G.shell.editor;
    if (!ed || !G.shell.setMode) return nope('编辑器还没就绪');
    const target = (want === 'edit' || want === 'preview') ? want : (ed.editing ? 'preview' : 'edit');
    if ((target === 'edit') === !!ed.editing) return done(target === 'edit' ? '已经在编辑了' : '已经是预览了');
    G.shell.setMode(target);
    if ((target === 'edit') !== !!ed.editing) return nope('这篇加密了，解锁后才能编辑');
    return done(target === 'edit' ? '切到编辑了' : '切到预览了');
  },
  'ui.trash': () => {
    const t = G.trashpanel;
    if (!t || !t.toggle || !t.isOpen) return nope('回收站还没就绪');
    if (t.isOpen()) return done('回收站开着呢');
    t.toggle();
    return done('回收站打开了');
  },
  'ui.trashOff': () => {
    const t = G.trashpanel;
    if (!t || !t.toggle || !t.isOpen) return nope('回收站还没就绪');
    if (!t.isOpen()) return done('回收站没开着');
    t.toggle();
    return done('回收站收起来了');
  },
  'ui.scroll': (where) => {
    const body = G.shell && G.shell.dom && G.shell.dom.body;
    if (!body) return nope('正文还没就绪');
    const max = body.scrollHeight - body.clientHeight;
    if (max <= 0) return done('这一页就这么长，不用滚');
    body.scrollTop = where === 'bottom' ? max : 0;
    return done(where === 'bottom' ? '到底了' : '到顶了');
  },
};

G.petorderextra = { EXEC };
})(window.Garden);
