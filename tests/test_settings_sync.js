// 手机 ↔ 电脑互联同步：前端接线静态守卫（接口 / 面板 / 推送刷新 / 手机端布局）。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ROOT = path.resolve(__dirname, '..');
const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');

test('同步 API 与脚本样式接线齐全', () => {
  const api = read('web/js/api.js');
  for (const name of ['syncStatus', 'syncEnable', 'syncNewCode', 'syncPull']) {
    assert.ok(api.includes(name + ':'), 'api.js 缺少 ' + name);
  }
  const html = read('web/index.html');
  assert.ok(html.includes('css/settings-sync.css'));
  assert.ok(html.indexOf('settings-sync.js') < html.indexOf('settings-data.js'));
  assert.ok(read('web/js/components/settings-data.js').includes('G.settingsSync.group()'));
});

test('同步面板：输入校验、状态刷新与收到远端写回后自动重载', () => {
  const js = read('web/js/components/settings-sync.js');
  assert.ok(js.includes("!/^\\d{6}$/.test(code)"));
  assert.ok(js.includes("bus.on('sync:applied'"));
  assert.ok(js.includes('G.app.reloadLibrary'));
  assert.ok(js.includes("localStorage.setItem('hortus-sync-host'"));
  assert.ok(!js.includes('已收到对方同步的数据'), '自动同步不应弹气泡打断编辑');
  const app = read('web/js/app.js');
  assert.ok(app.includes('editorBusy()'));
  assert.ok(app.includes('!keepEditor'), '正在编辑时不能 reload 正文编辑器');
  assert.ok(read('web/js/store.js').includes('function clearContents(keepId)'));
});

test('手机端同步表单纵向铺满且规则限定 mobile 宿主', () => {
  const css = read('web/css/mobile-panels.css');
  assert.ok(css.includes('html[data-host="mobile"] .settings .set-pane[data-pane="data"] .sync-form { flex-direction: column; }'));
  assert.ok(css.includes('html[data-host="mobile"] .settings .set-pane[data-pane="data"] .sync-form .sync-go { width: 100%; }'));
});
