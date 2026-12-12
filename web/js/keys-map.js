window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 快捷键注册表 + 改键存储。动作表是唯一出处：app-keys 按 id 分派、设置 → 快捷键
// 按同一张表渲染；改键值写 ui_state（dg-keys），localStorage 先行、重启由后端兜底。

const STORE_KEY = 'dg-keys';
const MOD_KEYS = ['Control', 'Alt', 'Shift', 'Meta'];

/* Windows 系统保留组合：永远不参与改键，也不参与命中。
   Alt+Tab 是最坏的一类——它一半被 Windows 吃掉、一半漏进页面：漏进来的那个 Tab
   会被浏览器当成焦点切换，转发到应用页又变成一次标签切换；连按几下就是「系统在
   切窗口、页面在挪焦点、应用在重建视图」三件事叠在一起（2026-12-11 用户实测卡死）。
   旧配置里已经存过的系统键由 all() 当成「没设过」，回落默认值。 */
const RESERVED = {
  'Alt+Tab': 'Alt+Tab 是 Windows 切换窗口的系统快捷键',
  'Alt+Shift+Tab': 'Alt+Shift+Tab 是 Windows 反向切换窗口的系统快捷键',
  'Alt+F4': 'Alt+F4 是 Windows 关闭窗口的系统快捷键',
  'Alt+Space': 'Alt+Space 是 Windows 窗口菜单的系统快捷键',
  'Alt+Esc': 'Alt+Esc 是 Windows 循环切换窗口的系统快捷键',
  'Ctrl+Alt+Tab': 'Ctrl+Alt+Tab 是 Windows 保持任务切换器打开的系统快捷键',
  'Ctrl+Esc': 'Ctrl+Esc 是 Windows 打开开始菜单的系统快捷键',
  'Ctrl+Shift+Esc': 'Ctrl+Shift+Esc 是 Windows 任务管理器的系统快捷键',
  'Shift+Tab': 'Tab / Shift+Tab 是系统的焦点切换键',
};

function reserved(combo) {
  return RESERVED[combo] || '';
}

/* 可改键动作。skipTyping 沿用旧行为：光标在输入框里时不触发。 */
const ACTIONS = [
  { id: 'new', label: '新建列表', def: 'Ctrl+N' },
  { id: 'quicknote', label: '快捷记录', def: 'Ctrl+Shift+N' },
  { id: 'search', label: '聚焦层级搜索', def: 'Ctrl+F' },
  { id: 'gsearch', label: '全局搜索', def: 'Ctrl+G' },
  { id: 'save', label: '保存文本', def: 'Ctrl+S' },
  { id: 'delete', label: '删除选中项', def: 'Ctrl+D', skipTyping: true },
  { id: 'rename', label: '重命名当前标题', def: 'F2', skipTyping: true },
  { id: 'selectall', label: '全选当前列表', def: 'Ctrl+A', skipTyping: true },
  { id: 'leftpanel', label: '收起 / 展开左侧栏', def: 'Ctrl+B' },
  { id: 'rightpanel', label: '收起 / 展开右侧栏', def: 'Ctrl+Shift+B' },
  { id: 'gardener', label: '唤起 / 收起 AI 助手', def: 'Ctrl+I' },
  { id: 'tabswitch', label: '切换顶部标签页', def: 'Ctrl+Tab' },
  { id: 'petorder', label: '唤出大肥鱼吩咐框', def: 'Ctrl+1' },
];

/* 上下文键：与焦点 / 弹层强绑定，不做改键，设置页只读展示。 */
const FIXED = [
  ['Delete 键删除选中项', 'Delete'],
  ['取消选择 / 返回上一级', 'Esc'],
  ['树空白处左键双击：新建节点', '双击'],
  ['移动选择框', '↑ ↓'],
  ['树内就地展开 / 收起子节点', '→ / ←'],
  ['返回原文', 'Alt+←'],
  ['标题编辑：提交 / 放弃', 'Enter / Esc'],
  ['编辑态撤销 / 重做', 'Ctrl+Z / Ctrl+Shift+Z'],
];

const KEY_ALIAS = {
  escape: 'Esc', esc: 'Esc',
  arrowleft: '←', arrowright: '→', arrowup: '↑', arrowdown: '↓',
  ' ': 'Space', space: 'Space',
};

let recording = false;

function keyName(event) {
  const raw = String(event.key || '');
  if (MOD_KEYS.includes(raw)) return '';
  const low = raw.toLowerCase();
  if (KEY_ALIAS[low]) return KEY_ALIAS[low];
  return raw.length === 1 ? raw.toUpperCase() : raw;
}

/* 把一次按键事件翻成规范组合键，如 Ctrl+Shift+N、Alt+←；只按修饰键返回空串。 */
function fromEvent(event) {
  /* Windows 上 metaKey 就是 Win 键。以前把它并进 Ctrl，Win+D 会被记成 Ctrl+D
     （删节点）、Win+N 会撞「新建」。纯 Win 组合是系统的，应用一律不认。 */
  if (event.metaKey) return '';
  const key = keyName(event);
  if (!key) return '';
  const parts = [];
  if (event.ctrlKey || event.metaKey) parts.push('Ctrl');
  if (event.altKey) parts.push('Alt');
  if (event.shiftKey) parts.push('Shift');
  parts.push(key);
  return parts.join('+');
}

function normalize(combo) {
  const parts = String(combo || '').split('+').map((p) => p.trim()).filter(Boolean);
  if (!parts.length) return '';
  const mods = [];
  const keys = [];
  for (const part of parts) {
    const low = part.toLowerCase();
    if (low === 'ctrl' || low === 'cmd' || low === 'meta') {
      if (!mods.includes('Ctrl')) mods.push('Ctrl');
    } else if (low === 'alt' || low === 'option') {
      if (!mods.includes('Alt')) mods.push('Alt');
    } else if (low === 'shift') {
      if (!mods.includes('Shift')) mods.push('Shift');
    } else {
      keys.push(KEY_ALIAS[low] || (part.length === 1 ? part.toUpperCase() : part));
    }
  }
  // 必须恰好一个非修饰键：`Ctrl`、`Ctrl+`、`Ctrl+A+B` 都是坏输入，不能
  // 悄悄丢掉多余的键（旧实现让最后一个非修饰键覆盖前面的，A 被吞掉）。
  if (keys.length !== 1) return '';
  return mods.concat(keys).join('+');
}

function stored() {
  const raw = G.persist.readJSON(STORE_KEY, null);
  return raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
}

function byId(id) {
  return ACTIONS.find((action) => action.id === id) || null;
}

/* 全部动作的当前生效组合键：{ id: 'Ctrl+N', ... }
   旧配置里存过系统保留键（Alt+Tab 等）的，这里当没设过、回落默认值——
   不清理存储，只保证它永远不会再被命中。 */
function all() {
  const saved = stored();
  const out = {};
  const used = new Set();
  for (const action of ACTIONS) {
    const value = saved[action.id];
    const combo = typeof value === 'string' ? normalize(value) : '';
    let hit = validCombo(combo) && !reserved(combo) ? combo : action.def;
    /* 旧配置 / 改键顺序留下的重复组合：先出现的动作占住，后面的回落默认。
       不这样收口时 reset() 可以把某个动作还原成另一个动作正在用的默认键，
       find() 永远命中前面的那个，后面的动作静默失效。 */
    if (used.has(hit)) hit = action.def;
    used.add(hit);
    out[action.id] = hit;
  }
  return out;
}

function comboOf(id) {
  return all()[id] || '';
}

/* 命中哪个可改键动作（不判输入态，交给调用方）。 */
function find(event) {
  const hit = fromEvent(event);
  if (!hit) return null;
  const map = all();
  for (const action of ACTIONS) {
    if (map[action.id] === hit) return Object.assign({ combo: hit }, action);
  }
  return null;
}

function matches(event, id) {
  return fromEvent(event) === comboOf(id);
}

function clashOf(combo, exceptId) {
  const map = all();
  for (const action of ACTIONS) {
    if (action.id !== exceptId && map[action.id] === combo) return action;
  }
  return null;
}

function hasModifier(combo) {
  return combo.split('+').some((part) => ['Ctrl', 'Alt', 'Shift'].includes(part));
}

/* 可生效的组合：至少带一个修饰键，或单用 F1–F12。all() 与 set() 共用同一
   口径——存储里的旧值 / 手改值若只有 `Ctrl` 或裸 `Tab`，不能当成有效快捷键。 */
function validCombo(combo) {
  return Boolean(combo) && (hasModifier(combo) || /^F\d{1,2}$/.test(combo));
}

/* 改键：返回 { ok, combo } 或 { ok:false, error }。单键容易误触，只放行 F1–F12。 */
function set(id, combo) {
  const action = byId(id);
  if (!action) return { ok: false, error: '未知动作' };
  const norm = normalize(combo);
  if (!norm) return { ok: false, error: '没有识别到按键' };
  if (!validCombo(norm)) {
    return { ok: false, error: '至少带 Ctrl / Alt / Shift，或改用 F1–F12' };
  }
  const why = reserved(norm);
  if (why) return { ok: false, error: `${why}，不能设为应用快捷键` };
  const clash = clashOf(norm, id);
  if (clash) return { ok: false, error: `该组合已被「${clash.label}」占用` };
  const map = Object.assign({}, stored());
  if (norm === action.def) delete map[id];
  else map[id] = norm;
  G.persist.set(STORE_KEY, map);
  return { ok: true, combo: norm };
}

function reset(id) {
  const map = Object.assign({}, stored());
  delete map[id];
  G.persist.set(STORE_KEY, map);
  return comboOf(id);
}

function resetAll() {
  G.persist.set(STORE_KEY, {});
}

function setRecording(on) {
  recording = Boolean(on);
}

G.keys = {
  ACTIONS, FIXED, fromEvent, normalize, all, comboOf, find, matches, reserved,
  set, reset, resetAll, setRecording, isRecording: () => recording,
};
})(window.Garden);
