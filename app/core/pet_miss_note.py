"""「跳节点没对上」那一轮的临时提示词（从 pet_persona.py 拆出，只为守住 400 行）。

纯函数、无依赖：把本地摘出来的名字与相近候选交给模型复判，防止她编一个节点名跳空。
"""

from __future__ import annotations


def miss_note(candidates: list[str], fragment: str = "") -> str:
    """本地没对上的那句，交给模型重新判：是别的话，还是候选里的某一篇。

    `fragment` 是本地正则从原句里摘出来的「名字」原文。多数误读一眼就能看出来：
    摘出来的是「话题聊聊天」这种句子，而不是「主题笔记」那样的标题。
    """
    lines = ["补充：系统刚把用户这句话当成了「跳到某个节点」，但库里没有名字完全对得上的。"]
    if fragment:
        lines.append("系统摘出来当成名字的是「" + fragment + "」——如果它读着像一句话而不是标题，"
                     "那这句八成不是找节点。")
    if candidates:
        lines.append("库里最接近的几篇（ui.navigate 的 value 只能从这里逐字抄，不许自己编）：")
        lines += ["  - " + name for name in candidates]
        lines.append("怎么处理：")
        lines.append("· 有一篇明显就是他要的 → ui.navigate 抄那篇原名，say 里要带不确定语气，"
                     "比如「是这篇吗？」「已经把你带到…啦，你看对不对」。")
        lines.append("· 这句根本不是想找节点（只是恰好有「打开 / 去 / 带」这种词）→ 直接按它本来的意思接话，"
                     "act 给 null，别解释「这听着不像篇名」。摘出来的那几个字像半句话"
                     "（带「聊聊 / 说说 / 怎么办 / 好累」这类），就一定不是标题。")
        lines.append("· 都不像 → act 给 null，老实说没找着，问他那篇大概叫什么。")
    else:
        lines.append("库里也没有相近的，这句多半不是「找节点」：按它本来的意思回答。"
                     "确实想找节点就问他那篇大概叫什么，别给 ui.navigate——名字你已经没法核准了。")
    return "\n".join(lines)
