/* 桌宠 · 录制热键（原始副本；正式页面 2026-12-11 已重新挂载）
 *
 * 拍演示视频时临时加的功能，拍完已从正式页面摘掉；代码留在这里，随时可装回去。
 * 要重新启用：
 *   1) 把本文件和 pet-hotkeys-sheet.js 复制回 web/js/components/
 *   2) web/index.html 的 pet-work.js 之后加两行：
 *        <script src="js/components/pet-hotkeys-sheet.js" defer></script>
 *        <script src="js/components/pet-hotkeys.js" defer></script>
 *   3) PROJECT_MAP.md §三 登记两行（否则 map_check 报「实际存在但未登记」）
 *
 * 键位：Tab 总开关；H 弹键位表；基础 13 键 + 数字 10 段 + 字母 13 段，见 GROUPS。
 * 只做「键 → 现有入口」转发，不复制播放逻辑；动作全来自 G.pet.* 的现有接口。
 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

let ON = true;

function toast(msg) {
  if (G.ui && G.ui.toast) G.ui.toast(msg, 2600);
  else if (G.pet.log) G.pet.log(msg);
}

/* 输入框 / 可编辑区里一个键都不抢（Tab 也不抢，焦点该跳还得跳） */
function typing(e) {
  const t = e.target;
  if (!t) return false;
  const tag = (t.tagName || '').toLowerCase();
  return tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable;
}

/* 接手前先让她回待机：否则上一条链的定时器会把刚起播的段掐掉 */
function free() {
  if (G.pet.react && G.pet.react.toIdle) G.pet.react.toIdle(true);
}

function safe(label, fn) {
  return function () {
    try {
      fn();
    } catch (err) {
      toast(label + ' 没走通：' + (err && err.message ? err.message : err));
    }
  };
}

/* 直接播一段一次性动作：只在待机时接，播完 / 兜底回待机。
   照 pet-event::play 的写法，但不带悬停 2s 与 30s/60s 冷却——录制要按一次出一次。 */
function clip(key, tag, end, guardMs) {
  const M = G.pet.motion, S = G.pet.S;
  if (!M || !S) return;
  if (S.curState !== 'idle' || S.phase !== 'none') { toast('先等她停下来再按'); return; }
  G.pet.clearTimers();
  G.pet.setPhase('none');
  S.curState = tag;
  const tok = String(performance.now());
  S.hotTok = tok;
  M.playRange(key, 0, end, 1, function () {
    if (S.curState === tag && S.hotTok === tok) G.pet.react.toIdle(true);
  });
  setTimeout(function () {
    if (S.curState === tag && S.hotTok === tok) G.pet.react.toIdle(true);
  }, guardMs || 12000);
}

/* 随机池里的中文片段要先把 webm 转成 blob 才能 seek 起播（和 playRandomClip 同路） */
function act(key) {
  const M = G.pet.motion, S = G.pet.S;
  if (!M || !S) return;
  if (S.curState !== 'idle' || S.phase !== 'none') { toast('先等她停下来再按'); return; }
  G.pet.clearTimers();
  G.pet.setPhase('none');
  S.curState = 'hotclip';
  const tok = String(performance.now());
  S.hotTok = tok;
  const end = Math.round(M.DUR * M.FPS) - 1;
  const back = function () {
    if (S.curState === 'hotclip' && S.hotTok === tok) G.pet.react.toIdle(true);
  };
  G.pet.assets.ensureBlob(key).then(function () {
    if (S.curState !== 'hotclip' || S.hotTok !== tok) return;
    M.playRange(key, 0, end, 1, back);
  }).catch(function () {
    back();
    toast(key + ' 没加载上');
  });
  setTimeout(back, 13000);
}

const MAP = {
  /* ---------------- 基础类动作（原有 13 个） ---------------- */
  q: ['追鼠标', safe('追鼠标', function () {
    free();
    if (!G.pet.chase || !G.pet.chase.toChase()) toast('先晃一下鼠标再按 Q');
  })],
  w: ['报余额', safe('报余额', function () {
    free();
    if (G.pet.balance && G.pet.balance._checkNow) G.pet.balance._checkNow();
  })],
  e: ['害羞', safe('害羞', function () {
    free();
    clip('clickShy', 'shy', G.pet.motion.clickEnd('clickShy'), 12000);
  })],
  r: ['东张西望', safe('东张西望', function () {
    free();
    const M = G.pet.motion;
    clip('东张西望', 'gaze', Math.round(M.DUR * M.FPS) - 1, 12000);
  })],
  t: ['睡觉', safe('睡觉', function () {
    free();
    if (G.pet.nap && G.pet.nap._begin) G.pet.nap._begin();
  })],
  y: ['叫醒', safe('叫醒', function () {
    if (G.pet.nap && G.pet.nap._wake) G.pet.nap._wake();
  })],
  u: ['唤出跑位', safe('唤出跑位', function () {
    free();
    if (G.pet.react && G.pet.react.toSummon) G.pet.react.toSummon();
  })],
  i: ['敲边框', safe('敲边框', function () {
    free();
    if (!G.pet.knock || !G.pet.knock.playKnock) return;
    G.pet.knock.playKnock({
      onDone: function () { G.pet.setPhase('none'); G.pet.react.toIdle(true); },
    });
  })],
  o: ['工作让位', safe('工作让位', function () {
    free();
    if (G.pet.work && G.pet.work.enter) G.pet.work.enter();
  })],
  p: ['收工', safe('收工', function () {
    if (G.pet.work && G.pet.work.leave) G.pet.work.leave();
  })],
  a: ['传送回家', safe('传送回家', function () {
    free();
    if (!G.pet.teleport || !G.pet.teleport.toHome()) toast('离角落太近，先把她拖远一点');
  })],
  s: ['随机点击反应', safe('随机点击反应', function () {
    free();
    if (G.pet.react && G.pet.react.toReact) G.pet.react.toReact();
  })],
  h: ['键位表', function () { sheet(); }],

  /* ---------------- 数字键 · 小动作 ---------------- */
  1: ['撸猫', safe('撸猫', function () { act('撸猫'); })],
  2: ['吃冰淇淋融化', safe('吃冰淇淋', function () { act('吃冰淇淋融化'); })],
  3: ['收红包', safe('收红包', function () { act('收红包'); })],
  4: ['拆礼物', safe('拆礼物', function () { act('拆礼物'); })],
  5: ['吹气球', safe('吹气球', function () { act('吹气球'); })],
  6: ['放风筝', safe('放风筝', function () { act('放风筝'); })],
  7: ['荡秋千', safe('荡秋千', function () { act('荡秋千'); })],
  8: ['骑木马', safe('骑木马', function () { act('骑木马'); })],
  9: ['玩水枪', safe('玩水枪', function () { act('玩水枪'); })],
  0: ['三球抛接', safe('三球抛接', function () { act('三球抛接'); })],

  /* ---------------- 字母键 · 才艺与玩耍 ---------------- */
  z: ['扑克魔术', safe('扑克魔术', function () { act('扑克魔术'); })],
  x: ['变鸽子', safe('变鸽子', function () { act('变鸽子'); })],
  c: ['可爱宅舞', safe('可爱宅舞', function () { act('可爱宅舞'); })],
  v: ['轻快摇摆舞', safe('轻快摇摆舞', function () { act('轻快摇摆舞'); })],
  b: ['小提琴演奏', safe('小提琴演奏', function () { act('小提琴演奏'); })],
  n: ['吹笛子', safe('吹笛子', function () { act('吹笛子'); })],
  m: ['照镜子', safe('照镜子', function () { act('照镜子'); })],
  f: ['抽陀螺', safe('抽陀螺', function () { act('抽陀螺'); })],
  g: ['踢毽子', safe('踢毽子', function () { act('踢毽子'); })],
  j: ['堆雪人', safe('堆雪人', function () { act('堆雪人'); })],
  k: ['鲸鱼吐泡泡', safe('鲸鱼吐泡泡', function () { act('鲸鱼吐泡泡特效'); })],
  l: ['蓝鲸现世', safe('蓝鲸现世', function () { act('蓝鲸现世'); })],
  d: ['蝴蝶蜜蜂环绕', safe('蝴蝶蜜蜂环绕', function () { act('蝴蝶蜜蜂环绕头顶开花'); })],
};

const GROUPS = [
  { title: '基础类动作', keys: ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p', 'a', 's', 'h'] },
  { title: '数字键 · 小动作', keys: ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0'] },
  { title: '字母键 · 才艺与玩耍', keys: ['z', 'x', 'c', 'v', 'b', 'n', 'm', 'f', 'g', 'j', 'k', 'l', 'd'] },
];

const HINT = 'Tab 开 / 关全部热键 · 再按 H 关表 · 动作没出时先等她回待机';

function sheet() {
  const S = G.pet.hotkeysSheet;
  if (S) S.toggle(GROUPS.map(function (g) {
    return {
      title: g.title,
      rows: g.keys.map(function (k) { return [k.toUpperCase(), MAP[k][0]]; }),
    };
  }), HINT);
  else toast('键位表没装上（pet-hotkeys-sheet.js）');
}

function toggle() {
  ON = !ON;
  if (!ON && G.pet.hotkeysSheet) G.pet.hotkeysSheet.close();
  G.pet.log('⌨ 录制热键 ' + (ON ? '开' : '关'));
  toast('录制热键 ' + (ON ? '开' : '关'));
}

function onKey(e) {
  const k = (e.key || '');
  if (k === 'Tab') {
    if (typing(e)) return;
    e.preventDefault();
    e.stopPropagation();
    toggle();
    return;
  }
  if (!ON) return;
  if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
  const hit = MAP[k.toLowerCase()];
  if (!hit) return;
  if (typing(e)) return;
  if (G.whiteboard && G.whiteboard.isActive && G.whiteboard.isActive()) return;
  if (G.keys && G.keys.isRecording && G.keys.isRecording()) return;
  e.preventDefault();
  e.stopPropagation();
  /* 不弹 toast：录视频时右上角冒一句「Q · 追鼠标」会一起入镜 */
  G.pet.log('⌨ ' + k.toUpperCase() + ' · ' + hit[0]);
  hit[1]();
}

if (G.pet && !G.pet.hotkeys) {
  G.pet.hotkeys = { map: MAP, help: HINT, groups: GROUPS, isOn: function () { return ON; } };
  document.addEventListener('keydown', onKey, true);
  G.pet.log('⌨ 录制热键已开（Tab 开关 / H 键位表）');
}

})(window.Garden);
