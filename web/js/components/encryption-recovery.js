window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 恢复码只显示这一次：不给关闭按钮，必须确认已保存才离开。
// 单独一层，避免主加密组件继续膨胀；调用方在设置 / 恢复流程里等它 resolve。

const { el, toast } = G.ui;

function modalForm(className) {
  const form = document.createElement('form');
  form.className = className;
  form.setAttribute('role', 'dialog');
  form.setAttribute('aria-modal', 'true');
  return form;
}

function showCode(code) {
  return new Promise((resolve) => {
    const mask = el('div', 'ctxdlg-mask');
    const form = modalForm('ctxdlg enc-dlg enc-code-dlg');
    form.innerHTML = ''
      + '<div class="ctxdlg-head"><span>保存恢复码</span></div>'
      + '<div class="ctxdlg-body">'
      + '<div class="enc-note enc-code-note">恢复码只显示这一次。忘记主密码时用它解锁并重设；不要发给别人。</div>'
      + '<input class="enc-code" readonly spellcheck="false" aria-label="恢复码">'
      + '<label class="enc-check"><input type="checkbox" data-saved> 我已保存到安全位置</label>'
      + '</div>'
      + '<div class="ctxdlg-foot"><span class="ctxdlg-hint"></span>'
      + '<button type="button" class="btn" data-copy>复制</button>'
      + '<button type="submit" class="btn primary" data-done disabled>我已保存，继续</button></div>';
    const input = form.querySelector('.enc-code');
    const check = form.querySelector('[data-saved]');
    const done = form.querySelector('[data-done]');
    input.value = code;
    check.addEventListener('change', () => { done.disabled = !check.checked; });
    form.querySelector('[data-copy]').addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(code);
      } catch (err) {
        input.select();
        document.execCommand('copy');
      }
      input.select();
      toast('恢复码已复制');
    });
    function finish() {
      mask.remove();
      document.removeEventListener('keydown', onKey, true);
      resolve();
    }
    function onKey(event) {
      if (event.key !== 'Escape') return;
      event.preventDefault();       // 必须确认保存，Esc 不能把码关掉
      event.stopPropagation();
    }
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      if (check.checked) finish();
    });
    document.addEventListener('keydown', onKey, true);
    mask.appendChild(form);
    document.body.appendChild(mask);
    setTimeout(() => input.select(), 30);
  });
}

G.encryptionRecovery = { showCode };
})(window.Garden);