window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 数据与备份 → 手机 ↔ 电脑互联同步（电脑端出二维码，手机端扫码配对后自动同步）。
const { el, toast } = G.ui;
const { group, kvRow } = G.settingsDataParts;
let seq = 0;
let busy = false;
const load = () => G.api.api.syncStatus().catch(() => null);
const isMobileHost = () => document.documentElement && document.documentElement.getAttribute('data-host') === 'mobile';
function refresh(host) {
  const box = host && host.querySelector ? host.querySelector('.sync-box') : null;
  if (!box) return;
  const token = ++seq;
  load().then((st) => { if (token === seq && box.isConnected) render(box, st); });
}
function renderKv(box, st) {
  const kv = el('div', 'kv-list');
  const addrs = (st.addresses || []).join('  /  ') || '未检测到局域网地址（请先连 Wi-Fi）';
  kv.appendChild(kvRow('本机名称', st.name || '—'));
  kv.appendChild(kvRow('服务状态', st.running ? '已开启，等待对方连接' : '未开启'));
  kv.appendChild(kvRow('本机地址', addrs));
  kv.appendChild(kvRow('配对码', st.code || '—'));
  const last = st.last_sync ? `${st.last_sync}${st.peer_name ? ' · ' + st.peer_name : ''}` : '尚未同步';
  kv.appendChild(kvRow('上次同步', last));
  let auto = '未配对（扫码或手输同步后开启）';
  if (st.paired && st.enabled && st.auto_sync) auto = `已配对 ${st.peer_address || ''} · 自动同步开`;
  else if (st.paired && !st.enabled) auto = '已配对 · 互联未开启（开启后自动同步恢复）';
  else if (st.paired) auto = '已配对 · 自动同步已暂停（重新扫码配对可恢复）';
  kv.appendChild(kvRow('自动同步', auto));
  box.appendChild(kv);
}
function renderActions(box, st) {
  const actions = el('div', 'sync-actions');
  const toggle = el('button', 'btn' + (st.running ? '' : ' fill-up-btn'), st.running ? '关闭互联' : '开启互联');
  toggle.type = 'button';
  toggle.addEventListener('click', async () => {
    toggle.disabled = true;
    try {
      const res = await G.api.api.syncEnable(!st.running);
      toast(res && res.running ? '互联同步已开启' : '互联同步已关闭');
    } catch (err) { /* api 已 toast */ }
    toggle.disabled = false;
    refresh(box.parentElement);
  });
  const codeBtn = el('button', 'btn', '换配对码');
  codeBtn.type = 'button';
  codeBtn.addEventListener('click', async () => {
    codeBtn.disabled = true;
    try {
      await G.api.api.syncNewCode();
      toast('配对码已更换，另一台设备需要重新扫码');
    } catch (err) { /* api 已 toast */ }
    codeBtn.disabled = false;
    refresh(box.parentElement);
  });
  actions.appendChild(toggle);
  actions.appendChild(codeBtn);
  if (st.paired && st.running) {
    const now = el('button', 'btn sync-now', '立即同步');
    now.type = 'button';
    now.addEventListener('click', () => {
      if (G.settingsSyncAuto && G.settingsSyncAuto.trigger) G.settingsSyncAuto.trigger('manual', { force: true, notify: true });
      else toast('请展开「手动填写地址和配对码」重新同步');
    });
    actions.appendChild(now);
  }
  box.appendChild(actions);
}
function renderDesktopQr(wrap, st) {
  const addr = (G.settingsSyncQr && G.settingsSyncQr.pickAddress(st.addresses)) || '';
  if (!st.running || !addr || !st.code) {
    wrap.appendChild(el('div', 'sync-qr-empty', st.running ? '未检测到局域网地址（请先连 Wi-Fi）' : '点「开启互联」后这里会显示二维码'));
    return;
  }
  const qrHost = el('div', 'sync-qr');
  const payload = G.settingsSyncQr.buildPayload(addr, st.code);
  if (!G.settingsSyncQr.renderQr(qrHost, payload)) { wrap.appendChild(qrHost); return; }
  wrap.appendChild(qrHost);
  wrap.appendChild(el('div', 'sync-qr-tip', '手机打开 Hortus → 设置 → 数据与备份 → 手机 ↔ 电脑 互联同步，点「扫码配对电脑」对准这里'));
}
function renderPairing(box, st) {
  const wrap = el('div', 'sync-pair');
  if (isMobileHost()) {
    const scan = el('button', 'btn fill-up-btn sync-scan', '扫码配对电脑');
    scan.type = 'button';
    scan.addEventListener('click', scanQr);
    wrap.appendChild(scan);
    wrap.appendChild(el('div', 'sync-qr-tip', '先在电脑端点「开启互联」显示二维码，再用这里扫它，扫完自动同步'));
  } else {
    renderDesktopQr(wrap, st);
  }
  box.appendChild(wrap);
}
function renderForm(box) {
  const details = el('details', 'sync-manual');
  details.appendChild(el('summary', 'sync-manual-sum', '手动填写地址和配对码'));
  const form = el('div', 'sync-form');
  const addr = el('input', 'sync-input sync-addr');
  addr.type = 'text';
  addr.placeholder = '对方地址，例如 192.168.1.5:8787';
  addr.autocomplete = 'off';
  addr.spellcheck = false;
  addr.value = localStorage.getItem('hortus-sync-host') || '';
  const code = el('input', 'sync-input sync-code-input');
  code.type = 'text';
  code.inputMode = 'numeric';
  code.maxLength = 6;
  code.placeholder = '对方的 6 位配对码';
  code.autocomplete = 'off';
  const go = el('button', 'btn fill-up-btn sync-go', '开始同步');
  go.type = 'button';
  go.addEventListener('click', () => runSync(addr, code, go));
  form.appendChild(addr);
  form.appendChild(code);
  form.appendChild(go);
  details.appendChild(form);
  box.appendChild(details);
  box.appendChild(el('div', 'sync-note', '双向合并节点树与正文；两边都改按更新时间新者胜，旧版留在 sync_backups；两边新建撞 id 会自动错开保留。' + '不同步密码 / 回收站 / 设置 / 附件。配对后回前台、编辑停顿 3 秒及定时自动检查（手机每 8 秒轻量比对，有改动立即同步）。'));
}
function render(box, st) {
  box.textContent = '';
  if (!st) {
    box.appendChild(el('div', 'sync-note', '同步服务状态读取失败'));
    return;
  }
  renderKv(box, st);
  renderActions(box, st);
  renderPairing(box, st);
  renderForm(box);
}
function scanQr() {
  const n = window.HortusNative;
  if (n && typeof n.scanQr === 'function') return n.scanQr();
  toast('当前设备不支持扫码，请展开「手动填写地址和配对码」');
}
function onScanResult(raw) {
  let data = null;
  try { data = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (e) { data = null; }
  if (!data) return;
  if (!data.ok) {
    if (data.error) toast(data.error);
    return;
  }
  const pair = G.settingsSyncQr && G.settingsSyncQr.parsePair(data.text);
  if (!pair) { toast('二维码不是 Hortus 同步码'); return; }
  localStorage.setItem('hortus-sync-host', pair.address);
  const box = document.querySelector('.sync-box');
  const addr = box && box.querySelector('.sync-addr');
  const code = box && box.querySelector('.sync-code-input');
  const btn = box && box.querySelector('.sync-go');
  if (!addr || !code || !btn) {
    toast('已识别同步码，请打开 设置 → 数据与备份 再点「开始同步」');
    return;
  }
  addr.value = pair.address;
  code.value = pair.code;
  toast('已识别电脑端同步码，开始同步…');
  runSync(addr, code, btn);
}
async function runSync(addrEl, codeEl, btn) {
  if (busy) return;
  const address = (addrEl.value || '').trim();
  const code = (codeEl.value || '').trim();
  if (!address) { toast('请填写对方地址'); addrEl.focus(); return; }
  if (!/^\d{6}$/.test(code)) { toast('请填写对方 6 位数字配对码'); codeEl.focus(); return; }
  busy = true;
  btn.disabled = true;
  btn.textContent = '同步中…';
  try {
    const res = await G.api.api.syncPull(address, code);
    localStorage.setItem('hortus-sync-host', address);
    const s = (res && res.stats) || {};
    toast(`同步完成 · 新增 ${s.added || 0} · 更新 ${s.updated || 0} · 删除 ${s.deleted || 0}` + (s.conflicts ? ` · 冲突取新 ${s.conflicts}` : ''));
    if (res && res.changed && G.app && G.app.flushEditor) {
      await G.app.flushEditor();
      if (G.app.refreshAfterSync) await G.app.refreshAfterSync();
      else if (G.app.reloadLibrary) await G.app.reloadLibrary();
    }
    if (G.settingsSyncAuto && G.settingsSyncAuto.onPaired) G.settingsSyncAuto.onPaired();
  } catch (err) {
    // 失败信息由 api.call 统一 toast（包含配对码错误 / 连不上等原因）
  } finally {
    busy = false;
    btn.disabled = false;
    btn.textContent = '开始同步';
    refresh(btn.closest('.settings'));
  }
}
function group_() {
  const wrap = group('手机 ↔ 电脑 互联同步', '同一 Wi-Fi 下直连 · 节点与正文双向合并');
  const box = el('div', 'sync-box');
  box.appendChild(el('div', 'sync-note', '正在读取本机同步状态…'));
  wrap.appendChild(box);
  load().then((data) => { if (box.isConnected) render(box, data); });
  wrap._syncBox = box;
  return wrap;
}
let wired = false;
function wireBus() {
  if (wired || !G.bus || !G.bus.bus) return;
  wired = true;
  G.bus.bus.on('sync:applied', async (payload) => {
    if (!payload || payload.source !== 'remote' || busy) return;
    /* 自动同步不再弹气泡打断输入；也不在对方推回时 flush / 重载编辑器，
       refreshAfterSync 会检测编辑态，只刷新树与统计并保留当前正文。 */
    try {
      if (G.app && G.app.refreshAfterSync) await G.app.refreshAfterSync();
      else if (G.app && G.app.reloadLibrary) await G.app.reloadLibrary();
    } catch (err) { /* 刷新失败留给下次打开 */ }
    const box = document.querySelector('.sync-box');
    if (box && box.isConnected) refresh(box.parentElement);
  });
}
wireBus();
G.settingsSync = { group: group_, refresh, onScanResult };
})(window.Garden);
