/* 知识库统计页：数据全部来自 /api/stats_kb（后端只读聚合），这里只负责画。
   占比、分档、分桶标签都由后端算好返回——前端不重复算同一份统计口径。 */

const API_URL = '/api/stats_kb';
const $ = (sel) => document.querySelector(sel);
const fmt = (n) => Number(n || 0).toLocaleString('en-US');
const gb = (b) => (b / 1024 / 1024 / 1024).toFixed(2) + ' GB';
const kb = (k) => (k >= 1024 ? (k / 1024).toFixed(0) + ' MB' : k.toFixed(0) + ' KB');

/* 节点名是用户自己写的，可以包含任何字符；一律转义后再进 innerHTML */
function esc(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/* 图表里的颜色从 CSS 变量取：主界面换了主题 / 色调，这里跟着走 */
function token(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function bar(name, pct, text) {
  return `<div class="row"><span class="nm" title="${esc(name)}">${esc(name)}</span>
    <span class="track"><span class="fill" style="width:${Math.max(pct, 1.2)}%"></span></span>
    <span class="v">${text}</span></div>`;
}

function fact(index, main, note) {
  return `<div class="fact"><span class="i">${index}</span>
    <div><div class="b">${main}</div>${note ? `<div class="m">${note}</div>` : ''}</div></div>`;
}

function item(row, badge) {
  return `<div class="item" data-p="${esc(row.path || row.rel || '')}"
      title="${esc(row.path || row.rel || '')}">
    <div class="h"><span class="t">${esc(row.name)}</span>
    <span class="badge">${badge}</span></div>
    <div class="m">${esc(row.dir)}</div></div>`;
}

/* ---------------- 概览 ---------------- */
function drawCards(D) {
  const kinds = (D.att.kinds || []).slice(0, 3).map((k) => k[0]).filter(Boolean);
  $('#cards').innerHTML = [
    ['总字数', fmt(D.total_chars), '字', '不含回收站'],
    ['有正文', fmt(D.lived), '篇', '共 ' + fmt(D.nodes) + ' 个节点（不含回收站）'],
    ['中位 / 均值', D.median + ' / ' + D.avg, '字', '差距越大越偏斜'],
    ['附件', fmt(D.att.total), '个 · ' + gb(D.att.bytes), kinds.join(' ') || '磁盘占用'],
  ].map(([k, v, unit, note]) => `<div class="card"><div class="k">${k}</div>
    <div class="v">${v}<small>${unit}</small></div><div class="u">${esc(note)}</div></div>`).join('');
}

function drawVerdict(D) {
  const top = D.roots[0];
  const longest = D.longest;
  if (!top || !longest) {
    $('#verdict').innerHTML = '库里还没有正文，先写第一篇再看这里。';
    return;
  }
  const wide = D.wide_bucket || { k: '', n: 0 };
  $('#verdict').innerHTML = `形态判断：<b>${esc(D.shape_label)}</b>——中位 ${D.median} 字、均值 ${D.avg} 字，
    ${esc(wide.k)} 只有 ${wide.n} 篇；最长一篇 <b>${fmt(longest.chars)}</b> 字吃掉全库 ${D.longest_share_pct}%，
    看占比时开「剔除过长」。`;
}

function drawFacts(D) {
  const longest = D.longest;
  const kinds = D.att.kinds || [];
  const boxes = [
    ['01', `中位 ${D.median} 字 / 均值 ${D.avg} 字`, ''],
    ['02', `${D.lived} 篇有正文，占 ${D.lived_pct}%`,
      '其余是目录层'],
    ['03', longest ? `最长 ${fmt(longest.chars)} 字：${esc(longest.dir)}` : '还没有正文',
      longest ? esc(longest.name) : ''],
    ['04', `附件 ${fmt(D.att.total)} 个 / ${gb(D.att.bytes)}` +
      (kinds.length ? `，${esc(kinds[0][0])} 最多` : ''), '磁盘占用'],
  ];
  $('#facts').innerHTML = boxes.map((b) => fact(...b)).join('');
}

function drawRecent(D) {
  const points = D.growth || [];
  const newest = D.newest;
  const boxes = [
    ['01', newest ? esc(newest.name) : '—', newest ? esc(newest.dir) + ' · ' + newest.at : ''],
    points.length > 1
      ? ['02', `共有 ${points.length} 个数据快照`,
        `${points[0].d} → ${points[points.length - 1].d}，累计 +` +
        fmt(points[points.length - 1].chars - points[0].chars) + ' 字']
      : ['02', '还没有数据快照', '每天首次启动会自动补一次'],
    ['03', `${D.stale.total} 篇超 ${D.stale_days} 天没改`, ''],
    ['04', `标签 ${D.tags.n} 种，${D.tags.once} 种只用一次`, ''],
  ];
  $('#recent').innerHTML = boxes.map((b) => fact(...b)).join('');
}

/* ---------------- 节奏 ---------------- */
function drawMonths(D) {
  const rows = D.months || [];
  if (!rows.length) {
    $('#mchart').innerHTML = '<p class="empty">还没有可统计的修改时间</p>';
    return;
  }
  const W = 960, H = 210, pad = { l: 8, r: 8, t: 20, b: 26 };
  const n = rows.length;
  const max = Math.max(...rows.map((m) => m.n));
  const gap = 26;
  const bw = Math.max((W - pad.l - pad.r - gap * (n - 1)) / n, 2);
  const accent = token('--accent');
  const faint = token('--faint');
  const line = token('--line');
  let bars = '', labels = '';
  rows.forEach((m, i) => {
    const x = pad.l + i * (bw + gap);
    const h = Math.max((m.n / max) * (H - pad.t - pad.b), 2);
    const y = H - pad.b - h;
    const cur = i === n - 1;
    bars += `<rect x="${x}" y="${y}" width="${bw}" height="${h}" rx="3"
      fill="${accent}" opacity="${cur ? 0.92 : 0.42}"/>`
      + `<text x="${x + bw / 2}" y="${y - 7}" text-anchor="middle" font-size="11"
         fill="${cur ? accent : faint}">${m.n}</text>`;
    labels += `<text x="${x + bw / 2}" y="${H - 8}" text-anchor="middle" font-size="11"
      fill="${faint}">${m.m.slice(2).replace('-', '/')}</text>`;
  });
  const axis = `<line x1="${pad.l}" y1="${H - pad.b}" x2="${W - pad.r}" y2="${H - pad.b}"
    stroke="${line}" stroke-width="1"/>`;
  $('#mchart').innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}"
    style="display:block">${axis}${bars}${labels}</svg>`;
}

function drawGrowth(D) {
  const points = D.growth || [];
  if (points.length < 2) {
    $('#gchart').innerHTML = '<p class="empty">快照还不够两个点，再攒几天就有曲线了</p>';
    $('#gnote').textContent = '';
    return;
  }
  const W = 960, H = 170, pad = { l: 54, r: 56, t: 16, b: 24 };
  const lo = Math.min(...points.map((p) => p.chars));
  const hi = Math.max(...points.map((p) => p.chars));
  const accent = token('--accent');
  const faint = token('--faint');
  const x = (i) => pad.l + (i / (points.length - 1)) * (W - pad.l - pad.r);
  const y = (v) => pad.t + (1 - (v - lo) / Math.max(hi - lo, 1)) * (H - pad.t - pad.b);
  const path = points.map((p, i) =>
    `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.chars).toFixed(1)}`).join(' ');
  const area = `${path} L${x(points.length - 1)},${H - pad.b} L${x(0)},${H - pad.b} Z`;
  const dots = points.map((p, i) => `<circle cx="${x(i).toFixed(1)}" cy="${y(p.chars).toFixed(1)}"
    r="2.4" fill="${accent}"/>`).join('');
  const marks = [0, Math.floor((points.length - 1) / 2), points.length - 1];
  const yl = [hi, Math.round((hi + lo) / 2), lo].map((v) =>
    `<text x="${pad.l - 8}" y="${y(v) + 4}" text-anchor="end" font-size="11"
      fill="${faint}">${fmt(v)}</text>`).join('');
  const xl = points.map((p, i) => (marks.includes(i)
    ? `<text x="${x(i).toFixed(1)}" y="${H - 6}" text-anchor="middle" font-size="11"
        fill="${faint}">${p.d.slice(5)}</text>` : '')).join('');
  $('#gchart').innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}"
    style="display:block">
    <defs><linearGradient id="ga" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="${accent}" stop-opacity=".16"/>
      <stop offset="100%" stop-color="${accent}" stop-opacity="0"/>
    </linearGradient></defs>
    ${yl}<path d="${area}" fill="url(#ga)"/>
    <path d="${path}" fill="none" stroke="${accent}" stroke-width="1.6"/>${dots}${xl}</svg>`;
  const first = points[0], last = points[points.length - 1];
  $('#gnote').textContent = `${first.d} → ${last.d}，+${fmt(last.chars - first.chars)} 字`;
}

function drawStale(D) {
  const dist = D.stale_roots || [];
  $('#qnote').textContent = `${D.stale.total} 篇`;
  if (!dist.length) {
    $('#qbars').innerHTML = '<p class="empty">没有静置超过 ' + D.stale_days + ' 天的篇目</p>';
    $('#qwhy').textContent = '';
    $('#qbtn').hidden = true;
    return;
  }
  const max = Math.max(...dist.map((r) => r.n));
  $('#qbars').innerHTML = dist.map((r) =>
    bar(r.name, r.n / max * 100, `${r.n} 篇 · ${r.pct}%`)).join('');
  const top = dist[0];
  const three = dist.slice(0, 3).reduce((sum, r) => sum + r.pct, 0);
  $('#qwhy').innerHTML = `<b>${top.pct}%</b> 在 ${esc(top.name)}，前三块占 ${three}%。
    不再改是正常的，这里只标位置。`;
  const rows = D.stale.rows || [];
  $('#qlist').innerHTML = rows.map((r) => item(r, `${r.days} 天`)).join('');
  $('#qbtn').hidden = !rows.length;
  $('#qbtn').dataset.total = String(D.stale.total);
  $('#qbtn').textContent = `展开全部 ${D.stale.total} 条清单`;
}

/* ---------------- 结构 ---------------- */
let ROOTS = null;
function drawRoots(noBig) {
  if (!ROOTS) return;
  const rows = noBig ? ROOTS.noBig : ROOTS.all;
  if (!rows.length) {
    $('#roots').innerHTML = '<p class="empty">还没有正文</p>';
    return;
  }
  const max = Math.max(...rows.map((r) => r.pct));
  $('#roots').innerHTML = rows.map((r) =>
    bar(r.name, r.pct / max * 100, fmt(r.chars) + '<i>' + r.pct + '%</i>')).join('');
}

function drawHist(D) {
  const rows = D.hist || [];
  const max = Math.max(...rows.map((h) => h.n), 1);
  $('#hist').innerHTML = rows.map((h) =>
    bar(h.k, h.n / max * 100, h.n + ' 篇')).join('');
}

function drawTags(D) {
  const top = D.tags.top || [];
  const max = top.length ? top[0][1] : 1;
  $('#tagcap').innerHTML = `标签使用 Top ${top.length}
    <span>共 ${D.tags.n} 种，${D.tags.once} 种只用过一次</span>`;
  $('#tags').innerHTML = top.length
    ? top.map(([name, n]) =>
      bar(name.split('/').slice(-2).join('/'), n / max * 100, n + ' 次')).join('')
    : '<p class="empty">还没有打过标签</p>';
}

function drawDepth(D) {
  const rows = D.depth || [];
  const opacity = (i) => (0.9 - i * 0.075).toFixed(2);
  const seg = rows.map((d, i) =>
    `<span style="flex:${d.n};opacity:${opacity(i)}" title="${esc(d.k)} · ${d.n} 个"></span>`)
    .join('');
  const legend = rows.map((d, i) =>
    `<span><i style="opacity:${opacity(i)}"></i>${esc(d.k)}<em>${d.n}</em></span>`).join('');
  $('#depth').innerHTML = rows.length
    ? `<div class="stack">${seg}</div><div class="legend">${legend}</div>`
    : '<p class="empty">还没有节点</p>';
}

/* ---------------- 待处理 ----------------
   三列等高对齐、尺寸由外层 `.cols` 定死：标题与说明固定，条目区自己滚。
   所以行要包在 `.col-body` 里——没有这层容器，overflow 会落在这块板上，
   把标题一起卷走。 */
function drawTodo(D) {
  const empty = D.empty, big = D.big, near = D.near, att = D.att;
  $('#todoCols').innerHTML = `
  <div class="col"><h3>空的 <em>${empty.total}</em></h3>
    <div class="note">只列出，不替你删</div>
    <div class="col-body">
      ${empty.rows.map((r) => item(r, `${r.days} 天`)).join('') ||
        '<p class="empty">没有空的节点</p>'}
      <div class="split">共 ${empty.total} 个，列前 ${empty.rows.length}；
        另有 ${empty.att_only} 个挂附件、${empty.ref_only || 0} 个含引用，<b>都不是空的</b></div>
    </div>
  </div>
  <div class="col"><h3>过大 <em>${big.total}</em></h3>
    <div class="note">≥5,000 字</div>
    <div class="col-body">
      ${big.rows.map((r) => item(r, fmt(r.chars))).join('') ||
        '<p class="empty">没有超长的篇目</p>'}
      <div class="split">3k–5k 共 ${near.total} 篇，列前 ${near.rows.length}</div>
      ${near.rows.map((r) => item(r, fmt(r.chars)).replace('class="item"', 'class="item dim"'))
        .join('')}
    </div>
  </div>
  <div class="col"><h3>太占地方 <em>TOP ${att.rows.length}</em></h3>
    <div class="note">${fmt(att.total)} 个 / ${gb(att.bytes)}</div>
    <div class="col-body">
      ${att.rows.map((r) => item(r, kb(r.size / 1024))).join('') ||
        '<p class="empty">还没有附件</p>'}
    </div>
  </div>`;
}

/* ---------------- 装配 ---------------- */
function render(D) {
  ROOTS = { all: D.roots || [], noBig: D.roots_no_big || [] };
  drawCards(D);
  drawVerdict(D);
  drawFacts(D);
  drawRecent(D);
  drawMonths(D);
  drawGrowth(D);
  drawStale(D);
  drawRoots($('#nobig').checked);
  drawHist(D);
  drawTags(D);
  drawDepth(D);
  drawTodo(D);
  bindCopy($('#qlist'));
  bindCopy($('#todoCols'));
  $('#stamp').textContent = '数据截至 ' + D.generated.slice(5);
}

async function fetchStats() {
  const res = await fetch(API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: '{}',
  });
  const payload = await res.json().catch(() => null);
  if (!payload || payload.ok !== true) {
    const err = payload && payload.error;
    throw new Error((err && err.message) || ('HTTP ' + res.status));
  }
  return payload.data;
}

/* 点清单条目复制路径——路径是拿去搜索 / 定位用的，直接可粘贴 */
const toast = $('#toast');
let toastTimer = 0;
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (err) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.cssText = 'position:fixed;opacity:0';
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch (err2) {
      ok = false;
    }
    ta.remove();
    return ok;
  }
}

function bindCopy(root) {
  if (!root || root.dataset.bound) return;
  root.dataset.bound = '1';
  root.addEventListener('click', async (event) => {
    const hit = event.target.closest('.item');
    if (!hit) return;
    const ok = await copyText(hit.dataset.p);
    toast.textContent = (ok ? '已复制：' : '复制被拦截，路径：') + hit.dataset.p;
    toast.classList.add('on');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove('on'), 1800);
  });
}

/* ---------------- 标签切换 ---------------- */
const ORDER = ['ov', 'rh', 'st', 'td'];
const HASH = { ov: '', rh: '#rhythm', st: '#structure', td: '#triage' };
const pill = $('#pill');
const tabs = [...document.querySelectorAll('.tab')];

function movePill(btn) {
  pill.style.width = btn.offsetWidth + 'px';
  pill.style.translate = (btn.offsetLeft - 3) + 'px 0';
}

function activate(key, push) {
  const index = ORDER.indexOf(key);
  if (index < 0) return;
  tabs.forEach((btn, i) => btn.classList.toggle('on', i === index));
  document.querySelectorAll('.pane').forEach((pane, i) => pane.classList.toggle('on', i === index));
  // 待处理页要「三块板拉满并各滚各的」，得让 .page 有个确定高度可分；
  // 其余页照旧由内容撑高、整页滚动。
  document.body.classList.toggle('td-on', key === 'td');
  movePill(tabs[index]);
  if (push) history.replaceState(null, '', HASH[key] || location.pathname);
}

tabs.forEach((btn, i) => btn.addEventListener('click', () => activate(ORDER[i], true)));

const startKey = location.hash === '#rhythm' ? 'rh'
  : location.hash === '#structure' ? 'st'
  : location.hash === '#triage' ? 'td' : 'ov';
activate(startKey, false);

let resizeTimer = 0;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => movePill($('.tab.on')), 80);
});

$('#nobig').addEventListener('change', (event) => drawRoots(event.target.checked));
$('#qbtn').addEventListener('click', () => {
  const list = $('#qlist');
  const open = list.hidden;
  list.hidden = !open;
  if (open) list.scrollTop = 0;
  $('#qbtn').textContent = open
    ? '收起清单'
    : '展开全部 ' + ($('#qbtn').dataset.total || '') + ' 条清单';
});

/* 主界面切主题时，这个页面跟着换（同源文档之间 localStorage 变更会派发 storage） */
window.addEventListener('storage', (event) => {
  if (event.key !== 'dg-theme' && event.key !== 'dg-accent') return;
  const root = document.documentElement;
  root.dataset.theme = localStorage.getItem('dg-theme') || 'light';
  root.dataset.accent = localStorage.getItem('dg-accent') || 'purple';
  if (LAST) render(LAST);
});

/* ---------------- 启动 ---------------- */
let LAST = null;
const boot = $('#boot');

/* 等待态那朵花：和内置浏览器加载页、附件压缩共用同一套（css/brandflower.css 的 .bf-load
   循环：长出来 → 停住 → 自下而上收起 → 空一拍）。flower.js 没加载出来时退回 assets 的
   静态图，不能让等待页空着。 */
const FLOWER_WAIT = window.Garden && window.Garden.flower
  ? `<span class="boot-flower">${window.Garden.flower.svg('bf-load')}</span>`
  : '<span class="boot-flower"><img src="/assets/flower.svg" alt="" width="58"></span>';

function showError(message) {
  boot.classList.remove('gone');
  boot.innerHTML = `<p class="boot-err">读不到统计数据</p>
    <p class="boot-sub">${esc(message)}</p>
    <button class="ghost" type="button" id="retry">重试</button>`;
  $('#retry').addEventListener('click', load);
}

let lastLoadAt = 0;
async function load() {
  if ($('#reload').disabled) return;
  lastLoadAt = Date.now();
  const btn = $('#reload');
  btn.disabled = true;
  btn.textContent = '统计中…';
  boot.classList.remove('gone');
  boot.innerHTML = `${FLOWER_WAIT}<p>正在统计全库…</p>`;
  try {
    LAST = await fetchStats();
    render(LAST);
    boot.classList.add('gone');
  } catch (err) {
    console.warn('[stats] 统计失败', err);
    showError(err && err.message ? err.message : '后端没有响应');
  } finally {
    btn.disabled = false;
    btn.textContent = '刷新';
  }
}

$('#reload').addEventListener('click', load);
load();

// 从别的标签切回统计页时顺手重算一次：正文/节点改过之后，旧画面不该一直挂着。
// 2 秒内不重复打，避免标签页快速来回切时连续扫全库。
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && Date.now() - lastLoadAt > 2000) load();
});

// WebView2 的多个标签页常驻同一个窗口，切标签不一定触发 visibilitychange；
// 再兜一层 10 秒轮询。数据没变时 stats_kb 走缓存，不会反复扫全库。
window.addEventListener('pageshow', () => load());
setInterval(() => {
  if (!document.hidden && !$('#reload').disabled && Date.now() - lastLoadAt > 8000) load();
}, 10000);
