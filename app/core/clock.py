"""全库统一的时间字符串口径：本地时区、秒级、可读排序。

单拎出来是因为它被仓储与多个服务共用——`app/data/repository.py` 曾经是它的家，
但批量写在 `repository_batch.py` 里也要用，两个模块互相 import 会成环。
"""

from datetime import datetime

TIME_FMT = "%Y-%m-%d %H:%M:%S"


def now_str() -> str:
    return datetime.now().strftime(TIME_FMT)
