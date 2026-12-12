window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 前端事件总线。
// 后端推送（bridge → evaluate_js）也走这里：window.__bus.emit(...)
// 等价于后端的 R5 约束：组件之间只通过事件通信，不互相持有引用。

const handlers = new Map();

const bus = {
  on(name, fn) {
    if (!handlers.has(name)) handlers.set(name, new Set());
    handlers.get(name).add(fn);
    return () => this.off(name, fn);
  },

  off(name, fn) {
    const set = handlers.get(name);
    if (set) set.delete(fn);
  },

  emit(name, payload) {
    const set = handlers.get(name);
    if (!set) return;
    for (const fn of [...set]) {
      try {
        fn(payload);
      } catch (err) {
        console.error(`[bus] 事件 ${name} 的订阅者出错`, err);
      }
    }
  },
};

// 供 Python 端 evaluate_js 调用
window.__bus = bus;

G.bus = { bus };
})(window.Garden);
