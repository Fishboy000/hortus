window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 整库加密的前端入口：状态、密码对话框、单篇加密/解密。
   主密码只在这几个对话框里短暂存在，发完请求立刻丢弃；前端从不缓存口令或密钥。 */

const { api } = G.api;
const { el, toast } = G.ui;

let st = { configured: false, unlocked: false, encrypted_nodes: 0, min_password: 6 };
let opts = {};
let lastLocal = 0;

function state() {
  return { ...st };
}

function applyStatus(data) {
  if (!data) return;
  st = {
    configured: !!data.configured,
    unlocked: !!data.unlocked,
    encrypted_nodes: Number(data.encrypted_nodes) || 0,
    min_password: Number(data.min_password) || 6,
  };
}

async function refresh() {
  const data = await api.encryptionStatus();
  applyStatus(data);
  return state();
}

/* 本地动作已经知道结果，后端还会再推一次 encryption:changed；500ms 内只处理一次 */
function notifyLocal() {
  lastLocal = Date.now();
  if (opts.onChange) opts.onChange(state());
}

function onPush(data) {
  applyStatus(data);
  if (Date.now() - lastLocal < 500) return;
  if (opts.onChange) opts.onChange(state());
}

/* ---------------- 对话框 ---------------- */
function dialog(conf) {
  const parts = buildDialog(conf);
  const close = bindDialog(parts, conf);
  return { close, error: parts.errorEl };
}

function buildDialog(conf) {
  const mask = el('div', 'ctxdlg-mask');
  const form = document.createElement('form');
  form.className = 'ctxdlg enc-dlg';
  form.innerHTML = ''
    + '<div class="ctxdlg-head"><span></span>'
    + `<button type="button" class="ctxdlg-x" title="关闭（Esc）">${G.icons.html('close', 14)}</button></div>`
    + '<div class="ctxdlg-body"><div class="enc-fields"></div>'
    + '<div class="enc-error"></div><div class="enc-note"></div></div>'
    + '<div class="ctxdlg-foot"><span class="ctxdlg-hint"></span>'
    + '<button type="button" class="btn" data-cancel>取消</button>'
    + '<button type="submit" class="btn primary" data-ok></button></div>';

  form.querySelector('.ctxdlg-head span').textContent = conf.title || '';
  form.querySelector('[data-ok]').textContent = conf.okText || '确定';
  form.querySelector('.enc-note').textContent = conf.note || '';
  form.querySelector('.ctxdlg-hint').textContent = conf.hint || '';

  const fields = conf.fields || [];
  const box = form.querySelector('.enc-fields');
  const inputs = {};
  for (const field of fields) {
    const wrap = el('div', 'enc-field');
    const label = el('label', '', field.label);
    const input = document.createElement('input');
    input.type = 'password';
    input.name = field.name;
    input.autocomplete = field.autocomplete || 'current-password';
    input.placeholder = field.placeholder || '';
    label.htmlFor = input.id = `enc-${field.name}-${Math.random().toString(36).slice(2, 8)}`;
    wrap.append(label, input);
    box.appendChild(wrap);
    inputs[field.name] = input;
  }
  mask.appendChild(form);
  return {
    mask, form, inputs, fields,
    okBtn: form.querySelector('[data-ok]'),
    errorEl: form.querySelector('.enc-error'),
  };
}

function bindDialog(parts, conf) {
  const { mask, form, inputs, fields, okBtn, errorEl } = parts;
  let busy = false;
  let closed = false;

  function close() {
    if (closed) return;
    closed = true;
    mask.remove();
    document.removeEventListener('keydown', onEsc, true);
    if (conf.onClose) conf.onClose();
  }

  function onEsc(event) {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    close();
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (busy) return;
    const values = {};
    for (const [name, input] of Object.entries(inputs)) values[name] = input.value;
    busy = true;
    okBtn.disabled = true;
    errorEl.textContent = '';
    try {
      await conf.submit(values, close);
    } catch (err) {
      errorEl.textContent = (err && err.message) || '操作失败';
    } finally {
      busy = false;
      okBtn.disabled = false;
    }
  });

  mask.addEventListener('click', (event) => {
    if (event.target === mask) close();
  });
  form.querySelector('.ctxdlg-x').addEventListener('click', close);
  form.querySelector('[data-cancel]').addEventListener('click', close);
  document.addEventListener('keydown', onEsc, true);
  document.body.appendChild(mask);
  const first = fields.length ? inputs[fields[0].name] : null;
  if (first) setTimeout(() => first.focus(), 30);
  return close;
}

/* 统一包装：对话框成功时 resolved=true，取消/关闭时 false */
function ask(conf) {
  return new Promise((resolve) => {
    let done = false;
    const finish = (value) => {
      if (done) return;
      done = true;
      resolve(value);
    };
    dialog({
      ...conf,
      submit: (values, close) => conf.submit(values).then(() => {
        finish(true);
        close();
      }),
      onClose: () => finish(false),
    });
  });
}

/* ---------------- 主密码 ---------------- */
async function promptSetup() {
  return ask({
    title: '设置主密码',
    okText: '设置',
    note: '忘记无法恢复正文',
    fields: [
      { name: 'pw', label: '主密码', placeholder: `至少 ${st.min_password} 位`, autocomplete: 'new-password' },
      { name: 'pw2', label: '确认主密码', autocomplete: 'new-password' },
    ],
    async submit(values) {
      const pw = values.pw || '';
      if (pw.length < st.min_password) throw new Error(`主密码至少 ${st.min_password} 位`);
      if (pw !== values.pw2) throw new Error('两次输入不一致');
      const data = await api.encryptionSetup(pw).catch((err) => {
        if (err && err.code === 'ENCRYPTION_CONFIGURED') {
          throw new Error('主密码已设置，请直接解锁');
        }
        throw err;
      });
      applyStatus(data);
      toast('主密码已设置');
      notifyLocal();
    },
  });
}

async function promptUnlock() {
  return ask({
    title: '解锁加密笔记',
    okText: '解锁',
    note: '',
    fields: [
      { name: 'pw', label: '主密码' },
    ],
    async submit(values) {
      const data = await api.encryptionUnlock(values.pw || '');
      applyStatus(data);
      toast('已解锁');
      notifyLocal();
    },
  });
}

async function promptChange() {
  if (!st.configured) return toast('还没有设置主密码');
  return ask({
    title: '修改主密码',
    okText: '修改',
    note: '',
    fields: [
      { name: 'old', label: '当前主密码' },
      { name: 'pw', label: '新主密码', placeholder: `至少 ${st.min_password} 位`, autocomplete: 'new-password' },
      { name: 'pw2', label: '确认新主密码', autocomplete: 'new-password' },
    ],
    async submit(values) {
      const pw = values.pw || '';
      if (pw.length < st.min_password) throw new Error(`主密码至少 ${st.min_password} 位`);
      if (pw !== values.pw2) throw new Error('两次输入不一致');
      const data = await api.encryptionChange(values.old || '', pw);
      applyStatus(data);
      toast('主密码已更换');
      notifyLocal();
    },
  });
}

/* 需要密钥的动作统一走这里：没设置就引导设置，设置了但锁着就解锁 */
async function ensureUnlocked() {
  await refresh();
  if (!st.configured) return promptSetup();
  if (st.unlocked) return true;
  return promptUnlock();
}

/* ---------------- 单篇加密 / 解密 / 锁定 ---------------- */
async function toggleNode(node) {
  if (!node) return;
  if (G.app && G.app.flushEditor) {
    const ok = await G.app.flushEditor();
    if (!ok) return;                               // 未保存的草稿先别动，避免加解密读到旧正文
  }
  if (!(await ensureUnlocked())) return;
  const id = Number(node.id);
  try {
    const res = node.is_encrypted
      ? await api.encryptionDecryptNode(id)
      : await api.encryptionEncryptNode(id);
    if (res && res.changed === false) {
      toast(node.is_encrypted ? '这篇已经是明文' : '这篇已经加密');
    } else {
      toast(node.is_encrypted ? '已解密' : '已加密');
    }
    await refresh();
    notifyLocal();
  } catch (err) {
    /* api.call 已经 toast 过后端消息，这里只需要保持现状 */
  }
}

async function lockNow() {
  if (!st.unlocked) return toast('加密内容当前未解锁');
  if (G.app && G.app.flushEditor) {
    const ok = await G.app.flushEditor();   // 锁定后防抖保存会被拒，先把手里的草稿落盘
    if (!ok) return;
  }
  const data = await api.encryptionLock().catch(() => null);
  if (!data) return;
  applyStatus(data);
  toast('已锁定加密笔记');
  notifyLocal();
}

function init(options) {
  opts = options || {};
  G.bus.bus.on('encryption:changed', onPush);
  return refresh();
}

G.encryption = {
  init, state, refresh, ensureUnlocked, promptSetup, promptUnlock, promptChange,
  toggleNode, lockNow,
};
})(window.Garden);
