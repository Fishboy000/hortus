window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 快捷键：动作清单来自 keys-map（唯一出处），点组合键即可改键；
// 改键结果存 ui_state（dg-keys），重启保留。上下文键不做改键，只读展示。

const { el, clear, toast } = G.ui;

let listBox = null;
let recordingId = null;

/* 四组：按 ACTIONS 原顺序连续分段，chip 的 DOM 顺序与 G.keys.ACTIONS 索引一致，
   paintRecording() 靠该索引定位，不能改变顺序。组标题用非 .key-chip 的 div。 */
const GROUPS = [
  { label: '新建与检索', from: 0, to: 4 },
  { label: '内容编辑', from: 4, to: 8 },
  { label: '界面与助手', from: 8, to: 13 },
];

function mount(host) {
  listBox = null;

  // 四组可改键：无页首标题，分组小标题直接用 demo 的 group-h 样式
  const editable = el('div', 'set-group');
  listBox = el('div', 'kv-list');
  editable.appendChild(listBox);
  host.appendChild(editable);

  // 固定键（只读）
  const fixed = el('div', 'set-group');
  const fixedList = el('div', 'kv-list');
  fixedList.appendChild(groupHead('上下文键'));
  for (const [name, combo] of G.keys.FIXED) fixedList.appendChild(fixedRow(name, combo));
  fixed.appendChild(fixedList);

  const foot = el('div', 'set-actions');
  const resetBtn = el('button', 'btn', '恢复全部默认');
  resetBtn.type = 'button';
  resetBtn.addEventListener('click', () => {
    G.keys.resetAll();
    render();
    toast('快捷键已恢复默认');
  });
  foot.appendChild(resetBtn);
  fixed.appendChild(foot);
  host.appendChild(fixed);

  render();
}

function render() {
  if (!listBox) return;
  clear(listBox);
  for (const group of GROUPS) {
    listBox.appendChild(groupHead(group.label));
    for (let i = group.from; i < group.to; i++) listBox.appendChild(actionRow(G.keys.ACTIONS[i]));
  }
}

/* 分组小标题：套 demo 的 group-t 规格（13px / 500 / --text） */
function groupHead(text) {
  return el('div', 'key-group', text);
}

function actionRow(action) {
  const row = el('div', 'kv');
  row.appendChild(el('span', 'k', action.label));
  const val = el('span', 'v');
  const chip = el('button', 'chip key-chip', G.keys.comboOf(action.id));
  chip.type = 'button';
  chip.title = '点击后按下新组合键（Esc 取消）';
  chip.addEventListener('click', () => record(action.id));
  val.appendChild(chip);
  row.appendChild(val);
  return row;
}

function fixedRow(name, combo) {
  const row = el('div', 'kv fixed');
  row.appendChild(el('span', 'k', name));
  const val = el('span', 'v');
  val.appendChild(el('span', 'chip', combo));
  row.appendChild(val);
  return row;
}

/* 录制：document 捕获阶段先吃掉按键，避免同一下也触发真正的全局快捷键 */
function record(id) {
  stopRecord();
  recordingId = id;
  G.keys.setRecording(true);
  paintRecording();
  document.addEventListener('keydown', onRecordKey, true);
}

function paintRecording() {
  if (!listBox) return;
  const chips = listBox.querySelectorAll('.key-chip');
  chips.forEach((chip, index) => {
    const action = G.keys.ACTIONS[index];
    const on = action && action.id === recordingId;
    chip.classList.toggle('recording', on);
    chip.textContent = on ? '按下新键…' : G.keys.comboOf(action.id);
  });
}

function onRecordKey(event) {
  // 录制中面板被关掉（点遮罩 / 快捷键）时先收摊，否则全局快捷键会一直哑着
  if (!G.settings || !G.settings.isOpen()) {
    stopRecord();
    return;
  }
  event.preventDefault();
  event.stopPropagation();
  if (event.key === 'Escape') {
    stopRecord();
    render();
    return;
  }
  const combo = G.keys.fromEvent(event);
  if (!combo) return;                       // 只按了修饰键，继续等真正的键
  const result = G.keys.set(recordingId, combo);
  stopRecord();
  render();
  toast(result.ok ? `已改为 ${result.combo}` : result.error);
}

function stopRecord() {
  if (recordingId === null) return;
  recordingId = null;
  G.keys.setRecording(false);
  document.removeEventListener('keydown', onRecordKey, true);
}

G.settings.register({ id: 'keys', label: '快捷键', mount });
})(window.Garden);
