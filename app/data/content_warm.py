"""正文预热：开窗后把分片正文读进内存，赶在用户点开第一篇之前做完。

分片存储是惰性的（`content_files.load_all(lazy=True)` 开库只解析索引），代价落在
第一次真正要全文的时候：点开一篇笔记（右栏反链要扫全库正文）、开欢迎页（统计要
字符数）、开图谱、搜索。本机实测 734 篇冷读 282 ms，预热之后同样的调用 1–3 ms。

只读、不写盘；失败只记日志，不影响任何功能。旧格式（正文还在整份 JSON 里）的库
不需要预热，直接返回。
"""

from __future__ import annotations

import logging
import threading
import time

from app.data.repository import ContentRepo

logger = logging.getLogger(__name__)

DELAY = 1.2          # 让开窗与首帧先落定，别抢磁盘


def warm(store, delay: float = DELAY, after=None):
    """起一条后台线程预热正文；返回线程对象，旧格式库不用预热、返回 None。

    after 是可选的后续预热（例如搜索语料）：正文读完再跑，避免两条线程同时
    抢磁盘；它自己的失败只记日志，不把正文预热标成失败。
    """
    if not getattr(store, "file_mode", False):
        return None

    def work() -> None:
        time.sleep(delay)
        try:
            ContentRepo(store).all_texts()
            logger.info("正文预热完成：%d 篇", len(store.contents))
        except Exception:                # noqa: BLE001 - 预热失败不该挡住任何功能
            logger.warning("正文预热失败（不影响使用）", exc_info=True)
            return
        if after is not None:
            try:
                after()
            except Exception:            # noqa: BLE001 - 后置预热同样只是锦上添花
                logger.warning("后置预热失败（不影响使用）", exc_info=True)

    thread = threading.Thread(target=work, name="content-warm", daemon=True)
    thread.start()
    return thread
