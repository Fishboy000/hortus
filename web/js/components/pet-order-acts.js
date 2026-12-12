window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 桌宠「吩咐」的动作表与本地规则（从 pet-order.js 拆出来：那边只管气泡 UI，
   这边只管「这句话是什么动作、怎么执行」，两边各自都别再涨到贴红线）。

   两条原则：
   1. 只放纯 UI 动作。新建 / 删除 / 保存 / 改名这类写库的一律不进表——吩咐框没有
      确认界面，给了写能力等于给了一行无确认的写库通道。
      唯一例外是 `pet.self`（改桌宠自己的参数），它只转发给 pet-self.js：
      那张表碰状态机和 pet-prefs，不属于「应用界面」，不放在这里。
   2. 能算出来的本地算。短指令正则命中就不问模型：零延迟、零 token、也不会谎报。 */

const SIDE_LABEL = { tree: '导航树', recent: '最近浏览', fav: '收藏' };
const TAB_LABEL = { edit: '笔记编辑', browser: '浏览器', graph: '知识图谱' };

/* 当前主题以 DOM 为准：app-shell.applyTheme 写 data-theme，theme-panel 也这么读。
   「调回来」这类话不知道目标色，必须先读到现状才翻得动。 */
function curTheme() {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

function done(text) { return { ok: true, text: text }; }
function nope(text) { return { ok: false, text: text }; }

/* 关键词 → 动作。顺序有意义：越具体越靠前。
   「打开设置」不能被最后的 navigate 抢走，「打开读书笔记」才该走 navigate。 */
const RULES = [
  /* 主题：翻转不知道目标色，只读现状；指定色直接给值 */
  { re: /^(?:那|就|再|给我)*(调回来|换回来|切回来|切回去|调回去|换回去|改回来|改回去|反过来|反一下)[吧呀啊嘛呗\s。！!]*$/, op: 'ui.flipTheme' },
  { re: /^(?:帮我|给我)?(?:切成|切到|切回|切|调成|调到|调回|换到|换成|换回|改成|改回|转成|变成|打开|开启|设为)(暗色|深色|夜间|夜间模式|深色模式|暗色模式|黑|黑色)[吧呀啊嘛呗\s。！!]*$/, op: 'ui.setTheme', value: 'dark' },
  { re: /^(?:帮我|给我)?(?:切成|切到|切回|切|调成|调到|调回|换到|换成|换回|改成|改回|转成|变成|打开|开启|设为)(浅色|亮色|日间|日间模式|浅色模式|亮色模式|白|白色)[吧呀啊嘛呗\s。！!]*$/, op: 'ui.setTheme', value: 'light' },
  { re: /^(暗色|深色|夜间|夜间模式)$/, op: 'ui.setTheme', value: 'dark' },
  { re: /^(浅色|亮色|日间|日间模式)$/, op: 'ui.setTheme', value: 'light' },
  /* 「换个主题」= 打开面板让她自己挑，与「打开主题」同一件事 */
  { re: /^(?:打开|开一下|开|帮我打开|换个|换一个|换换|换|切换)?(主题|界面主题|主题设置|主题面板|配色)$/, op: 'ui.theme' },

  /* 关闭：比「收起左栏」泛，所以排在它后面 */
  { re: /^(收起左栏|折叠左栏)$/, op: 'ui.leftRail', value: true },
  { re: /^(展开左栏|打开左栏)$/, op: 'ui.leftRail', value: false },
  { re: /^(收起右栏|折叠右栏)$/, op: 'ui.rightPanel' },
  { re: /^(展开右栏|打开右栏|右侧栏|打开大纲|查看大纲|看看大纲)$/, op: 'ui.rightPanel' },
  { re: /^(?:把|帮我)?(?:(?:设置|助手|记录|书签|面板)(?:关掉|关闭|关了|收起来|关起来)|(?:关掉|关闭|收起|关起来)(?:设置|助手|记录|书签|面板|窗口)?)[吧呀啊嘛呗\s。！!]*$/, op: 'ui.close' },

  /* 目录树本身（右键空白菜单里那几项）：刷新 / 全部展开 / 全部收起。
     「刷新」不是页面刷新 —— 走 appdata.reloadTree，与别处写库后同步目录同一条路。 */
  { re: /^(?:刷新|刷新一下|刷新目录|刷新一下目录|刷新树|刷新一下树|重新加载|重载)(?:吧|呀|啊|嘛)?$/, op: 'ui.reload' },
  { re: /^(?:展开|打开)\s*(?:全部|所有|所有节点|整个树|整棵树)$|^(?:全部|全都|都)\s*(?:展开|打开)(?:吧|呀|嘛)?$/, op: 'ui.expandAll' },
  { re: /^(?:收起|折叠|关上|关闭)\s*(?:全部|所有|所有节点|整个树|整棵树)$|^(?:全部|全都|都)\s*(?:收起|折叠)(?:吧|呀|嘛)?$/, op: 'ui.collapseAll' },

  /* 左栏视图 */
  { re: /^(?:切到|切去|看到|打开|看|去|进)?(收藏|我的收藏|收藏一下|收藏页|收藏视图|收藏列表)$/, op: 'ui.sideView', value: 'fav' },
  { re: /^(?:切到|看到|打开|看)?(历史|最近|历史浏览|最近浏览)$/, op: 'ui.sideView', value: 'recent' },
  { re: /^(?:切到|看到|打开|看|回到|退回)?(导航树|目录|树)(?:去|看看|里|吧)?$/, op: 'ui.sideView', value: 'tree' },

  /* 编辑 / 预览：带「模式」的才是编辑器模式，单说「编辑」仍归下面的 switchTab
     （那是切视图）。加密笔记切不进编辑模式（setMode 只弹 toast），执行器切完会复查。 */
  { re: /^(?:(?:切到|切换到|切成|切回|换到|转成|用|打开|进入)\s*)?(?:预览|预览模式|只读模式|阅读模式)$/, op: 'ui.mode', value: 'preview' },
  { re: /^(?:切成|切到|切换到|切回|换到|转成|进入|打开|开始)\s*(?:编辑|编辑模式|写作模式)$/, op: 'ui.mode', value: 'edit' },
  { re: /^(?:开始|我要|我想)(?:编辑|写|写字)(?:了|吧)?$/, op: 'ui.mode', value: 'edit' },
  { re: /^(?:切换|换)(?:一下)?(?:编辑预览|编辑和预览|预览|模式)$/, op: 'ui.mode' },

  /* 主视图：允许「打开 / 切到」前缀，「打开图谱」不能被 navigate 抢走。
     「回到 / 切回」也要认：从图谱、浏览器回来是常见动作，漏了它就得问模型绕一圈。 */
  { re: /^(?:切到|切换到|切回|退回|回到|回|打开|进入)?(笔记|编辑|笔记编辑)$/, op: 'ui.switchTab', value: 'edit' },
  { re: /^(?:切到|切换到|切回|退回|回到|回|打开|进入)?(浏览器)$/, op: 'ui.switchTab', value: 'browser' },
  { re: /^(?:切到|切换到|切回|退回|回到|回|打开|进入)?(图谱|知识图谱|关系图)$/, op: 'ui.switchTab', value: 'graph' },
  { re: /^(下一个视图|切视图|切换视图|换个视图|切标签页|下一个标签页)$/, op: 'ui.cycleTab' },

  /* 面板 */
  /* 「桌宠设置」也归这里：`ui.settings` 本来就直接开设置页的桌宠分栏（G.settings.open('pet')）。 */
  { re: /^(?:打开|开一下|开|帮我打开)?(设置|设置面板|偏好设置|桌宠设置|大肥鱼设置)$/, op: 'ui.settings' },
  { re: /^(?:打开|叫出|唤起|叫|找)?(ai|AI|助手|ai助手|小助手)$/, op: 'ui.gardener' },
  { re: /^(?:打开|开一下|开)?(工具箱|拓展工具|工具)$/, op: 'ui.toolbox' },
  { re: /^(?:打开|开)?(附件|附件库)$/, op: 'ui.attachmentLibrary' },
  { re: /^(?:打开|开)?(书签|收藏夹|浏览器书签)$/, op: 'ui.bookmarks' },
  { re: /^(?:打开|查看|看看|开)?(回收站|垃圾桶|废纸篓)$/, op: 'ui.trash' },
  { re: /^(?:关掉|关闭|收起|关起来)(回收站|垃圾桶|废纸篓)$/, op: 'ui.trashOff' },
  { re: /^(?:打开|来个|开)?(快捷记录|随手记|快速记录|记一笔)$/, op: 'ui.quickNote' },

  /* 音乐卡：播放在主页音乐卡里，关 = 暂停并收起。模式与上次来源由音乐卡自己记住，
     这里只管「放 / 关」；不带音乐词的单说「关掉」仍归上面的 ui.close。 */
  { re: /^(?:(?:帮我|给我|快|先|再|就)\s*)?(?:打开|开|播放|放|来|听听|听|启动)?\s*(?:一下|一点|一首|首|点|个)?\s*(?:音乐|音乐卡|歌|歌声|曲子|点音乐|点歌)(?:吧|呀|啊|嘛|呗)?[。！!～~\s]*$/, op: 'music.play' },
  { re: /^(?:(?:帮我|给我|快|先|再|就|把)\s*)?(?:(?:关闭|关掉|关了|关一下|停止|停掉|停了|暂停|别放|别播|不要放|不要播)(?:一下)?(?:音乐卡|音乐|歌|歌声|播放|播放器)|(?:音乐卡|音乐|歌|播放)(?:关了|关掉|停掉|停止|暂停))(?:吧|呀|啊|嘛|呗|了)?[。！!～~\s]*$/, op: 'music.close' },

  /* 搜索：层级搜索更窄，先判 */
  /* 清空搜索：顶部全局搜索框与左栏层级筛选是两份状态，执行器两个都清 */
  { re: /^(?:清空|清除|清掉|取消|关掉|去掉)(?:一下)?(?:搜索|搜索框|搜索词|检索|筛选)(?:吧|呀|啊|嘛)?$/, op: 'ui.clearSearch' },
  { re: /^(搜当前层|在当前层搜索|这一层搜|层级搜索|搜索这一层)$/, op: 'ui.searchHere' },
  /* 单字「查 / 找」不进表：「查看大纲」「找她聊聊」会被当成搜索词。 */
  { re: /^(?:全局)?(搜索|搜一下|搜搜|搜|查找|查一下|查一查|查查|找一下|找找)\s*(.*)$/, op: 'ui.searchGlobal', pick: (m) => m[2].trim() },

  /* 动线 */
  /* 首页 = 根目录（用户 11-22 10:01：「我说回到首页 就是返回根节点」）。
     必须排在最后那条 navigate 兜底之前：否则「去首页」会被当成节点名去库里找，
     找不到就回一句「没找到首页」+ 失败表情——那正是这次报的现象。
     词表刻意不含单字「根」：太泛，容易把「根目录」之外的话也吞进来。 */
  { re: /^(?:(?:帮我|给我|快|先|再|就)\s*)?(?:回到|回|返回|去|退到|退回|转到|切到|打开|跳到|跳去|前往|进入)?\s*(?:首页|主页|主界面|主页面|根节点|根目录|顶层|最顶层|最上层)(?:去吧|去|看看|吧|呀|啊|嘛|呗|一下)?[。！!.\s]*$/, op: 'ui.home' },

  /* 桌宠自身（安静点 / 别动 / 藏起来 / 变大 / 回原位…）：执行在 pet-self.js。
     必须排在 navigate 兜底之前 —— 「回到角落」会被 `回到 + 角落` 当成节点名，
     结果是一句「没找到角落」加一次垂头叹气（R35 报过的同一个坑）。 */
  { re: /^(?:(?:大肥鱼|你|桌宠)\s*)?(安静点|安静一点|小声点|别出声|别响了|静音|关掉音效|别说话|少说两句|开开音效|恢复音效|出点声|有点声音|别动了|别动|不许动|站着别动|别乱动|别做小动作|老实待着|安分点|动起来|可以动了|别老待着|活跃一点|活泼点|藏起来|隐藏桌宠|隐藏|躲起来|消失一下|藏一下|出来吧|出来|显示出来|现身|别藏了|变大一点|大一点|变大|放大|长大一点|长胖点|缩小一点|小一点|缩小|变小|回原位|回到原位|回角落|回到角落|回老地方|回到老地方|回待机位|回到待机位|回右边|回到右边|回来吧)[吧呀啊嘛呗哦\s。！!]*$/, op: 'pet.self', pick: (m) => m[1] },

  /* 正文滚动：只动 shell.dom.body 的 scrollTop，与「回到首页」不是一回事 */
  { re: /^(?:滚|翻|跳|回)?(?:到|去)?(?:顶部|最上面|最顶|页首|开头|顶)$/, op: 'ui.scroll', value: 'top' },
  { re: /^(?:滚|翻|跳)?(?:到|去)?(?:底部|最下面|最底层|页尾|结尾|底|到底)$/, op: 'ui.scroll', value: 'bottom' },

  /* 上一层：这个应用是「文件管理器式」浏览，Esc 本来就是这个动作
     （`app-keys.js::goUp`，还带引用组的虚拟父级）。词表漏了它，说「回上一层」
     就得问模型——模型能给的 op 里没有上跳，只会回一句办不到。
     排在「返回上一页」前面：一个退层级、一个退历史，别互相抢。 */
  { re: /^(?:(?:帮我|给我)\s*)?(?:回到|回|退到|退回|返回|返回去|退|往上|向上|上去|上)(?:走|跳|退)?(?:一层|一级|上层|上一层|上一级|上一级目录|上一层目录|父级|上级)[吧呀啊嘛呗\s。！!]*$/, op: 'ui.up' },
  { re: /^(返回|回去|上一页|退回去|后退|返回上一页)$/, op: 'ui.back' },
  { re: /^(漫游|随机漫游|随便逛逛|随便走走|逛逛|走走|转转|带我逛逛|带我转转)$/, op: 'ui.wander' },

  /* 最后兜：开头的动词把它当成节点名，先剥掉「一趟 / 一下」这类量词 */
  { re: /^(跳到|跳去|去|打开|前往|导航到|进入|回到|带我去|带我看看)\s*(.+)$/, op: 'ui.navigate',
    pick: (m) => m[2].replace(/^(一趟|一下|一眼|看看|看|个)/, '').trim() },
];

/* 宽松层（pet-self-loose.js）插在 navigate 兜底之前：整词先命中，没中再走词素层
   （「别那么吵」「躲一下」「回到原来的位置」），最后才轮到「把动词当成节点名」那条。
   顺序不能反 —— 反了「回到原来的位置」就被当节点名去库里找，回一句没找到再垂头。 */
if (G.petselfloose && G.petselfloose.RULES) {
  const at = RULES.findIndex((r) => r.op === 'ui.navigate');
  RULES.splice(at < 0 ? RULES.length : at, 0, ...G.petselfloose.RULES);
}

/* ---------------- 节点名比对 ----------------
   用户说的和库里的名字很少逐字相同：「带我去看看读书笔记那页」「注意力那篇」。
   归一去掉空白与标点，拿二元组算重叠（Dice 系数），两三个字的短词也经得起错位。 */
const PUNCT = /[\s\u3000·・,，、.。;；:：!！?？"'“”‘’()（）[\]【】《》<>「」『』~～\-—_]/g;

function normName(s) { return String(s || '').replace(PUNCT, '').toLowerCase(); }

function grams(s) {
  const text = normName(s);
  const out = new Set();
  if (!text) return out;
  if (text.length <= 2) { out.add(text); return out; }
  for (let i = 0; i < text.length - 1; i += 1) out.add(text.slice(i, i + 2));
  return out;
}

function dice(a, b) {
  if (!a.size || !b.size) return 0;
  let hit = 0;
  a.forEach((g) => { if (b.has(g)) hit += 1; });
  return (2 * hit) / (a.size + b.size);
}

function shared(a, b) {
  let hit = 0;
  a.forEach((g) => { if (b.has(g)) hit += 1; });
  return hit;
}

/* 打分：逐字 > 名字里含请求 > 请求里含名字 > 二元组重合。
   重合不只看 Dice，还看「短的那一侧被覆盖了多少」——长句子里只提到某个短语时
   （「我想找找快捷键那篇」），Dice 会被长句摊薄，覆盖度才不会。 */
function scoreOf(q, qg, name, ng) {
  if (!name) return 0;
  if (name === q) return 1;
  if (name.indexOf(q) >= 0) return 0.95;
  if (name.length >= 2 && q.indexOf(name) >= 0) return 0.9;
  const hit = shared(qg, ng);
  if (!hit) return 0;
  const cover = (2 * hit) / Math.min(qg.size, ng.size);   // 短的一侧被覆盖多少
  return Math.max(dice(qg, ng), cover * 0.8);
}

/* 真跳转只认「逐字 / 包含」，不认模糊：宁可说没找到去问一句，也不能把
   「今天的计划」自作主张跳到「今天」。模糊的那些交给模型挑（见 pet-order.js）。 */
function resolveNode(index, q) {
  const nq = normName(q);
  const qg = grams(q);
  let best = null;
  for (const node of index.values()) {
    if (!node.name) continue;
    if (node.name === q) return node;
    const score = scoreOf(nq, qg, normName(node.name), grams(node.name));
    if (score < 0.9) continue;
    if (!best || score > best.score
      || (score === best.score && node.name.length < best.node.name.length)) {
      best = { node: node, score: score };
    }
  }
  return best ? best.node : null;
}

/* 候选：给模型挑的「相近但不精确」的一小撮。门槛卡在 0.45——低于这个数，
   剩下的只是共用一两个常用字（「笔记」「记录」遍地都是），列出来反而误导。 */
const CAND_MAX = 6;
const CAND_MIN = 0.45;

function related(q, index) {
  const src = index || (G.store && G.store.get() && G.store.get().index);
  if (!src) return [];
  const nq = normName(q);
  if (!nq) return [];
  const qg = grams(q);
  const seen = new Set();
  const list = [];
  for (const node of src.values()) {
    const name = String(node.name || '');
    const nn = normName(name);
    if (!nn || seen.has(nn)) continue;
    const score = scoreOf(nq, qg, nn, grams(name));
    if (score < CAND_MIN) continue;
    seen.add(nn);
    list.push({ name: name, score: score });
  }
  list.sort((a, b) => b.score - a.score || a.name.length - b.name.length);
  return list.slice(0, CAND_MAX).map((item) => item.name);
}

/* 执行器：只放纯 UI 动作。数据写入一律不进这张表，仍走 propose_plan 审批。 */
const EXEC = {
  'ui.navigate': (name) => {
    const index = G.store && G.store.get().index;
    if (!index) return nope('目录还没就绪');
    const q = String(name || '').trim();
    if (!q) return nope('你要去哪一篇？');
    const hit = resolveNode(index, q);
    if (!hit) {
      /* 找不到不等于到此为止：带一批相近的节点名出去，让 pet-order 交给大肥鱼再判一次
         （「打开心结」这种其实是想聊天，甩一句「没找到」太生硬）。 */
      const cands = related(q, index);
      return { ok: false, text: '没找到「' + q + '」'
        + (cands.length ? '，是不是「' + cands.slice(0, 2).join('」「') + '」？' : ''),
        candidates: cands };
    }
    const id = hit.id, name2 = hit.name;
    const p = G.appnav.jumpToNode(id);
    if (p && typeof p.then === 'function') return p.then((ok) => ok === false ? nope('打不开「' + name2 + '」') : done('已跳到「' + name2 + '」'));
    return done('已跳到「' + name2 + '」');
  },
  'ui.wander': () => { G.wander.next(); return done('这就去逛逛'); },
  'ui.setTheme': (mode) => {
    if (!G.shell || !G.shell.applyTheme) return nope('主题功能还没就绪');
    G.shell.applyTheme(mode === 'dark' ? 'dark' : 'light', true);
    return done('已切到' + (mode === 'dark' ? '深色' : '浅色'));
  },
  'ui.flipTheme': () => {
    if (!G.shell || !G.shell.applyTheme) return nope('主题功能还没就绪');
    const next = curTheme() === 'dark' ? 'light' : 'dark';
    G.shell.applyTheme(next, true);
    return done('已切回' + (next === 'dark' ? '深色' : '浅色'));
  },
  'ui.theme': () => { G.themepanel.open(); return done('主题面板已打开'); },
  'ui.settings': () => { G.settings.open('pet'); return done('设置已打开'); },
  'ui.gardener': () => { G.gardener.open(); return done('AI 助手已打开'); },
  'ui.sideView': (view) => {
    if (!G.appside || !G.appside.setSideView) return nope('左栏还没就绪');
    G.appside.setSideView(view);
    return done('已切到' + (SIDE_LABEL[view] || view));
  },
  'ui.attachmentLibrary': () => { G.appnav.openAttachmentLibrary(); return done('附件库已打开'); },
  'ui.switchTab': (tab) => {
    if (!G.apptab || !G.apptab.switchTab) return nope('视图还没就绪');
    G.apptab.switchTab(tab);
    return done('已切到' + (TAB_LABEL[tab] || tab));
  },
  'ui.toolbox': () => { G.toolbox.open(); return done('工具箱已打开'); },
  'ui.leftRail': (collapsed) => { G.apprail.setRailCollapsed(!!collapsed); return done(collapsed ? '左栏已收起' : '左栏已展开'); },
  'ui.rightPanel': () => {
    if (!G.rightpanel || !G.rightpanel.togglePanel) return nope('右侧栏还没就绪');
    G.rightpanel.togglePanel();
    return done('右侧栏给你切了');
  },
  'ui.cycleTab': () => {
    if (!G.apptab || !G.apptab.cycleTab) return nope('视图还没就绪');
    G.apptab.cycleTab();
    return done('换了个视图');
  },
  'ui.searchGlobal': (word) => {
    const el = G.shell && G.shell.dom && G.shell.dom.gsearch;
    if (!el) return nope('搜索框还没就绪');
    el.focus();
    const q = String(word || '').trim();
    if (!q) return done('来，搜索框在这儿');
    el.value = q;
    el.dispatchEvent(new Event('input', { bubbles: true }));   // 交给她自己的防抖搜索
    return done('在搜「' + q + '」');
  },
  'ui.searchHere': () => {
    const el = G.shell && G.shell.dom && G.shell.dom.search;
    if (!el) return nope('搜索框还没就绪');
    /* 左栏收起来时那个输入框是 display:none，focus 会静默失败 —— 先展开再给光标，
       否则等于说了「你搜」其实什么都没发生。 */
    if (typeof el.focus !== 'function') return nope('搜索框还没就绪');
    if (!el.offsetParent && G.apprail && G.apprail.setRailCollapsed) G.apprail.setRailCollapsed(false);
    el.focus();
    return done('这一层你搜');
  },
  'ui.quickNote': () => {
    if (!G.quicknote) return nope('快捷记录还没就绪');
    if (G.quicknote.isOpen()) { G.quicknote.close(); return done('记录收起来了'); }
    G.quicknote.open();
    return done('记吧，我听着');
  },
  /* 音乐：交给 music-card 的 play/stop —— 打开卡片、沿用上次来源与模式；
     关掉是暂停并收起卡片，不清设置，下次还能接着放。 */
  'music.play': () => {
    if (!G.musicCard || !G.musicCard.play) return nope('音乐还没就绪');
    return Promise.resolve(G.musicCard.play()).then((ok) =>
      ok ? done('音乐放起来啦') : nope('曲库里还没歌，先去拓展工具加点'));
  },
  'music.close': () => {
    if (!G.musicCard || !G.musicCard.stop) return nope('音乐还没就绪');
    if (G.musicCard.isClosed && G.musicCard.isClosed()) return done('音乐已经关着呢');
    G.musicCard.stop();
    return done('音乐关啦');
  },
  'ui.bookmarks': () => {
    if (!G.browserbm) return nope('书签还没就绪');
    G.browserbm.toggle();
    return done(G.browserbm.isOpen() ? '书签打开了' : '书签收起来了');
  },
  /* ---------------- 纯界面 · 补漏（R37） ----------------
     刷新 / 全部展开 / 全部收起 / 清空搜索 / 模式切换 / 回收站 / 滚动这七条的执行器
     在 pet-order-extra.js（本文件贴 400 红线），加载时合并进下面这张 EXEC。
     词表仍在本文件的 RULES：顺序有意义，拆走会让规则互相抢。 */
  /* 桌宠自身：执行全在 pet-self.js（那里才碰 pet-prefs / 状态机 / 甩出）。 */
  'pet.self': (word) => (G.petself && G.petself.run ? G.petself.run(word) : nope('桌宠控制还没就绪')),

  /* 回首页：左栏回根层级 + 取消选中 + 正文回欢迎页。
     直接走 views/edit.js::navigate(null) —— 这三件事它一次做完，也是应用内
     「回到根目录」的唯一口径（左栏再点一次「树」只是它的一个子集）。
     只把左栏摆回根、正文还摊着上一篇的话，她说的是「回到首页」而屏幕只回了一半。 */
  'ui.home': () => {
    const view = G.shell && G.shell.view;
    if (!G.appside || !G.appside.setSideView || !view || !view.navigate) return nope('页面还没就绪');
    if (G.apptab && G.apptab.switchTab) G.apptab.switchTab('edit');   // 在图谱/浏览器里也先回笔记视图
    if (G.store.get().sideView !== 'tree') G.appside.setSideView('tree');
    view.navigate(null);
    return done('回到首页了');
  },
  /* 上一层 = Esc 那个动作，连引用组的虚拟父级一起继承（`app-keys.js::goUp`）。
     已经在最外层就直说，别走 nope —— 那不是失败，撒个娇垂头叹气反而莫名其妙。 */
  'ui.up': () => {
    if (!G.appkeys || !G.appkeys.goUp) return nope('上一层还没就绪');
    const cur = G.store && G.store.get ? G.store.get().currentId : null;
    if (cur === null || cur === undefined) return done('已经在最外层了');
    G.appkeys.goUp();
    return done('上来一层');
  },
  'ui.back': () => {
    if (!G.appnav || !G.appnav.backNote) return nope('还没就绪');
    const p = G.appnav.backNote();
    if (p && typeof p.then === 'function') {
      return p.then((ok) => ok === false ? nope('没有上一页了') : done('退回上一页'));
    }
    return done('退回上一页');
  },
  /* 关面板：逐个问，谁开着关谁；一个都没开就老实说 */
  'ui.close': () => {
    const shut = [];
    const shutOne = (key, label) => {
      const api = G[key];
      if (!api || !api.isOpen || !api.isOpen()) return;
      if (typeof api.close === 'function') { api.close(); shut.push(label); }
    };
    shutOne('settings', '设置');
    shutOne('gardener', '助手');
    shutOne('quicknote', '记录');
    shutOne('browserbm', '书签');
    return shut.length ? done('收起了' + shut.join('、')) : nope('现在没开着面板');
  },
};

/* 补充动作（刷新/展开/模式/回收站/滚动）的执行器在 pet-order-extra.js，
   index.html 里它先加载。合并进来，对外 `G.petorder.EXEC` 仍是完整一张表。 */
if (G.petorderextra && G.petorderextra.EXEC) Object.assign(EXEC, G.petorderextra.EXEC);

function match(q) {
  for (const r of RULES) {
    const m = q.match(r.re);
    if (m) return { op: r.op, value: r.pick ? r.pick(m) : r.value };
  }
  return null;
}

function dispatch(op, arg) {
  const fn = EXEC[op];
  if (!fn) return nope('这个吩咐我暂时办不到');
  try { return fn(arg); }
  catch (e) { return nope('执行出错：' + (e && e.message ? e.message : e)); }
}

G.petorder = { match, dispatch, RULES, EXEC, curTheme, related };
})(window.Garden);
