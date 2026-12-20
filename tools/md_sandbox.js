// 纯函数沙箱：把 web/js 里的 markdown 三个模块拉进 Node 跑，检查渲染结果与异常。
// 跑法：node tools/md_sandbox.js   （不连后端、不写库）
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
// ui.js 必须先进来：markdown.js 顶层就解构 G.ui.esc。直接加载生产文件而不是在这里
// 再造一份替身——替身漏掉引号转义过一次，测试却全绿。
const files = ['web/js/ui.js', 'web/js/markdown-media.js',
  'web/js/markdown-table.js', 'web/js/markdown.js'];

const sandbox = { window: {}, console };
sandbox.window.Garden = {};
sandbox.Garden = sandbox.window.Garden;
vm.createContext(sandbox);
for (const f of files) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, f), 'utf8'), sandbox, { filename: f });
}

const md = sandbox.window.Garden.markdown;
const samples = {
  '表格': '| A | B |\n|:--|--:|\n| 1 | 2 |',
  '图片(attachment)': '![图](attachment://att_9169d0f9f3b4)',
  '图片(http)': '![网](https://example.com/a.png)',
  '任务': '- [ ] 待办\n- [x] 已办',
  '锚点': '[跳转](#标题)\n\n## 标题',
  '多级列表': '- 一\n  - 一二\n- 二',
  '双链': '见 [[小满]] 和 [[张三|别名]]',
  '删除线/高亮': '~~删~~ ==亮~~ 混排',
  '代码块里的双链': '```\n[[不是链接]]\n```',
  '外链': '[官网](https://example.com)',
};
let bad = 0;
for (const [label, src] of Object.entries(samples)) {
  let out;
  try {
    out = md.renderMarkdown(src);
  } catch (err) {
    bad += 1;
    console.log(`FAIL  ${label}：抛异常 ${err.message}`);
    continue;
  }
  console.log(`${label}\n  ${out.replace(/\n/g, ' ').slice(0, 220)}`);
}
// ---- 回归：双链 / Markdown 链接优先级（后端 app/core/linktext.py 同口径）----
const r = (src) => md.renderMarkdown(src);
function ok(cond, label, detail) {
  if (cond) {
    console.log(`PASS  ${label}`);
    return;
  }
  bad += 1;
  console.log(`FAIL  ${label}${detail ? `：${detail}` : ''}`);
}

const back = r('[[返回目录]](# 目录)\n\n# 目录');
ok(back.includes('class="anchor-link" href="#目录"')
  && back.includes('>返回目录</a>') && !back.includes('wikilink'),
'双方括号文字链接按锚点渲染、不再是双链', back);
ok(r('[[小满]]').includes('class="wikilink" data-wiki="小满"'), '[[x]] 仍是双链');
ok(r('[[张三|别名]]').includes('>别名</a>'), '双链别名不受影响');
ok(r('[[x]] (y)').includes('class="wikilink"'), ']] 后有空格再跟 ( 仍是双链');
ok(r('[[官网]](https://example.com)').includes('href="https://example.com"'),
  '双方括号外链按外链渲染');
ok(r('![[图]](attachments/a.png)').includes('md-img'), '双方括号图片按图片渲染');
const fenced = r('```\n[[x]]\n```');
ok(fenced.includes('<pre><code>[[x]]') && !fenced.includes('wikilink'),
  '代码块内 [[x]] 不生成双链');
const sharp = r('[返回目录](### 目录)');
const plain = r('[返回目录](# 目录)');
ok(sharp === plain && sharp.includes('href="#目录"'),
  '(### 标题) 与 (# 标题) 落到同一个锚点 id：409 的写法不用改正文',
  `${sharp} / ${plain}`);
ok(r('## 目录').includes('id="目录"'), '标题 id 与锚点 href 一致');

/* ---- 回归：有序列表编号 -------------------------------------------------
   旧行为：项之间夹空行 / 空 `>` 引用就把 <ol> 拆成好几段，每段从 1 重数，
   一篇写着 1./2./3. 的笔记渲染出来满屏 1.；源码从 3. 开头也被抹成 1.。
   CommonMark 口径：只认首项数字当 start，后续交给浏览器递增，所以「每行都写 1.」
   仍显示 1. 2. 3.，绝不能给 li 补 value（那会把它钉成 1. 1. 1.）。 */
const count = (s, re) => (s.match(re) || []).length;
const olTight = r('1. a\n2. b\n3. c');
ok(count(olTight, /<ol/g) === 1 && count(olTight, /<li>/g) === 3 && !olTight.includes('start='),
  '紧凑 1./2./3. 仍是单个 ol、三个 li', olTight);

const olLoose = r('1. [myfreemp3](https://a.com)\n\n2. [无损音乐下载](https://b.com)\n\n3. [有歌单](https://c.com)');
ok(count(olLoose, /<ol/g) === 1 && count(olLoose, /<li>/g) === 3
  && olLoose.includes('myfreemp3') && olLoose.includes('有歌单'),
  '项间夹空行的有序列表不被拆段（浏览器数出 1. 2. 3.）', olLoose);

const olQuote = r('1. a\n   >\n2. b\n   >\n3. c');
ok(count(olQuote, /<ol/g) === 1 && count(olQuote, /<li>/g) === 3,
  '项间夹空 > 引用行同样不拆段', olQuote);

const emptyQuote = r('1. a\n   >\n2. b\n   >\n3. c\n   >');
ok(!emptyQuote.includes('<blockquote') && count(emptyQuote, /<li>/g) === 3,
  '列表末尾的空 > 不再留下空 blockquote', emptyQuote);
const loneQuote = r('前文\n>\n后文');
ok(!loneQuote.includes('<blockquote') && loneQuote.includes('<p>前文</p>')
  && loneQuote.includes('<p>后文</p>'),
  '独立的空 > 同样不渲染空块，段落分隔照旧', loneQuote);

ok(r('3. a\n4. b\n5. c').includes('<ol start="3">'),
  '从 3. 开头的列表保留起始编号', r('3. a\n4. b'));
const olOnes = r('1. a\n1. b\n1. c');
ok(count(olOnes, /<ol/g) === 1 && !olOnes.includes('value='),
  '「每行都写 1.」是合法写法，仍自动递增、不许加 li value', olOnes);

const olBroken = r('1. a\n> 注释\n2. b');
ok(olBroken.includes('<blockquote>注释</blockquote>') && olBroken.includes('<ol start="2">'),
  '有内容的引用仍中断列表，但后段按原文从 2 继续', olBroken);
const olEnd = r('1. a\n\n正文一段');
ok(olEnd.includes('<p>正文一段</p>') && count(olEnd, /<ol/g) === 1,
  '列表后的空行 + 普通段落不被吞进列表', olEnd);
const ulAfter = r('1. a\n\n- b');
ok(count(ulAfter, /<ol/g) === 1 && count(ulAfter, /<ul/g) === 1,
  '空行后的无序列表不并进有序列表', ulAfter);
const nested = r('- 一\n  - 一二\n- 二');
ok(count(nested, /<ul/g) === 2 && count(nested, /<li>/g) === 3,
  '多级嵌套列表不受影响', nested);

/* ---- 回归：任务项勾选（2026-12-13）----
   预览态复选框要能点：渲染时把**原文行号**写进 data-line，点一下按行翻转 [ ] / [x]。
   两条容易错的地方：① 代码块折叠会把后面的行号整体前移，占位符必须补齐换行；
   ② 嵌套列表的每个任务项要记自己那一行，不是列表起始行。 */
const tasks = r('- [ ] 待办\n- [x] 已办');
ok(tasks.includes('class="tbox" data-line="0"') && tasks.includes('class="tbox on" data-line="1"'),
  '任务项带原文行号 data-line，勾选态照旧', tasks);

const nestedTasks = r('- 父项\n  - [ ] 子项\n- [x] 尾项');
ok(nestedTasks.includes('data-line="1"') && nestedTasks.includes('data-line="2"'),
  '嵌套任务各记自己那一行', nestedTasks);

const afterFence = r('```\n- [ ] 不是任务\n```\n\n- [ ] 真任务');
ok(afterFence.includes('data-line="4"') && !afterFence.includes('data-line="1"'),
  '代码块折叠后行号不乱（占位补齐换行）', afterFence);

const on = md.toggleTask('- [ ] 待办\n- [x] 已办', 0);
ok(on && on.done === true && on.text === '- [x] 待办\n- [x] 已办',
  'toggleTask 把 [ ] 勾上，只改这一行', on && on.text);
const off = md.toggleTask(on ? on.text : '', 1);
ok(off && off.done === false && off.text === '- [x] 待办\n- [ ] 已办',
  'toggleTask 把 [x] 取消', off && off.text);
const crlf = md.toggleTask('- [ ] a\r\n- [ ] b', 1);
ok(crlf && crlf.text === '- [ ] a\r\n- [x] b',
  'CRLF 行尾原样保留，不把整篇洗成 LF', crlf && JSON.stringify(crlf.text));
ok(md.toggleTask('- 普通列表项', 0) === null, '不是任务项的行返回 null，不瞎改');
ok(md.toggleTask('- [ ] 只有一行', 9) === null, '行号越界返回 null');

/* ---- 回归：有序列表的任务项（2026-12-14）----
   GFM 里 `1. [ ]` 本来就是任务项，之前只认 `- * +`，会退化成普通有序列表、括号原样露出。
   渲染仍要保住原文序号（3. 开头就 start=3），勾选回写要认 `1.` 与 `1)` 两套。 */
const olTasks = r('1. [ ] 有序一\n2. [x] 有序二');
ok(olTasks.startsWith('<ol') && olTasks.includes('class="tbox" data-line="0"')
  && olTasks.includes('class="tbox on" data-line="1"'),
  '有序列表的任务项也出复选框', olTasks);

const olStart = r('3. [ ] 从三开始');
ok(olStart.includes('<ol start="3">') && olStart.includes('data-line="0"'),
  '有序任务保留原文序号（ol start）', olStart);

const olNested = r('1. [ ] 父\n  1. [ ] 子');
ok(count(olNested, /<ol/g) === 2 && count(olNested, /data-line=/g) === 2,
  '嵌套的有序任务各记自己那一行', olNested);

const olOn = md.toggleTask('1. [ ] 甲\n2. [x] 乙', 0);
ok(olOn && olOn.done === true && olOn.text === '1. [x] 甲\n2. [x] 乙',
  '有序任务能翻 [ ] → [x]，只改目标行', olOn && olOn.text);

const olParen = md.toggleTask('1) [x] 甲', 0);
ok(olParen && olParen.done === false && olParen.text === '1) [ ] 甲',
  '1) 写法同样能翻', olParen && olParen.text);

/* ---- 安全回归：正文里的引号不能逃出属性 ----
   esc 以前只转义 & < >，`[[x" onmouseover="alert(1)]]` 会渲染成
   `<a data-wiki="x" onmouseover="alert(1)">`，在本页直接执行脚本。 */
const wikiInj = r('先看 [[x" onmouseover="alert(1)]] 这段');
ok(!wikiInj.includes('onmouseover="alert(1)"') && wikiInj.includes('&quot;'),
  '双链名里的引号不能逃出 data-wiki 属性', wikiInj);
const linkInj = r('[点我](https://a.com" onmouseover="alert(2))');
ok(!linkInj.includes('onmouseover="alert(2') && linkInj.includes('&quot;'),
  '链接地址里的引号不能逃出 href 属性', linkInj);
const imgInj = r('![a" onerror="alert(3)](https://example.com/a.png)');
ok(!imgInj.includes('onerror="alert(3') && imgInj.includes('&quot;'),
  '图片 alt/src 里的引号不能逃出属性', imgInj);
ok(r('他说"好"').includes('&quot;'), '正文里的普通引号同样转义（显示不受影响）');

/* ---- 回归：本地文件链接 `[原文](C:\...\x.html)` ----
   以前这几种写法全落到 md-link-plain（只剩文字、点不动），可正文里"网页存档"这类
   引用恰好都是绝对路径。判定链：锚点 → http(s) → 本地路径 → 附件 → 纯文本。 */
const f = (src) => md.inline(src);
const winPath = '[原文](C:\\数字花园\\网络资讯\\示例网页.html)';
ok(f(winPath).includes('class="md-filelink"')
  && f(winPath).includes('data-file="C:\\数字花园\\网络资讯\\示例网页.html"')
  && f(winPath).includes('data-suffix="html"'),
'反斜杠盘符 → md-filelink，后缀取最后一段', f(winPath));
ok(f('[原文](C:/数字花园/网络资讯/示例网页.html)')
  .includes('data-file="C:/数字花园/网络资讯/示例网页.html"'),
'正斜杠盘符同样认');
ok(f('[原文](file:///C:/数字花园/网络资讯/示例网页.html)')
  .includes('data-file="C:/数字花园/网络资讯/示例网页.html"'),
'file:// 剥成磁盘路径（中文按百分号编码还原）');
ok(f('[原文](file:///C:/%E7%A6%81%E6%9E%9C.html)').includes('data-file="C:/禁果.html"'),
'file:// 里的百分号编码要 decode，否则系统找不到文件');
ok(f('[报告](D:\\资料\\a.pdf)').includes('data-suffix="pdf"'),
'非网页后缀也认得（交给系统默认程序）');
ok(f('[共享](\\\\nas\\share\\a.html)').includes('md-filelink'),
'UNC 路径 \\\\server\\share 也是本地文件');
ok(f('[x](//example.com/a)').includes('href="//example.com/a"'),
'协议相对 //host 仍是外链，不能被 UNC 判定吃掉');
ok(f('[图](attachments/a.png)').includes('md-attlink')
  && f('[图](att_9169d0f9f3b4)').includes('md-attlink'),
'attachments/ 与 att_id 仍走附件，不被文件链接抢走');
ok(f('[目录](C:\\数字花园\\网络资讯)').includes('data-suffix=""'),
'没有扩展名的路径也生成链接（点了会报"文件不存在"，比静默点不动好）');

/* ---- 回归：目录跳转「滚动停稳后再高亮」（web/js/views/attachview.js）----
   假 DOM + 可控 rAF 队列 + 可控时钟，覆盖 scrollend 主路径、老版本降级、
   连跳取消、超时兜底、目标不在视口、正文重绘等分支。 */
function anchorEnv(opts = {}) {
  const toasts = [];
  const listeners = Object.create(null);
  const timers = [];
  const scrollCalls = [];
  let clock = 1000;
  let rafQ = [];
  let reflows = 0;
  function mkTarget(id) {
    const cls = new Set();
    const t = {
      id, isConnected: opts.connected !== false,
      get offsetWidth() { reflows += 1; return 100; },
      getBoundingClientRect: () => ({ top: 64, bottom: 98 }),
      scrollIntoView(o) { scrollCalls.push(Object.assign({ el: t }, o)); },
      classList: {
        add: (...xs) => xs.forEach((x) => cls.add(x)),
        remove: (...xs) => xs.forEach((x) => cls.delete(x)),
        contains: (x) => cls.has(x),
      },
      get className() { return [...cls].join(' '); },
      flash: () => cls.has('anchor-flash'),
    };
    return t;
  }
  const targets = { A: mkTarget('A'), B: mkTarget('B') };
  // 同 id 的重复小标题（模拟代码转储类笔记：462 实测 35 组重复）
  const dupes = (opts.dupes || []).map((s) => {
    const t = mkTarget(s.id);
    t.getBoundingClientRect = () => ({ top: s.top, bottom: s.top + 34 });
    return t;
  });
  const scroller = {
    scrollTop: 0, clientHeight: 700, scrollHeight: 10000,
    getBoundingClientRect: () => ({ top: 0, bottom: 700 }),
    querySelectorAll: (sel) => {
      const s = String(sel);
      return s.startsWith('#') ? dupes.filter((el) => el.id === s.slice(1)) : [];
    },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    removeEventListener(type, fn) {
      listeners[type] = (listeners[type] || []).filter((f) => f !== fn);
    },
  };
  const win = {};
  if (opts.scrollEnd !== false) win.onscrollend = null;   // Chromium 114+ 的原生 scrollend
  win.Garden = {
    api: { api: {} }, store: { get: () => ({ tree: [] }) },
    ui: { el: () => ({}), toast: (m) => toasts.push(m) },
    persist: { readSession: () => '[]', writeSession: () => {} },
  };
  const ctx = {
    window: win, console,
    document: {
      scrollingElement: scroller, documentElement: scroller,
      getElementById: (id) => targets[id] || null,
    },
    CSS: { escape: (s) => s },
    Date: { now: () => clock },
    requestAnimationFrame: (fn) => { rafQ.push(fn); return rafQ.length; },
    setTimeout: (fn, ms) => { timers.push({ at: clock + (ms || 0), fn, dead: false }); return timers.length; },
    clearTimeout: (id) => { const t = timers[id - 1]; if (t) t.dead = true; },
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'web/js/views/attachview.js'), 'utf8'),
    ctx, { filename: 'attachview.js' });
  const env = {
    win, scroller, targets, toasts, scrollCalls, dupes,
    flush(n = 1) { for (let i = 0; i < n; i++) { const q = rafQ; rafQ = []; q.forEach((f) => f()); } },
    setClock(ms) { clock = 1000 + ms; },
    advance(ms) {
      clock += ms;
      timers.filter((t) => !t.dead && t.at <= clock).forEach((t) => { t.dead = true; t.fn(); });
    },
    fireScrollEnd() { (listeners.scrollend || []).slice().forEach((f) => f()); },
    listenerCount(type) { return (listeners[type] || []).length; },
    get reflows() { return reflows; },
  };
  win.Garden.attachview.bind(scroller);
  return env;
}
const jump = (e, href) => e.win.Garden.attachview.jumpAnchor(href);

(() => {
  const e = anchorEnv();
  jump(e, '#A');
  ok(e.scrollCalls.length === 1 && e.scrollCalls[0].behavior === 'smooth',
    '目录跳转仍是平滑滚动');
  ok(!e.targets.A.flash(), '点击瞬间不再开播高亮（旧行为已移除）');
  e.scroller.scrollTop = 120; e.flush(2);
  e.scroller.scrollTop = 800; e.flush(2);
  ok(!e.targets.A.flash(), '滚动过程中不高亮');
  e.fireScrollEnd();
  ok(e.targets.A.flash(), 'scrollend（滚动真正结束）后才高亮');
  ok(e.listenerCount('scrollend') === 0, '结束后移除监听，不泄漏');
  ok(e.reflows >= 1, '高亮前强制回流，连点同一标题可重播');
})();

(() => {
  const e = anchorEnv();
  jump(e, '#A');
  e.flush(3);
  ok(e.targets.A.flash(), '目标本来就在位时不产生滚动，几帧内立即高亮');
})();

(() => {
  const e = anchorEnv();
  jump(e, '#A');
  e.scroller.scrollTop = 300; e.flush(8);
  e.scroller.scrollTop = 900; e.flush(8);
  ok(!e.targets.A.flash(), '滚动中连刷多帧也不闪（已无 rAF 轮询判停稳）');
  e.fireScrollEnd();
  ok(e.targets.A.flash(), '只认 scrollend 作为到位信号');
})();

(() => {
  const e = anchorEnv();
  jump(e, '#A');
  e.advance(2600);                 // scrollend 始终不触发
  ok(e.targets.A.flash(), 'scrollend 不触发时由 2500ms 兜底高亮');
})();

(() => {
  const e = anchorEnv();
  jump(e, '#A');
  jump(e, '#B');
  e.fireScrollEnd();
  ok(!e.targets.A.flash(), '连跳时旧目标的等待被取消');
  ok(e.targets.B.flash(), '连跳时只高亮最后一个目标');
})();

(() => {
  const e = anchorEnv();
  jump(e, '#A');
  jump(e, '#不存在');
  ok(e.toasts.length === 1 && /没找到/.test(e.toasts[0]), '找不到目标仍给 toast');
  e.fireScrollEnd();
  ok(!e.targets.A.flash(), '找不到目标时旧的高亮等待一并取消');
})();

(() => {
  // 同篇重复小标题（462 实测 35 组）：应跳到离当前阅读位置最近的那一处，而不是文档里第一个
  const e = anchorEnv({ dupes: [{ id: 'X', top: 6000 }, { id: 'X', top: 400 }] });
  jump(e, '#X');
  ok(e.scrollCalls.length === 1 && e.scrollCalls[0].el === e.dupes[1],
    '重复 id 跳到离当前视口最近的一处，不是文档里第一个');
  e.fireScrollEnd();
  ok(e.dupes[1].flash() && !e.dupes[0].flash(), '只高亮选中的那一处');
})();

(() => {
  const e = anchorEnv();
  e.targets.A.getBoundingClientRect = () => ({ top: 2000, bottom: 2034 });
  jump(e, '#A');
  e.fireScrollEnd();
  ok(!e.targets.A.flash(), '目标被滚出视口时不乱闪');
})();

(() => {
  const e = anchorEnv({ connected: false });
  jump(e, '#A');
  e.fireScrollEnd();
  ok(!e.targets.A.flash(), '正文被重绘、目标已脱离 DOM 时不闪游离节点');
})();

(() => {
  const e = anchorEnv();
  jump(e, '#A'); e.fireScrollEnd();
  const before = e.reflows;
  jump(e, '#A'); e.fireScrollEnd();
  ok(e.targets.A.flash() && e.reflows > before, '连点同一标题能重播高亮');
})();

console.log(bad ? `\n${bad} 个用例失败` : '\n全部用例通过');
process.exit(bad ? 1 : 0);
