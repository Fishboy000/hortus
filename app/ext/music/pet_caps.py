"""音乐扩展给桌宠的「按需能力」：动作表 + 临时提示词 + 候选复核。

为什么单独放：核心人格（pet_persona）只认通用的 extra_note / extra 参数，不 import
音乐模块；本文件整个删掉，桌宠就退回只有 music.play / music.close 的旧行为。

白名单的钥匙也留在这里——前端只传 `music: true` 和环境信息（曲目 / 来源 / 候选名），
不能传 op 名。否则「按需放行」就从「模型写错」变成「前端能自己放大权限」。
"""

from __future__ import annotations

MUSIC_ACTIONS: dict[str, object] = {
    "music.playPlaylist": "name",     # 播整张歌单；value 必须是本轮候选里的原名
    "music.playTrack": "name",        # 播单曲；同上
    "music.next": None,
    "music.prev": None,
    "music.pause": None,              # 只暂停，不收卡（与 music.close 不同）
    "music.setMode": ("order", "shuffle", "loop"),
    "music.cycleMode": None,          # 切到下一个模式，op 本身不带目标值
    "music.volume": ("up", "down", "mute"),
    # 收藏带方向：模型兜底说「取消收藏」时不能靠翻转（已经收藏就会反手点上）。
    # 空串也放行——老示范里 music.like 没有 value，不能因为加了方向就把它判成非法。
    "music.like": ("on", "off", ""),
}

NAMED_OPS = ("music.playPlaylist", "music.playTrack")
NAME_MAX = 40                          # 与 pet_persona.VALUE_MAX 同数，避免跨模块 import


def _clean(value, limit: int = NAME_MAX) -> str:
    return " ".join(str(value or "").split())[:limit]


def _lead(focus: dict | None) -> list[str]:
    """开场口径：暂停 / 别的页面都算挂着；有焦点时补一句「优先按音乐理解」。"""
    lines = ["补充：音乐卡还挂着（暂停也算，用户此刻在笔记或别的标签页也算），"
             "用户可能在控制音乐或点歌，别因为看不见卡片就说办不了。"]
    if focus:
        lines.append("最近 " + str(focus.get("turns")) + " 轮你都在帮用户弄音乐，这句要是没点名别的界面，"
                     "像「收藏 / 静音 / 关掉」这种短句优先按音乐理解；"
                     "用户明确说了别的界面就照他说的办。")
    return lines


def _state_line(state: dict | None) -> list[str]:
    """把这一轮的音乐状态压成一行；没状态就不占提示词。"""
    if not state:
        return []
    parts: list[str] = []
    track = _clean(state.get("track"))
    source = _clean(state.get("source"))
    if track:
        parts.append("当前曲目《" + track + "》")
    if source:
        parts.append("来源《" + source + "》")
    parts.append("正在播放" if state.get("playing") else "已暂停")
    mode = _clean(state.get("mode"))
    if mode in ("order", "shuffle", "loop"):
        parts.append("当前模式" + {"order": "顺序", "shuffle": "随机",
                                 "loop": "循环"}[mode])
    return ["当前音乐：" + "，".join(parts) + "。以这一行为准，别按聊天记录猜。"]


def _control_lines() -> list[str]:
    """控制 op 的换说法与取值约束；这部分与状态无关，整段固定。"""
    return [
        "下一首 / 上一首 / 暂停 / 音量 / 收藏当前这首，通常本地已经办了；"
        "只有本地没认出来时才给控制 op。换说法对照："
        "「换一首 / 来首别的 / 下一首歌」= music.next；"
        "「倒回去 / 重听上一首」= music.prev；"
        "「继续播 / 接着放 / 恢复播放」= music.play；"
        "「小点声 / 别那么吵」= music.volume down / mute；"
        "「点红心 / 加个收藏」= music.like on；"
        "「先别放了」= music.pause，不是 music.close；"
        "「随机 / 乱序播放」= music.setMode shuffle，"
        "「循环播放 / 列表循环」= music.setMode loop，"
        "「顺序播放」= music.setMode order；"
        "只说「换播放模式」= music.cycleMode。",
        "控制 op 的 value：music.volume 只能写 up / down / mute；"
        "music.like 写 on 收藏、off 取消收藏，不写就按当前状态翻转。"
        "music.setMode 只能写 order / shuffle / loop；"
        "music.next / music.prev / music.pause / music.cycleMode 不带 value。"]


def _candidate_lines(candidates: list[str] | None, kind: str) -> list[str]:
    """点歌规则 + 本轮候选；没候选就明确禁止两个点歌 op。"""
    names = [_clean(name) for name in (candidates or [])]
    names = [name for name in names if name][:6]
    if not names:
        return ["这一轮没有给候选：别给 music.playPlaylist / music.playTrack，"
                "先问一句他想听哪首 / 哪张。"]
    return (["候选" + ("歌单" if kind == "playlist" else "曲目")
             + "（value 只能从这里挑一个逐字抄）："]
            + ["  - " + name for name in names]
            + ["有一首 / 一张明显就是他要的，就给对应 op 并抄原名，say 里留点"
               "不确定语气（「是这张吗？」）；都不像就 act 给 null，问他想听哪首 / 哪张。"])


def _fragment_line(fragment: str) -> list[str]:
    """本地误把半句话当歌名时，给模型一个「按本意回答」的出口。"""
    frag = _clean(fragment)
    if not frag:
        return []
    return ["系统把「" + frag + "」当成了歌名 / 歌单名；如果它读着像半句话，"
            "这句八成不是点歌，按本意回答。"]


def build_note(state: dict | None, candidates: list[str] | None,
               kind: str = "", fragment: str = "", focus: dict | None = None) -> str:
    """只在 `music=true` 那一轮压进提示词；`miss` 那样只管本轮，不进历史。

    第一条把「挂起」的口径写死：暂停也算、人在别的页面也算。模型以前会拿
    「音乐卡不在眼前」当理由拒答，这句话堵住那个口子。

    `candidates` 为空时明确禁止点歌 op：没有候选就没法核准名字，宁可问一句。
    """
    lines = _lead(focus)
    lines += _state_line(state)
    lines += _control_lines()
    lines.append("点歌只有两个 op：music.playPlaylist 播整张歌单，music.playTrack 播单曲。"
                 "value 必须逐字照抄候选原名，不许自己编、不许翻译。"
                 "「放深夜电台」没说「歌单」二字也可能是点歌单——按候选类型判断。"
                 "用户说的是搜 / 查 / 聊聊 / 说说，就算提到歌名也别点歌。")
    lines += _candidate_lines(candidates, kind)
    lines += _fragment_line(fragment)
    return "\n".join(lines)


def _named_act(parsed: dict) -> dict | None:
    """只处理两个点歌 op；其它动作原样放行，不归本函数复核。"""
    act = parsed.get("act")
    if not isinstance(act, dict) or act.get("op") not in NAMED_OPS:
        return None
    return act


def _miss_reply(value: str, kind: str) -> dict:
    """名字对不上 / 类型反了：动作丢掉，老实问用户是哪首 / 哪张。"""
    label = "歌单" if kind == "playlist" else "首歌"
    tail = "哪张歌单？" if kind == "playlist" else "哪首歌？"
    return {"say": "诶，我没找准「" + value + "」这" + label + "，你再说说" + tail,
            "act": None}


def finish(parsed: dict, candidates: list[str] | None,
           kind: str = "") -> dict:
    """点歌复判：模型给的歌名必须落在本轮候选里，否则动作丢掉、老实说没找准。"""
    act = _named_act(parsed)
    if act is None:
        return parsed
    # 名字对上了但 op 类型反了（拿歌单名去播单曲）也一样执行不了，别让她先答应再失败。
    expected = "music.playPlaylist" if kind == "playlist" else "music.playTrack"
    value = _clean(act.get("value"))
    names = [_clean(name) for name in (candidates or [])]
    if act.get("op") == expected and value and value in names:
        return parsed
    return _miss_reply(value, kind)
