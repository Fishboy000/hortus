"""桌宠闲聊接口：校验入参 + 转发（R4），业务判断全在 service。"""

from __future__ import annotations

from app.api.dto import as_list, as_str, envelope
from app.services.pet_chat_service import PetChatService


class PetChatApi:
    def __init__(self, chat: PetChatService):
        self.chat = chat

    @envelope
    def start(self, params: dict) -> dict:
        # theme 只是「当下界面长什么样」的环境信息，不是指令，缺了照样能聊。
        # candidates 同理不是指令：它出现（哪怕是空列表）表示「本地把这句话当成
        # 跳节点但没对上」，这一轮要让模型复判，并对节点名过候选白名单。
        # fragment 是本地正则从原句里摘出来的「名字」，让模型一眼看出是不是误读。
        # self 是「按需注入」的开关（11-22 11:32）：前端判定这句可能在使唤她自己
        # 才传 true，这一轮才多一段提示词、多放行 pet.self。**只认布尔真值**——
        # 字符串 "false" 之类一律当 False，别让一个手滑的参数放大她的动作范围。
        miss = None
        if "candidates" in params:
            miss = {"candidates": as_list(params, "candidates"),
                    "fragment": as_str(params, "fragment")}
        # 音乐扩展的按需注入（11-25）：前端只给布尔 + 环境信息（曲目 / 来源 /
        # 在播 / 候选名），op 名与白名单一律留在后端扩展里；只认布尔真值，
        # 字符串 "false" 不能放大她的动作范围。music_state 不是 dict 就当没给。
        music_state = params.get("music_state")
        return self.chat.start(as_str(params, "text"), as_str(params, "theme"), miss,
                               self_hint=params.get("self") is True,
                               music=params.get("music") is True,
                               music_state=music_state if isinstance(music_state, dict) else None,
                               music_candidates=as_list(params, "music_candidates"),
                               music_kind=as_str(params, "music_kind"),
                               music_fragment=as_str(params, "music_fragment"),
                               music_focus=params.get("music_focus"))

    @envelope
    def job(self, params: dict) -> dict:
        return self.chat.job(as_str(params, "job_id"))
