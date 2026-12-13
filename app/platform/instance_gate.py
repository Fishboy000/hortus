"""启动闸门的判定与提示文案（不依赖 main.py，入口只负责装配）。

`instance_lock` 负责抢锁，`instance` 负责读标记；这里把两者的结果翻译成
「继续启动 / 亮回原窗 / 拒绝并提示」三种出口。抽出来是因为 `main.py` 已经
贴着 400 行红线，而这段分支又必须保持可读。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

BUSY_ALERT = ("Hortus 已经在启动中，但还没有完全就绪。\n\n"
              "请稍等片刻；如果一直没有窗口，再在任务管理器里结束 "
              "pythonw.exe（命令行带 garden_v2\\main.py）后重新打开。")


@dataclass(frozen=True)
class Hooks:
    """入口注入的副作用，测试可逐项替换。"""

    acquire: Callable[[], bool]
    release: Callable[[], None]
    running: Callable[[], dict | None]
    stuck: Callable[[], dict | None]
    reopen: Callable[[dict], None]
    refuse: Callable[[dict], None]
    say: Callable[[str], None]
    alert: Callable[[str], None]


def guard(args: Any, hooks: Hooks) -> int | None:
    """第一道闸：已经开着了就亮窗，卡着就拦下。返回退出码，None 表示继续启动。

    先抢命名互斥锁，再读标记。顺序不能反：启动要加载数据、建 WebView2，几秒内
    两个双击都能读到「没有标记」；只靠后写的 instance.json 会叠出第二套进程。
    """
    locked = hooks.acquire()
    running = hooks.running()
    if running is not None:
        return _reopen(args, hooks, running, locked)
    stuck = hooks.stuck()
    if stuck is not None and not args.force:
        return _refuse(hooks, stuck, locked)
    return _start_or_busy(args, hooks, locked, stuck)


def _reopen(args: Any, hooks: Hooks, running: dict, locked: bool) -> int:
    hooks.say(f"[单实例] 已经开着了：{running['url']}")
    if locked:
        hooks.release()          # 亮旧窗的进程不继续启动，锁要让出去
    if not args.no_open:
        hooks.reopen(running)
    return 0


def _refuse(hooks: Hooks, stuck: dict, locked: bool) -> int:
    if locked:
        hooks.release()
    hooks.refuse(stuck)
    return 1


def _start_or_busy(args: Any, hooks: Hooks, locked: bool,
                   stuck: dict | None) -> int | None:
    if not locked and stuck is None:
        hooks.say("[单实例] 另一个实例正在启动"
                  + ("，按 --force 继续" if args.force else "，还没有就绪"))
        if not args.force and not args.no_open:
            hooks.alert(BUSY_ALERT)
        return None if args.force else 1
    if stuck is not None:
        hooks.say("[单实例] 忽略卡住的上一次实例，继续启动（可能同时跑两份）")
    return None
