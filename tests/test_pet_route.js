/* 桌宠能力域路由的 Node 级回归：不启 WebView，只验「这句话归谁 + 交接会不会被拦住」。
   跑法：node tests/test_pet_route.js */
'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

function boot() {
  const window = { Garden: {} };
  const context = { window, console, setTimeout };
  vm.createContext(context);
  const root = path.join(__dirname, '..', 'web', 'js', 'components');
  for (const file of ['pet-self-loose.js', 'pet-self.js', 'pet-route.js']) {
    vm.runInContext(fs.readFileSync(path.join(root, file), 'utf8'), context);
  }
  return window.Garden;
}

async function main() {
  const G = boot();
  const calls = { size: 0, run: [], dispatch: [], settings: 0, theme: 0, close: 0, volume: [] };
  const prefs = { size: 100 };
  G.pet = {
    prefs: {
      get: () => ({ size: prefs.size }),
      set: (patch) => {
        Object.assign(prefs, patch);
        if (patch.size != null) calls.size = patch.size;
        return Promise.resolve();
      },
    },
  };
  G.petcaps = {
    music: {
      suspended: () => false,
      EXEC: {
        'music.play': () => ({ ok: true, text: '放歌' }),
        'music.next': () => ({ ok: true, text: '下一首' }),
        'music.close': () => { calls.close += 1; return { ok: true, text: '关掉' }; },
        'music.volume': (v) => { calls.volume.push(v); return { ok: true, text: '音量 ' + v }; },
      },
    },
  };
  G.petorder = {
    dispatch(op, arg) { calls.dispatch.push([op, arg]); return { ok: true, text: op }; },
  };
  G.settings = { open() { calls.settings += 1; } };
  G.themepanel = { open() { calls.theme += 1; } };

  assert.strictEqual(G.petroute.of('变到最大').id, 'self');
  assert.strictEqual(G.petroute.of('切换桌宠尺寸').id, 'self');
  assert.strictEqual(G.petroute.of('音量调到最大').id, 'music');
  assert.strictEqual(G.petroute.of('播放音乐').id, 'music');
  assert.strictEqual(G.petroute.of('换个背景').id, 'theme');
  assert.strictEqual(G.petroute.of('打开设置').id, 'ui');
  assert.strictEqual(G.petroute.of('字体大小调大').id, 'ui');
  assert.strictEqual(G.petroute.of('总结这篇笔记'), null);
  assert.strictEqual(G.petroute.of('删除这篇笔记'), null);

  const params = {};
  G.petroute.decorate('变到最大', params);
  assert.strictEqual(params.local_only, true);
  assert.strictEqual(params.self, true);

  const audioParams = { self: true };
  G.petroute.decorate('音量调到最大', audioParams);
  assert.strictEqual(audioParams.local_only, true);
  assert.strictEqual(audioParams.self, false, '音量句不能被当成桌宠尺寸');

  let said = '';
  assert.strictEqual(G.petroute.handleHandoff('变到最大', (text) => { said = text; }), true);
  await new Promise((r) => setTimeout(r, 0));
  assert.strictEqual(calls.size, 150);
  assert.ok(said.includes('150'));

  assert.strictEqual(G.petroute.handleHandoff('总结这篇笔记', () => {
    throw new Error('数据活不该在这里被拦');
  }), false);

  G.petroute.handleHandoff('换个背景', () => {});
  await new Promise((r) => setTimeout(r, 0));
  assert.strictEqual(calls.theme, 1);

  G.petroute.handleHandoff('关掉音乐', () => {});
  await new Promise((r) => setTimeout(r, 0));
  assert.strictEqual(calls.close, 1, '关掉音乐不能走成播放');

  G.petroute.handleHandoff('声音小一点', () => {});
  await new Promise((r) => setTimeout(r, 0));
  assert.deepStrictEqual(calls.volume, ['down'], '小一点是降一档，不是静音');

  const maxRule = G.petselfloose.RULES.find((rule) => rule.re.test('变到最大'));
  assert.strictEqual(maxRule.pick(['变到最大']), '最大');
  const soundRule = G.petselfloose.RULES.find((rule) => rule.re.test('音量调到最大'));
  assert.strictEqual(soundRule, undefined, '音量极值不能被自身尺寸规则抢走');

  console.log('pet-route passed');
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
