/* 附件改名「先看引用再动手」的交互冒烟。
 *
 * 没有真 DOM / 真后端：桩住 ctxmenuDialog / api / ui / store，只验顺序与文案——
 * 这几件事最容易静默坏：
 *   1. 有引用时**不能**第一下就改名（否则正文里旧路径立刻变「附件不存在」）；
 *   2. 第二段要摆出「哪几篇、各几处」，确定键改成「改名并同步」；
 *   3. 第二下才真调 attachments_rename，并回报同步了几处；
 *   4. 只有「跳过项」（同名歧义 / 加密）也要进确认，不能默默放过；
 *   5. 预览接口挂了不阻断改名（退回老行为）；
 *   6. 当前笔记有未保存草稿且保存失败时，不许改名（否则草稿里的引用改不到）。
 */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failed = 0;

function ok(name, cond, extra) {
  if (cond) console.log('ok   ' + name);
  else { failed += 1; console.log('FAIL ' + name + (extra ? '  → ' + extra : '')); }
}

function el(tag, cls, text) {
  const node = {
    tagName: tag, className: cls || '', value: '', children: [],
    appendChild(c) { this.children.push(c); return c; },
    focus() {}, select() {},
  };
  node.childNodes = node.children;
  let t = text || '';
  Object.defineProperty(node, 'textContent', {
    get() { return t; },
    // 真 DOM 里 textContent = '' 会连子节点一起清掉——showRefs 清 body 依赖这一点
    set(v) { t = v; if (!v) node.children.length = 0; },
  });
  return node;
}

function setup(opts) {
  const conf = opts || {};
  const calls = { preview: [], rename: [], toast: [], reload: 0, cleared: [] };
  const dlg = {
    body: el('div'), hintEl: el('span'), okBtn: el('button'), closed: 0, conf: null,
    close() { this.closed += 1; },
  };
  const api = {
    attachmentsRenamePreview(id, name) {
      calls.preview.push({ id, name });
      if (conf.previewError) return Promise.reject(new Error('boom'));
      return Promise.resolve(conf.preview);
    },
    attachmentsRename(id, name) {
      calls.rename.push({ id, name });
      return Promise.resolve(conf.rename
        || { id, name, changed: true, sync: { changed: 2, affected: [{ node_id: 1, count: 2 }] } });
    },
  };
  const Garden = {
    api: { api },
    ui: { el, toast: (m) => calls.toast.push(m) },
    store: {
      nodeOf: (id) => ({ id, name: '笔记' + id }),
      clearContent: (id) => calls.cleared.push(id),
    },
    ctxmenuDialog: {
      open(o) {
        dlg.conf = o;
        dlg.okBtn.textContent = o.okText || '确定';
        return dlg;
      },
    },
    shell: conf.editor ? { editor: conf.editor } : undefined,
    attachpanel: { refreshAll: () => { calls.refresh = (calls.refresh || 0) + 1; } },
    editView: {
      openId: () => (conf.openId === undefined ? 1 : conf.openId),
      reload: () => { calls.reload += 1; return Promise.resolve(); },
    },
  };
  const win = { Garden };
  const ctx = { window: win, console, Promise };
  vm.createContext(ctx);
  const src = fs.readFileSync(path.join(__dirname, '..', 'web/js/components/attachmenu.js'), 'utf8');
  vm.runInContext(src, ctx);
  return { menu: win.Garden.attachmenu, dlg, calls };
}

async function press(dlg) {
  await dlg.conf.onOk(dlg.close.bind(dlg));
}

const ITEM = { id: 'att_1', name: '华游蛇.jpeg' };

async function main() {
  // 1. 没有引用：一下就走，不打扰
  {
    const { menu, dlg, calls } = setup({ preview: { ok: true, total: 0, affected: [], skipped: [] } });
    menu.rename(ITEM);
    await press(dlg);
    ok('无引用：直接改名', calls.rename.length === 1, 'rename=' + calls.rename.length);
    ok('无引用：不展示清单', dlg.okBtn.textContent === '重命名', dlg.okBtn.textContent);
    ok('无引用：对话框关闭', dlg.closed >= 1);
  }

  // 2. 有引用：第一下只展示，不改名
  {
    const preview = {
      ok: true, total: 2, skipped: [],
      affected: [{ node_id: 7, count: 2 }],
    };
    const { menu, dlg, calls } = setup({ preview });
    menu.rename(ITEM);
    const input = dlg.body.children.find((c) => c.tagName === 'input');
    ok('有引用：输入框预填原名', !!input && input.value === '华游蛇.jpeg', input && input.value);
    input.value = '11华游蛇.jpeg';                    // 用户改的名字
    await press(dlg);
    ok('有引用：第一下不改名', calls.rename.length === 0, 'rename=' + calls.rename.length);
    ok('有引用：对话框不关', dlg.closed === 0);
    ok('有引用：确定键变「改名并同步」', dlg.okBtn.textContent === '改名并同步', dlg.okBtn.textContent);
    ok('有引用：hint 写明处数与前后名字',
      /华游蛇\.jpeg.*11华游蛇.*2 处/.test(dlg.hintEl.textContent), dlg.hintEl.textContent);
    const list = dlg.body.children.find((c) => c.tagName === 'ul');
    ok('有引用：清单列出笔记与处数', !!list && /笔记7/.test(list.children[0].textContent)
      && /2 处/.test(list.children[0].textContent), list && list.children[0].textContent);
    ok('有引用：预览按新名字查', calls.preview[0] && calls.preview[0].name === '11华游蛇.jpeg',
      calls.preview[0] && calls.preview[0].name);

    // 第二下：真改
    await press(dlg);
    ok('有引用：第二下才改名', calls.rename.length === 1, 'rename=' + calls.rename.length);
    ok('有引用：改的是输入的名字', calls.rename[0] && calls.rename[0].name === '11华游蛇.jpeg',
      calls.rename[0] && calls.rename[0].name);
    ok('有引用：提示同步处数', /同步更新了 2 处引用/.test(calls.toast.join('|')), calls.toast.join('|'));
    ok('有引用：改完重读正文', calls.reload === 1, 'reload=' + calls.reload);

    // 7. 被改写的笔记不止当前这篇：缓存必须逐个作废，否则切过去还是旧引用
    const { menu: m2, dlg: d2, calls: c2 } = setup({
      preview: { ok: true, total: 5, affected: [{ node_id: 7, count: 3 }, { node_id: 8, count: 2 }], skipped: [] },
      rename: { id: 'att_1', name: '11华游蛇.jpeg', changed: true,
        sync: { changed: 5, affected: [{ node_id: 7, count: 3 }, { node_id: 8, count: 2 }] } },
      openId: 1,
    });
    m2.rename(ITEM);
    d2.body.children.find((c) => c.tagName === 'input').value = '11华游蛇.jpeg';
    await press(d2);
    await press(d2);
    ok('别的笔记：缓存逐个作废', c2.cleared.sort().join(',') === '7,8', 'cleared=' + c2.cleared.join(','));
    ok('别的笔记：当前这篇不重读', c2.reload === 0, 'reload=' + c2.reload);

    // 8. 当前这篇也在被改写的清单里：既要作废也要重读
    const { menu: m3, dlg: d3, calls: c3 } = setup({
      preview: { ok: true, total: 2, affected: [{ node_id: 3, count: 2 }], skipped: [] },
      rename: { id: 'att_1', name: '11华游蛇.jpeg', changed: true,
        sync: { changed: 2, affected: [{ node_id: 3, count: 2 }] } },
      openId: 3,
    });
    m3.rename(ITEM);
    d3.body.children.find((c) => c.tagName === 'input').value = '11华游蛇.jpeg';
    await press(d3);
    await press(d3);
    ok('当前这篇：缓存作废', c3.cleared.join(',') === '3', 'cleared=' + c3.cleared.join(','));
    ok('当前这篇：重读一次', c3.reload === 1, 'reload=' + c3.reload);
  }

  // 3. 只有跳过项（total=0）：也要进确认，并说明无法自动同步
  {
    const preview = { ok: true, total: 0, affected: [], skipped: [{ node_id: 9, reason: 'ambiguous', count: 1 }] };
    const { menu, dlg, calls } = setup({ preview });
    menu.rename(ITEM);
    await press(dlg);
    ok('仅跳过项：仍进确认', calls.rename.length === 0 && dlg.closed === 0);
    const warn = dlg.body.children.find((c) => c.tagName === 'div');
    ok('仅跳过项：提示无法自动同步', !!warn && /无法自动同步/.test(warn.textContent),
      warn && warn.textContent);
    ok('仅跳过项：hint 说明要手动改', /手动改/.test(dlg.hintEl.textContent), dlg.hintEl.textContent);
  }

  // 4. 预览接口挂了：不阻断，退回直接改名
  {
    const { menu, dlg, calls } = setup({ previewError: true });
    menu.rename(ITEM);
    await press(dlg);
    ok('预览失败：仍能改名', calls.rename.length === 1, 'rename=' + calls.rename.length);
  }

  // 5. 草稿没保存上：不许改名
  {
    const { menu, dlg, calls } = setup({
      preview: { ok: true, total: 1, affected: [{ node_id: 1, count: 1 }], skipped: [] },
      editor: { dirty: true, flush: () => Promise.resolve(false) },
    });
    menu.rename(ITEM);
    await press(dlg);
    ok('草稿没存上：不改名', calls.rename.length === 0, 'rename=' + calls.rename.length);
    ok('草稿没存上：提示先保存', /先按 Ctrl\+S/.test(calls.toast.join('|')), calls.toast.join('|'));
  }

  // 6. 草稿脏但能存上：先存再改名
  {
    let flushed = 0;
    const { menu, dlg, calls } = setup({
      preview: { ok: true, total: 0, affected: [], skipped: [] },
      editor: { dirty: true, flush: () => { flushed += 1; return Promise.resolve(true); } },
    });
    menu.rename(ITEM);
    await press(dlg);
    ok('草稿脏：先 flush 再改名', flushed === 1 && calls.rename.length === 1,
      'flush=' + flushed + ' rename=' + calls.rename.length);
  }

  // 7. 看过清单后又改了名字：按新名字重算，不能拿旧名字悄悄改
  {
    const { menu, dlg, calls } = setup({
      preview: { ok: true, total: 2, affected: [{ node_id: 1, count: 2 }], skipped: [] },
    });
    menu.rename(ITEM);
    const input = dlg.body.children.find((c) => c.tagName === 'input');
    input.value = '11华游蛇.jpeg';
    await press(dlg);
    input.value = '12华游蛇.jpeg';                     // 看完清单改主意
    await press(dlg);
    ok('改主意：按新名字重新预览', calls.preview.length === 2
      && calls.preview[1].name === '12华游蛇.jpeg', JSON.stringify(calls.preview));
    ok('改主意：还没改名', calls.rename.length === 0, 'rename=' + calls.rename.length);
    ok('改主意：清单换成新名字', /12华游蛇/.test(dlg.hintEl.textContent), dlg.hintEl.textContent);
    await press(dlg);
    ok('改主意：第二下改的是新名字', calls.rename.length === 1
      && calls.rename[0].name === '12华游蛇.jpeg', JSON.stringify(calls.rename));
  }

  // 8. 后端会消毒名字：确认页与提交都用落盘的那个
  {
    const { menu, dlg, calls } = setup({
      preview: { ok: true, total: 1, affected: [{ node_id: 1, count: 1 }], skipped: [],
        name: '11_华游蛇.jpeg' },
    });
    menu.rename(ITEM);
    const input = dlg.body.children.find((c) => c.tagName === 'input');
    input.value = '11:华游蛇.jpeg';                    // 冒号在 Windows 上非法
    await press(dlg);
    ok('消毒名：确认页写真实名字', /11_华游蛇/.test(dlg.hintEl.textContent), dlg.hintEl.textContent);
    await press(dlg);
    ok('消毒名：提交的是真实名字', calls.rename[0] && calls.rename[0].name === '11_华游蛇.jpeg',
      JSON.stringify(calls.rename));
  }

  // 9. 加密笔记：只说「没法检查」，不编「0 处」
  {
    const { menu, dlg } = setup({
      preview: { ok: true, total: 0, affected: [],
        skipped: [{ node_id: 9, reason: 'encrypted', count: 0 }] },
    });
    menu.rename(ITEM);
    await press(dlg);
    const note = dlg.body.children.find((c) => c.tagName === 'div');
    ok('加密笔记：单独一句提醒', !!note && /加密笔记/.test(note.textContent),
      note && note.textContent);
    ok('加密笔记：不写「0 处」', !!note && !/0 处/.test(note.textContent),
      note && note.textContent);
  }

  // 10. 撞名：没有引用也要停下来提醒一次（别人的裸名引用会变歧义）
  {
    const { menu, dlg, calls } = setup({
      preview: { ok: true, total: 0, affected: [], skipped: [], name_taken: 2 },
    });
    menu.rename(ITEM);
    const input = dlg.body.children.find((c) => c.tagName === 'input');
    input.value = '风景.jpeg';
    await press(dlg);
    ok('撞名：即使零引用也进确认页', calls.rename.length === 0 && /同名附件/.test(
      dlg.body.children.map((c) => c.textContent).join('|')), 'rename=' + calls.rename.length);
    await press(dlg);
    ok('撞名：确认后才改名', calls.rename.length === 1, 'rename=' + calls.rename.length);
  }

  // 11. 名字清空：提示而不是静默
  {
    const { menu, dlg, calls } = setup({
      preview: { ok: true, total: 0, affected: [], skipped: [] },
    });
    menu.rename(ITEM);
    dlg.body.children.find((c) => c.tagName === 'input').value = '   ';
    await press(dlg);
    ok('空名字：不改名', calls.rename.length === 0, 'rename=' + calls.rename.length);
    ok('空名字：给出提示', /名字不能为空/.test(calls.toast.join('|')), calls.toast.join('|'));
  }

  console.log(failed ? `\n${failed} 条未通过` : '\n全部断言通过');
  process.exit(failed ? 1 : 0);
}

main().catch((err) => { console.error(err); process.exit(1); });
