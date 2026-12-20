window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 手机 ↔ 电脑互联同步的二维码：电脑端把「本机地址 + 6 位配对码」编成 QR，
// 手机端扫一下自动填地址和配对码并发起同步（不依赖手输）。
// 二维码内容：hortus-sync://pair?address=192.168.0.100:8787&code=123456
// 依赖 web/vendor/qrcode.js（MIT，全局 qrcode(typeNumber, ecLevel)）。

const PREFIX = 'hortus-sync://pair';

function pickAddress(list) {
  const arr = (list || []).map((x) => String(x || '').trim()).filter(Boolean);
  const rank = (a) => (
    /^192\.168\./.test(a) ? 0
      : /^10\./.test(a) ? 1
        : /^172\.(1[6-9]|2\d|3[01])\./.test(a) ? 2
          : /^169\.254\./.test(a) ? 4 : 3
  );
  return arr.slice().sort((a, b) => rank(a) - rank(b))[0] || '';
}

function buildPayload(address, code) {
  return PREFIX + '?address=' + encodeURIComponent(address) + '&code=' + encodeURIComponent(code);
}

function parsePair(text) {
  const raw = String(text || '').trim();
  if (!raw) return null;
  let address = '';
  let code = '';
  if (raw.charAt(0) === '{') {
    try {
      const obj = JSON.parse(raw);
      address = String(obj.address || '').trim();
      code = String(obj.code || '').trim();
    } catch (e) {
      return null;
    }
  } else {
    try {
      const url = new URL(raw);
      if (url.protocol !== 'hortus-sync:' || !url.searchParams) return null;
      address = String(url.searchParams.get('address') || '').trim();
      code = String(url.searchParams.get('code') || '').trim();
    } catch (e) {
      return null;
    }
  }
  if (!/^[A-Za-z0-9._-]+:\d{2,5}$/.test(address)) return null;
  if (!/^\d{6}$/.test(code)) return null;
  return { address, code };
}

function svgNode(tag, attrs) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  Object.keys(attrs || {}).forEach((key) => node.setAttribute(key, attrs[key]));
  return node;
}

function emptyHint(host, text) {
  host.textContent = '';
  const hint = document.createElement('div');
  hint.className = 'sync-qr-empty';
  hint.textContent = text;
  host.appendChild(hint);
}

function qrPath(qr, count, margin) {
  let d = '';
  for (let r = 0; r < count; r++) {
    for (let c = 0; c < count; c++) {
      if (qr.isDark(r, c)) d += 'M' + (c + margin) + ' ' + (r + margin) + 'h1v1h-1z';
    }
  }
  return d;
}

function renderQr(host, text) {
  if (!host) return false;
  if (typeof qrcode !== 'function') {
    emptyHint(host, '二维码组件未加载');
    return false;
  }
  try {
    const qr = qrcode(0, 'M');
    qr.addData(text);
    qr.make();
    const count = qr.getModuleCount();
    const margin = 3;
    const total = count + margin * 2;
    const svg = svgNode('svg', {
      viewBox: '0 0 ' + total + ' ' + total,
      class: 'sync-qr-svg',
      role: 'img',
      'aria-label': '互联同步二维码',
    });
    svg.appendChild(svgNode('rect', { width: total, height: total, fill: '#fff' }));
    svg.appendChild(svgNode('path', { d: qrPath(qr, count, margin), fill: '#111' }));
    host.textContent = '';
    host.appendChild(svg);
    return true;
  } catch (e) {
    emptyHint(host, '二维码生成失败');
    return false;
  }
}

G.settingsSyncQr = { pickAddress, buildPayload, parsePair, renderQr };
})(window.Garden);