/* 附件压缩页：扫描/压缩都走「发起任务 + 轮询状态」两步，重活不占主线程。
   后端只列值得压的；替换开关会校验通过后写回原附件，失败自动回滚。 */

const $ = (sel) => document.querySelector(sel);
let DATA = null;
let KIND = 'all';
let QUERY = '';

/* 压缩档位：与后端 MODES 的 key 一一对应，文案写在这里（后端只回 key）。
   默认画质优先 = 0.2.x 一直在用的口径，换档位不改变老用户看到的结果。 */
const MODES = {
  quality: { label: '画质优先', tip: '视频 CRF 18 · 码率上限 60% · 不降分辨率；图片 JPEG 92 / WebP 82' },
  balanced: { label: '均衡', tip: '视频 CRF 22 · 上限 45% · 不降分辨率；图片 JPEG 86 / WebP 76' },
  small: { label: '体积优先', tip: '视频 CRF 26 · 上限 30% · 长边压到 1920；图片 JPEG 80 / WebP 70' },
};
let MODE = 'quality';
function modeLabel(key) { return (MODES[key] || MODES.quality).label; }

function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}
function mb(bytes) {
  const n = Number(bytes || 0) / 1024 / 1024;
  return n >= 1024 ? (n / 1024).toFixed(2) + ' GB' : n.toFixed(1) + ' MB';
}
/* 请求都带超时：后端卡住时不能让界面无限转圈（任务本身在后台继续）。 */
function api(name, params) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 30000);
  return fetch('/api/' + name, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params || {}),
    signal: ctrl.signal,
  }).then((res) => res.json().catch(() => null)).then((payload) => {
    if (!payload || payload.ok !== true) {
      const err = payload && payload.error;
      throw new Error((err && err.message) || '后端没有响应');
    }
    return payload.data;
  }).catch((err) => {
    throw err.name === 'AbortError' ? new Error('后端响应超时') : err;
  }).finally(() => clearTimeout(timer));
}
function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

/* 圆圈加载器：CSS 变量 --p 是 0–1 的完成度；不确定态只转圈不显示数字。
   轮询每 400ms 一次，值没变就不写 DOM——数字和 --p 都只在实际变化时落。 */
function dialHTML() {
  return '<svg class="dial-svg" viewBox="0 0 48 48" aria-hidden="true">'
    + '<circle class="dial-track" cx="24" cy="24" r="20"/>'
    + '<circle class="dial-bar" cx="24" cy="24" r="20"/></svg>'
    + '<span class="dial-num">0%</span>';
}
function setDial(el, percent, indeterminate) {
  if (!el) return;
  if (!el.firstChild) el.innerHTML = dialHTML();
  const indet = !!indeterminate;
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  const shown = Math.round(value);
  const key = shown + '/' + indet;      // 数字和「是否不确定态」一起比，避免切换时漏画
  if (el.dataset.key === key) return;
  el.dataset.key = key;
  el.classList.toggle('indet', indet);
  el.style.setProperty('--p', String(value / 100));
  const num = el.querySelector('.dial-num');
  if (num) num.textContent = indet ? '' : shown + '%';
  if (el.getAttribute('role') === 'progressbar') el.setAttribute('aria-valuenow', String(shown));
}

const POLL_GAP = 400;
const POLL_RETRY = 3;

/* 轮询：网络抖一下不算任务失败（后端还在跑），连续三次才报错；
   百分比取历史最大值，避免阶段切换时数字倒退。标签页在后台时降频。 */
async function poll(jobId, onProgress, limitMs) {
  const started = Date.now();
  let lastPct = -1;
  let fails = 0;
  for (;;) {
    let job = null;
    try {
      job = await api('media_job', { job_id: jobId });
      fails = 0;
    } catch (err) {
      fails += 1;
      if (fails >= POLL_RETRY) throw err;
    }
    if (job) {
      if (!job.id) throw new Error('任务已过期，请重试');
      const pct = Number(job.percent) || 0;
      if (pct < lastPct) job = { ...job, percent: lastPct };
      lastPct = Number(job.percent) || 0;
      if (onProgress) onProgress(job);
      if (job.state === 'done') return job;
      if (job.state === 'error') throw new Error(job.error || '任务失败');
    }
    if (Date.now() - started > limitMs) throw new Error('任务超时，可在后台继续等待后重试');
    await sleep(document.hidden ? POLL_GAP * 3 : (fails ? POLL_GAP * fails : POLL_GAP));
  }
}

function drawCards(D) {
  const skippedNote = D.skipped_count
    ? `另有 ${D.skipped_count} 个不值得压` : '压了能变小、不伤画质';
  const pending = D.pending_count || 0;
  const replaced = D.replaced_count || 0;
  /* 第三张卡同时是「待替换」的入口：清单在页面下方，压完几个以后很容易看不见，
     点卡片直接跳过去（数量为 0 时不做成按钮，免得点了没反应）。 */
  const cards = [
    ['扫描到', D.total, '个附件', '图片 + 视频', ''],
    ['值得压', D.candidate_count, '个', skippedNote, ''],
    ['待替换', pending, '个',
      replaced ? `另有 ${replaced} 个已替换` : '压过的副本可一键换回原件',
      pending ? '#doneBox' : ''],
    ['预计可省', mb(D.saving_est), '', '按经验比例估算，非承诺', ''],
  ];
  $('#cards').innerHTML = cards.map(([k, v, unit, note, jump]) => {
    const body = `<div class="k">${esc(k)}</div>
    <div class="v">${esc(v)}<small>${esc(unit)}</small></div>
    <div class="u">${esc(note)}</div>`;
    return jump
      ? `<button class="card link" type="button" data-jump="${esc(jump)}" title="跳到待替换清单">${body}</button>`
      : `<div class="card">${body}</div>`;
  }).join('');
  $('#stamp').textContent = `${D.candidate_count} 个候选`
    + (pending ? ` · 待替换 ${pending}` : '')
    + (D.cache_hits ? ` · 复用缓存 ${D.cache_hits}` : '');
  $('#skipsum').textContent = `跳过的附件（${D.skipped_count} 个，展示前 ${(D.skipped || []).length} 个）`;
  const replace = $('#replace').checked;
  $('#foot').innerHTML = `估算按「${esc(modeLabel(MODE))}」档的经验区间给出，仅用于排序；实际省多少以压缩后回传为准。
    当前模式：<b>${replace ? '替换原附件（不可撤销）' : '只生成副本，不写回附件目录'} · ${esc(modeLabel(MODE))}</b>。
    视频统一输出 MP4（H.264/AAC），图片保持原格式；失败或副本没变小会自动丢弃，不留半成品。
    连点多个条目会按顺序排队压，队列里的任务按点击时的开关与档位执行。
    ${replace ? '' : '副本模式压完后，仍可在下面「已压过 · 待替换」里点「替换原件」——直接拿现成副本写回，不重新编码。'}
    压过的记在 <code>data/media_done.json</code>，重扫时不再推荐、也不会重复压；扫描结果在
    <code>data/media_scan_cache.json</code>，删除后下轮全量重建。`;
}

/* 已压过单独成块：压完的附件不再出现在候选里，若只给一个折叠标题，用户会以为
   「压完就没了、想换回来也没入口」。副本模式的行给两个动作——定位副本、替换原件，
   两个都不重新编码。已替换的收进下面小折叠里备查，不占待办的位置。 */
function doneRow(r, pending) {
  const copy = String(r.done_copy || '');
  const acts = pending
    ? `<div class="act">
      <button class="mini" type="button" data-act="reveal"${copy ? ` title="${esc(copy)}"` : ''}>定位副本</button>
      <button class="mini accent" type="button" data-act="adopt">替换原件</button></div>`
    : '<div class="act"></div>';
  const where = copy ? `副本：${esc(copy.split(/[\\/]/).pop())}` : '';
  return `<div class="row" data-id="${esc(r.id || '')}">
    <div class="nm"><div class="t">${esc(r.name)}
      <span class="badge ok">${pending ? '已压' : '已替换'}</span></div>
      <div class="m">${esc(r.rel || '')}${where ? ` · ${where}` : ''}</div></div>
    <div class="why">${mb(r.before)} → <b>${mb(r.after)}</b>${r.done_at ? `<i>${esc(r.done_at)}</i>` : ''}</div>
    ${acts}</div>`;
}

function drawDone(D) {
  const pending = D.done || [];
  const replaced = D.replaced || [];
  const total = D.done_count || pending.length + replaced.length;
  $('#doneBox').hidden = !total;
  $('#donesum').innerHTML = pending.length
    ? `已压过 · 待替换 <span>${pending.length} 个副本可以换回原件，不重新编码</span>`
    : '已压过 · 待替换 <span>还没有待替换的副本</span>';
  $('#doneList').innerHTML = pending.length
    ? pending.map((r) => doneRow(r, true)).join('')
    : '<div class="empty">副本模式下压完的附件会出现在这里，点「替换原件」就换回原附件</div>';
  $('#replacedBox').hidden = !replaced.length;
  $('#replacedsum').textContent = `已替换的原件（${D.replaced_count || replaced.length} 个）`;
  $('#replacedList').innerHTML = replaced.map((r) => doneRow(r, false)).join('');
}

function kindBadge(row) {
  const codec = String(row.codec || '').toUpperCase();
  return `<span class="badge">${esc(row.kind === 'video' ? codec || '视频' : codec || '图片')}</span>`;
}

function visibleRows() {
  if (!DATA) return [];
  return (DATA.items || []).filter((r) => {
    if (KIND !== 'all' && r.kind !== KIND) return false;
    if (QUERY && !String(r.name || '').toLowerCase().includes(QUERY)) return false;
    return true;
  });
}

const RENDER_CAP = 300;   // 候选可能上千条，全量铺 DOM 会拖慢首屏与输入；筛选仍按全量算

function drawList() {
  const rows = visibleRows();
  $('#listcap').innerHTML = `可压缩的附件 <span>${rows.length} 条 · 按预计可省体积排序</span>`;
  if (!rows.length) {
    $('#list').innerHTML = '<div class="empty">没有符合条件的附件</div>';
    paintQueue();
    return;
  }
  const shown = rows.slice(0, RENDER_CAP);
  const more = rows.length > shown.length
    ? `<div class="more">只渲染前 ${RENDER_CAP} 条，还有 ${rows.length - shown.length} 条——用上面的筛选缩小范围</div>`
    : '';
  $('#list').innerHTML = shown.map((r) => `<div class="row" data-id="${esc(r.id)}">
    <div class="nm"><div class="t" title="${esc(r.rel || r.name)}">${esc(r.name)}${kindBadge(r)}</div>
      <div class="m">${esc(r.rel || '')} · ${esc(r.reason || '')}</div></div>
    <div class="sz"><b>${mb(r.size)}</b></div>
    <div class="sv">省 ~${mb(r.saving_est)}</div>
    <button class="go" type="button">压缩</button></div>`).join('') + more;
  paintQueue();     // 刚重画过：把排队/进度状态按 TASKS 复原
}

function drawSkipped(D) {
  const rows = D.skipped || [];
  $('#skipped').innerHTML = rows.length
    ? rows.map((r) => `<div class="row"><div class="nm"><div class="t">${esc(r.name)}</div>
        <div class="m">${esc(r.rel || '')}</div></div>
        <div class="why">${esc(r.reason || '不值得压')}</div></div>`).join('')
    : '<div class="empty">没有跳过的附件</div>';
}

function render(D) {
  DATA = D;
  pruneQueue();          // 重扫后已经不存在的条目不该继续占着队列位置
  drawCards(D);
  drawList();
  drawDone(D);
  drawSkipped(D);
}

/* 重扫会换掉整份候选：排着队但已经不在候选里的 id 直接丢掉，否则轮到时
   只会回一句「没有这个附件」，还白占一个「排队 N」的位置。 */
function pruneQueue() {
  const ids = new Set((DATA.items || []).map((r) => r.id));
  for (let i = QUEUE.length - 1; i >= 0; i -= 1) {
    if (!ids.has(QUEUE[i])) {
      TASKS.delete(QUEUE[i]);
      QUEUE.splice(i, 1);
    }
  }
}

const toast = $('#toast');
let toastTimer = 0;
function say(msg) {
  toast.textContent = msg;
  toast.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove('on'), 3200);
}

/* 压完就从「可压缩」里摘出来、记进「已压过 · 待替换」。留在原地只把按钮改成
   「完成」，用户再点一下就会重新压一遍（实测踩到）；队列里也不该留着做完的活。
   重画会跳回顶部，所以先记住滚动位置再还原。 */
function settle(id, r) {
  if (!DATA) return;
  const item = (DATA.items || []).find((x) => x.id === id) || {};
  DATA.items = (DATA.items || []).filter((x) => x.id !== id);
  DATA.candidate_count = Math.max(0, (DATA.candidate_count || 0) - 1);
  DATA.saving_est = Math.max(0, (DATA.saving_est || 0) - (item.saving_est || 0));
  /* 副本模式的标题用原件名（产物叫 xxx-压缩.mp4，那是「副本」不是这个附件）；
     替换模式反过来——改名后 r.name 才是它现在的名字。 */
  const name = r.replaced ? (r.name || item.name || '') : (item.name || r.name || '');
  const row = {
    id, name, rel: item.rel || '',
    before: r.before, after: r.after, done_at: '刚刚',
    done_mode: r.replaced ? 'replace' : 'copy',
    done_copy: r.replaced ? '' : (r.path || ''),
    reason: r.replaced ? '已替换原附件' : '已生成副本，待替换',
  };
  DATA.done_count = (DATA.done_count || 0) + 1;
  if (r.replaced) {
    DATA.replaced = [row, ...(DATA.replaced || [])];
    DATA.replaced_count = (DATA.replaced_count || 0) + 1;
  } else {
    DATA.done = [row, ...(DATA.done || [])];
    DATA.pending_count = (DATA.pending_count || 0) + 1;
  }
  const box = $('#list');
  const top = box.scrollTop;
  drawList();
  drawCards(DATA);
  drawDone(DATA);
  box.scrollTop = top;
}

/* ---------- 压缩队列 ----------
   连点多个条目时，如果每条各起一个轮询循环，settle() 重画列表会把这些按钮的 DOM
   整个换掉，第二条的进度就断了（实测）。改成一个前端队列：QUEUE 存待跑的 id，
   runQueue 一次只发一个任务；状态放 TASKS（按 id 索引），重画列表时按 id 复原，
   排队位置和进度都不会丢。后端本来就是单线程编码池，前端顺序执行还能让「排队 N」
   说得准，也避免 N 个轮询同时打后端。 */
const QUEUE = [];
const TASKS = new Map();
let RUNNING = null;

function goInner(t, pos) {
  if (!t) return '压缩';
  if (t.state === 'queued') return `排队 ${pos}`;
  if (t.state === 'error') return '重试';
  return `<span class="mini-dial"></span><span class="go-text">${esc(t.phase || '压缩中')}</span>`;
}

/* 只改这一行的按钮：整表重画会把正在转的 mini-dial 换掉，进度看起来就断了。 */
function paintGo(id) {
  const row = [...document.querySelectorAll('#list .row')].find((x) => x.dataset.id === id);
  const btn = row && row.querySelector('.go');
  if (!btn) return;
  const t = TASKS.get(id);
  const pos = t && t.state === 'queued' ? QUEUE.indexOf(id) + 1 : 0;
  const key = t ? `${t.state}|${pos}|${t.phase || ''}` : '';
  if (btn.dataset.paint === key) {          // 只有百分比在动：不重建 DOM
    if (t && t.state === 'running') {
      setDial(btn.querySelector('.mini-dial'), t.percent, !t.percent);
    }
    return;
  }
  btn.dataset.paint = key;
  if (t) btn.dataset.state = t.state; else btn.removeAttribute('data-state');
  btn.disabled = !!t && t.state === 'running';
  btn.title = !t ? '' : (t.state === 'error' ? (t.error || '')
    : (t.state === 'queued' ? '点击取消排队' : (t.phase || '')));
  btn.innerHTML = goInner(t, pos);
  if (t && t.state === 'running') {
    setDial(btn.querySelector('.mini-dial'), t.percent, !t.percent);
  }
}

function paintQueue() {
  if (DATA) (DATA.items || []).forEach((r) => { if (TASKS.has(r.id)) paintGo(r.id); });
  drawQueueStrip();
}

let stripHTML = null;
function drawQueueStrip() {
  const bar = $('#qrun');
  const parts = [];
  if (RUNNING) {
    const t = TASKS.get(RUNNING) || {};
    const pct = t.percent ? ` ${t.percent}%` : '';
    parts.push(`正在压缩 <b>${esc(t.name || '')}</b> · ${esc(t.phase || '准备中')}${pct}`);
  }
  if (QUEUE.length) parts.push(`队列还有 <b>${QUEUE.length}</b> 条`);
  const html = parts.join(' · ');
  bar.hidden = !html;
  if (html !== stripHTML) { bar.innerHTML = html; stripHTML = html; }
}

function enqueue(id) {
  const item = (DATA && (DATA.items || []).find((x) => x.id === id)) || {};
  TASKS.set(id, {
    state: 'queued', percent: 0, phase: '', error: '',
    replace: $('#replace').checked,     // 按点击那一刻的开关执行，中途切换不影响已排的
    mode: MODE,                         // 档位同理：排队时锁定，改档只影响后面的
    name: item.name || '',
  });
  QUEUE.push(id);
  paintQueue();
  runQueue();
}

function dequeue(id) {
  const at = QUEUE.indexOf(id);
  if (at >= 0) QUEUE.splice(at, 1);
  TASKS.delete(id);
  paintGo(id);        // 恢复成「压缩」
  paintQueue();       // 后面几条的「排队 N」往前挪
}

async function runQueue() {
  if (RUNNING) return;
  const id = QUEUE.shift();
  if (!id) { drawQueueStrip(); return; }
  const task = TASKS.get(id);
  if (!task) { runQueue(); return; }         // 排队期间被取消
  RUNNING = id;
  task.state = 'running';
  task.phase = '准备压缩';
  paintQueue();
  try {
    const started = await api('media_compress_start',
      { id, replace: !!task.replace, mode: task.mode || MODE });
    const job = await poll(started.job_id, (j) => {
      if (TASKS.get(id) !== task) return;
      task.percent = Number(j.percent) || 0;
      task.phase = j.phase || '处理中';
      paintGo(id);
      drawQueueStrip();
    }, 30 * 60 * 1000);
    const r = job.result || {};
    if (!r.ok) throw new Error(r.error || '未知原因');
    TASKS.delete(id);
    settle(id, r);
    say(r.replaced
      ? `已替换原附件：${r.name}（${mb(r.before)} → ${mb(r.after)}）`
      : `已生成副本：${r.name}（${mb(r.before)} → ${mb(r.after)}）`);
  } catch (err) {
    task.state = 'error';
    task.error = err.message || '后端没有响应';
    say(`压缩失败：${task.error}（点「重试」再排一次）`);
  } finally {
    RUNNING = null;
    paintGo(id);        // 失败时画成「重试」；成功时这一行已经不在列表里
    drawQueueStrip();
    runQueue();         // 接着下一条
  }
}

$('#list').addEventListener('click', (event) => {
  const btn = event.target.closest('.go');
  if (!btn) return;
  const row = btn.closest('.row');
  const id = row && row.dataset.id;
  if (!id) return;
  const t = TASKS.get(id);
  if (t && t.state === 'running') return;    // 正压着：按钮已禁用，这里再兜一层
  if (t && t.state === 'queued') { dequeue(id); return; }
  TASKS.delete(id);                          // error 态：清掉重排
  enqueue(id);
});

/* 卡片跳转：待替换清单在页面下方，压完几个以后很容易被长列表挤到看不见。 */
$('#cards').addEventListener('click', (event) => {
  const card = event.target.closest('[data-jump]');
  if (!card) return;
  const box = $(card.dataset.jump);
  if (!box || box.hidden) { say('暂时没有待替换的副本'); return; }
  box.scrollIntoView({ behavior: 'smooth', block: 'center' });
  box.classList.add('hit');
  setTimeout(() => box.classList.remove('hit'), 1200);
});

/* 已压区两个动作：定位副本（文件管理器里选中）、用副本替换原件（不重新压）。
   替换是真的覆盖原文件，先问一句；替换完把这一行就地改成「已替换」，不重扫整页。 */
async function adopt(id, btn) {
  const row = btn.closest('.row');
  if (!row || btn.dataset.busy === '1') return;
  if (!window.confirm('用压缩副本替换这个附件？原文件会被覆盖，无法撤销。')) return;
  const idle = btn.innerHTML;        // 失败时要还原，不能把转圈留在按钮里
  btn.dataset.busy = '1';
  btn.disabled = true;
  btn.innerHTML = '<span class="mini-dial"></span><span class="go-text">替换中</span>';
  try {
    const started = await api('media_adopt_start', { id });
    const job = await poll(started.job_id, (j) => {
      setDial(btn.querySelector('.mini-dial'), j.percent, !j.percent);
      const text = btn.querySelector('.go-text');
      if (text) text.textContent = j.phase || '替换中';
    }, 5 * 60 * 1000);
    const r = job.result || {};
    if (!r.ok) { say('未替换：' + (r.error || '未知原因')); return; }
    const rec = (DATA.done || []).find((x) => x.id === id);
    if (rec) {
      Object.assign(rec, { done_mode: 'replace', done_copy: '', done_at: '刚刚',
        after: r.after, before: r.before });
      DATA.done = DATA.done.filter((x) => x.id !== id);
      DATA.replaced = [rec, ...(DATA.replaced || [])];
      DATA.pending_count = Math.max(0, (DATA.pending_count || 0) - 1);
      DATA.replaced_count = (DATA.replaced_count || 0) + 1;
    }
    const top = $('#doneList').scrollTop;
    drawDone(DATA);
    drawCards(DATA);            // 「待替换」卡片的数字要跟着减
    $('#doneList').scrollTop = top;
    say(`已用副本替换原件：${r.name}（${mb(r.before)} → ${mb(r.after)}）`);
  } catch (err) {
    say('替换失败：' + (err.message || '后端没有响应'));
  } finally {
    btn.dataset.busy = '';
    btn.disabled = false;
    /* 成功时整块已重画（按钮跟着行搬进「已替换」），这个节点已经离场，不用管；
       失败或未替换时它还在页面上，必须把「替换中」换回「替换原件」。 */
    if (btn.isConnected) btn.innerHTML = idle;
  }
}

$('#doneList').addEventListener('click', async (event) => {
  const btn = event.target.closest('button[data-act]');
  if (!btn || btn.disabled) return;
  const row = btn.closest('.row');
  const id = row && row.dataset.id;
  if (!id) return;
  if (btn.dataset.act === 'adopt') { adopt(id, btn); return; }
  try {
    const out = await api('media_reveal_copy', { id });
    say(`已在文件管理器中定位：${out.name || '副本'}`);
  } catch (err) {
    say('定位失败：' + (err.message || '后端没有响应'));
  }
});

$('#filters').addEventListener('click', (event) => {
  const chip = event.target.closest('.chip');
  if (!chip) return;
  KIND = chip.dataset.kind;
  document.querySelectorAll('.chip').forEach((c) => c.classList.toggle('on', c === chip));
  drawList();
});

/* 输入防抖：每敲一个字就重排几百行会明显卡手，等停手 120ms 再画。 */
let queryTimer = 0;
$('#q').addEventListener('input', (event) => {
  const value = String(event.target.value || '').trim().toLowerCase();
  clearTimeout(queryTimer);
  queryTimer = setTimeout(() => { QUERY = value; drawList(); }, 120);
});

/* 开关记忆：localStorage 只负责本页立即生效，跨重启靠后端 ui_state。
   本地 HTTP 服务每次启动端口都变，而 localStorage 按 origin（含端口）分区，
   只存本地的话关掉软件就回到默认——这正是「选项重置」的根因。 */
function remember(patch) {
  fetch('/api/ui_state_set', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ patch }),
  }).catch(() => { /* 记不住不影响本次使用 */ });
}
async function recall() {
  const ctrl = new AbortController();
  let timer = 0;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => { ctrl.abort(); resolve(null); }, 3000);
  });
  const request = fetch('/api/ui_state_get', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: '{}',
    signal: ctrl.signal,
  }).then((res) => res.json()).then((payload) => (
    payload && payload.ok && payload.data ? payload.data : null
  )).catch(() => null);              // 后端没起来就按本地默认走
  try {
    return await Promise.race([request, timeout]);
  } finally {
    clearTimeout(timer);
  }
}

$('#replace').checked = localStorage.getItem('dg-compress-replace') === '1';
$('#replace').addEventListener('change', (event) => {
  const on = event.target.checked;
  localStorage.setItem('dg-compress-replace', on ? '1' : '0');
  remember({ 'dg-compress-replace': on ? '1' : '0' });
  if (DATA) drawCards(DATA);
});

/* 档位：记忆在 localStorage；换档就重扫一次——「预计可省」是按档位算的，
   不重扫的话卡片上的数字还是上一档的口径。扫描走缓存，通常一秒内回来。 */
function applyMode(key, reload) {
  MODE = MODES[key] ? key : 'quality';
  document.querySelectorAll('#modes .chip').forEach((chip) => {
    const on = chip.dataset.mode === MODE;
    chip.classList.toggle('on', on);
    chip.setAttribute('aria-checked', on ? 'true' : 'false');
  });
  $('#modeTip').textContent = MODES[MODE].tip;
  localStorage.setItem('dg-compress-mode', MODE);
  if (DATA) drawCards(DATA);
  if (reload) load(false);
}
$('#modes').addEventListener('click', (event) => {
  const chip = event.target.closest('.chip');
  if (!chip || chip.dataset.mode === MODE) return;
  applyMode(chip.dataset.mode, true);
  remember({ 'dg-compress-mode': MODE });
});

window.addEventListener('storage', (event) => {
  if (event.key !== 'dg-theme' && event.key !== 'dg-accent') return;
  const root = document.documentElement;
  root.dataset.theme = localStorage.getItem('dg-theme') || 'light';
  root.dataset.accent = localStorage.getItem('dg-accent') || 'purple';
});

/* 条形进度：结构照 ext/stats 的横条（.track 里套 .fill，宽度即完成度）。
   不确定态由 .indet 让色块来回扫，此时不显示数字——同圆圈加载器的约定。 */
function setBar(el, percent, indeterminate) {
  if (!el) return;
  const indet = !!indeterminate;
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  const shown = Math.round(value);
  const key = shown + '/' + indet;
  if (el.dataset.key === key) return;
  el.dataset.key = key;
  el.classList.toggle('indet', indet);
  el.style.setProperty('--p', String(value / 100));
  const pct = el.querySelector('.pct');
  if (pct) pct.textContent = indet ? '' : shown + '%';
  el.setAttribute('aria-valuenow', String(shown));
  el.setAttribute('aria-valuetext', indet ? '扫描中' : shown + '%');
}

const BOOT_HTML = '<div class="boot-flower" id="bootFlower"></div>'
  + '<p id="bootText">正在扫描附件…</p>'
  + '<div class="pbar" id="bootBar" role="progressbar" aria-label="扫描进度"'
  + ' aria-valuemin="0" aria-valuemax="100" aria-valuenow="0">'
  + '<span class="track"><span class="fill"></span></span><span class="pct">0%</span></div>'
  + '<p class="boot-sub" id="bootSub">首次扫描较慢，之后只查变化的文件</p>';

const BOOT_DELAY = 220;
let bootTimer = 0;
let bootTick = 0;
let bootAt = 0;

function resetBoot() {
  const boot = $('#boot');
  boot.innerHTML = BOOT_HTML;
  const flower = $('#bootFlower');
  if (flower && window.Garden && window.Garden.flower) {
    flower.innerHTML = window.Garden.flower.svg('bf-load');
  }
}

/* 只慢才亮：增量扫描约 0.6 秒，这时盖一张全屏再撤掉反而显得更慢，
   所以等 220ms 还没完再显示；等待期间补一个已用秒数，长任务心里有数。 */
function armBoot() {
  bootAt = Date.now();
  clearTimeout(bootTimer);
  bootTimer = setTimeout(() => {
    const boot = $('#boot');
    boot.hidden = false;
    boot.classList.remove('gone');
    clearInterval(bootTick);
    bootTick = setInterval(() => {
      const sub = $('#bootSub');
      const sec = Math.round((Date.now() - bootAt) / 1000);
      if (sub && sec >= 2) sub.textContent = `首次扫描较慢，之后只查变化的文件 · 已用 ${sec} 秒`;
    }, 500);
  }, BOOT_DELAY);
}

function closeBoot() {
  clearTimeout(bootTimer);
  clearInterval(bootTick);
  const boot = $('#boot');
  boot.classList.add('gone');
  setTimeout(() => {
    if (boot.classList.contains('gone')) boot.hidden = true;
  }, 240);
}

function showError(message) {
  clearTimeout(bootTimer);
  clearInterval(bootTick);
  const boot = $('#boot');
  boot.hidden = false;
  boot.classList.remove('gone');
  boot.innerHTML = `<p class="boot-err">扫描失败</p><p class="boot-sub">${esc(message)}</p>
    <button class="ghost" type="button" id="retry">重试</button>`;
  $('#retry').addEventListener('click', () => load(false));
}

async function load(force) {
  const reload = $('#reload');
  const forceBtn = $('#force');
  reload.disabled = true;
  forceBtn.disabled = true;
  reload.textContent = '扫描中…';
  resetBoot();
  armBoot();
  try {
    const started = await api('media_scan_start', { force: !!force, mode: MODE });
    const job = await poll(started.job_id, (j) => {
      setBar($('#bootBar'), j.percent, !j.percent);
      const text = $('#bootText');
      if (text) text.textContent = j.message || j.phase || '正在扫描附件…';
    }, 10 * 60 * 1000);
    render(job.result);
    closeBoot();
  } catch (err) {
    showError(err && err.message ? err.message : '后端没有响应');
  } finally {
    reload.disabled = false;
    forceBtn.disabled = false;
    reload.textContent = '重新扫描';
  }
}

$('#reload').addEventListener('click', () => load(false));
$('#force').addEventListener('click', () => load(true));

/* 启动：先按本地缓存渲染，再拉后端保存的偏好覆盖（端口变了本地就是空的），
   最后才发起扫描——免得用默认档位扫一遍、取回偏好又重扫。 */
async function boot() {
  applyMode(localStorage.getItem('dg-compress-mode') || 'quality', false);
  const saved = await recall();
  if (saved) {
    if (saved['dg-compress-mode']) applyMode(saved['dg-compress-mode'], false);
    if (saved['dg-compress-replace'] !== undefined) {
      const on = saved['dg-compress-replace'] === true || saved['dg-compress-replace'] === '1';
      $('#replace').checked = on;
      localStorage.setItem('dg-compress-replace', on ? '1' : '0');
    }
  }
  load(false);
}
boot();
