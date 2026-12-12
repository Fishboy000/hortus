"""收藏夹浮层（注入网页那一层）的渲染 / 交互冒烟：真 Chromium，不启软件。

为什么要有这条：面板从应用页 DOM 搬进了网页的 shadow DOM，假 DOM 跑不出
`adoptedStyleSheets`、`getBoundingClientRect`、事件委托这些真行为。这里把
model.js + panel.js + panel-form.js + css 内联进一张本地页，用 Edge 的
headless 跑一遍，断言写在页面里、结果经 `--dump-dom` 收回。

覆盖：渲染（宽高 / 行数 / 页签数）、搜索过滤、点行打开并收窗、右键菜单项、
移动到 / 删除两段式、新建分组与编辑表单、Esc 关闭、再开；收藏至卡片的四条关闭路径
（× / 保存 / 再点一次星 / 点网页空白）与落点（top / right 照推送、不出页面右边）。

用法：python tools/_bm_panel_probe.py   （退出码 0 = 全过）
产物：tools/_bm_panel_probe.html（临时，可重复生成）
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PF86 = os.environ.get("ProgramFiles(x86)") or os.environ.get("ProgramFiles") or ""
EDGE = Path(os.environ.get("EDGE") or (Path(_PF86) / "Microsoft" / "Edge" / "Application" / "msedge.exe"))

SRC = ["web/js/bm/model.js", "web/js/bm/panel.js", "web/js/bm/panel-form.js",
       "web/js/bm/save-panel.js", "web/js/bm/plugin-panel.js"]
CSS = "web/css/bm-panel.css"

ITEMS = [
    {"id": "b1", "name": "MDN 文档", "url": "https://developer.mozilla.org/docs", "group": "前端", "at": 300},
    {"id": "b2", "name": "React", "url": "https://react.dev/", "group": "前端", "at": 200},
    {"id": "b3", "name": "菜谱", "url": "https://cook.example.com/a", "group": "生活", "at": 100},
    {"id": "b4", "name": "旧收藏", "url": "https://old.example.com/", "group": "", "at": 400},
]

_TEST_JS = r"""
(function () {
  var calls = [], opens = [], out = [];
  window.reportBm = function (text) { try { calls.push(JSON.parse(text)); } catch (e) { calls.push({ act: 'bad' }); } };
  window.open = function (url) { opens.push(url); return null; };

  function host() { return document.querySelector('[data-garden-bm]'); }
  function sr() { var h = host(); return h && h.shadowRoot; }
  function rows() { var s = sr(); return s ? s.querySelectorAll('.row') : []; }
  function tabs() { var s = sr(); return s ? s.querySelectorAll('.tab') : []; }
  function menu() { var s = sr(); return s && s.querySelector('.menu'); }
  function card() { var s = sr(); return s && s.querySelector('.card'); }
  function click(node) {
    var e = new MouseEvent('click', { bubbles: true, cancelable: true });
    node.dispatchEvent(e);
  }
  function put(name, ok, extra) { out.push({ name: name, ok: !!ok, extra: extra || '' }); }
  /* 滑轨是伪元素样式，getComputedStyle 量不到；直接查 adopt 进去的规则在不在。 */
  function cssHas(sel, hostSel) {
    var h = document.querySelector(hostSel);
    if (!h || !h.shadowRoot) { return false; }
    var sheets = h.shadowRoot.adoptedStyleSheets || [];
    for (var i = 0; i < sheets.length; i++) {
      var rules = sheets[i].cssRules || [];
      for (var j = 0; j < rules.length; j++) {
        if (rules[j].selectorText && rules[j].selectorText.indexOf(sel) >= 0) { return true; }
      }
    }
    return false;
  }
  function last() { return calls[calls.length - 1] || {}; }

  function step1() {
    window.__gardenBm.render({ items: ITEMS, groups: GROUPS });
    var h = host();
    put('面板可见', h && h.style.display === 'block');
    put('宽度 400', h && Math.round(h.getBoundingClientRect().width) === 400,
      h ? h.getBoundingClientRect().width : 'no host');
    put('高度不超过 560', h && h.getBoundingClientRect().height <= 560.5,
      h ? h.getBoundingClientRect().height : 'no host');
    put('四行收藏', rows().length === 4, String(rows().length));
    put('页签 全部+未分组+2 组', tabs().length === 4, String(tabs().length));
    put('页签计数正确', tabs().length && tabs()[0].textContent.indexOf('4') >= 0,
      tabs().length ? tabs()[0].textContent : '');

    var q = sr().querySelector('.q');
    q.value = 'mdn';
    q.dispatchEvent(new Event('input', { bubbles: true }));
    put('搜索过滤命中 1', rows().length === 1, String(rows().length));
    q.value = '';
    q.dispatchEvent(new Event('input', { bubbles: true }));
    put('清词恢复 4', rows().length === 4, String(rows().length));

    var gtab = tabs()[2];
    click(gtab);
    put('切到分组只剩 2', rows().length === 2, String(rows().length));
    click(tabs()[0]);
  }

  function step2() {
    var rowId = rows()[0].getAttribute('data-id'), want = null;
    for (var i = 0; i < ITEMS.length; i += 1) {
      if (String(ITEMS[i].id) === String(rowId)) { want = ITEMS[i].url; break; }
    }
    click(rows()[0]);
    var opened = calls.filter(function (c) { return c.act === 'open'; });
    put('点条目交宿主开标签', opened.length === 1 && opened[0].url === want,
      JSON.stringify(opened));
    put('点条目回 close', last().act === 'close', JSON.stringify(last()));
    put('点条目后面板收起', host().style.display === 'none');

    window.__gardenBm.open();
    put('再开可见', host().style.display === 'block');
    put('再开数据还在', rows().length === 4, String(rows().length));

    var row = rows()[0];
    row.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 120, clientY: 120 }));
    var m = menu();
    put('右键出菜单', m && !m.hidden);
    put('菜单项数 = 3+3 分组+1 删除', m && m.querySelectorAll('.mi').length === 7,
      m ? String(m.querySelectorAll('.mi').length) : '');
    var items = m ? m.querySelectorAll('.mi') : [];
    put('当前分组禁用', items.length > 3 && items[3].disabled === true,
      items.length > 3 ? String(items[3].disabled) : '');
    put('移动到未分组可用', items.length > 4 && items[4].disabled === false,
      items.length > 4 ? String(items[4].disabled) : '');
    click(items[4]);
    put('移动到回 move', last().act === 'move' && last().group === '前端', JSON.stringify(last()));
    put('移动后面板仍开着', host().style.display === 'block');
  }

  function step3() {
    window.__gardenBm.render({ items: ITEMS, groups: GROUPS });
    var row = rows()[0];
    row.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 100, clientY: 100 }));
    var del = menu().querySelectorAll('.mi');
    del = del[del.length - 1];
    var before = calls.length;
    click(del);
    put('删除第一下不发请求', calls.length === before, String(calls.length - before));
    put('删除第一下变确认', del.textContent.indexOf('再点') >= 0, del.textContent);
    click(del);
    put('删除第二下回 remove', last().act === 'remove', JSON.stringify(last()));

    var add = sr().querySelector('[data-act="group"]');
    click(add);
    put('新建分组出表单', card() && !card().hidden);
    var input = card().querySelector('.f-group');
    input.value = '新组';
    click(card().querySelector('[data-f="ok"]'));
    put('新建分组回 group_add', last().act === 'group_add' && last().group === '新组',
      JSON.stringify(last()));

    row = rows()[0];
    row.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 100, clientY: 100 }));
    click(menu().querySelectorAll('.mi')[2]);
    put('编辑出表单', card() && !card().hidden && !!card().querySelector('.f-name'));
    card().querySelector('.f-name').value = '改名了';
    click(card().querySelector('[data-f="ok"]'));
    put('编辑回 update', last().act === 'update' && last().name === '改名了',
      JSON.stringify(last()));
  }


  /* ---- 收藏至卡片（bm/save-panel.js） ---- */
  var favCalls = [];
  function lastFav() { return favCalls[favCalls.length - 1] || {}; }

  function step5() {
    window.reportFav = function (text) { favCalls.push(JSON.parse(text)); };
    var fav = window.__gardenFav;
    var data = { url: 'https://x.test/', name: '页面标题', group: '', hit: false,
      folders: [{ group: '', count: 1 }, { group: 'AI', count: 2 }], top: 60, right: 12 };
    fav.open(data);
    var fh = document.querySelector('[data-garden-fav]');
    put('收藏至卡片可见', fh && fh.style.display === 'block');
    var fsr = fh && fh.shadowRoot;
    put('标题 = 收藏至', fsr && fsr.querySelector('.ftitle').textContent === '收藏至',
      fsr ? fsr.querySelector('.ftitle').textContent : '');
    put('名称预填页面标题', fsr && fsr.querySelector('.fname').value === '页面标题');
    put('分组两行 + 新建行', fsr && fsr.querySelectorAll('.frow').length === 3,
      fsr ? String(fsr.querySelectorAll('.frow').length) : '');
    put('未收藏时不显示移除', fsr && fsr.querySelector('.frm').hidden === true);
    click(fsr.querySelectorAll('.frow')[1]);          // 索引 0 = 未分组，1 = AI，2 = 新建行
    put('选中分组高亮', fsr.querySelectorAll('.frow')[1].classList.contains('on'));
    click(fsr.querySelector('[data-act="save"]'));
    put('保存回 save(AI)', lastFav().act === 'save' && lastFav().group === 'AI',
      JSON.stringify(lastFav()));
    put('保存后卡片收起', fh.style.display === 'none');

    fav.open(Object.assign({}, data, { hit: true, group: 'AI', name: '旧的收藏名' }));
    put('已收藏显示移除', fsr.querySelector('.frm').hidden === false);
    push_name_hint(fsr);
    click(fsr.querySelector('[data-act="remove"]'));
    put('移除回 remove', lastFav().act === 'remove', JSON.stringify(lastFav()));

    fav.open(data);
    click(fsr.querySelector('[data-new]'));
    var input = fsr.querySelector('.fnewinput');
    put('新建文件夹出输入框', !!input);
    input.value = '新组';
    click(fsr.querySelector('[data-act="save"]'));
    put('新建文件夹回 save(新组)', lastFav().group === '新组', JSON.stringify(lastFav()));

    fav.open(data);
    click(fsr.querySelector('[data-act="manage"]'));
    put('去管理页回 manage', lastFav().act === 'manage', JSON.stringify(lastFav()));

    /* 收起的四条路：× / 保存 / 再点一次星 / 点网页空白。前两条上面已经验过，
       这里补后两条——它们决定「面板能不能顺手关掉」。 */
    fav.open(data);
    put('开一次就亮', fh.style.display === 'block');
    fav.open(data);                                   // 再点一次星 = 收起（判断在网页里做）
    put('再点一次星收起', fh.style.display === 'none');
    put('再点一次星回 close', lastFav().act === 'close', JSON.stringify(lastFav()));

    fav.open(data);
    click(fsr.querySelector('.ftitle'));              // 点面板自己不算「点外面」
    put('点面板里面不收', fh.style.display === 'block');
    var before = favCalls.length;
    document.body.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
    put('点网页空白收起', fh.style.display === 'none');
    put('点网页空白回 close', lastFav().act === 'close' && favCalls.length === before + 1,
      JSON.stringify(favCalls.slice(before)));

    fav.open(data);
    fsr.querySelector('.fwrap').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    put('Esc 收起', fh.style.display === 'none' && lastFav().act === 'close',
      JSON.stringify(lastFav()));

    fav.open(Object.assign({}, data, { top: 8, right: 147 }));
    var fr = fh.getBoundingClientRect();
    put('面板贴在推下来的位置', Math.round(fr.top) === 8
      && Math.round(window.innerWidth - fr.right) === 147,
      Math.round(fr.top) + '/' + Math.round(window.innerWidth - fr.right));
    put('面板不出页面右边', fr.right <= window.innerWidth + 0.5,
      fr.right + ' vs ' + window.innerWidth);
    window.__gardenFav.close();
    /* 收藏夹浮层刚才被上面那一下 mousedown 顺手收掉了：还给 step4，它要验 Esc。 */
    window.__gardenBm.render({ items: ITEMS, groups: GROUPS });
  }

  /* ---- 插件管理浮层（bm/plugin-panel.js） ---- */
  var plCalls = [];
  function lastPl() { return plCalls[plCalls.length - 1] || {}; }
  function prows(pr) { return pr ? pr.querySelectorAll('.pl-row') : []; }
  function rowOf(pr, id) {
    var all = prows(pr);
    for (var i = 0; i < all.length; i += 1) {
      if (all[i].getAttribute('data-id') === id) { return all[i]; }
    }
    return null;
  }

  function step6() {
    window.reportPlugin = function (text) { plCalls.push(JSON.parse(text)); };
    var P = window.__gardenPlugin;
    var LANGS = [['chinese_simplified', '简体中文'], ['english', '英语']];
    P.open({
      ndm: { found: true, version: '1.9.91' },
      langs: LANGS,
      currentLang: 'chinese_simplified',
      prefs: {
        translate: { enabled: false, shown: true },
        ndm: { enabled: true, shown: false },
      },
    });
    var ph = document.querySelector('[data-garden-plugin]');
    put('插件面板可见', ph && ph.style.display === 'block');
    var pr = ph && ph.shadowRoot;
    put('插件标题 = 插件管理', pr && pr.querySelector('.ftitle').textContent === '插件管理',
      pr ? pr.querySelector('.ftitle').textContent : '');
    put('两行插件（翻译/NDM）', prows(pr).length === 2, String(prows(pr).length));
    put('已删除的附件检测不显示', !rowOf(pr, 'downloader'));
    put('每行各有一个悬浮点', pr && pr.querySelectorAll('.pl-more').length === 2);
    put('扩展显示已接入', rowOf(pr, 'ndm').querySelector('.pl-pill').textContent === '已接入',
      rowOf(pr, 'ndm').querySelector('.pl-pill').textContent);
    put('版本写进说明', /1\.9\.91/.test(rowOf(pr, 'ndm').querySelector('.pl-desc').textContent));
    put('默认没有灰条目', !rowOf(pr, 'ndm').classList.contains('off'));

    /* 翻译条目：语种菜单与顶栏图标右键同一份数据，选中项打勾，选完回 lang 动作 */
    var trow = rowOf(pr, 'translate');
    put('翻译条目在列表里', !!trow && /网页翻译/.test(trow.querySelector('.pl-name').textContent));
    put('翻译默认停用画灰', trow.classList.contains('off'));
    put('翻译条目 pill = 已停用', trow.querySelector('.pl-pill').textContent === '已停用');
    var tlangs = trow.querySelectorAll('.pl-langs .mi.lang');
    put('语种菜单两行', tlangs.length === 2, String(tlangs.length));
    put('当前语种打勾', tlangs[0].classList.contains('on') && !tlangs[1].classList.contains('on'));
    click(tlangs[1]);
    put('选语种回 lang(english)', lastPl().act === 'lang' && lastPl().code === 'english',
      JSON.stringify(lastPl()));
    /* 右键这一行 = 同一份菜单（含语种区）；host.getBoundingClientRect 在探针里
       返回 0，placeMenu 夹到左上角，测的是「打开了 + 语种还在」 */
    var tmenu = trow.querySelector('.pl-menu');
    tmenu.hidden = true;
    trow.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
    put('右键翻译条目打开同份菜单', !tmenu.hidden
      && tmenu.querySelectorAll('.pl-langs .mi.lang').length === 2);

    var nmenu = rowOf(pr, 'ndm').querySelector('.pl-menu');
    var tmenu = rowOf(pr, 'translate').querySelector('.pl-menu');
    tmenu.hidden = true;
    put('菜单初始收起', nmenu.hidden && tmenu.hidden);
    click(rowOf(pr, 'ndm').querySelector('.pl-more'));
    put('三点打开自己的菜单', !nmenu.hidden && tmenu.hidden);
    put('菜单两项：禁用 + 显示',
      nmenu.querySelectorAll('.mi').length === 2
      && nmenu.querySelectorAll('.mi')[0].textContent === '禁用插件'
      && nmenu.querySelectorAll('.mi')[1].textContent === '在工具栏显示',
      nmenu.textContent);
    click(nmenu.querySelectorAll('.mi')[0]);
    put('禁用回 toggle(ndm,false)', lastPl().act === 'toggle' && lastPl().id === 'ndm'
      && lastPl().on === false, JSON.stringify(lastPl()));
    put('关掉的条目变灰', rowOf(pr, 'ndm').classList.contains('off'));
    put('菜单项文案跟着翻', rowOf(pr, 'ndm').querySelector('.pl-menu .mi').textContent === '启用插件',
      rowOf(pr, 'ndm').querySelector('.pl-menu .mi').textContent);
    put('点菜单后面板仍开着', ph.style.display === 'block');

    click(rowOf(pr, 'translate').querySelector('.pl-more'));
    put('开另一个菜单会收前一个', !tmenu.hidden && nmenu.hidden);

    P.state({
      ndm: { found: true, version: '1.9.91' },
      langs: LANGS,
      currentLang: 'chinese_simplified',
      prefs: {
        translate: { enabled: false, shown: true },
        ndm: { enabled: false, shown: true },
      },
    });
    put('工具栏图标点完只重画、不重开', ph.style.display === 'block'
      && rowOf(pr, 'ndm').classList.contains('off'));

    click(rowOf(pr, 'ndm').querySelector('.pl-more'));
    var wrapEl = pr.querySelector('.fwrap');
    wrapEl.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    put('Esc 先收菜单不关面板', nmenu.hidden && ph.style.display === 'block');
    wrapEl.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    put('再按 Esc 才关面板', ph.style.display === 'none');
    P.open({
      ndm: { found: true, version: '1.9.91' },
      langs: LANGS, currentLang: 'chinese_simplified',
      prefs: { ndm: { enabled: true, shown: false },
               translate: { enabled: false, shown: true } },
    });
    pr = ph.shadowRoot;
    click(pr.querySelector('[data-act="close"]'));
    put('关闭回 close', lastPl().act === 'close', JSON.stringify(lastPl()));
    put('插件面板收起', ph.style.display === 'none');

    /* 顶栏翻译图标右键：菜单画进网页自己的浮层（面板没开也能弹）。这正是用户
       报的两个 bug 的核心——应用页 DOM 被 WebView2 挡、Edge 原生菜单抢焦点。 */
    var fh = document.querySelector('[data-garden-plugin-float]');
    put('网页里备好语种浮层', !!fh);
    var fm = fh && fh.shadowRoot && fh.shadowRoot.querySelector('.pl-menu');
    put('浮层铺满但不吃网页鼠标', !!fh && fh.style.zIndex === '2147483647'
      && fh.style.pointerEvents === 'none',
      fh ? fh.style.zIndex + '/' + fh.style.pointerEvents : '');
    put('菜单本体接鼠标', !!fm && fm.style.pointerEvents === 'auto');
    P.menuAt(812, 46);
    put('面板关着也能弹语种浮层', !!fm && !fm.hidden);
    put('浮层贴应用页给的坐标', !!fm && fm.style.left === '812px' && fm.style.top === '46px',
      fm ? fm.style.left + ',' + fm.style.top : '');
    var fl = fm && fm.querySelectorAll('.pl-langs .mi.lang');
    put('浮层语种与面板同一份清单', !!fl && fl.length === 2
      && fl[0].classList.contains('on') && !fl[1].classList.contains('on'),
      fl ? fl.length + ' 行' : '无');
    /* 上一版浮层是普通 DOM，吃不到 adoptedStyleSheets，按钮裸奔成白底小方块。 */
    put('浮层吃到同一份面板 CSS', !!fm && fh.shadowRoot !== null
      && getComputedStyle(fm).backgroundColor.indexOf('34, 37, 45') >= 0,
      fm ? getComputedStyle(fm).backgroundColor : '无');
    put('语种按钮整行不换行', !!fl && fl.length && getComputedStyle(fl[0]).display === 'block'
      && getComputedStyle(fl[0]).whiteSpace === 'nowrap',
      fl && fl.length ? getComputedStyle(fl[0]).display + '/' + getComputedStyle(fl[0]).whiteSpace : '无');
    click(fl[1]);
    put('浮层选语种回 lang(english)', lastPl().act === 'lang' && lastPl().code === 'english',
      JSON.stringify(lastPl()));
    put('选完浮层收起', fm.hidden === true);
    P.menuAt(100, 100);
    document.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
    put('点网页别处收起浮层', fm.hidden === true);

    /* 滑轨：收藏夹列表 / 右键菜单 / 语种菜单这些会滚的容器都要有细轨，
       并且颜色走面板自己的 --bm-*（网页里没有应用页的 --scrollbar）。 */
    put('收藏夹列表画了细滑轨', cssHas('.list::-webkit-scrollbar-thumb', '[data-garden-bm]'));
    put('右键菜单画了细滑轨', cssHas('.menu::-webkit-scrollbar-thumb', '[data-garden-bm]'));
    put('语种菜单画了细滑轨', cssHas('.pl-langs::-webkit-scrollbar-thumb', '[data-garden-plugin]'));
    /* 没铺 --gdl-* 主题的网页会回落到兜底色，这是设计行为——只要变量有值就行。 */
    put('滑轨色走面板变量', !!fh
      && getComputedStyle(fh).getPropertyValue('--bm-scrollbar').trim().length > 0,
      fh ? getComputedStyle(fh).getPropertyValue('--bm-scrollbar') : '无');
  }

  function push_name_hint(fsr) {
    put('已收藏沿用收藏名', fsr.querySelector('.fname').value === '旧的收藏名',
      fsr.querySelector('.fname').value);
  }

  function step4() {
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    put('Esc 收起面板', host().style.display === 'none');
    put('Esc 回 close', last().act === 'close', JSON.stringify(last()));

    window.__gardenBm.open();
    put('空数据也能开', host().style.display === 'block');

    var pre = document.createElement('pre');
    pre.id = 'result';
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  }

  var ITEMS = window.__bmItems, GROUPS = window.__bmGroups;
  try {
    step1();
    step2();
    step3();
    step5();
    step6();
    step4();
  } catch (err) {
    out.push({ name: '脚本抛错', ok: false, extra: String(err && (err.stack || err.message)) });
    var pre = document.createElement('pre');
    pre.id = 'result';
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  }
})();
"""


def build() -> Path:
    """把源内联成一张页：model → 收藏夹浮层（含表单）→ 收藏至卡片 → 数据 → 测试。"""
    css = json.dumps((ROOT / CSS).read_text(encoding="utf-8"))
    model = (ROOT / SRC[0]).read_text(encoding="utf-8")
    panel = (ROOT / SRC[1]).read_text(encoding="utf-8").replace(
        "__BM_CSS__", css).replace(
        "__BM_FORM__", (ROOT / SRC[2]).read_text(encoding="utf-8"))
    save = (ROOT / SRC[3]).read_text(encoding="utf-8").replace("__BM_CSS__", css)
    plugin = (ROOT / SRC[4]).read_text(encoding="utf-8").replace("__BM_CSS__", css)
    body = [
        "<!doctype html><html><head><meta charset=\"utf-8\">",
        "<style>html,body{margin:0;height:100%;background:#1b1b1f}</style></head><body>",
        "<script>%s</script>" % model,
        "<script>%s</script>" % panel,
        "<script>%s</script>" % save,
        "<script>%s</script>" % plugin,
        "<script>window.__bmItems = %s; window.__bmGroups = %s;</script>"
        % (json.dumps(ITEMS, ensure_ascii=False), json.dumps(["前端", "生活"], ensure_ascii=False)),
        "<script>%s</script>" % _TEST_JS,
        "</body></html>",
    ]
    path = Path(tempfile.gettempdir()) / "_bm_panel_probe.html"
    path.write_text("\n".join(body), encoding="utf-8")
    return path


def _grab_result(page: Path) -> str:
    """用 CDP 把页面里 `#result` 的正文取回来。

    为什么不再用 `--dump-dom`：Edge 158 实测三种 headless 模式（`--headless` /
    `--headless=new` / `--headless=old`）都返回空输出、退出码 0，页面根本没被读过。
    CDP 这条路在同一个 Edge 上是稳的（音乐扩展那几套探针都走它）。
    """
    from cdp_shot import WsClient, cdp_call

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # Edge 退出后还会攥着 profile 里的缓存文件一会儿（WinError 32），清理失败不算错
    with tempfile.TemporaryDirectory(prefix="bm-panel-edge-",
                                     ignore_cleanup_errors=True) as profile:
        proc = subprocess.Popen(
            [str(EDGE), "--headless=new", "--disable-gpu", "--no-first-run",
             f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
             page.as_uri()],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            target = None
            deadline = time.time() + 40
            while time.time() < deadline and target is None:
                time.sleep(0.4)
                try:
                    raw = urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/json/list", timeout=3).read()
                    for item in json.loads(raw):
                        if item.get("type") == "page" and "_bm_panel_probe" in (item.get("url") or ""):
                            target = item
                except Exception:      # noqa: BLE001 - 端口还没起来，接着等
                    pass
            if target is None:
                return ""
            ws_path = "/" + target["webSocketDebuggerUrl"].split("://", 1)[1].split("/", 1)[1]
            ws = WsClient("127.0.0.1", port, ws_path)
            cdp_call(ws, "Runtime.enable", {}, 1)
            for _ in range(80):
                res = cdp_call(ws, "Runtime.evaluate", {
                    "expression": "(() => { const n = document.querySelector('#result');"
                                  " return n ? n.textContent : ''; })()",
                    "returnByValue": True}, 2)
                text = (res.get("result") or {}).get("value") or ""
                if text:
                    return text
                time.sleep(0.25)
            return ""
        finally:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run(page: Path) -> int:
    global EDGE
    if not EDGE.exists():
        EDGE = Path(shutil.which("msedge") or shutil.which("msedge.exe") or EDGE)
    if not EDGE.exists():
        print("找不到 Edge，跳过（可用 EDGE 指定路径）")
        return 0
    text = _grab_result(page)
    if not text:
        print("页面没跑出结果（CDP 取到的 #result 是空的）")
        return 1
    rows = json.loads(text)
    fails = 0
    for row in rows:
        if row["ok"]:
            print("  ok  %s" % row["name"])
        else:
            fails += 1
            print("FAIL  %s — %s" % (row["name"], row["extra"]))
    print("\n%d passed, %d failed" % (len(rows) - fails, fails))
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    page = build()
    try:
        sys.exit(run(page))
    finally:
        page.unlink(missing_ok=True)
