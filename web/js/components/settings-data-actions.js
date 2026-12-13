window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 数据与备份的写操作：核心备份、删除、恢复。
// 渲染与读数留在 settings-data.js；这里只管按钮状态、二次确认和调后端。

const { el, toast } = G.ui;
const ARM_MS = 3000;
const POLL_MS = 900;                              // 全量要跑数分钟，进度靠 stats().job 轮询
const POLL_MISSES = 3;
const KIND_NAME = { core: '核心', full: '全量', incr: '增量' };
let busy = false;
let armed = null;                                 // 当前处于「再点一次」确认态的删除按钮
let armedRestore = null;                          // 同上，恢复按钮单独记，复位文案不同
let armedImport = null;                          // 同上，导回按钮

/* done(res) 由页面负责 toast + 刷新，成功后才回调 */
async function create(btn, kind, done) {
  if (busy) {
    toast('已有备份、恢复或导回在进行，请稍后再试');
    return;
  }
  busy = true;
  btn.disabled = true;
  setLabel(btn, '备份中…');
  const bar = progressOf(btn);
  setProgress(bar, null, '正在盘点附件…');
  try {
    const start = await G.api.api.backupCreate(kind);
    if (!start) return;
    if (kind !== 'core') {
      toast(`${KIND_NAME[kind] || ''}备份已开始，完成前请不要关闭窗口`);
    }
    const job = start.job && start.job.name
      ? await follow(start.job.name, btn, '备份', () => settled(start.job.name), bar) : null;
    await done(job || start);
  } catch (err) {
    // call() 已弹提示；异步任务的失败在 follow() 里弹，这里只还原按钮
  } finally {
    busy = false;
    btn.disabled = false;
    setLabel(btn, '立即备份');
    setDone(bar);
  }
}

/* 后端在后台线程干活，这里只读 stats().job；done/error 都会停在 job 里等我们取走 */
async function follow(name, btn, label, missing, bar = null) {
  let misses = 0;
  for (;;) {
    await sleep(POLL_MS);
    const stats = await G.api.api.backupStats();
    if (!stats) {
      if (++misses < POLL_MISSES) continue;
      toast(`取${label}进度失败，请刷新页面确认结果`);
      throw new Error(`取${label}进度失败`);
    }
    misses = 0;
    const job = stats.job;
    if (!job || job.name !== name) return await missing();
    if (job.state === 'error') {
      toast(`${label}失败：${job.error || '未知错误'}`);
      throw new Error(job.error || `${label}失败`);
    }
    if (job.state === 'done') return job;
    showProgress(btn, job, label, bar);
  }
}

/* job 从 stats 里消失（后端重启 / 另一窗口又发了一份）：只有记录里真有这份才算成功 */
async function settled(name) {
  const records = await G.api.api.backupRecords();
  const rec = records && (records.items || []).find((item) => item.name === name);
  if (rec) return { name, state: 'done', bytes: rec.bytes };
  toast('备份没有完成（任务已丢失），请重试');
  throw new Error('备份未完成');
}

/* 还原不新增记录，任务消失只能按失败处理（半成品会由下次还原清掉） */
function lostRestore() {
  toast('还原没有完成（任务已丢失），请检查 restore 目录后重试');
  throw new Error('还原未完成');
}

function showProgress(btn, job, label, bar) {
  const total = Number(job.bytes_total) || 0;
  const doneBytes = Number(job.bytes_done) || 0;
  if (!total) {
    setLabel(btn, `${label}中…`);
    setProgress(bar, null, '正在盘点附件…');
    return;
  }
  const pct = Math.min(99, Math.floor((doneBytes / total) * 100));
  setLabel(btn, `${label}中 ${pct}%`);
  setProgress(bar, pct, `${pct}% · ${sizeText(doneBytes)} / ${sizeText(total)}`);
}

/* 备份卡按钮预置了一个 <span>：fill-up-btn 的填充层是绝对定位，只更新
   btn.textContent 会把 span 换成裸文本，::before 就压到字上面了。 */
function setLabel(btn, text) {
  const span = btn.firstElementChild;
  if (span && span.tagName === 'SPAN') {
    span.textContent = text;
    return;
  }
  btn.textContent = text;
}

/* 进度条就长在备份卡里：按钮文字太小，15 GB 的全量只靠它看不出来还在动 */
function progressOf(btn) {
  const card = btn.closest('.bk-card');
  if (!card) return null;
  let bar = card.querySelector('.bk-progress');
  if (bar) return bar;
  bar = el('div', 'bk-progress');
  bar.hidden = true;
  const track = el('span', 'bk-track');
  track.appendChild(el('i'));
  bar.appendChild(track);
  bar.appendChild(el('span', 'bk-num'));
  card.insertBefore(bar, btn);
  return bar;
}

function setProgress(bar, pct, text) {
  if (!bar) return;
  bar.hidden = false;
  const fill = bar.querySelector('.bk-track i');
  const num = bar.querySelector('.bk-num');
  if (fill) {
    fill.style.width = pct === null ? '100%' : `${pct}%`;
    fill.style.opacity = pct === null ? '.25' : '1';
  }
  if (num) num.textContent = text;
}

function setDone(bar) {
  if (bar) bar.hidden = true;
}

function sizeText(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0) return '—';
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(1)}G`;
  if (n >= 1024 ** 2) return `${(n / 1024 ** 2).toFixed(0)}M`;
  if (n >= 1024) return `${(n / 1024).toFixed(0)}K`;
  return `${Math.round(n)}B`;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/* 删除：沿用回收站的「按钮原地变红 + 再点一次」，3 秒不点自动复原 */
function remove(btn, rec, done) {
  if (busy) {
    toast('备份、恢复或导回正在进行，完成后才能删除备份');
    return;
  }
  if (armed && armed !== btn) disarm(armed);
  if (armedRestore) disarmRestore(armedRestore);
  if (armedImport) disarmImport(armedImport);
  G.settingsDataFold.disarm();
  if (btn.dataset.armed) {
    disarm(btn);
    runDelete(btn, rec, done);
    return;
  }
  btn.dataset.armed = '1';
  const kids = Number(rec.dependents) || 0;
  btn.textContent = kids > 0 ? `再点一次：连同 ${kids} 份增量一起删` : '再点一次确认删除';
  btn.classList.add('btn-danger');
  armed = btn;
  setTimeout(() => { if (btn.dataset.armed) disarm(btn); }, ARM_MS);
}

function disarm(btn) {
  if (!btn || !btn.dataset.armed) return;
  delete btn.dataset.armed;
  btn.textContent = '删除备份';
  btn.classList.remove('btn-danger');
  if (armed === btn) armed = null;
}

async function runDelete(btn, rec, done) {
  if (busy) return;
  busy = true;
  btn.disabled = true;
  btn.textContent = '删除中…';
  try {
    const cascade = (Number(rec.dependents) || 0) > 0;
    const res = await G.api.api.backupDelete(rec.name, cascade);
    if (!res) {
      btn.disabled = false;
      btn.textContent = '删除备份';
      return;                       // 超时 / 失败降级为 null：不假报「已删除」
    }
    await done(rec, res);
  } catch (err) {
    btn.disabled = false;
    btn.textContent = '删除备份';
  } finally {
    busy = false;
  }
}

/* 合并链的按钮状态与轮询在 settings-data-fold.js；这里只把共用的帮手注进去 */
function disarmOthers() {
  if (armed) disarm(armed);
  if (armedRestore) disarmRestore(armedRestore);
  if (armedImport) disarmImport(armedImport);
}

function lock() { if (busy) return false; busy = true; return true; }
function unlock() { busy = false; }

/* 核心恢复会整库覆盖，确认文案必须把后果写清楚；同样 3 秒不点自动复原 */
function restore(btn, rec, done) {
  if (busy) return;
  if (armed) disarm(armed);
  if (armedRestore && armedRestore !== btn) disarmRestore(armedRestore);
  if (armedImport) disarmImport(armedImport);
  if (btn.dataset.armed) {
    disarmRestore(btn);
    runRestore(btn, rec, done);
    return;
  }
  btn.dataset.armed = '1';
  btn.textContent = rec.kind === 'core' ? '确认恢复（覆盖当前库）' : '确认还原（导出到文件夹）';
  armedRestore = btn;
  setTimeout(() => { if (btn.dataset.armed) disarmRestore(btn); }, ARM_MS);
}

function disarmRestore(btn) {
  if (!btn || !btn.dataset.armed) return;
  delete btn.dataset.armed;
  btn.textContent = btn.dataset.idle || '恢复到此备份';
  if (armedRestore === btn) armedRestore = null;
}

async function runRestore(btn, rec, done) {
  if (busy) return;
  // 先占住 busy/禁用再刷正文：flush 是异步的，否则这段时间里还能再点一次，发出第二个恢复请求
  busy = true;
  btn.disabled = true;
  btn.textContent = rec.kind === 'core' ? '恢复中…' : '还原中…';
  let fresh = false;                 // 成功后整个列表会重渲染，这个按钮作废，不用还原
  try {
    // 核心恢复会换掉整个库：先把编辑器里没发出去的正文刷掉，否则防抖定时器会往新库写旧内容
    if (rec.kind === 'core' && G.app && G.app.flushEditor) {
      const saved = await G.app.flushEditor();
      if (!saved) {
        toast('正文还没保存上，先别恢复（按 Ctrl+S 重试）');
        return;
      }
    }
    const res = await G.api.api.backupRestore(rec.name);
    if (!res) return;
    const result = res.job && res.job.name
      ? await follow(res.job.name, btn, '还原', lostRestore) : res;
    await done(result, rec);
    fresh = true;
  } catch (err) {
    // call() 已弹过错误提示，这里只负责还原按钮，方便重试
  } finally {
    busy = false;
    if (!fresh) {
      btn.disabled = false;
      btn.textContent = btn.dataset.idle || '恢复到此备份';
    }
  }
}

/* 导回会覆盖核心 JSON，附件只补当前库缺失的；同样 3 秒不点自动复原 */
function importLive(btn, rec, done) {
  if (busy) return;
  if (armed) disarm(armed);
  if (armedRestore) disarmRestore(armedRestore);
  if (armedImport && armedImport !== btn) disarmImport(armedImport);
  if (btn.dataset.armed) {
    disarmImport(btn);
    runImport(btn, rec, done);
    return;
  }
  btn.dataset.armed = '1';
  btn.textContent = '确认导回（覆盖当前库）';
  armedImport = btn;
  setTimeout(() => { if (btn.dataset.armed) disarmImport(btn); }, ARM_MS);
}

function disarmImport(btn) {
  if (!btn || !btn.dataset.armed) return;
  delete btn.dataset.armed;
  btn.textContent = btn.dataset.idle || '导回当前库';
  if (armedImport === btn) armedImport = null;
}

/* 导回任务丢失时无法确认现用库处于哪一步，只能提示刷新核对 */
function lostImport() {
  toast('导回没有完成（任务已丢失），请刷新页面确认当前库状态');
  throw new Error('导回未完成');
}

async function runImport(btn, rec, done) {
  if (busy) return;
  busy = true;
  btn.disabled = true;
  btn.textContent = '导回中…';
  let fresh = false;
  try {
    // 导回会换掉整个库：先把编辑器里没发出去的正文刷掉，否则防抖定时器会往新库写旧内容
    if (G.app && G.app.flushEditor) {
      const saved = await G.app.flushEditor();
      if (!saved) {
        toast('正文还没保存上，先别导回（按 Ctrl+S 重试）');
        return;
      }
    }
    const res = await G.api.api.backupImport(rec.name);
    if (!res) return;
    const result = res.job && res.job.name
      ? await follow(res.job.name, btn, '导回', lostImport) : res;
    await done(result, rec);
    fresh = true;
  } catch (err) {
    // call() 已弹过错误提示；轮询失败在 follow() 里弹
  } finally {
    busy = false;
    if (!fresh) {
      btn.disabled = false;
      btn.textContent = btn.dataset.idle || '导回当前库';
    }
  }
}

/* 记录行按钮：导回后的 toast / 整库重载 / 刷新都收在这里，页面只给一个刷新回调 */
/* 备份体检的标记：硬伤（缺基点 / 包被改过）点了必失败；缺附件看操作——
   导回只补库里没有的，还原到文件夹才要求一个不缺。返回 {chip, note} 或 null。 */
function recordState(rec) {
  if (!rec || (!rec.problem && !rec.unsourced && !rec.note)) return null;
  if (!rec.problem && !rec.unsourced) {        // 只是文件名不合规：提醒但不拦操作
    const chip = el('span', 'bk-state warn', '文件名不可识别');
    chip.title = rec.note;
    return { chip, note: el('div', 'bk-warn warn', rec.note) };
  }
  const bad = !!rec.problem;
  const sizeBad = Number(rec.mismatched) || 0;
  const sizeHint = sizeBad
    ? `；其中 ${sizeBad} 个包内字节与索引对不上（多半是备份途中文件被改写，只能退回更旧的副本）`
    : '';
  const hint = bad
    ? `${rec.problem}。这份包现在点哪个按钮都会失败；缺基点时先把基点那份放回原处或恢复它。`
    : `链上找不到 ${rec.unsourced} 个附件的原件${sizeHint}：还原到文件夹会失败；`
      + '导回当前库只补库里没有的，可以试。';
  const chip = el('span', `bk-state ${bad ? 'bad' : 'warn'}`, bad ? '不可恢复' : `缺 ${rec.unsourced} 个附件`);
  chip.title = hint;
  return { chip, note: el('div', `bk-warn ${bad ? 'bad' : 'warn'}`, hint) };
}

function importButton(rec, after) {
  const btn = el('button', 'btn btn-danger', '导回当前库');
  btn.type = 'button';
  btn.dataset.idle = btn.textContent;
  if (rec.problem) {                    // 缺基点 / 包坏了：导回也一样跑不起来
    btn.disabled = true;
    btn.title = rec.problem;
  } else if (rec.unsourced > 0) {
    const sizeBad = Number(rec.mismatched) || 0;
    btn.title = `链上缺 ${rec.unsourced} 个附件`
      + `${sizeBad ? `（${sizeBad} 个字节数与索引不符）` : ''}；导回只补当前库没有的，库里已有的不受影响`;
  }
  btn.addEventListener('click', () => importLive(btn, rec, async (res) => {
    // 同步结果叫 copied，轮询拿到的 job 里同名计数叫 files
    const copied = Number(res && (res.copied !== undefined ? res.copied : res.files)) || 0;
    const parts = [`已导回 ${rec.name}`, copied ? `补回 ${copied} 个附件` : '附件无需补齐'];
    if (res && res.safety) parts.push(`导回前已备份 ${res.safety}`);
    toast(parts.join(' · '));
    if (G.app && G.app.reloadLibrary) await G.app.reloadLibrary();
    await after();
  }));
  return btn;
}

/* 合并按钮的状态机在 settings-data-fold.js；把共用的轮询 / 进度帮手注进去，出口仍走这里 */
const fold = (btn, rec, done) => G.settingsDataFold.fold(btn, rec, done);

G.settingsDataFold.bind({
  toast, follow, settled, lock, unlock, busy: () => busy,
  disarmOthers, setLabel, progressOf, setProgress, setDone,
});

G.settingsDataActions = { create, remove, fold, restore, importLive, importButton, recordState };
})(window.Garden);
