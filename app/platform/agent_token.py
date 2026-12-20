"""外部 agent 口令：一枚长随机串，落在 `data/agent_token.json`。

为什么要有它：`/api` 的边界是「Host 回环 + Origin 同站」，那是挡浏览器的
（见 http_guard），挡不住本机任意进程。`/agent/*` 是给本机脚本与外部 agent
用的写入口，必须比 `/api` 多一道凭证——否则等于把写库权限开放给整台机器。

口径：
    文件缺失 / 损坏 → 现场生成一枚（部署即可用，不用先跑命令）
    删掉文件 → 等于吊销；下次调用自动重建，旧脚本手里的口令立刻失效
    Windows 上 chmod 只能置只读位，不指望它做权限隔离（同一账户本来就同权）

管理器只管「看尾号 / 复制 / 重置」；完整口令不写日志、不进备份。
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
from datetime import datetime
from pathlib import Path

from app.config import data_path

logger = logging.getLogger(__name__)

TOKEN_BYTES = 32
HEADER = "X-Garden-Token"


def token_path() -> Path:
    return data_path("agent_token_json")


def ensure() -> str:
    """读口令；文件缺失或损坏时新建一枚并返回。"""
    try:
        info = json.loads(token_path().read_text("utf-8"))
        token = str(info.get("token") or "")
        if token:
            return token
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as exc:
        logger.warning("口令文件不可用，重新生成：%s", exc)

    return _write_new()


def info() -> dict:
    """给管理器看的状态：完整口令 + 尾号 + 生成时间。

    完整口令只通过本机 `/api` 返回，用于「复制」按钮；不写日志、不进备份。
    """
    token = ensure()
    created = ""
    try:
        raw = json.loads(token_path().read_text("utf-8"))
        created = str(raw.get("created_at") or "")
    except (OSError, ValueError, AttributeError):
        pass
    return {"token": token, "hint": hint(token), "created_at": created}


def reset() -> dict:
    """吊销旧口令并生成新口令；返回新口令的完整信息。"""
    _write_new()
    return info()


def hint(token: str) -> str:
    return ("…" + token[-4:]) if token else ""


def check(presented: str | None) -> bool:
    """定长比较，不给按字符猜口令留时间差。"""
    if not presented:
        return False
    return hmac.compare_digest(presented, ensure())


def _write_new() -> str:
    token = secrets.token_urlsafe(TOKEN_BYTES)
    payload = {"token": token,
               "created_at": datetime.now().isoformat(timespec="seconds")}
    try:
        token_path().parent.mkdir(parents=True, exist_ok=True)
        token_path().write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(token_path(), 0o600)
        except OSError:                      # Windows 只置只读位，失败不影响可用性
            pass
    except OSError as exc:
        logger.error("写口令文件失败（本次仍放行已生成的口令）：%s", exc)
    return token