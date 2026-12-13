window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 桌宠「吩咐」——点花瓣弹出的头顶气泡输入框。
   一步执行、一行回执、框常驻：说完不自己收，回执留在下面，输入行还回来接下一句；
   要收就点空白处或点她本人（Escape 也行）。不是 AI 助手那种多轮长对话。
   两层：本地 RULES 先认短的常见指令（零延迟、不费 token）；没命中就问她本人
   （pet_chat_* 独立链路，人格是「大肥鱼」，历史只在内存里留三轮、不建会话档案）。
   回执契约 {say, act}：say 是她说的一句话，act 是可选的一个界面动作，动作由本文件
   dispatch 执行，后端只做白名单校验。
   复用现有 chat 花瓣（标签改「吩咐」），不加第六瓣——花盘几何刚在 R15 修完，不动。 */

let box = null, mine = null, her = null, input = null, said = null;
let opened = false;
let token = 0;
let hideTimer = 0;
let followTimer = 0;             // 常驻期间她可能自己游荡走：跟一下锚点，别让框被窗口裁掉
let lastPos = '';
let aiTimer = 0;                 // 轮询闹钟；关闭 / 重开必须清掉，别让旧回执串进新框
const AI_POLL_MS = 250;          // 比园丁那条（700）密：这里轮询是本地内存查询，
                                 //   而「回执什么时候到」直接决定思考动画演多久（11-22 加思考态）
                                 //   700ms 的粒度会让每次闲聊都凭空多等半秒
const AI_FAIL_MAX = 6;           // 连续拿不到任务状态就放弃，别无限转圈
const AI_TIMEOUT_MS = 60000;     // 模型偶尔卡住，给个总上限
const AI_REPLY_MAX = 160;        // 小框只放一句回执，长回复截断，不撑成多轮对话
const REPLY_HOLD_MS = 1600;      // 回执至少留这么久再换回输入行（不是收起框）
const FOLLOW_MS = 350;           // 跟随锚点的巡检间隔：只在贴近窗口边缘时真的会改 left
const HAS_WORD = /[\p{L}\p{N}]/u;  // 至少有一个字母/汉字/数字才算「说了话」

/* 动作表与本地规则在 pet-order-acts.js：那边只管「这句话是什么动作、怎么执行」，
   这边只管气泡 UI。只做转发，免得两处各留一份白名单。
   万一那个文件没加载上（404 / 顺序错），降级成「纯聊天」而不是整块崩掉。 */
const acts = G.petorder || {
  RULES: [], EXEC: {}, curTheme: () => 'light',
  match: () => null,
  dispatch: () => ({ ok: false, text: '吩咐功能没加载好，先聊两句吧' }),
};
const curTheme = acts.curTheme;
function match(q) { return acts.match(q); }
/* 扩展能力钩子在 pet-caps.js：那边问 G.petcaps，没加载就退回 acts。 */
function dispatch(op, arg) {
  return G.petcapbridge ? G.petcapbridge.dispatch(op, arg, acts.dispatch) : acts.dispatch(op, arg);
}

function mount() {
  const pet = G.pet.el();
  if (!pet || box) return !!box;
  box = document.createElement('div');
  box.className = 'order-box';
  /* maxlength 与后端 pet_chat_service.MAX_TEXT 是同一个数（200）：改一处记得改另一处，
     否则超长那句会在后端被拒，回执变成「没能喊到她：一次说短一点」。 */
  box.innerHTML = '<div class="mine-bubble">'
    + '<div class="order-row">'
    + '<input class="order-input" type="text" maxlength="200" placeholder="跟大肥鱼说一句…" autocomplete="off" spellcheck="false" aria-label="吩咐内容">'
    + '</div>'
    + '<div class="order-said"></div>'
    + '</div>'
    + '<div class="her-bubble" role="status"></div>';
  pet.appendChild(box);
  mine = box.querySelector('.mine-bubble');
  her = box.querySelector('.her-bubble');
  input = box.querySelector('.order-input');
  said = box.querySelector('.order-said');
  input.addEventListener('keydown', (e) => {
    e.stopPropagation();              // 别让全局快捷键把小框里的按键吃掉
    /* 输入法候选态里的回车是「选中候选字」，不是「发出去」。不放过这一下，
       打「深色」选词时回车就会把拼音（shen）当成吩咐发出去；Esc 同理该留给输入法。
       keyCode 229 是老 WebView 上合成事件的唯一信号，两个都看。 */
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Enter') { e.preventDefault(); submit(); }
    else if (e.key === 'Escape') { e.preventDefault(); close(); }
  });
  /* 气泡里的指针事件不能漏给桌宠本体：漏 pointerdown 会被当成「按住她准备拖」，
     漏 click 会触发 her 的单击反应（Q 弹 + 换动作 + 冒气泡）。菜单的 .pf 早就做了
     同样一层隔离，这里补上，否则输入框点一下人就被戳一下。 */
  ['pointerdown', 'click', 'contextmenu'].forEach((t) => {
    box.addEventListener(t, (e) => e.stopPropagation());
  });
  return true;
}

/* CSS 里的 top:-84px 是「头顶」的静态值；但桌宠待机位 top≈58、顶栏 48，
   盒子实际落在 -26px，被 .app{overflow:hidden} 剪掉，右边也会溢出 60px ——
   表现就是「点了吩咐、菜单关了，却什么都没出现」。这里按花朵菜单同口径
   （pet-menu::needDown/anchorX/fitShift）现场算：优先头顶，放不下翻脚下，左右夹进窗口。 */
const BOX_MARGIN = 6;
const PET_H = 66;

function place() {
  if (!box) return;
  const s = typeof G.pet.scaleOf === 'function' ? G.pet.scaleOf() : 1;
  const p = G.pet.pos();
  const app = G.pet.appSize();
  const bar = G.pet.topbarH();
  const w = box.offsetWidth || 184;
  const h = box.offsetHeight || 78;

  /* 水平：以角色中心（pet 局部 25.3px，同花朵菜单）为锚，夹进窗口左右边 */
  const lo = w / 2 * s + BOX_MARGIN;
  const hi = app.w - w / 2 * s - BOX_MARGIN;
  const cx = Math.max(lo, Math.min(hi, p.left + 25.3 * s));
  box.style.left = Math.round((cx - p.left) / s) + 'px';

  /* 垂直：头顶能放就朝上（箭头在下），否则翻到脚下（箭头在上）；
     两边都不够时选空间大的一边，再把超出量折算回 pet 局部坐标补掉。 */
  const upTop = p.top - (h + 8) * s;
  const downTop = p.top + (PET_H + 8) * s;
  let down = false, shift = 0;
  if (upTop < bar + 4) {
    if (downTop + h * s <= app.h - BOX_MARGIN) down = true;
    else {
      down = (app.h - downTop) > (p.top - bar);
      shift = down ? Math.min(0, app.h - BOX_MARGIN - downTop - h * s)
                   : Math.max(0, bar + 4 - upTop);
    }
  }
  box.classList.toggle('down', down);
  box.style.top = Math.round((down ? PET_H + 8 : -(h + 8)) + shift / s) + 'px';
}

/* 框是挂在她身上的，她游荡时自己会跟着平移；但靠近窗口左右边时 place() 算出的夹取量
   会变，不重算就会有一半伸出 .app（被 overflow:hidden 剪掉）。窗口缩小也一样——那时她
   未必挪窝，夹取量却变了，所以签名里带上 app 尺寸，光看位置会漏。 */
function anchorKey(p, a) {
  return Math.round(p.left) + ',' + Math.round(p.top) + ',' + a.w + ',' + a.h;
}

function tickFollow() {
  if (!opened) { stopFollow(); return; }
  const key = anchorKey(G.pet.pos(), G.pet.appSize());
  if (key === lastPos) return;
  lastPos = key;
  place();
}

function startFollow() {
  stopFollow();
  lastPos = anchorKey(G.pet.pos(), G.pet.appSize());
  followTimer = setInterval(tickFollow, FOLLOW_MS);
}

function stopFollow() {
  if (followTimer) { clearInterval(followTimer); followTimer = 0; }
}

/* 提交即定稿：把这句话钉进「我的气泡」（输入行隐去），
   下面再冒出她的回执 —— 两条气泡上下分开，不再挤在一个框里。
   上一句回执同时撤掉，免得新指令下面还挂着旧答复。
   原文马上从输入框清掉：连按两下回车时第二下不能再发一遍（输入行藏了，值还留着）。 */
function freeze(q) {
  said.textContent = q;
  input.value = '';
  mine.classList.add('said');
  her.classList.remove('show', 'thinking', 'bad');
  place();
}

/* 回执：框不再自动收起（吩咐框是常驻的），只是把输入行还回来接下一句，
   她的这句话留在下面不撤。抬头看回执的人不会因为框闪没而丢掉结果。 */
function showReply(text, ok) {
  her.classList.remove('thinking');
  /* 办成了就直说那句话，别在前面挂「✓」——她是在跟你说话，不是打勾的任务清单。
     没办成才留「✗」：那是唯一一眼能看出「没成」的记号（配色之外的第二重提示）。 */
  her.textContent = (ok ? '' : '✗ ') + text;
  her.classList.toggle('bad', !ok);
  her.classList.add('show');
  place();                            // 回执撑高盒子，重算朝上/朝下与夹取
  clearTimeout(hideTimer);
  hideTimer = setTimeout(unfreeze, REPLY_HOLD_MS);
  /* 没办成就垂头叹气（11-22 09:40 用户定）。放在回执之后：字先出来，她再演，
     视线是「看完这句 → 看她垂头」，不是反过来。
     先 think.cancel()：超时那条路（AI_TIMEOUT_MS）从没走过 end()，思考态还挂着，
     不先收掉她会停在思考段末帧、curState 还是 think，失败表情也就插不进去。 */
  if (!ok) {
    if (G.pet.think) G.pet.think.cancel();
    if (G.pet.sad) G.pet.sad.play();
  }
}

function unfreeze() {
  if (!opened) return;
  mine.classList.remove('said');
  input.value = '';
  place();
  input.focus();
}

/* ---------------- 本地规则没命中 → 问她本人 ----------------
   独立链路 pet_chat_start / pet_chat_job：人格「大肥鱼」，不建会话、不写流水、不给写工具，
   历史只在后端内存里留三轮。一轮回 {say, act}：先把她那句话贴上，再执行可选动作。
   和右侧抽屉不是同一条路——那边干正事、出计划；这边只回一句话。 */
function showThinking(my) {
  her.classList.remove('bad', 'show', 'thinking');
  her.textContent = '想想';
  void her.offsetWidth;               // 强制重排，让入场动画重播
  her.classList.add('show', 'thinking');
  place();
  /* 舞台上也进思考态：她在「思考冒泡」里等回执（pet-chat-act.js）。
     模块没加载上就只保留气泡「想想」，功能降级不报错。 */
  if (G.pet.think) G.pet.think.begin();
  clearTimeout(hideTimer);
  /* 思考态不自动淡出，但要有时限：超时走失败回执，别永远挂着「想想…」 */
  hideTimer = setTimeout(() => {
    if (my !== token || !opened) return;
    showReply('想太久啦，稍后再问我', false);
  }, AI_TIMEOUT_MS);
}

function askPet(q, my, cands, frag, mctx) {
  showThinking(my);
  if (!G.api || !G.api.call) { showReply('接口还没就绪', false); return; }
  /* theme 只是环境信息（不是指令）：她得知道界面现在是什么样，才答得对「调回来」。
     candidates 是「本地当成跳节点但没对上」的证据：传空数组也算数，意思是连相近的
     都没有，这时她只能按本意回答，不许再编个节点名跳空。fragment 是本地从原句里
     摘出来的「名字」原文——「打开话题聊聊天」摘出个「话题聊聊天」，她一眼就知道
     这句不是找节点。 */
  /* self 是「按需注入」的开关（11-22 11:32）：只有这句**可能**在使唤她自己时
     才带 true，后端这一轮才多一段提示词、多放行 pet.self。
     判定词素在 pet-self-loose.js 的 HINT（那张表比本地规则宽，因为模型还会再判一次）；
     模块没加载上就不带，退化成改动前那样——只回话、不动手，不会更糟。 */
  const params = { text: q, theme: curTheme() };
  if (G.petselfloose && G.petselfloose.HINT && G.petselfloose.HINT.test(q)) params.self = true;
  /* 扩展按需注入（11-25）：布尔 + 环境信息由 pet-caps.js 填，op 名从不经前端。 */
  if (G.petcapbridge) G.petcapbridge.decorate(q, params, mctx);
  if (G.petroute) G.petroute.decorate(q, params);
  if (Array.isArray(cands)) params.candidates = cands.slice(0, 6);
  if (frag) params.fragment = String(frag).slice(0, 40);
  G.api.call('pet_chat_start', params).then((started) => {
    if (my !== token || !opened) return;
    if (!started || !started.job_id) { showReply('没能喊到她', false); return; }
    G.pet.log('✎ 吩咐 → 大肥鱼（job ' + started.job_id + '）');
    pollPet(started.job_id, my, 0, Date.now(), q);
  }).catch((err) => {
    if (my !== token || !opened) return;
    showReply('没能喊到她：' + ((err && err.message) || '未知错误'), false);
  });
}

function pollPet(jobId, my, fails, began, q) {
  if (my !== token || !opened) return;             // 框已被关 / 重开：旧轮次作废
  if (Date.now() - began > AI_TIMEOUT_MS) {
    if (G.pet.think) G.pet.think.cancel();
    showReply('她走神了，再喊一次', false);
    return;
  }
  G.api.callQuiet('pet_chat_job', { job_id: jobId }, null).then((info) => {
    if (my !== token || !opened) return;
    if (!info) {
      if (fails + 1 >= AI_FAIL_MAX) {
        if (G.pet.think) G.pet.think.cancel();
        showReply('她好像不在，稍后再喊', false);
        return;
      }
      aiTimer = setTimeout(() => pollPet(jobId, my, fails + 1, began, q), AI_POLL_MS);
      return;
    }
    if (info.status !== 'done' && info.status !== 'error') {
      aiTimer = setTimeout(() => pollPet(jobId, my, 0, began, q), AI_POLL_MS);
      return;
    }
    deliverReply(info, my, q);
  }).catch(() => {
    if (my !== token || !opened) return;
    showReply('读取回复时出错了', false);
  });
}

/* 任务已落地：按 error / 空回复 / 转工作台 / 普通回执分派。
   文字统一等「收势段」演完再出 —— pet-chat-act.js 的 end() 在末帧回调，
   于是「思考动画结束」与「文字出现」同一瞬间（11-22 09:12 用户口径）。 */
function deliverReply(info, my, q) {
  her.classList.remove('thinking');
  if (info.status === 'error' || info.error) {
    /* 出错不演收势段：垂头留给工作态那条链路；未配 Key 直接指路，别让她猜「模型」 */
    if (G.pet.think) G.pet.think.cancel();
    const err = info.error || {};
    showReply(err.code === 'AI_NOT_CONFIGURED'
      ? '我还不会说话，先在设置里填个 Key'
      : (err.message || '她走神了，再喊一次'), false);
    return;
  }
  const result = info.result || {};
  const say = String(result.say || '').trim();
  G.pet.log('✎ 大肥鱼 ← ' + (say || '（没吭声）') + (result.act ? '（+' + result.act.op + '）' : ''));
  /* 等收势时被新一句顶掉（token 变了）或框关掉，这段回执直接作废 */
  const deliver = (fn) => {
    if (!G.pet.think) { fn(); return; }
    G.pet.think.end(() => {
      if (my !== token || !opened) return;
      fn();
    });
  };
  if (!say) { deliver(() => showReply('她没吭声', false)); return; }
  if (result.handoff) {
    /* 办不了、去工作台：先贴出这句，再让她带原话跑过去（交接链在 pet-handoff.js） */
    deliver(() => {
      if (G.petroute && G.petroute.handleHandoff(q, showReply)) return;
      showReply(say.slice(0, AI_REPLY_MAX), true);
      if (!G.pet.handoff || !G.pet.handoff.run(q)) G.pet.log('⇥ 交接链不可用，只回了句话');
    });
    return;
  }
  deliver(() => {
    showReply(say.slice(0, AI_REPLY_MAX), true);
    runAct(result.act);
  });
}

/* 动作由她挑、由这里执行：op 已在后端过一遍白名单，这里再走 dispatch 的兜底。
   只有「跳到 XX」失败要额外补一句——她刚说「这就带你去」结果人没动，比不说话更尴尬。 */
function runAct(act) {
  if (!act || !act.op) return;
  const res = dispatch(act.op, act.value);
  Promise.resolve(res).then((r) => {
    if (!r || r.ok) return;
    /* 任何动作没办成都要说出来。原来只给 navigate 补一句，其余只写日志——动作从 11
       个涨到 20 个以后，面板没就绪这种静默失败就变成「她答应了、屏幕没动」。 */
    G.pet.log('✎ 动作没办成：' + r.text);
    showReply(r.text, false);
  }).catch(() => {});
}

function submit() {
  if (!opened) return;
  const q = input.value.trim();
  if (!q) return;                     // 框是常驻的，回车不该顺手把它关掉；空句就当没按
  /* 只有标点 / 符号（中文输入法顺手敲个「。」就回车是常事）：当她没听见。
     不拦的话每敲一下就起一次模型调用，还会答非所问地回一句。 */
  if (!HAS_WORD.test(q)) return;
  /* 每一句自己一个号：上一句的模型轮询还在飞时又提交了新的一句，
     旧回执不能盖到新指令上（常驻以后这种连发比以前常见得多）。 */
  const my = ++token;
  clearTimeout(aiTimer);
  freeze(q);                                     // 先把她听到的那句钉住
  /* 扩展先认、核心 RULES 后认，都没有才带候选问模型（pet-caps.js）。 */
  const got = G.petcapbridge ? G.petcapbridge.match(q, match) : { hit: match(q), mctx: null };
  const hit = got.hit;
  if (!hit) { askPet(q, my, undefined, undefined, got.mctx); return; }
  G.pet.log('✎ 吩咐：' + q + ' → ' + hit.op);
  const result = dispatch(hit.op, hit.value);
  Promise.resolve(result).then((res) => {
    if (my !== token || !opened) return;      // 期间被打断或重新打开：旧回执作废
    /* 「跳到 XX」没找到那个节点 → 带着候选取她那儿复判一次：
       ①「打开心结」这种句子里有动作词、其实是想聊天 → 她按本意回一句；
       ②确实在找节点 → 她只能从候选里挑一篇，回话带「你看对不对」。
       直接甩「没找到」太生硬，而且库里 770 个节点，用户很难记得准名字。 */
    if (hit.op === 'ui.navigate' && res && !res.ok) {
      askPet(q, my, Array.isArray(res.candidates) ? res.candidates : [], hit.value);
      return;
    }
    showReply(res && res.text ? res.text : '办好了', !!(res && res.ok));
  });
}

function open() {
  if (!mount()) return false;
  token += 1;
  clearTimeout(aiTimer);                 // 上一框的 AI 轮询作废（token 已变，回调也会自己退）
  opened = true;
  clearTimeout(hideTimer);
  box.classList.add('show');
  mine.classList.remove('said');
  her.classList.remove('show', 'thinking', 'bad');
  her.textContent = '';
  input.value = '';
  const bub = G.pet.el().querySelector('.bubble');   // 和文本气泡不重叠
  if (bub) bub.classList.remove('show');
  place();                              // 桌宠可能在右下角/被拖走过，现场算锚点
  startFollow();
  G.pet.log('✎ 吩咐框已打开（' + (box.classList.contains('down') ? '脚下' : '头顶')
    + '，left ' + box.style.left + ' / top ' + box.style.top + '）');
  setTimeout(() => { if (opened) input.focus(); }, 60);
  return true;
}

function close() {
  if (!opened) return false;
  opened = false;
  token += 1;
  clearTimeout(hideTimer);
  clearTimeout(aiTimer);                 // 关框即停轮询，别在背后继续打 pet_chat_job
  /* 思考态一起收掉：框都关了还站在那儿冒泡很奇怪；回执也不会再放出来（token 已变） */
  if (G.pet.think) G.pet.think.cancel();
  stopFollow();
  if (box) { box.classList.remove('show'); box.classList.remove('down'); }
  if (input) input.blur();
  return true;
}

/* 点框外收起；点桌宠本身也一样（单击互动照常发生）。
   常驻以后这条是唯一的手动出口，所以放在捕获阶段：先关框，再让被点的地方照常干活。 */
document.addEventListener('pointerdown', (e) => {
  if (!opened || !box) return;
  if (e.target && e.target.closest && e.target.closest('.order-box')) return;
  close();
}, true);

G.pet.order = { open, close, isOpen: () => opened, match, dispatch,
  RULES: acts.RULES, EXEC: acts.EXEC };
})(window.Garden);
