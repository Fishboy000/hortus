/* 首帧底色脚本（http_preview.py::_BOOT_THEME）的行为验证。
 *
 * 静态断言只能证明「脚本排在 <link> 前面」，证明不了它**真把颜色设对了**。
 * 这里把那段内联脚本从 Python 侧原样取出来，在 vm + 最小 DOM stub 里跑一遍：
 * dark 设 #151a20、light 设 #f7f8fa（默认主题包「峡湾」）、读不到偏好按默认 light（与 app-shell 一致，
 * **不跟随系统**）、存储被禁时不崩、DOMContentLoaded 后让位给 CSS。
 *
 * 用法：node tools/_boottheme.js；可用 PYTHON 覆盖 Python 可执行文件。
 */
'use strict';

const { execFileSync } = require('child_process');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
const PY = process.env.PYTHON || 'python';

let failed = 0;
function ok(name, cond, extra) {
  if (cond) console.log('ok   ' + name);
  else { failed += 1; console.log('FAIL ' + name + (extra ? '  → ' + extra : '')); }
}

/* 走 base64：Windows 下 print 中文会撞上控制台编码，注释乱码不影响执行，但没必要冒险 */
const b64 = execFileSync(PY, ['-c',
  'import sys,base64;sys.path.insert(0,".");'
  + 'from app.platform.http_preview import _BOOT_THEME as b;'
  + 'print(base64.b64encode(b.encode()).decode())',
], { cwd: ROOT, encoding: 'utf8' }).trim();
const raw = Buffer.from(b64, 'base64').toString('utf8');
const code = raw.replace(/^\s*<script>/, '').replace(/<\/script>\s*$/, '');

ok('取到了内联脚本（含 dg-theme 读取）', code.includes('dg-theme'), code.slice(0, 60));
ok('脚本不含未替换的占位符', !/__DARK__|__LIGHT__/.test(code));

function run(store, opts) {
  const throwOnRead = !!(opts && opts.throwOnRead);
  const root = {
    attrs: {},
    style: {},
    setAttribute(k, v) { this.attrs[k] = v; },
  };
  let onReady = null;
  const sandbox = {
    document: {
      documentElement: root,
      addEventListener(type, fn) { if (type === 'DOMContentLoaded') onReady = fn; },
    },
    localStorage: {
      getItem(k) {
        if (throwOnRead) throw new Error('blocked');
        return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null;
      },
    },
    // 故意一律报 dark：证明主题**不跟随系统**（应用默认 scoped 到 light）
    matchMedia: () => ({ matches: true }),
  };
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox);
  return { root, fireReady: () => { if (onReady) onReady(); } };
}

const dark = run({ 'dg-theme': 'dark' });
ok('dark：根底色是 --bg dark', dark.root.style.backgroundColor === '#151a20',
  dark.root.style.backgroundColor);
ok('dark：data-theme 落在根节点', dark.root.attrs['data-theme'] === 'dark',
  dark.root.attrs['data-theme']);
ok('dark：color-scheme 跟着走（滚动条不会白）', dark.root.style.colorScheme === 'dark',
  dark.root.style.colorScheme);
dark.fireReady();
ok('dark：DOMContentLoaded 后让位给 CSS', dark.root.style.backgroundColor === '',
  dark.root.style.backgroundColor);

const light = run({ 'dg-theme': 'light' });
ok('light：根底色是 --bg light', light.root.style.backgroundColor === '#f7f8fa',
  light.root.style.backgroundColor);

const empty = run({});
ok('无偏好：默认 light（与 app-shell 一致，不跟系统）',
  empty.root.style.backgroundColor === '#f7f8fa' && empty.root.attrs['data-theme'] === 'light',
  JSON.stringify(empty.root.style));

const weird = run({ 'dg-theme': 'auto' });
ok('未知主题值：退回 light，不把属性设成 auto',
  weird.root.attrs['data-theme'] === 'light', weird.root.attrs['data-theme']);

const blocked = run({}, { throwOnRead: true });
ok('存储被禁（隐私模式）：不抛异常，按默认 light',
  blocked.root.style.backgroundColor === '#f7f8fa',
  blocked.root.style.backgroundColor);

console.log(failed === 0 ? '\n全部断言通过' : `\n${failed} 条失败`);
process.exit(failed === 0 ? 0 : 1);
