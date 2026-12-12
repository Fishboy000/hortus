/* 桌宠 · 键位表浮层（2026-12-10 留档，未挂载；配合 pet-hotkeys.js）
 *
 * H 键弹出的那张表：固定右上角、三组两列、可滚动。DOM 和样式全在 JS 里建，
 * 不碰 .css，也不受 CSP 的 style-src 约束。
 * 要重新启用：与 pet-hotkeys.js 一起复制回 web/js/components/，见那边文件头的三步。
 */
(function (G) {
  'use strict';
  if (!G || !G.pet) return;

  let box = null;

  function el(tag, css, text) {
    const n = document.createElement(tag);
    if (css) Object.assign(n.style, css);
    if (text != null) n.textContent = text;
    return n;
  }

  function row(k, label) {
    const r = el('div', {
      display: 'flex', gap: '6px', alignItems: 'baseline',
      padding: '1px 0', whiteSpace: 'nowrap',
    });
    r.appendChild(el('b', {
      flex: '0 0 34px', color: '#ffd479', fontWeight: '600',
      fontFamily: 'Consolas, monospace',
    }, k));
    r.appendChild(el('span', { color: '#e8e8ea' }, label));
    return r;
  }

  function build(groups, hint) {
    const b = el('div', {
      position: 'fixed', right: '10px', top: '10px', zIndex: '99999',
      width: '306px', maxHeight: 'calc(100vh - 20px)', overflowY: 'auto',
      padding: '10px 12px 8px', boxSizing: 'border-box',
      background: 'rgba(22, 24, 30, .94)', color: '#e8e8ea',
      border: '1px solid rgba(255,255,255,.14)', borderRadius: '10px',
      boxShadow: '0 8px 28px rgba(0,0,0,.4)',
      font: '11px/1.55 "Microsoft YaHei", system-ui, sans-serif',
      userSelect: 'none',
    });
    b.id = 'petHotkeysSheet';

    b.appendChild(el('div', {
      display: 'flex', justifyContent: 'space-between', alignItems: 'baseline',
      marginBottom: '4px',
    }, ''));
    b.firstChild.appendChild(el('span', {
      fontSize: '12px', fontWeight: '700', color: '#fff',
    }, '大肥鱼 · 键位表'));
    b.firstChild.appendChild(el('span', { color: '#8b8f98' }, 'H 关闭'));

    groups.forEach(function (g) {
      b.appendChild(el('div', {
        margin: '7px 0 2px', color: '#8fd6a8', fontSize: '10px',
        letterSpacing: '.08em',
      }, g.title));
      const grid = el('div', {
        display: 'grid', gridTemplateColumns: '1fr 1fr', columnGap: '10px',
      });
      g.rows.forEach(function (r) { grid.appendChild(row(r[0], r[1])); });
      b.appendChild(grid);
    });

    if (hint) {
      b.appendChild(el('div', {
        marginTop: '8px', paddingTop: '6px', borderTop: '1px solid rgba(255,255,255,.1)',
        color: '#9aa0aa', whiteSpace: 'normal',
      }, hint));
    }
    const foot = el('div', {
      marginTop: '6px', color: '#6f747d', cursor: 'pointer', textAlign: 'right',
    }, '点这里关闭');
    foot.addEventListener('click', close);
    b.appendChild(foot);
    return b;
  }

  function close() {
    if (!box) return;
    box.remove();
    box = null;
  }

  function open(groups, hint) {
    close();
    box = build(groups, hint);
    document.body.appendChild(box);
  }

  function toggle(groups, hint) {
    if (box) close(); else open(groups, hint);
  }

  G.pet.hotkeysSheet = { open: open, close: close, toggle: toggle, isOpen: function () { return !!box; } };
})(window.Garden);
