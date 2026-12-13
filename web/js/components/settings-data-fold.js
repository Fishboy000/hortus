window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 合并链：把「全量 + 后面的增量」收成一份自包含的全量，成功校验后才删旧链。
// 轮询 / 进度条帮手由 settings-data-actions.js 在加载时注入（bind），不重复实现 follow。

const ARM_MS = 3000;
let deps = null;
let armed = null;

function bind(next) {
  deps = next;
}

function button(rec, done) {
  if (!rec.foldable) return null;
  const btn = G.ui.el('button', 'btn', '合并成一份全量');
  btn.type = 'button';
  btn.title = '把这份与它前面的全量 / 增量收成一个自包含的包；旧包在新包校验通过后才删';
  btn.addEventListener('click', () => fold(btn, rec, done));
  return btn;
}

function fold(btn, rec, done) {
  if (deps.busy()) {
    deps.toast('已有备份、恢复或导回正在进行，请稍后再试');
    return;
  }
  deps.disarmOthers();
  if (armed && armed !== btn) disarm();
  if (btn.dataset.armed) {
    disarm();
    run(btn, rec, done);
    return;
  }
  btn.dataset.armed = '1';
  btn.textContent = '再点一次：合并并删掉旧包';
  btn.classList.add('btn-danger');
  armed = btn;
  setTimeout(() => { if (btn.dataset.armed) disarm(); }, ARM_MS);
}

function disarm() {
  if (!armed || !armed.dataset.armed) return;
  delete armed.dataset.armed;
  armed.textContent = '合并成一份全量';
  armed.classList.remove('btn-danger');
  armed = null;
}

async function run(btn, rec, done) {
  if (!deps.lock()) return;
  deps.setLabel(btn, '合并中…');
  const bar = deps.progressOf(btn);
  deps.setProgress(bar, null, '正在盘点这条链…');
  try {
    const start = await G.api.api.backupFold(rec.name);
    if (!start) {
      deps.setLabel(btn, '合并成一份全量');
      return;
    }
    deps.toast('开始合并，完成前请不要关闭窗口');
    const job = start.job && start.job.name
      ? await deps.follow(start.job.name, btn, '合并', () => deps.settled(start.job.name), bar)
      : null;
    await done(job || start, rec);
  } catch (err) {
    // 失败提示由 call() / follow() 弹出；这里只还原按钮
  } finally {
    deps.unlock();
    btn.disabled = false;
    deps.setLabel(btn, '合并成一份全量');
    deps.setDone(bar);
  }
}

G.settingsDataFold = { bind, button, fold, disarm };
})(window.Garden);
