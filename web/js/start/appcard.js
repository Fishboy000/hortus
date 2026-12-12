/* 起始页图标卡片的 DOM 工厂：一张卡 = 52px 图标块 + 站名 + 链接。
   从 `apps.js` 拆出来（那边撞了 B 类 400 行红线）：这里全是不带状态的
   「数据 → 元素」，不读 apps 数组、不碰保存；拖动 / 键盘 / 右键都只认产出物。

   卡片一律 `target="_blank"` + `rel=noopener`：另开标签再切过去，起始页不动
   （裸 href 就地导航会顶掉整块 WebView2）。图标三种模式：auto（`/icon/fetch`）/
   text（文字 + 底色，文字色按底色亮度自动黑 / 白）/ url（自定义图片地址）；
   抓不到一律退首字母，页面上不留破图。

   **必须在 `apps.js` 之前加载**（与 core.js 同级：没有它就没有图标盘）。
   纯函数（initial / inkOn）挂 module.exports，Node 侧可测；两个 DOM 工厂
   要 document / Image，走 tools/_start_*.js 的假 DOM。 */

(function (G, isNode) {
  'use strict';

  /* 首字母兜底：中文取第一个字，英文转大写 */
  function initial(name) {
    var text = String(name || '').trim();
    return text ? text.charAt(0).toUpperCase() : '?';
  }

  /* 底色上该用黑字还是白字：按相对亮度，阈值 0.62 偏保守（宁可黑字，
     白字压在浅色底上最先糊）。只认 #rgb / #rrggbb，认不出就当深底给白字。 */
  function inkOn(hex) {
    var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(hex || '');
    if (!m) return '#fff';
    var raw = m[1];
    if (raw.length === 3) raw = raw[0] + raw[0] + raw[1] + raw[1] + raw[2] + raw[2];
    var r = parseInt(raw.slice(0, 2), 16);
    var g = parseInt(raw.slice(2, 4), 16);
    var b = parseInt(raw.slice(4, 6), 16);
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 > 0.62 ? '#1b1d22' : '#fff';
  }

  /* 深色单色 logo 压在深色毛玻璃上等于隐形：GitHub 的 favicon 是纯黑猫
     （实测不透明像素均值 (23,21,21)），图标块底又是 rgba(22,22,24,.32) 的
     半透明玻璃，两者差不到 2/255，看着就像「图标整块变淡 / 没了」。这不是
     设了透明度——是黑图标配黑底。判据取「又暗又无彩」，只给这类铺浅底：
     彩色图标（红底、蓝底）本身对比够，铺白底反而难看。
     阈值来自 data/cache/icons 全量取样：GitHub lum .085 / chroma 2 命中；
     浅灰 lum .839、红 lum .496 chroma 114、蓝 chroma 153 都不命中。 */
  var DARK_LUM = 0.30, DARK_CHROMA = 40;

  function isDarkInk(r, g, b) {
    var lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
    var chroma = Math.max(r, g, b) - Math.min(r, g, b);
    return lum < DARK_LUM && chroma < DARK_CHROMA;
  }

  /* 取样：`/icon/fetch` 是同源，画布读得到像素。**任何一步失败都返回 null**，
     调用方当「彩色图标」处理（不加底）——宁可维持现状，也不能让一块拿不到
     2d 上下文的假 DOM 把整盘图标搞成空白。 */
  function darkInk(img) {
    try {
      var cv = document.createElement('canvas');
      cv.width = cv.height = 24;
      var g = cv.getContext('2d');
      if (!g) return null;
      g.drawImage(img, 0, 0, 24, 24);
      var d = g.getImageData(0, 0, 24, 24).data;
      var r = 0, gg = 0, b = 0, n = 0, i;
      for (i = 0; i < d.length; i += 4) {
        if (d[i + 3] < 128) continue;      /* 透明边不算色，否则暗底透明图会误判 */
        r += d[i]; gg += d[i + 1]; b += d[i + 2]; n++;
      }
      if (!n) return null;
      return isDarkInk(r / n, gg / n, b / n);
    } catch (e) { return null; }
  }

  /* 图标块：文字模式当场出字，其余先放首字母、图加载成功再换掉（onload 才换，
     免得 src 报错时留一个空块） */
  function iconBox(app) {
    var box = document.createElement('span');
    box.className = 'app-ico';
    box.textContent = app.iconType === 'text'
      ? (app.icon || initial(app.name)) : initial(app.name);
    if (app.iconType === 'text' && app.bg) {
      box.classList.add('is-text');
      box.style.background = app.bg;
      box.style.color = inkOn(app.bg);
      return box;
    }
    var img = new Image();
    img.alt = '';
    img.draggable = false;
    img.onload = function () {
      box.textContent = '';
      box.appendChild(img);
      if (darkInk(img)) box.classList.add('on-light');
    };
    img.src = app.iconType === 'url' && app.icon
      ? app.icon : '/icon/fetch?u=' + encodeURIComponent(app.url);
    return box;
  }

  /* href 用 setAttribute 写：dragorder 摘还 href 走 get/setAttribute 口径。
     编辑与删除不在卡上（右键菜单），所以这里不再挂任何按钮。 */
  function card(app) {
    var link = document.createElement('a');
    link.className = 'app';
    link.setAttribute('href', app.url);
    link.title = app.url;
    link.target = '_blank';
    link.rel = 'noopener';
    link.draggable = false;
    link.dataset.id = app.id;
    link.appendChild(iconBox(app));

    var label = document.createElement('span');
    label.className = 'app-name';
    label.textContent = app.name;
    link.appendChild(label);
    return link;
  }

  var pure = {
    initial: initial, inkOn: inkOn, isDarkInk: isDarkInk,
    darkInk: darkInk, iconBox: iconBox, card: card
  };

  if (isNode) { module.exports = pure; }
  if (G) {
    G.DGStart = G.DGStart || {};
    G.DGStart.appCard = pure;
  }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
