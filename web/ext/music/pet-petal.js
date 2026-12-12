window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐卡 → 桌宠花瓣：把音乐注册成一个可拔插的花瓣动作。

   契约由桌宠核心提供：G.pet.petals.register({ id, label, d, c, run })。
   本文件只注册，不改写 pet 核心、不碰菜单几何与设置；注册表还不存在
   （另一窗口未落地）或音乐扩展被整块摘掉时，本文件静默退出，零报错。

   id 是稳定键 'music'，与设置里花瓣槽位绑定的 id 同一口径；图标沿用
   原「笔记」花瓣那一枚（11-24 起这个位就是音乐入口），换绑不换外观。 */
const reg = G.pet && G.pet.petals;
if (!reg || typeof reg.register !== 'function') return;

reg.register({
  id: 'music',
  label: '音乐',
  d: 'M9 18V6l11-2v12M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm11-2a3 3 0 1 1-6 0 3 3 0 0 1 6 0z',
  run: function () {
    if (G.musicCard && typeof G.musicCard.startFromPet === 'function') {
      return G.musicCard.startFromPet();
    }
    if (G.pet && typeof G.pet.say === 'function') G.pet.say('音乐还没就绪', 1100);
    return null;
  }
});
})(window.Garden);
