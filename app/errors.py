"""统一错误体系。

禁区 6：禁止散落 except: pass / except: print(...)。业务异常一律抛 AppError，
由 api 层统一捕获转成 {ok:false, error:{code,message}} 信封。
"""

from __future__ import annotations


class AppError(Exception):
    """业务异常基类。code 供前端分支处理，message 直接给用户看。"""

    def __init__(self, code: str, message: str, detail: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail

    def to_dict(self) -> dict:
        d = {"code": self.code, "message": self.message}
        if self.detail:
            d["detail"] = self.detail
        return d


# ---- 常用错误码 ----
NODE_NOT_FOUND = "NODE_NOT_FOUND"
NODE_NAME_EXISTS = "NODE_NAME_EXISTS"    # 新建撞车：同一父节点下已有同名同类型节点
CONTENT_NOT_FOUND = "CONTENT_NOT_FOUND"
ATTACHMENT_NOT_FOUND = "ATTACHMENT_NOT_FOUND"
DENIED = "DENIED"
RATE_LIMITED = "RATE_LIMITED"
INVALID_ARG = "INVALID_ARG"
PARENT_NOT_FOUND = "PARENT_NOT_FOUND"
CYCLE_DETECTED = "CYCLE_DETECTED"
STORE_FAILED = "STORE_FAILED"
NOT_IMPLEMENTED = "NOT_IMPLEMENTED"
NOT_FOUND = "NOT_FOUND"
BUSY = "BUSY"
TAG_EXISTS = "TAG_EXISTS"
# ---- 音乐在线源 ----
ONLINE_FAILED = "ONLINE_FAILED"          # 搜索 / 下载的网络或上游异常
ONLINE_UNAVAILABLE = "ONLINE_UNAVAILABLE"  # 版权受限，上游没给音频
# ---- 园丁 ----
AI_NOT_CONFIGURED = "AI_NOT_CONFIGURED"
AI_REQUEST_FAILED = "AI_REQUEST_FAILED"
AI_BAD_RESPONSE = "AI_BAD_RESPONSE"
AI_BALANCE_UNSUPPORTED = "AI_BALANCE_UNSUPPORTED"  # 非 DeepSeek 官方域名，没有 /user/balance
AI_BAD_PLAN = "AI_BAD_PLAN"
AI_PLAN_NOT_FOUND = "AI_PLAN_NOT_FOUND"
AI_PLAN_CONFLICT = "AI_PLAN_CONFLICT"
AI_PLAN_STALE = "AI_PLAN_STALE"
AI_NAME_EXISTS = "AI_NAME_EXISTS"        # 改名撞车：已有同名节点
AI_LIMIT_EXCEEDED = "AI_LIMIT_EXCEEDED"  # 条目 / 联动数量超出单次上限
# 正文定点编辑：找不到 / 歧义 / 越界 / 空操作 / 只命中代码，各自独立
AI_PATCH_NOT_FOUND = "AI_PATCH_NOT_FOUND"
AI_PATCH_AMBIGUOUS = "AI_PATCH_AMBIGUOUS"
AI_PATCH_RANGE = "AI_PATCH_RANGE"
AI_PATCH_EMPTY = "AI_PATCH_EMPTY"
AI_PATCH_ONLY_CODE = "AI_PATCH_ONLY_CODE"
# 正文链接改写：找不到旧链接 / 目标不存在或重名 / 锚点找不到或不唯一 / 空操作
AI_LINK_NOT_FOUND = "AI_LINK_NOT_FOUND"
AI_LINK_TARGET_NOT_FOUND = "AI_LINK_TARGET_NOT_FOUND"
AI_LINK_TARGET_AMBIGUOUS = "AI_LINK_TARGET_AMBIGUOUS"
AI_LINK_ANCHOR_NOT_FOUND = "AI_LINK_ANCHOR_NOT_FOUND"
AI_LINK_ANCHOR_AMBIGUOUS = "AI_LINK_ANCHOR_AMBIGUOUS"
AI_LINK_EMPTY = "AI_LINK_EMPTY"
AI_LINK_ONLY_CODE = "AI_LINK_ONLY_CODE"  # 目标链接只在代码块内，移除不处理
# ---- 外部 agent 范围 ----
AGENT_OUT_OF_SCOPE = "AGENT_OUT_OF_SCOPE"       # 节点不在外部 agent 的读写范围内
AGENT_SCOPE_ROOT = "AGENT_SCOPE_ROOT"           # 范围根不能由外部删除
AGENT_DELETE_DENIED = "AGENT_DELETE_DENIED"     # 删除总开关未开
AGENT_OVERWRITE_DENIED = "AGENT_OVERWRITE_DENIED"  # 覆盖总开关未开
# ---- 加密 ----
ENCRYPTION_NOT_CONFIGURED = "ENCRYPTION_NOT_CONFIGURED"
ENCRYPTION_CONFIGURED = "ENCRYPTION_CONFIGURED"
ENCRYPTION_LOCKED = "ENCRYPTION_LOCKED"
ENCRYPTION_BAD_PASSWORD = "ENCRYPTION_BAD_PASSWORD"
ENCRYPTION_BAD_DATA = "ENCRYPTION_BAD_DATA"


def not_found(what: str, ident) -> AppError:
    return AppError(NODE_NOT_FOUND, f"{what} 不存在：{ident}")


def invalid_arg(msg: str, detail: str = "") -> AppError:
    return AppError(INVALID_ARG, msg, detail)
