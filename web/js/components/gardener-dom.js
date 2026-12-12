/* 园丁抽屉的 DOM 与事件接线：结构、元素引用、四组事件绑定。
   HTML 按「头 / 范围 / 对话 / 设置」拆成小函数，只负责拼字符串，不做逻辑。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const { el, esc } = G.ui;
const K = G.gardenerKit;
const st = K.st;

/* 深聊模式的那句暗号：文案只留这一份，输入区（gardener-composer）通过
   K.DEEP_PROMPT 复用；文档锚点与深聊探针对齐测试也都指向这里。 */
const DEEP_PROMPT = '现在进入贤者时间，这个时间下你当一个理性的知心朋友陪我向内探索，先不用做整理动作，和我一起聊天或者分析就行；聊到具体的人、事、时间、作品，先去翻库里的记录再开口，翻不到再问我。';

/* ---------------- 抽屉骨架 ---------------- */
function ensure() {
  if (st.dom) return st.dom;
  const scrim = el('div', 'gd-scrim');
  scrim.id = 'gdScrim';
  const drawer = el('aside', 'gd');
  drawer.id = 'gd';
  drawer.setAttribute('aria-hidden', 'true');
  drawer.setAttribute('aria-label', `${K.agents.activeMeta().name} AI 助手`);
  drawer.innerHTML = panelHtml();
  document.body.appendChild(scrim);
  document.body.appendChild(drawer);
  st.dom = {
    scrim, drawer,
    status: K.$('gdStatus'),
    config: K.$('gdConfig'),
    key: K.$('gdKey'),
    base: K.$('gdBase'),
    model: K.$('gdModel'),
    blocked: K.$('gdBlocked'),
    blockedCount: K.$('gdBlockedCount'),
    scopePop: K.$('gdScopePop'),
    scopeLabel: K.$('gdScopeLabel'),
    scopeCurrentDesc: K.$('gdScopeCurrentDesc'),
    scopeAllDesc: K.$('gdScopeAllDesc'),
    customDesc: K.$('gdCustomDesc'),
    capPop: K.$('gdCapPop'),
    log: K.$('gdLog'),
    jump: K.$('gdJump'),
    input: K.$('gdInput'),
    send: K.$('gdSend'),
    sessionBar: K.$('gdSessions'),
  };
  wire();
  if (G.store && G.store.subscribe) {
    G.store.subscribe(() => {
      // 切文件夹时范围标签跟着走（订阅不撤销：抽屉是常驻组件）
      if (st.open && st.scope === 'current') K.scope.refreshScope();
    });
  }
  return st.dom;
}

function panelHtml() {
  return headHtml() + K.agents.tabHtml() + K.sessions.barHtml()
    + logHtml() + K.composer.html() + configHtml();
}

function headHtml() {
  const m = K.agents.activeMeta();
  return ''
    + '<div class="gd-head">'
    +   `<div class="gd-logo" id="gdLogo">${K.agents.iconHtml(m.icon, 19)}</div>`
    +   '<div class="gd-head-main">'
    +     `<div class="gd-title"><span id="gdTitleName">${esc(m.name)}</span>`
    +     `<span class="kind" id="gdKind">${m.can_write ? '维护型 AI' : '只读 AI'}</span></div>`
    +     '<div class="gd-sub" id="gdStatus"><span class="gd-dot"></span>正在读取配置…</div>'
    +   '</div>'
    +   '<div class="gd-cap-wrap">'
    +     `<button class="gd-icon gd-cap-btn" id="gdCapBtn" title="${esc(m.name)}能做什么（默认收起，点开看）">${G.icons.html('toolbox', 18)}</button>`
    +     '<div class="gd-cap-pop" id="gdCapPop"></div>'
    +   '</div>'
    +   `<button class="gd-icon" id="gdConfigBtn" title="模型设置">${G.icons.html('gear', 18)}</button>`
    +   `<button class="gd-icon" id="gdClose" title="关闭">${G.icons.html('close', 16)}</button>`
    + '</div>';
}

function logHtml() {
  return ''
    + '<div class="gd-body">'
    +   '<div class="gd-log" id="gdLog"></div>'
    +   `<button class="gd-jump" id="gdJump" type="button" title="回到最新消息">${G.icons.html('arrow-down', 12)} 跳至最新</button>`
    + '</div>';
}

function configHtml() {
  return ''
    + '<div class="gd-config" id="gdConfig" hidden>'
    +   '<div class="gd-config-head">模型设置<span class="sp"></span>'
    +     `<button class="gd-icon" id="gdConfigX" title="关闭">${G.icons.html('close', 16)}</button></div>`
    +   '<div class="gd-field"><label for="gdBase">接口地址（OpenAI 兼容）</label>'
    +     '<input id="gdBase" spellcheck="false" autocomplete="off" placeholder="https://api.deepseek.com/v1"></div>'
    +   '<div class="gd-field"><label for="gdModel">模型名</label>'
    +     '<input id="gdModel" spellcheck="false" autocomplete="off" placeholder="deepseek-chat"></div>'
    +   '<div class="gd-field"><label for="gdKey">API Key</label>'
    +     '<input id="gdKey" type="password" spellcheck="false" autocomplete="off" placeholder="sk-…"></div>'
    +   '<div class="gd-field"><label>禁止园丁查看的节点</label>'
    +     '<div class="gd-blocked">'
    +       '<span class="gd-blocked-n" id="gdBlockedCount">未设置</span>'
    +       '<button class="gd-btn ghost" type="button" id="gdBlocked">选择节点…</button>'
    +     '</div>'
    +     '</div>'
    +   '<div class="gd-config-note">密钥仅存本机</div>'
    +   '<div class="gd-config-foot">'
    +     '<button class="link" id="gdCleanCurrent">清理当前对话</button>'
    +     '<span class="sp"></span>'
    +     '<button class="gd-btn ghost" id="gdConfigCancel">取消</button>'
    +     '<button class="gd-btn primary" id="gdConfigSave">保存</button>'
    +   '</div>'
    + '</div>';
}

/* ---------------- 事件绑定 ---------------- */
function wire() {
  const dom = st.dom;
  wireHead(dom);
  K.sessions.wire();
  wireScope(dom);
  K.composer.wire();
  wireComposer(dom);
  wireLog(dom);
  wireGlobal(dom);
}

function wireHead(dom) {
  K.$('gdClose').addEventListener('click', () => { K.composer.stopDeep(); G.gardener.close(); });
  dom.scrim.addEventListener('click', () => { K.composer.stopDeep(); G.gardener.close(); });
  K.$('gdConfigBtn').addEventListener('click', () => {
    if (dom.config.hidden) K.scope.openConfig(); else K.scope.closeConfig();
  });
  dom.blocked.addEventListener('click', () => K.scope.openBlockedPicker());
  K.$('gdConfigX').addEventListener('click', () => K.scope.closeConfig());
  K.$('gdConfigCancel').addEventListener('click', () => K.scope.closeConfig());
  K.$('gdConfigSave').addEventListener('click', () => K.scope.saveConfig());
  K.$('gdCleanCurrent').addEventListener('click', () => {
    const id = K.sessions.current();
    if (id) K.sessions.cleanup(id);
    else G.ui.toast('当前没有可清理的对话');
  });
  K.$('gdCapBtn').addEventListener('click', (event) => {
    event.stopPropagation();
    if (K.scope.capOpen()) K.scope.closeCap(); else K.scope.openCap();
  });
  dom.capPop.addEventListener('click', (event) => event.stopPropagation());
}

function wireScope(dom) {
  K.$('gdPlusBtn').addEventListener('click', (event) => {
    event.stopPropagation();
    K.composer.closeMenus();
    if (K.scope.popOpen()) K.scope.closePop(); else K.scope.openPop();
  });
  dom.scopePop.addEventListener('click', (event) => event.stopPropagation());
  dom.scopePop.querySelectorAll('.gd-scope-opt').forEach((opt) => {
    opt.addEventListener('click', (event) => {
      event.stopPropagation();
      K.scope.setScope(opt.dataset.scope);
    });
  });
}

function wireComposer(dom) {
  dom.send.addEventListener('click', () => {
    K.composer.completeDeep();         // 还在逐字填就点了发送：先补全，别发半句暗号
    K.chat.send();
  });
  dom.input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      K.composer.completeDeep();       // 同点发送：补全再发
      K.chat.send();
    }
  });
}

/* 对话里的链接：[[节点]] 跳转并收起抽屉；[附件](id) 与图片复用正文的打开逻辑。
   这里不能调 attlinks.bind——它会改写模块内的 hostEl，把正文图片的连翻分组抢走。 */
function wireLog(dom) {
  /* 跟随/脱钩全靠这一个滚动入口判定：上滑即停，回到底部自动恢复 */
  dom.log.addEventListener('scroll', () => K.onLogScroll(), { passive: true });
  dom.jump.addEventListener('click', () => K.jumpLatest());
  dom.log.addEventListener('click', (event) => {
    const wiki = event.target.closest('.wikilink');
    if (wiki) {
      event.preventDefault();
      G.gardener.close();
      if (wiki.dataset.nodeId) G.appnav.jumpNote(Number(wiki.dataset.nodeId));
      else G.attachview.openWiki(wiki.dataset.wiki, G.appnav.jumpNote);
      return;
    }
    const link = event.target.closest('.md-attlink');
    if (link) {
      event.preventDefault();
      G.attlinks.open(link);
      return;
    }
    openLogImage(dom, event);
  });
}

/* 对话里的图片：已解析出 id 就交给 lightbox（只在当前对话内成组），否则放行原链接 */
function openLogImage(dom, event) {
  const fig = event.target.closest('.md-img');
  if (!fig || (event.target.tagName !== 'IMG' && event.target.tagName !== 'A')) return;
  const img = fig.querySelector('img');
  if (!img || !img.dataset.attid || !G.lightbox) return;
  const all = Array.from(dom.log.querySelectorAll('.md-img img[data-attid]'));
  const at = all.indexOf(img);
  if (at < 0) return;
  event.preventDefault();
  G.lightbox.open(all.map((im) => ({ id: im.dataset.attid, name: im.dataset.ref || '' })), at);
}

function wireGlobal(dom) {
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || !st.open) return;
    K.composer.stopDeep();                       // Esc 先让流式让路，再按层次关面板
    if (G.ctxmenuDialog && G.ctxmenuDialog.isOpen()) return;   // 弹层优先，它自己会关
    /* 抽屉吃掉 Esc：不拦住的话 window 上 app-keys 的「返回上一级」会再执行一遍，
       一次 Esc 既关抽屉又跳上一层（焦点不在输入框时必现）。 */
    event.preventDefault();
    event.stopPropagation();
    if (!dom.config.hidden) {
      K.scope.closeConfig();
      event.preventDefault();
      return;
    }
    if (K.scope.capOpen()) {
      K.scope.closeCap();
      event.preventDefault();
      return;
    }
    if (K.composer.escClose()) {                 // 模式 / 思考程度菜单先收
      event.preventDefault();
      return;
    }
    if (K.scope.popOpen()) {
      K.scope.closePop();
      event.preventDefault();
      return;
    }
    G.gardener.close();
  });
  document.addEventListener('click', (event) => {
    if (!st.open) return;
    if (K.scope.popOpen() && !dom.scopePop.contains(event.target)
      && !K.$('gdPlusBtn').contains(event.target)) K.scope.closePop();
    if (K.scope.capOpen() && !dom.capPop.contains(event.target)
      && !K.$('gdCapBtn').contains(event.target)) K.scope.closeCap();
  });
}

K.dom = { ensure, panelHtml };
K.DEEP_PROMPT = DEEP_PROMPT;
})(window.Garden);
