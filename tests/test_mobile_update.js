/* 手机端「设置 → 关于 → 检查更新」与 App 内更新前端逻辑（web/js/components/update-check.js）：
   检查三态、立即更新进度条 / 安装阶段提示、旧壳回退浏览器下载。没有真浏览器，用最小假 DOM 跑。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const UPDATE_SRC = fs.readFileSync(path.join(ROOT, 'web/js/components/update-check.js'), 'utf8');
const ABOUT_SRC = fs.readFileSync(path.join(ROOT, 'web/js/components/settings-about.js'), 'utf8');

/* ---------------- 最小假 DOM（只够 update-check.js 挂载与点击） ---------------- */
function makeClassList(el) {
  const set = () => new Set(el.className.split(/\s+/).filter(Boolean));
  const write = (s) => { el.className = Array.from(s).join(' '); };
  return {
    contains: (c) => set().has(c),
    add: (c) => { const s = set(); s.add(c); write(s); },
    remove: (c) => { const s = set(); s.delete(c); write(s); },
  };
}

function makeEl(tag) {
  const el = {
    tagName: tag.toUpperCase(),
    children: [],
    parentNode: null,
    dataset: {},
    attrs: {},
    id: '',
    className: '',
    innerHTML: '',
    type: '',
    style: {},
    textContent: '',
    hidden: false,
    disabled: false,
    value: '',
    placeholder: '',
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    addEventListener(t, fn) { (this._on = this._on || {})[t] = (this._on[t] || []).concat(fn); },
    fire(t) { ((this._on || {})[t] || []).forEach((fn) => fn({ target: this })); },
    focus() { this.focused = true; },
  };
  el.classList = makeClassList(el);
  return el;
}

function makeUpdateEnv(opts = {}) {
  const document = {
    createElement: (tag) => {
      const e = makeEl(tag);
      e._on = {};
      e.addEventListener = (t, fn) => { (e._on[t] = e._on[t] || []).push(fn); };
      e.fire = (t) => (e._on[t] || []).forEach((fn) => fn({ target: e }));
      return e;
    },
  };
  const calls = [];
  const st = { url: opts.url !== undefined ? opts.url : 'https://example.com/latest.json' };
  const window = { Garden: { ui: { el: (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  } } } };
  if (opts.native !== false) {
    window.HortusNative = {
      updateUrl: () => st.url,
      setUpdateUrl: (u) => { st.url = u; calls.push(['setUrl', u]); },
      checkUpdate: () => calls.push(['check']),
      openUrl: (u) => { calls.push(['open', u]); return opts.openOk !== false; },
      downloadAndInstall: opts.noInApp ? undefined : (u, c) => { calls.push(['install', u, c]); return true; },
      versionName: () => '0.2.1',
      versionCode: () => 3,
    };
  }
  vm.runInNewContext(UPDATE_SRC, { window, document, console });
  const host = document.createElement('div');
  return { G: window.Garden, host, calls, st, document };
}

function findClass(node, cls) {
  if (node.className && node.className.split(/\s+/).includes(cls)) return node;
  for (const c of node.children) {
    const hit = findClass(c, cls);
    if (hit) return hit;
  }
  return null;
}

function collectText(node) {
  let out = node.textContent || '';
  for (const c of node.children) out += collectText(c);
  return out;
}

function mountUpdate(opts) {
  const env = makeUpdateEnv(opts);
  env.G.update.mount(env.host);
  const wrap = env.host.children[0];
  return Object.assign(env, {
    wrap,
    input: findClass(wrap, 'upd-url'),
    btn: findClass(wrap, 'upd-check'),
    result: findClass(wrap, 'upd-result'),
  });
}

test('检查更新：桌面浏览器没有原生桥 → 不挂 UI，调用不炸', () => {
  const env = makeUpdateEnv({ native: false });
  env.G.update.mount(env.host);
  assert.equal(env.host.children.length, 0);
  env.G.update.check();
  env.G.update.onResult('{"status":"latest"}');
  assert.equal(env.G.update.openDownload('https://example.com/a.apk'), false);
});

test('检查更新：空地址 / 非 http 地址只提示不发请求；合法地址记住并调原生，检查中不重入', () => {
  const env = mountUpdate({ url: '' });
  assert.ok(env.input && env.btn && env.result.hidden === true);
  assert.equal(env.input.value, '');

  env.btn.fire('click');
  assert.ok(env.result.className.includes('is-error'));
  assert.ok(collectText(env.result).includes('先填更新地址'));
  assert.equal(env.input.focused, true);
  assert.equal(env.calls.filter((c) => c[0] === 'check').length, 0);

  env.input.value = 'ftp://example.com/latest.json';
  env.btn.fire('click');
  assert.ok(collectText(env.result).includes('http:// 或 https://'));
  assert.equal(env.calls.filter((c) => c[0] === 'check').length, 0);

  env.input.value = '  https://example.com/latest.json  ';
  env.input.fire('change');
  assert.deepEqual(env.calls[env.calls.length - 1], ['setUrl', 'https://example.com/latest.json']);

  env.btn.fire('click');
  assert.deepEqual(env.calls[env.calls.length - 1], ['check']);
  assert.equal(env.btn.disabled, true);
  assert.equal(env.btn.textContent, '检查中…');
  assert.ok(env.result.className.includes('is-info'));

  env.btn.fire('click');                       // 检查中再点：不重入
  assert.equal(env.calls.filter((c) => c[0] === 'check').length, 1);
});

test('检查更新：onResult 三态——有新版给「立即更新」+ 浏览器兜底 / 已是最新 / 错误原样展示', () => {
  const env = mountUpdate({ url: 'https://example.com/latest.json' });
  env.btn.fire('click');

  env.G.update.onResult(JSON.stringify({
    status: 'new', current: '0.2.1', currentCode: 3, versionCode: 4, versionName: '0.2.2',
    url: 'https://example.com/hortus-0.2.2-arm64-v8a.apk', size: 20600000, notes: '修复白板保存\n新增检查更新',
  }));
  assert.equal(env.btn.disabled, false);
  assert.equal(env.btn.textContent, '检查更新');
  assert.ok(env.result.className.includes('is-new'));
  const text = collectText(env.result);
  assert.ok(text.includes('发现新版本 v0.2.2（版本码 4）'));
  assert.ok(text.includes('当前 v0.2.1（版本码 3）'));
  assert.ok(text.includes('19.6 MB'));
  assert.ok(text.includes('修复白板保存'));
  const dl = findClass(env.result, 'upd-dl');
  assert.ok(dl, '有新版应给「立即更新」按钮');
  assert.equal(dl.textContent, '立即更新');
  dl.fire('click');
  assert.deepEqual(env.calls[env.calls.length - 1],
    ['install', 'https://example.com/hortus-0.2.2-arm64-v8a.apk', 4]);
  assert.equal(env.calls.filter((c) => c[0] === 'open').length, 0);
  const alt = findClass(env.result, 'upd-alt');
  assert.ok(alt, '还要留「用浏览器下载」兜底');
  alt.fire('click');
  assert.deepEqual(env.calls[env.calls.length - 1],
    ['open', 'https://example.com/hortus-0.2.2-arm64-v8a.apk']);

  env.G.update.onResult(JSON.stringify({ status: 'latest', current: '0.2.1', currentCode: 3, versionCode: 3, versionName: '0.2.1' }));
  assert.ok(env.result.className.includes('is-ok'));
  assert.ok(collectText(env.result).includes('已是最新版本'));

  env.G.update.onResult(JSON.stringify({ status: 'error', message: '连不上更新地址：timeout' }));
  assert.ok(env.result.className.includes('is-error'));
  assert.ok(collectText(env.result).includes('连不上更新地址：timeout'));

  env.G.update.onResult('not-json');
  assert.ok(collectText(env.result).includes('看不懂'));
});

test('检查更新：立即更新走 App 内下载进度与安装阶段提示；旧壳没有 downloadAndInstall 时退回浏览器下载', () => {
  const env = mountUpdate({ url: 'https://example.com/latest.json' });
  env.G.update.onResult(JSON.stringify({
    status: 'new', current: '0.2.3', currentCode: 5, versionCode: 6, versionName: '0.2.4',
    url: 'https://example.com/a.apk', size: 20600000, notes: 'x',
  }));
  const dl = findClass(env.result, 'upd-dl');
  const label = findClass(env.result, 'upd-progress-text');
  const bar = findClass(env.result, 'upd-progress-fill');
  assert.ok(label && bar && label.textContent === '');
  dl.fire('click');
  assert.equal(dl.disabled, true);
  assert.ok(label.textContent.includes('正在连接下载'));
  assert.deepEqual(env.calls[env.calls.length - 1],
    ['install', 'https://example.com/a.apk', 6]);

  env.G.update.onProgress(5242880, 20971520);
  assert.equal(bar.style.width, '25%');
  assert.ok(label.textContent.includes('25%'));
  assert.ok(dl.textContent.includes('25%'));
  env.G.update.onProgress(1048576, 0);
  assert.ok(label.textContent.includes('正在下载 1.0 MB'));

  env.G.update.onInstallState('permission', '去系统设置里允许安装应用');
  assert.ok(label.className.includes('is-warn'));
  assert.ok(label.textContent.includes('允许安装应用'));
  assert.equal(dl.disabled, true);
  assert.equal(dl.textContent, '等待授权…');

  env.G.update.onInstallState('need_permission', '还没开权限');
  assert.equal(dl.disabled, false);
  assert.equal(dl.textContent, '立即更新');

  dl.fire('click');                              // 再次点：重新走 App 内安装
  assert.equal(env.calls.filter((c) => c[0] === 'install').length, 2);
  env.G.update.onInstallState('installer', '已打开系统安装页');
  assert.equal(bar.style.width, '100%');
  assert.ok(label.textContent.includes('系统安装页'));
  assert.equal(dl.disabled, false);
  assert.equal(dl.textContent, '再次更新');

  dl.fire('click');
  env.G.update.onInstallState('error', '更新失败：HTTP 404');
  assert.ok(label.className.includes('is-error'));
  assert.ok(label.textContent.includes('HTTP 404'));
  assert.equal(dl.disabled, false);
  assert.equal(dl.textContent, '立即更新');

  // 旧壳（无 downloadAndInstall）：主按钮退回「打开下载链接」走 openUrl
  const old = mountUpdate({ url: 'https://example.com/latest.json', noInApp: true });
  old.G.update.onResult(JSON.stringify({
    status: 'new', current: '0.2.3', currentCode: 5, versionCode: 6, versionName: '0.2.4',
    url: 'https://example.com/a.apk', size: 100,
  }));
  const oldDl = findClass(old.result, 'upd-dl');
  assert.equal(oldDl.textContent, '打开下载链接');
  assert.equal(findClass(old.result, 'upd-alt'), null);
  oldDl.fire('click');
  assert.deepEqual(old.calls[old.calls.length - 1], ['open', 'https://example.com/a.apk']);
});

test('检查更新：下载链接打不开时把地址亮出来让人手动复制；settings-about 接入且 index.html 已引入脚本', () => {
  const env = mountUpdate({ url: 'https://example.com/latest.json', openOk: false });
  assert.equal(env.G.update.openDownload('https://example.com/a.apk'), false);
  assert.ok(collectText(env.result).includes('https://example.com/a.apk'));

  assert.ok(ABOUT_SRC.includes('G.update.mount(host)'));
  assert.ok(ABOUT_SRC.includes('window.HortusNative'));
  const html = fs.readFileSync(path.join(ROOT, 'web/index.html'), 'utf8');
  assert.ok(html.includes('js/components/update-check.js'));
  assert.ok(html.indexOf('js/components/update-check.js') > html.indexOf('js/components/settings-about.js'));
});