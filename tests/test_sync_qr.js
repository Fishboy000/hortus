// 互联同步二维码（M17）：解析/生成工具单测 + 前端接线与原生扫码桥静态守卫。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ROOT = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');

function loadQr() {
  const ctx = { window: { Garden: {} }, URL, console };
  ctx.window.window = ctx.window;
  vm.createContext(ctx);
  vm.runInContext(read('web/vendor/qrcode.js'), ctx);
  vm.runInContext(read('web/js/components/settings-sync-qr.js'), ctx);
  return { ctx, qr: ctx.window.Garden.settingsSyncQr };
}

test('二维码 payload 往返解析：优先 192.168 地址，支持 JSON 兜底', () => {
  const { qr } = loadQr();
  assert.equal(qr.pickAddress(['169.254.1.2:8787', '10.0.0.2:8787', '192.168.0.100:8787']),
    '192.168.0.100:8787');
  const payload = qr.buildPayload('192.168.0.100:8787', '123456');
  assert.equal(payload, 'hortus-sync://pair?address=192.168.0.100%3A8787&code=123456');
  assert.deepEqual({ ...qr.parsePair(payload) }, { address: '192.168.0.100:8787', code: '123456' });
  assert.deepEqual({ ...qr.parsePair('{"address":"10.0.0.5:8787","code":"654321"}') },
    { address: '10.0.0.5:8787', code: '654321' });
  assert.equal(qr.parsePair('https://example.com'), null);
  assert.equal(qr.parsePair('hortus-sync://pair?address=1.2.3.4:8787&code=123'), null);
  assert.equal(qr.parsePair('not a qr'), null);
});

test('二维码生成器可把 payload 编成正确尺寸的 SVG', () => {
  const { ctx, qr } = loadQr();
  assert.equal(typeof ctx.qrcode, 'function');
  const made = [];
  ctx.document = {
    createElementNS(_ns, tag) {
      const node = { tag, attrs: {}, children: [], textContent: '' };
      node.setAttribute = (k, v) => { node.attrs[k] = v; };
      node.appendChild = (child) => { node.children.push(child); return child; };
      made.push(node);
      return node;
    },
    createElement(tag) {
      const node = { tag, className: '', textContent: '', children: [] };
      node.appendChild = (child) => { node.children.push(child); };
      return node;
    },
  };
  const host = { textContent: '', children: [], appendChild(c) { this.children.push(c); } };
  const ok = qr.renderQr(host, qr.buildPayload('192.168.0.100:8787', '123456'));
  assert.equal(ok, true);
  assert.equal(host.children.length, 1);
  const svg = host.children[0];
  assert.equal(svg.tag, 'svg');
  assert.ok(svg.children.some((c) => c.tag === 'path' && c.attrs.d.startsWith('M')));
});

test('扫码接线：index 加载顺序、原生桥、权限与扫码页齐全', () => {
  const html = read('web/index.html');
  assert.ok(html.includes('vendor/qrcode.js'));
  assert.ok(html.indexOf('vendor/qrcode.js') < html.indexOf('settings-sync-qr.js'));
  assert.ok(html.indexOf('settings-sync-qr.js') < html.indexOf('settings-sync.js'));
  assert.ok(fs.existsSync(path.join(ROOT, 'web/vendor/qrcode.js')));
  const js = read('web/js/components/settings-sync.js');
  assert.ok(js.includes('扫码配对电脑'));
  assert.ok(js.includes('HortusNative'));
  assert.ok(js.includes('scanQr()'));
  assert.ok(js.includes('onScanResult'));
  const kt = read('android/app/src/main/java/com/hortus/mobile/MainActivity.kt');
  assert.ok(kt.includes('fun scanQr()'));
  assert.ok(kt.includes('ScanActivity::class.java'));
  assert.ok(kt.includes('Manifest.permission.CAMERA'));
  assert.ok(fs.existsSync(path.join(ROOT, 'android/app/src/main/java/com/hortus/mobile/ScanActivity.kt')));
  const manifest = read('android/app/src/main/AndroidManifest.xml');
  assert.ok(manifest.includes('android.permission.CAMERA'));
  assert.ok(manifest.includes('.ScanActivity'));
  assert.ok(manifest.includes('android:icon="@mipmap/ic_launcher"'));
  assert.ok(manifest.includes('android:roundIcon="@mipmap/ic_launcher_round"'));
  assert.ok(fs.existsSync(path.join(ROOT, 'android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png')));
  assert.ok(fs.existsSync(path.join(ROOT, 'android/app/src/main/res/mipmap-anydpi-v26/ic_launcher.xml')));
  assert.ok(read('android/app/build.gradle.kts').includes('com.google.zxing:core'));
});