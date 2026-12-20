// 编辑器保存失败自动重试：失败只提示一次，2.5 秒后自动再写，成功后恢复干净状态。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const SRC = fs.readFileSync(path.join(__dirname, '..', 'web/js/components/editor.js'), 'utf8');
const tick = () => new Promise((r) => setTimeout(r, 0));

test('保存失败：只报一次 error，自动重试成功后清脏并报 saved', async () => {
  const timers = [];
  const status = [];
  let attempts = 0;
  const Garden = {
    ui: {
      debounce: (fn) => { fn.cancel = () => {}; return fn; },
      esc: (v) => String(v),
      toast: () => {},
    },
  };
  const win = {
    Garden,
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    addEventListener: () => {},
  };
  const ctx = {
    window: win, console,
    setTimeout(fn, ms) { timers.push({ fn, ms, cleared: false }); return timers.length; },
    clearTimeout(id) { if (timers[id - 1]) timers[id - 1].cleared = true; },
    Date,
  };
  vm.createContext(ctx);
  vm.runInContext(SRC, ctx);
  const Editor = win.Garden.editor.Editor;
  const ed = new Editor({
    bodyEl: {},
    onSave: async () => {
      attempts += 1;
      if (attempts === 1) throw new Error('timeout');
      return { ok: true };
    },
    onStatus: (s) => status.push(s),
  });
  ed.load(1, '');
  ed.draft = '测试内容';
  ed.dirty = true;
  assert.equal(await ed.flush(), false);
  assert.equal(ed.dirty, true, '失败后必须保持脏标记');
  assert.deepEqual(status, ['error'], '失败只提示一次');
  const retry = timers.find((t) => t.ms === 2500 && !t.cleared);
  assert.ok(retry, '应安排 2.5 秒自动重试');
  await retry.fn();
  await tick();
  assert.equal(attempts, 2);
  assert.equal(ed.dirty, false);
  assert.equal(ed.raw, '测试内容');
  assert.equal(status[status.length - 1], 'saved');
  assert.equal(ed._errorShown, false);

  // 连续失败不重复弹 error
  status.length = 0;
  ed.onSave = async () => { throw new Error('offline'); };
  ed.draft = '第二次'; ed.dirty = true;
  await ed.flush();
  const retry2 = timers.filter((t) => t.ms === 2500 && !t.cleared).pop();
  await retry2.fn();
  assert.deepEqual(status, ['error']);
});
