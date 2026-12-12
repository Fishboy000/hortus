window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 功能区右键菜单：「功能设置 / 使用」在上，「移除（添加）」单独隔线压最底——
// 它改的是轨道本身，和上面两条「用这个功能」不是一类操作，离远点免得手滑。
// 只描述菜单内容；开小窗、切换轨道、执行动作都转调已有模块，不在这里复制业务。
// 没有独立设置或没有直接动作的功能，对应项置灰并说明原因，菜单形态保持一致。

function items(f, opts) {
  const conf = opts || {};
  const on = G.features.isOn(f.id);
  const setup = !!(G.featureSettings && G.featureSettings.has(f.id));
  const act = G.apprail && G.apprail.featureActions && G.apprail.featureActions[f.id];
  return [
    { id: 'setup', icon: '⚙', label: '功能设置', disabled: !setup,
      why: '这个功能没有可配置项', run: () => G.featureSettings.open(f.id) },
    { id: 'use', icon: '↗', label: '使用', disabled: !act,
      why: '没有可直接使用的动作',
      run: () => {
        if (!act) return;
        if (conf.beforeUse) conf.beforeUse();
        act();
      } },
    { sep: true },
    { id: 'take', icon: on ? '🗑' : '+', label: on ? '移除' : '添加', danger: on,
      run: () => {
        G.features.toggle(f.id);
        if (conf.onChanged) conf.onChanged();
      } },
  ];
}

G.ctxmenuFeature = { items };
})(window.Garden);
