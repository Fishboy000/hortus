"""桌宠闲聊接口：校验入参 + 转发（R4），业务判断全在 service。"""

from __future__ import annotations

from app.api.dto import as_list, as_str, envelope
from app.services.pet_chat_service import MusicHint, PetChatOptions, PetChatService


class PetChatApi:
    def __init__(self, chat: PetChatService):
        self.chat = chat

    @envelope
    def start(self, params: dict) -> dict:
        # theme 是环境信息；candidates 出现即表示本地当跳节点没对上，要让模型复判；
        # fragment 是摘出的名字；self 只认布尔真值，别让手滑参数放大动作范围。
        miss = None
        if "candidates" in params:
            miss = {"candidates": as_list(params, "candidates"),
                    "fragment": as_str(params, "fragment")}
        # 音乐扩展：前端只给布尔 + 环境信息（曲目 / 来源 / 在播 / 候选名），
        # op 名与白名单留在后端扩展；只认布尔真值，字符串 "false" 不能放大权限。
        music_state = params.get("music_state")
        music = MusicHint(
            enabled=params.get("music") is True,
            state=music_state if isinstance(music_state, dict) else None,
            candidates=as_list(params, "music_candidates"),
            kind=as_str(params, "music_kind"),
            fragment=as_str(params, "music_fragment"),
            focus=params.get("music_focus"))
        opts = PetChatOptions(theme=as_str(params, "theme"), miss=miss,
                              self_hint=params.get("self") is True, music=music,
                              local_only=params.get("local_only") is True)
        return self.chat.start(as_str(params, "text"), opts)

    @envelope
    def job(self, params: dict) -> dict:
        return self.chat.job(as_str(params, "job_id"))
