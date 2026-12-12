window.Garden = window.Garden || {};
(function (G) {
'use strict';
if (G.ctxmenu && G.ctxmenu.init) G.ctxmenu.init();
document.getElementById('demoReopen').addEventListener('click', () => G.graphview.open());
G.graphview.open();
})(window.Garden);
