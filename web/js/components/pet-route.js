window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 桌宠指令的「能力域路由」——本地整词表没命中、准备交给模型之前先过这一层。
   它只回答一个问题：这句话是不是桌宠自己的地盘？
     self  / 她的尺寸、显隐、声音、动作
     music / 音乐卡、播放控制、音量
     theme / 主题、背景、明暗
     ui    / 面板、视图、导航、设置
   是的话，绝不 handoff 去工作台：先让模型在「只准本地」模式里给动作；模型仍说
   办不了，就由本文件的 rescue 打开对应面板或追问一句。数据活（读 / 查 / 改）
   仍走原来的 handoff，不在这里抢。

   放在 pet-order.js 后面加载也可以；它只读 G.petself / G.petcaps / G.petorder，
   都是调用时才取，不缓存。 */

const DATA = /总结|整理|归纳|提炼|概括|新建|创建|删除|删掉|改名|重命名|保存|写入|导出|统计|分析|读一下|读读|看看内容|翻译|写一篇|写个|帮我找|查找|检索|查一下|计划|清单/;
const AUDIO = /声音|音量|音效|音乐|歌|喇叭/;
const SELF_CTX = /(?:桌宠|大肥鱼|你).{0,8}(?:尺寸|大小|个头|调大|调小|放大|缩小|变大|变小|最大|最小|藏|出来|安静|别动|回原位)/;
const UI_CTX = /字体|字号|文字|窗口|编辑器|预览|面板|设置|界面/;
const SELF_EXTREME = /(?:变|调|放|改|设|弄)(?:到|成|至)?(?:最大|最小)/;
const MUSIC = /音乐|歌单|歌曲|听歌|点歌|下一首|上一首|切歌|换一首|来首|播放|放歌|放首|音量|声音|静音|暂停|继续|接着放|恢复播放|倒回|重听|红心|曲子/;
const THEME = /主题|配色|背景|壁纸|暗色|深色|黑色|夜间|亮色|浅色|白色|日间|护眼|暖色|冷色|调回来|换回来/;
const UI = /(?:打开|跳到|带我|回到|返回|切到|切换到)|面板|设置|助手|工具箱|附件库|书签|回收站|快捷记录|左栏|右栏|侧栏|视图|标签页|首页|上一页|返回|顶部|底部|导航树|收藏页|最近浏览|图谱|浏览器|编辑模式|预览模式|搜索框|清空搜索|字体|字号|窗口|界面/;

function selfOwns(q) {
  if (AUDIO.test(q) && !SELF_CTX.test(q)) return false;
  if (UI_CTX.test(q) && !/(?:桌宠|大肥鱼|鱼鱼)/.test(q)) return false;
  if (G.petselfloose && G.petselfloose.HINT && G.petselfloose.HINT.test(q)) return true;
  return SELF_CTX.test(q) || SELF_EXTREME.test(q);
}

function musicOwns(q) {
  const m = G.petcaps && G.petcaps.music;
  if (!m) return false;
  if (MUSIC.test(q)) return true;
  return !!(m.suspended && m.suspended() && /收藏|红心|关掉|别放|静音/.test(q));
}

function of(q) {
  const text = String(q == null ? '' : q).trim();
  if (!text || DATA.test(text)) return null;
  if (selfOwns(text)) return { id: 'self' };
  if (musicOwns(text)) return { id: 'music' };
  if (THEME.test(text)) return { id: 'theme' };
  if (UI.test(text)) return { id: 'ui' };
  return null;
}

/* 前端只传「这轮不许交接」这个布尔；具体 op 白名单仍由后端按 self/music 注入。 */
function decorate(q, params) {
  const d = of(q);
  if (!d) return params;
  params.local_only = true;
  params.self = d.id === 'self';
  return params;
}

function done(text) { return { ok: true, text: text }; }

function selfRescue(q) {
  const p = G.petself;
  if (!p) return null;
  if (/(?:设置|管理)/.test(q) && /(?:桌宠|大肥鱼|你)/.test(q)) {
    if (G.settings && G.settings.open) {
      G.settings.open('pet');
      return done('桌宠设置打开啦');
    }
    return done('桌宠设置在设置页里，你打开设置找一下');
  }
  if (/(?:最大|最大号|最大尺寸|顶)/.test(q) && !/最小/.test(q)) return p.setSize(150);
  if (/(?:最小|最小号|最小尺寸|底)/.test(q) && !/最大/.test(q)) return p.setSize(50);
  if (/(?:尺寸|大小|个头)/.test(q) && !/(?:大|小|胖|瘦)/.test(q)) {
    if (G.settings && G.settings.open) {
      G.settings.open('pet');
      return done('桌宠设置打开啦，你拖一下尺寸');
    }
    return done('你是想调大还是调小？');
  }
  if (/(?:大|胖)/.test(q)) return p.run('变大一点');
  if (/(?:小|瘦|缩)/.test(q)) return p.run('缩小一点');
  if (/(?:藏|躲)/.test(q)) return p.run('藏起来');
  if (/(?:出来|现身)/.test(q)) return p.run('出来吧');
  if (/(?:安静|小声|静音|别出声|别响)/.test(q)) return p.run('安静点');
  if (/(?:别动|不许动|老实|安分)/.test(q)) return p.run('别动了');
  if (/(?:动起来|活跃|活泼)/.test(q)) return p.run('动起来');
  if (/(?:回|角落|老地方|待机位)/.test(q)) return p.run('回原位');
  return null;
}

function musicRescue(q) {
  const m = G.petcaps && G.petcaps.music;
  const E = m && m.EXEC;
  if (!E) return null;
  if (/(?:下一首|下首|换一首|切歌|来首别的)/.test(q) && E['music.next']) return E['music.next']();
  if (/(?:上一首|上首|倒回去|重听上一首)/.test(q) && E['music.prev']) return E['music.prev']();
  if (/(?:暂停|停一下|先停)/.test(q) && E['music.pause']) return E['music.pause']();
  if (/(?:继续|接着|恢复)/.test(q) && E['music.play']) return E['music.play']();
  if (/(?:音量|声音)/.test(q)) {
    if (/(?:最大|最高|到顶|调到顶)/.test(q)) {
      if (G.musicPlayer && G.musicPlayer.setVolume) {
        G.musicPlayer.setVolume(1);
        return done('音量开到最大啦');
      }
      return E['music.volume'] && E['music.volume']('up');
    }
    if (/(?:最小|最低|到底|调到低)/.test(q)) {
      if (G.musicPlayer && G.musicPlayer.setVolume) {
        G.musicPlayer.setVolume(0);
        return done('音量关到最小啦');
      }
      return E['music.volume'] && E['music.volume']('down');
    }
    if (/(?:静音|关掉|别响)/.test(q)) return E['music.volume'] && E['music.volume']('mute');
    if (/(?:大|高)/.test(q)) return E['music.volume'] && E['music.volume']('up');
    if (/(?:小|低)/.test(q)) return E['music.volume'] && E['music.volume']('down');
  }
  if (/(?:收藏|红心)/.test(q) && E['music.like']) return E['music.like']('on');
  if (/(?:关掉|关闭|收起|别放|不要放|不要播|别播|不想听|停止)/.test(q)) {
    if (E['music.close']) return E['music.close']();
    if (E['music.pause']) return E['music.pause']();
  }
  if (/(?:播放|放|听|音乐|歌)/.test(q) && E['music.play']) return E['music.play']();
  return null;
}

function themeRescue(q) {
  const dark = /暗|深|黑|夜间/.test(q);
  const light = /亮|浅|白|日间/.test(q);
  if (dark && !light) return G.petorder.dispatch('ui.setTheme', 'dark');
  if (light && !dark) return G.petorder.dispatch('ui.setTheme', 'light');
  if (/(?:换回来|调回来|反过来)/.test(q)) return G.petorder.dispatch('ui.flipTheme');
  if (G.themepanel && G.themepanel.open) {
    G.themepanel.open();
    return done('主题面板打开啦，你挑一个');
  }
  return null;
}

function rescue(domain, q) {
  if (domain.id === 'self') return selfRescue(q);
  if (domain.id === 'music') return musicRescue(q);
  if (domain.id === 'theme') return themeRescue(q);
  return null;
}

/* 返回 true 表示「已经按桌宠域处理，别再去调 handoff」。 */
function handleHandoff(q, showReply) {
  const d = of(q);
  if (!d) return false;
  let out = null;
  try { out = rescue(d, q); } catch (e) { out = null; }
  Promise.resolve(out).then(
    (r) => showReply((r && r.text) || '这个我能弄，你说得再具体点嘛', true),
    () => showReply('这个我能弄，你说得再具体点嘛', true));
  return true;
}

G.petroute = { of: of, decorate: decorate, rescue: rescue, handleHandoff: handleHandoff };
})(window.Garden);
