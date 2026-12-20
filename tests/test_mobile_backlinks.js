/* 手机端右侧双链抽屉（M25，接替 M23 挤压式窄栏）+ 桌面右栏原设计守卫。
   静态断言 HTML/CSS/JS 接线，vm 假 DOM 跑 rightpanel.loadPrefs / rpcollapse.settlePanel。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const read = (p) => fs.readFileSync(path.join(ROOT, p), 'utf8');
const HTML = read('web/index.html');
const TOKENS = read('web/css/tokens.css');
const RIGHT = read('web/css/rightpanel.css');
const CONTENT = read('web/css/content.css');
const MOBILE = read('web/css/mobile.css');
const PANELS = read('web/css/mobile-panels.css');
const RIGHTPANEL_JS = read('web/js/components/rightpanel.js');
const RPCOLLAPSE_JS = read('web/js/components/rpcollapse.js');
const MOBILE_RPANEL_JS = read('web/js/components/mobile-rpanel.js');
const MOBILE_JS = read('web/js/mobile.js');
const APPBIND_JS = read('web/js/app-bind.js');

function makeClassList(initial = '') {
  let set = new Set(String(initial).split(/\s+/).filter(Boolean));
  return {
    add(c) { set.add(c); },
    remove(c) { set.delete(c); },
    contains(c) { return set.has(c); },
    toggle(c, on) {
      const want = on === undefined ? !set.has(c) : !!on;
      if (want) set.add(c); else set.delete(c);
      return want;
    },
  };
}

function makeEl(initial = '') {
  return {
    style: {},
    offsetWidth: 0,
    classList: makeClassList(initial),
    attrs: {},
    title: '',
    dataset: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] === undefined ? null : this.attrs[k]; },
  };
}

test('桌面右栏原设计未被手机改动（152px / DOM 顺序 / 无标题栏双链按钮 / 默认收起）', () => {
  assert.match(TOKENS, /--rp-w:\s*152px\s*;/);
  assert.doesNotMatch(HTML, /rpNoteBtn/);
  assert.doesNotMatch(CONTENT, /\.rp-head-btn/);
  assert.doesNotMatch(RIGHTPANEL_JS, /paintNoteBtn|dg-rp-v2/);
  const body = HTML.slice(HTML.indexOf('id="rpBody"'), HTML.indexOf('id="rpBody"') + 1400);
  const iToc = body.indexOf('tocSection');
  const iBl = body.indexOf('blSection');
  const iOl = body.indexOf('olSection');
  assert.ok(iToc > 0 && iBl > iToc && iOl > iBl, 'DOM 顺序应保持 大纲 → 反链 → 引用');
  assert.match(RIGHT, /\.rp-rail\s*\{[^}]*width:\s*28px/);
  assert.doesNotMatch(MOBILE, /\.right-panel\s*\{[^}]*display\s*:\s*none\s*!important/);
});

test('手机端右栏改为右缘跟手抽屉：fixed 遮罩 + transform 滑入 / 右划收起', () => {
  // 标题栏「反链」按钮保留为备用入口，桌面隐藏
  assert.match(HTML, /<button class="rp-mobile-btn" id="rpMobileBtn"[^>]*aria-expanded="false"[^>]*>[\s\S]*?<span>反链<\/span>/);
  assert.match(CONTENT, /\.rp-mobile-btn\s*\{\s*display:\s*none/);
  assert.match(HTML, /components\/mobile-rpanel\.js/);
  // 抽屉容器：接管初始 inline display:none，固定贴右缘全高，同左树抽屉宽 --drawer-w
  assert.match(PANELS, /html\[data-host="mobile"\] \.right-panel\s*\{[^}]*display:\s*flex\s*!important/);
  assert.match(PANELS, /html\[data-host="mobile"\] \.right-panel\s*\{[^}]*position:\s*fixed/);
  assert.match(PANELS, /html\[data-host="mobile"\] \.right-panel\s*\{[^}]*right:\s*0/);
  assert.match(PANELS, /html\[data-host="mobile"\] \.right-panel\s*\{[^}]*width:\s*var\(--drawer-w\)/);
  assert.match(PANELS, /html\[data-host="mobile"\] \.right-panel\s*\{[^}]*transform:\s*translateX\(100%\)/);
  assert.match(PANELS, /html\[data-host="mobile"\] \.right-panel\s*\{[^}]*visibility:\s*hidden/);
  assert.match(PANELS, /\.mrpanel-open \.right-panel\s*\{[^}]*transform:\s*none[^}]*visibility:\s*visible/);
  assert.match(PANELS, /\.mrpanel-drag \.right-panel,\s*[\s\S]{0,80}\.mrpanel-mask\s*\{[^}]*transition:\s*none/);
  assert.match(PANELS, /\.mrpanel-mask\s*\{[^}]*position:\s*fixed[^}]*inset:\s*0[^}]*opacity:\s*0[^}]*pointer-events:\s*none/);
  assert.match(PANELS, /\.mrpanel-open \.mrpanel-mask\s*\{[^}]*opacity:\s*1[^}]*pointer-events:\s*auto/);
  // 收起时不再 display:none 主体：跟手滑入时内容不能是空的
  assert.match(PANELS, /\.right-panel\.collapsed \.rp-body\s*\{\s*display:\s*flex/);
  assert.match(PANELS, /\.right-panel \.rp-body\s*\{[^}]*flex:\s*1 1 auto[^}]*width:\s*auto[^}]*min-width:\s*0/);
  // 不再有 M23 挤压式窄栏与展开时改头部两行
  assert.doesNotMatch(PANELS, /--rp-w:\s*clamp\(112px/);
  assert.doesNotMatch(PANELS, /\.mrpanel-open \.chead-row/);
  assert.doesNotMatch(PANELS, /\.right-panel\.collapsed\s*\{\s*display:\s*none/);
  // 视觉顺序与桌面一致：大纲 → 反链 → 引用
  assert.match(PANELS, /#tocSection\s*\{\s*order:\s*1/);
  assert.match(PANELS, /#blSection\s*\{\s*order:\s*2/);
  assert.match(PANELS, /#olSection\s*\{\s*order:\s*3/);
});

test('右缘跟手手势接线：热区 / 单指 / 竖向让路 / 落点阈值 / 遮罩与返回键', () => {
  assert.match(MOBILE_RPANEL_JS, /const EDGE = 24;/);
  assert.match(MOBILE_RPANEL_JS, /p\.x < window\.innerWidth - EDGE/);
  assert.match(MOBILE_RPANEL_JS, /panel\.contains\(event\.target\)/);
  assert.match(MOBILE_RPANEL_JS, /event\.touches\.length !== 1/);
  assert.match(MOBILE_RPANEL_JS, /Math\.abs\(dy\) > Math\.abs\(dx\)/);
  assert.match(MOBILE_RPANEL_JS, /classList\.add\('mrpanel-drag'\)/);
  assert.match(MOBILE_RPANEL_JS, /setPanelCollapsed\(!open\)/);
  assert.match(MOBILE_RPANEL_JS, /-st\.dx > st\.w \* 0\.32 \|\| st\.vx < -0\.35/);
  assert.match(MOBILE_RPANEL_JS, /!\(st\.dx > st\.w \* 0\.28 \|\| st\.vx > 0\.35\)/);
  assert.match(MOBILE_RPANEL_JS, /#mrpanelMask/);
  assert.match(MOBILE_RPANEL_JS, /#rightPanel \.bl-item, #rightPanel \.rp-item:not\(\.rp-more\)/);
  assert.match(MOBILE_RPANEL_JS, /touchcancel/);
  // rpcollapse 手机分支不走 inlineanim.slideX；togglePanel / 手势统一走 foldPanel 与 setPanelCollapsed
  assert.match(RPCOLLAPSE_JS, /if \(isMobileHost\(\)\)\s*\{[\s\S]{0,260}panel\.classList\.toggle\('collapsed', collapsed\)/);
  assert.match(RIGHTPANEL_JS, /function setPanelCollapsed\(collapsed\)/);
  assert.match(RIGHTPANEL_JS, /G\.rightpanel = \{[^}]*setPanelCollapsed/);
  assert.match(APPBIND_JS, /rpMobileBtn[\s\S]{0,180}rightpanel\.togglePanel\(\)/);
  // 左右抽屉互斥 + 安卓返回键先收右侧抽屉
  assert.match(MOBILE_JS, /classList\.contains\('mrpanel-open'\)[\s\S]{0,120}classList\.contains\('mrpanel-drag'\)/);
  assert.match(MOBILE_JS, /function handleBack\(\)\s*\{\s*if \(G\.mobileRpanel[\s\S]{0,160}G\.mobileRpanel\.close\(\)/);
  // 新模块与 mobile.js 都要在 400 行红线内
  assert.ok(MOBILE_RPANEL_JS.split('\n').length <= 220, 'mobile-rpanel.js 应保持短小');
  assert.ok(MOBILE_JS.split('\n').length <= 400, 'mobile.js 仍须在 400 行红线内');
});

function loadRightpanel(host, stored = {}) {
  const els = {
    rpBody: makeEl('rp-body'),
    tocSection: makeEl('rp-section'),
    blSection: makeEl('rp-section'),
    olSection: makeEl('rp-section'),
  };
  const calls = { panel: [], sections: [] };
  const G = {
    api: {}, store: { get: () => ({}) }, ui: { on() {}, clear() {}, el() {}, failCard() {}, toast() {} },
    persist: {
      readStr: (k) => (stored[k] === undefined ? null : stored[k]),
      load: () => Promise.resolve(), set() {},
    },
    rpcollapse: {
      settlePanel: (v) => calls.panel.push(v),
      settleSection: (id, v) => calls.sections.push([id, v]),
    },
    outlinks: { init() {} },
  };
  const document = {
    documentElement: { dataset: host === 'mobile' ? { host: 'mobile' } : {} },
    getElementById: (id) => els[id] || null,
  };
  vm.runInNewContext(RIGHTPANEL_JS, { window: { Garden: G }, document, console });
  G.rightpanel.init({});
  return { calls, G };
}

test('rightpanel.loadPrefs：手机端每次启动右栏都收起（不恢复上次展开）、双链区块展开；桌面默认保持原状', async () => {
  const m = loadRightpanel('mobile');
  assert.deepEqual(m.calls.panel, [true], '手机端右栏默认收起');
  assert.deepEqual(m.calls.sections, [['tocSection', true], ['blSection', true], ['olSection', true]]);
  const mOpen = loadRightpanel('mobile', { 'dg-rp': '0' });
  assert.deepEqual(mOpen.calls.panel, [true], '即使上次持久化了展开，手机端重进也应收起抽屉');
  const d = loadRightpanel('desktop');
  assert.deepEqual(d.calls.panel, [false], '桌面右栏默认展开');
  assert.deepEqual(d.calls.sections, [['tocSection', true], ['blSection', false], ['olSection', false]]);
  const dOpen = loadRightpanel('desktop', { 'dg-rp': '1' });
  assert.deepEqual(dOpen.calls.panel, [true], '桌面仍按持久化偏好收起');
  await new Promise((r) => setTimeout(r, 0));
});

test('rpcollapse.settlePanel：同步手机抽屉类 / 按钮状态，且不改桌面 html 类', () => {
  const root = makeEl('');
  root.dataset = { host: 'mobile' };
  const panel = makeEl('right-panel');
  const body = makeEl('rp-body'); body.offsetWidth = 119;
  const rpToggle = makeEl('');
  const mbtn = makeEl('rp-mobile-btn');
  const els = { rightPanel: panel, rpBody: body, rpToggle, rpMobileBtn: mbtn };
  const G = {};
  const document = {
    documentElement: root,
    getElementById: (id) => els[id] || null,
  };
  vm.runInNewContext(RPCOLLAPSE_JS, { window: { Garden: G }, document, console });

  G.rpcollapse.settlePanel(false);
  assert.equal(panel.classList.contains('collapsed'), false);
  assert.equal(mbtn.classList.contains('on'), true);
  assert.equal(mbtn.getAttribute('aria-expanded'), 'true');
  assert.equal(mbtn.title, '收起反链栏');
  assert.equal(root.classList.contains('mrpanel-open'), true);

  G.rpcollapse.settlePanel(true);
  assert.equal(panel.classList.contains('collapsed'), true);
  assert.equal(mbtn.classList.contains('on'), false);
  assert.equal(mbtn.getAttribute('aria-expanded'), 'false');
  assert.equal(mbtn.title, '查看反链与引用');
  assert.equal(root.classList.contains('mrpanel-open'), false);

  // 桌面宿主：即使 rpToggle/按钮状态变化，也不给 html 挂手机专用类
  root.dataset = {};
  G.rpcollapse.settlePanel(false);
  assert.equal(root.classList.contains('mrpanel-open'), false);
});