window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 系统文件拖入 → 导入为附件。只处理 DataTransfer 里带 Files 的拖拽；
// 内部节点/附件拖拽走 pointer 事件（treedrag / attachdrag），两套互不干扰。
// 落点：左树节点行、面包屑、附件面板（归到当前选中节点）。
// 拖到别处一律吞掉 drop——否则 Edge 会拿文件去导航，把应用页换掉。

const { api } = G.api;
const { toast } = G.ui;
const { hitAt, fromTarget, noDropTip } = G.draghit;
const { filesFrom, shapeOf } = G.dropfiles;

let active = false;
let depth = 0;
let target = null;                 // { id, name, el, kind }
let watch = null;                  // 心跳兜底定时器
const WATCH_MS = 1200;

/* ---------------- 识别口径 ----------------
   第一判据是 event.target，不是坐标。

   event.target 是浏览器做完 hit-test 之后认定的「光标现在压着谁」，它由合成层
   按真实屏幕坐标算出来，**不经过 clientX/clientY 这一道转手**。外部拖放时壳把
   clientX/clientY 填歪（WebView2 会填成拖放图像的左上角，缩略图多大偏多少，所以
   看起来「偏移不恒定」），target 仍然是准的。既然要的是「鼠标光标所在处」，
   就该直接问引擎「光标压着谁」，而不是自己拿两个可能都不对的数字去猜。

   坐标只在 target 给不出精度时兜底（target 是 body / html 这类粗粒度结果，
   说明这一步没有逐元素的 hit-test）。此时按下面的老办法算：

     · 普通浏览器：clientX/clientY 就是视口里的 CSS 像素，可信；
     · 原生壳：OLE 交上来的是物理像素，壳当成 CSS 直接下发，150% 缩放下整体放大
       1.5 倍，这时 screenX 反而是真实光标。

   注意这层只解决「点算在哪」，不解决「事件比光标慢一帧」——那是时间问题。 */

const AGREE_TOL = 16;        // 两来源容差：窗口边框 + 像素舍入，正常不会超过
const VIEW_SLACK = 1;        // 视口边界留 1px，避免舍入把贴边的点判成越界

function clampPoint(x, y) {
  const w = window.innerWidth || 0;
  const h = window.innerHeight || 0;
  return {
    // 读不到视口尺寸就原样放行——夹紧只在知道边界的时候才有意义
    x: w > 0 ? Math.min(Math.max(x, 0), Math.max(w - VIEW_SLACK, 0)) : x,
    y: h > 0 ? Math.min(Math.max(y, 0), Math.max(h - VIEW_SLACK, 0)) : y,
  };
}

function spillOf(x, y) {                       // 越界总量，0 表示还在视口里
  const w = window.innerWidth || 0;
  const h = window.innerHeight || 0;
  let out = 0;
  if (w > 0) out += Math.max(0, -x) + Math.max(0, x - w);
  if (h > 0) out += Math.max(0, -y) + Math.max(0, y - h);
  return out;
}

function sourcesOf(event) {
  const list = [{ x: event.clientX, y: event.clientY, src: 'client' }];
  if (typeof event.screenX !== 'number' || typeof event.screenY !== 'number') return list;
  const dpr = window.devicePixelRatio || 1;
  const wx = typeof window.screenX === 'number' ? window.screenX : (window.screenLeft || 0);
  const wy = typeof window.screenY === 'number' ? window.screenY : (window.screenTop || 0);
  // screenX 是物理像素、窗口原点是 CSS 像素，相减才是物理视口原点
  list.push({ x: event.screenX / dpr - wx, y: event.screenY / dpr - wy, src: 'screen' });
  return list;
}

function weigh(src) {
  const at = clampPoint(src.x, src.y);
  return { x: at.x, y: at.y, src: src.src, hit: hitAt(at.x, at.y) };
}

function coordOf(event) {
  const found = sourcesOf(event);
  const raw = found[0];
  const folded = found[1];
  if (!folded) return weigh(raw);

  // 折算点跑出视口：这条公式在当前的壳里不成立，退回浏览器给的值
  if (spillOf(folded.x, folded.y) > spillOf(raw.x, raw.y)) return weigh(raw);

  // 两个来源对不上 ⇒ 壳在填 clientX 时出了偏差，这时只信 screen 这一个。
  //
  // 关键：**必须只留一个来源**，不能「首选落空就换另一个」。换成 client 会凭空
  // 制造出第二个判定——指针明明在空白处，client 却命中上面某一行，于是同一时刻
  // 既有真落点又有假高亮，看起来就像存在两个触发区。落空就是落空。
  const gap = Math.max(Math.abs(folded.x - raw.x), Math.abs(folded.y - raw.y));
  // 宿主自报物理像素时也采信折算点：窗口贴着屏幕左上角时 gap 会缩进容差以内，
  // 光看数值判不出来（dpr=1 下两来源本就相等，多这一条也不出错）。
  const trust = gap > AGREE_TOL || window.__dgDragUnit === 'physical';
  return weigh(trust ? folded : raw);
}

/* ---------------- 事件判定 ---------------- */
function hasFiles(event) {
  const types = event.dataTransfer && event.dataTransfer.types;
  return !!types && Array.prototype.indexOf.call(types, 'Files') >= 0;
}

/* 取文件的活拆在 dropfiles.js：files / items 两条通道、目录排除、形状描述都在那边，
   这里只管判定与导入。 */

/* ---------------- 落到哪 ----------------
   event.target 是主判据；它给不出精度（body/html）时才用坐标兜底。

   顺序不能反：坐标那条路要读一堆 getBoundingClientRect，而 dragover 是每秒
   几十次的高频事件，每次都强制重排的话，拖着文件在窗口里移动会明显发涩。
   target 已经答出来的问题，就不该再去量一遍。 */
function pointOf(event) {
  const hit = fromTarget(event);
  if (hit !== undefined) {
    return { x: event.clientX, y: event.clientY, src: 'target', hit };
  }
  return coordOf(event);
}

/* ---------------- 视觉 ----------------
   只有一处视觉：落点行高亮。不要再加跟随指针的浮层——浮层和高亮框位置不同，
   看起来就像存在两个互相独立的触发区（指针一个、框一个），而实际判定只有一个。
   落空时不描框，只把光标换成 no-drop，松手后由 toast 说清该往哪拖。 */
function clearTarget() {
  if (target && target.el) target.el.classList.remove('file-into');
  target = null;
  document.body.classList.remove('file-no-drop');
}

/* 比的是元素本身，不是 id：树被重画时同一个节点会换成新元素，按 id 短路就会
   认为「已经在亮了」而不再点名，于是高亮凭空消失，用户以为拖到了别处。 */
function paint(next) {
  if (target && next && target.el === next.el) return;
  clearTarget();
  target = next;
  if (!next) {
    document.body.classList.add('file-no-drop');
    return;
  }
  next.el.classList.add('file-into');
}

function endDrag() {
  active = false;
  depth = 0;
  clearTimeout(watch);
  clearTarget();
  document.body.classList.remove('file-dragging');
}

/* 兜底：拖放源被强杀（进程崩溃 / OLE 中断）时 dragleave 和 dragend 都可能不来，
   高亮就永久钉在最后一行上，看着像卡死。只要还在拖拽态，超过 WATCH_MS 没有
   新的 enter/over 就自己收摊——正常的 dragover 每秒几十次，绝不会误伤。 */
function keepAlive() {
  clearTimeout(watch);
  watch = setTimeout(() => {
    if (active) endDrag();
  }, WATCH_MS);
}

/* ---------------- 导入 ----------------
   opts.dirs：这次还拖了文件夹（已跳过）。跳过的说明并进结果那一句，不单开一条
   ——两个 toast 连着弹，「文件夹已跳过」会把「正在导入」盖掉，用户先看到这句话，
   很容易以为文件也没进去。 */
async function importFiles(files, dest, opts) {
  const total = files.length;
  const skipped = !!(opts && opts.dirs);
  const plural = total > 1 || skipped;
  let ok = 0;
  let fail = 0;
  let firstError = '';
  toast(plural ? `正在导入 ${total} 个文件到「${dest.name}」…` : `正在导入「${files[0].name}」…`);
  for (const file of files) {
    try {
      const res = await api.attachmentsUpload(dest.id, file);
      if (res) {
        ok += 1;
      } else {
        fail += 1;
        // uploadAttachment 拿不到响应时会返回 null 而不是抛错；这里必须自己补一句话，
        // 否则汇总提示只剩「1 个文件没有导入成功」，等于什么都没说。
        firstError = firstError || '上传通道没有回应，检查后端是否在运行';
      }
    } catch (err) {
      fail += 1;
      firstError = firstError || (err && err.message) || '';
    }
  }
  if (ok) {
    if (G.appdata) G.appdata.refreshAttachmentCounts();
    if (G.attachview) G.attachview.reload();
    if (G.editView && !(G.shell && G.shell.editor && G.shell.editor.editing)) {
      G.editView.renderPreview();
    }
  }
  const tail = skipped ? '（文件夹已跳过）' : '';
  if (fail) {
    // 部分成功时必须两个数都说：只说「1 个没成功」，用户不知道另外几个进没进来
    if (ok) {
      const why = firstError ? `：${firstError}` : '';
      return toast(`已导入 ${ok} 个，${fail} 个失败${why}${tail}`);
    }
    return toast(`${firstError || `${fail} 个文件没有导入成功`}${tail}`);
  }
  toast(plural ? `已导入 ${ok} 个文件到「${dest.name}」${tail}`
    : `已导入「${files[0].name}」`);
}

/* ---------------- 事件 ---------------- */
function onEnter(event) {
  if (!hasFiles(event)) return;
  event.preventDefault();
  depth += 1;
  if (!active) {
    active = true;
    document.body.classList.add('file-dragging');
  }
  keepAlive();
  paint(pointOf(event).hit);
}

function onOver(event) {
  if (!hasFiles(event)) return;
  event.preventDefault();
  keepAlive();
  paint(pointOf(event).hit);
  // 只要指针还在窗口里就允许放下。原先无落点时置 dropEffect='none'，本意是让
  // 系统画禁止光标，实际效果是告诉 OLE「这个目标不接受」——松手连 drop 都不发，
  // 于是坐标一偏就表现成「拖进来毫无反应」。宁可收下再提示，也不静默吞掉。
  event.dataTransfer.dropEffect = 'copy';
}

function onLeave(event) {
  if (!hasFiles(event)) return;
  depth = Math.max(0, depth - 1);
  // 进出都在 document 捕获阶段计数，行间移动会被成对的 enter/leave 抵消；
  // 减到 0 说明指针真的离开了窗口，这时才收摊，否则行间移动会把高亮闪掉。
  if (depth === 0) endDrag();
}

function onDrop(event) {
  if (!hasFiles(event)) return;
  event.preventDefault();
  event.stopPropagation();
  const at = pointOf(event);
  const dest = at.hit;
  const picked = filesFrom(event.dataTransfer);
  endDrag();
  if (!picked.files.length) {
    if (picked.dirs) return toast('暂不支持拖入文件夹');
    const shape = shapeOf(event.dataTransfer);
    if (window.console && console.warn) console.warn('[attachdrop] 没读到文件', shape);
    return toast(`没有读到文件（${shape}）`);
  }
  if (!dest) return toast(noDropTip());
  importFiles(picked.files, dest, { dirs: picked.dirs });
}

document.addEventListener('dragenter', onEnter, true);
document.addEventListener('dragover', onOver, true);
document.addEventListener('dragleave', onLeave, true);
document.addEventListener('drop', onDrop, true);
// dragend 覆盖正常取消（Esc / 松手），blur 覆盖「窗口失去激活」这类没收尾的离场；
// 两者都不来时由 keepAlive 的心跳收摊。
window.addEventListener('dragend', endDrag, true);
window.addEventListener('blur', endDrag, true);

G.attachdrop = { hitAt, pointOf, fromTarget, importFiles, isDragging: () => active };
})(window.Garden);
