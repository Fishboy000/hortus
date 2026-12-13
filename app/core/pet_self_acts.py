"""按需注入的「桌宠自身」动作（纯常量，不 import 任何服务）。

平时不进 `pet_persona.ACTIONS`：闲聊用不上，白占提示词，还会让模型动不动就想
「动自己」。只有本轮前端说「这句可能是在使唤她自己」（pet_chat_start 的 self=true），
才把 `SELF_NOTE` 压进提示词、并在 `parse_reply` 里放行 `SELF_ACTIONS`。

单独成文件是因为 `pet_persona.py` 已顶到 400 行红线（加这段时 426 行）：常量与
人格正文分开后，人格那边只多一行 import。前端只传布尔、不传 op 名——白名单的钥匙
不能交给前端，否则越权就从「模型写错」变成「前端能放行任意 op」。
"""

from __future__ import annotations

SELF_ACTIONS: dict[str, object] = {
    "pet.self": ("quiet", "loud", "still", "lively", "hide", "show",
                 "bigger", "smaller", "max", "min", "corner"),
}

SELF_NOTE = """补充：这一句可能是在使唤你自己（安静 / 别动 / 藏起来 / 变大变小 / 最大最小 / 回原位）。
如果是，可以多给一个 op：pet.self，value 只能从下面挑一个英文词，别写中文、别自创：
  quiet 不出声 ｜ loud 出声 ｜ still 别再乱动 ｜ lively 动起来
  hide 藏起来 ｜ show 出来 ｜ bigger 变大 ｜ smaller 变小
  max 调到最大尺寸 ｜ min 调到最小尺寸 ｜ corner 回原位
只有用户确实在说你（或「桌宠」「大肥鱼」）时才给。说的是某篇笔记、某个节点、
别的界面功能，act 照旧给 null，别硬套成 pet.self。"""

# 前端已经判定「这句属于桌宠界面域」时压进这一轮：不许再把人送去工作台。
# 它不是能力说明（能力表仍由 ACTIONS / SELF_NOTE / 音乐扩展提供），只负责改路由。
LOCAL_ONLY_NOTE = """补充：这一句已经判定属于你的界面能力域（主题 / 背景、音乐、桌宠自身、面板 / 视图），
不是工作台的数据活。不许 handoff，也不许说「办不了 / 去工作台」。
能从动作表里给 op 就给；不确定就给 act null，问一句具体要怎么做，或只打开对应面板。"""
