"""JS bridge 装配：前端唯一的调用面，也是 Python → 前端推送的唯一出口。

扁平方法名（不用嵌套域）：前端调 window.pywebview.api.nodes_get_tree({...})。
理由：嵌套域多一层动态查找，就多一次「拿不到就 undefined」的机会，且类型提示全丢。
内部依赖一律用下划线前缀，pywebview 遍历 dir() 时会跳过，不会被误暴露给前端。

前端可调方法按域拆在 app/api/calls/ 的 mixin 里（只为文件体量），Api 负责拼装与
传输分派；方法名仍是扁平的，pywebview 通过 dir() 能看到继承来的方法。

R5 的落点在这里：service 只 emit 事件，由本模块转成 evaluate_js。
业务层永远拿不到 window 对象。
"""

from __future__ import annotations

import json
import logging
from contextlib import nullcontext
from typing import NamedTuple

from app.api.calls.ai import AiCalls
from app.api.calls.content import ContentCalls
from app.api.calls.data import DataCalls
from app.api.calls.export import ExportCalls
from app.api.calls.library import LibraryCalls
from app.api.calls.move_undo import MoveUndoCalls
try:                                    # 音乐扩展可整块摘掉
    from app.api.calls.music import MusicCalls
except ImportError:
    class MusicCalls:                   # 空 mixin：Api 的继承表不必跟着改
        pass
from app.api.calls.pet_chat import PetChatCalls
from app.api.calls.system import SystemCalls
from app.api.handlers.ai import AiApi
from app.api.handlers.pet_chat import PetChatApi
from app.api.handlers.attachments import AttachmentsApi
from app.api.handlers.media_compress import MediaCompressApi
from app.api.handlers.move_undo import MoveUndoApi
try:
    from app.api.handlers.music import MusicApi
except ImportError:
    MusicApi = None
from app.api.handlers.auth import AuthApi
from app.api.handlers.backup import BackupApi
from app.api.handlers.encryption import EncryptionApi
from app.api.handlers.export import ExportApi
from app.api.handlers.graph import GraphApi
from app.api.handlers.history import HistoryApi
from app.api.handlers.browser_history import BrowserHistoryApi
from app.api.handlers.nodes import NodesApi
from app.api.handlers.quicknote import QuickNoteApi
from app.api.handlers.references import ReferenceApi
from app.api.handlers.search import SearchApi, TagsApi
from app.api.handlers.settings import SettingsApi
from app.api.handlers.stats import StatsApi
from app.api.handlers.startpage import StartPageApi
from app.api.handlers.trash import TrashApi
from app.api.handlers.uistate import UiStateApi
from app.api.handlers.wander import WanderApi
from app.config import CONFIG
from app.events import subscribe

logger = logging.getLogger(__name__)

PUSH_EVENTS = ("node:created", "node:updated", "node:deleted", "tree:reloaded",
               "trash:changed", "attachments:changed", "encryption:changed",
               "references:changed")
_window = None
_control = None                                  # WinControl，仅 pywebview 壳模式有值


class Handlers(NamedTuple):
    """各域 handler 的打包：逐个按位置传会在第 6 个撞「参数 > 5」红线，
    打包后新增域不必再改 Api / build_api 的签名。"""

    nodes: NodesApi
    search: SearchApi
    tags: TagsApi
    trash: TrashApi
    reference: ReferenceApi
    attachments: AttachmentsApi
    graph: GraphApi
    auth: AuthApi
    settings: SettingsApi
    uistate: UiStateApi
    backup: BackupApi
    history: HistoryApi
    move_undo: MoveUndoApi
    wander: WanderApi
    encryption: EncryptionApi
    quicknote: QuickNoteApi
    ai: AiApi
    pet_chat: PetChatApi                    # 桌宠闲聊：与 ai 同源凭据，各自独立链路
    startpage: StartPageApi
    browser_history: BrowserHistoryApi
    stats: StatsApi
    media_compress: MediaCompressApi
    music: MusicApi
    export: ExportApi
    balance: object = None                  # 余额查询（AiBalance），补装时为 None


class Services(NamedTuple):
    """各域 service 的打包，供 build_api 使用。字段名刻意短，与 handler 对应。"""

    node: object
    node_batch: object
    search: object
    tag: object
    trash: object
    reference: object
    attachments: object
    attachments_ops: object
    attachments_maint: object
    attachments_refs: object
    attachments_trash: object
    attachments_linker: object
    graph: object
    auth: object
    settings: object
    uistate: object
    backup: object
    history: object
    move_undo: object
    wander: object
    encryption: object
    quicknote: object
    ai: object
    pet_chat: object
    gardener: object
    garden_runner: object
    startpage: object
    browser_history: object
    stats: object
    media_probe: object
    media_compress: object
    media_jobs: object
    music: object
    export: object
    folder_picker: object
    balance: object = None                  # AiBalance（桌宠报余额用）
    music_online: object = None             # 在线音源未装时为 None


class Api(AiCalls, ContentCalls, ExportCalls, LibraryCalls, DataCalls, SystemCalls,
          PetChatCalls, MoveUndoCalls, MusicCalls):
    """pywebview 的 js_api 对象。每个方法都返回统一的 {ok, data} 信封。"""

    def __init__(self, handlers: Handlers, lock=None):
        # 整库写锁（GardenStore.lock）：一次 API 调用内的「校验 → next_id → 写入」
        # 必须原子。不传时保持旧行为（单测 / 纯读装配）。
        self._lock = lock
        self._ai = handlers.ai
        if self._ai is not None:                 # 纯读测试可能只装配部分 handler
            self._ai.balance_svc = handlers.balance  # 余额旁路（AiBalance），4 参数钩子装不下
        self._petchat = handlers.pet_chat
        self._nodes = handlers.nodes
        self._search = handlers.search
        self._tags = handlers.tags
        self._trash = handlers.trash
        self._ref = handlers.reference
        self._att = handlers.attachments
        self._graph = handlers.graph
        self._auth = handlers.auth
        self._settings = handlers.settings
        self._uistate = handlers.uistate
        self._backup = handlers.backup
        self._history = handlers.history
        self._move_undo = handlers.move_undo
        self._wander = handlers.wander
        self._encryption = handlers.encryption
        self._quicknote = handlers.quicknote
        self._startpage = handlers.startpage
        self._browser_history = handlers.browser_history
        self._stats = handlers.stats
        self._media = handlers.media_compress
        self._music = handlers.music
        self._export = handlers.export

    # ---------------- 传输入口 ----------------
    def invoke(self, name: str, params: dict | None = None) -> dict:
        """HTTP / WebSocket 传输的分派入口：按扁平方法名调用。

        整次调用持整库锁：HTTP 每请求一线程，WS 与静态资源也并发，没有这把锁时
        两个「新建节点」会撞同一个 id，恢复库期间的在途写入还会把旧库存回磁盘。
        与 pywebview 的 js_api 共用同一张方法表；js_api 直调方法不经过这里，
        但默认运行的窗口模式也是加载同一个 http 地址，走的是这条路径。
        """
        # getattr：少数测试用 object.__new__(Api) 只挂一个 handler 验分派，
        # 不经过构造函数，没有 _lock。
        # 选目录 / 打开导出目录不读库：文件夹对话框可能停很久，不能占着整库锁。
        if name in ("export_pick_dir", "export_open_dir", "music_pick_dir"):
            return self._dispatch(name, params)
        with (getattr(self, "_lock", None) or nullcontext()):
            return self._dispatch(name, params)

    def _dispatch(self, name: str, params: dict | None) -> dict:
        if not CONFIG.get("music_enabled", True) and name.startswith("music_"):
            return _no_such_api(name)
        if not name.isidentifier() or name.startswith("_"):
            return _no_such_api(name)
        fn = getattr(self, name, None)
        if not callable(fn):
            return _no_such_api(name)
        return fn(params or {})

    @staticmethod
    def _win(action) -> dict:
        """win_* 公共壳：无窗口返回 NO_WINDOW 信封，有则执行并把返回值作为 data。"""
        if _control is None:
            return _no_window()
        return {"ok": True, "data": action(_control)}


def _no_such_api(name: str) -> dict:
    return {"ok": False, "error": {"code": "NO_SUCH_API", "message": f"未知接口 {name}"}}


def _no_window() -> dict:
    return {"ok": False, "error": {"code": "NO_WINDOW",
                                   "message": "当前不在独立窗口模式，没有可控制的窗口"}}


def build_api(services: Services, snippet_len: int = 80, lock=None) -> Api:
    return Api(handlers=Handlers(
        nodes=NodesApi(services.node, services.node_batch, services.move_undo),
        search=SearchApi(services.search, snippet_len),
        tags=TagsApi(services.tag),
        trash=TrashApi(services.trash, services.attachments_trash),
        reference=ReferenceApi(services.reference),
        attachments=AttachmentsApi(
            services.attachments, services.attachments_ops,
            {"maintenance": services.attachments_maint, "refs": services.attachments_refs,
             "linker": services.attachments_linker, "undo": services.move_undo}),
        graph=GraphApi(services.graph),
        auth=AuthApi(services.auth),
        settings=SettingsApi(services.settings),
        uistate=UiStateApi(services.uistate),
        backup=BackupApi(services.backup),
        history=HistoryApi(services.history),
        move_undo=MoveUndoApi(services.move_undo),
        wander=WanderApi(services.wander),
        encryption=EncryptionApi(services.encryption), quicknote=QuickNoteApi(services.quicknote),
        ai=AiApi(services.ai, services.gardener, services.garden_runner),
        pet_chat=PetChatApi(services.pet_chat), startpage=StartPageApi(services.startpage),
        browser_history=BrowserHistoryApi(services.browser_history), stats=StatsApi(services.stats),
        media_compress=_media_api(services),
        music=MusicApi(services.music, getattr(services, "music_online", None),
                       services.folder_picker)
        if MusicApi and CONFIG.get("music_enabled", True) else None,
        export=ExportApi(services.export, services.folder_picker),
        balance=services.balance,
    ), lock=lock)


def _media_api(services: Services) -> MediaCompressApi:
    handler = MediaCompressApi(services.media_probe, services.media_compress)
    handler.bind_jobs(services.media_jobs)
    return handler


def attach_window(window, control=None) -> None:
    """绑定窗口并把事件总线接到前端 __bus（pywebview 壳模式下使用）。

    control 由调用方（main 层，允许 import platform）构造好传入：
    api 层禁止反向 import platform（tools/map_check.py 分层红线），
    所以这里只持有对象，不 import WinControl。
    """
    global _window, _control
    _window = window
    _control = control
    for name in PUSH_EVENTS:
        subscribe(name, _make_pusher(name))
    logger.info("bridge 已绑定窗口，推送事件 %s", ", ".join(PUSH_EVENTS))


def attach_hub(hub) -> None:
    """把事件总线接到 WebSocket 连接池（Edge / 浏览器模式下使用）。

    这是 HTTP 传输下唯一能真正送出推送的通道：此前只有 attach_window 一条，
    而它只在 pywebview 壳里被调用，于是 emit 出来的事件在默认模式下无人接收。
    """
    for name in PUSH_EVENTS:
        subscribe(name, _make_ws_pusher(hub, name))
    logger.info("bridge 已绑定 ws 连接池，推送事件 %s", ", ".join(PUSH_EVENTS))


def _make_ws_pusher(hub, name: str):
    def push(payload: dict) -> None:
        try:
            hub.broadcast(name, payload)
        except Exception as exc:                       # noqa: BLE001 - 推送失败不影响业务
            logger.warning("ws 推送失败 %s：%s", name, exc)

    return push


def _make_pusher(name: str):
    def push(payload: dict) -> None:
        if _window is None:
            return
        try:
            _window.evaluate_js(_js_call(name, payload))
        except Exception as exc:                       # noqa: BLE001 - 推送失败不应拖垮业务
            logger.warning("推送到前端失败 %s：%s", name, exc)

    return push


def _js_call(name: str, payload: dict) -> str:
    """拼接 JS 调用语句。只有这里允许拼 JS 字符串。"""
    return (
        "window.__bus && window.__bus.emit("
        f"{json.dumps(name)}, {json.dumps(payload, ensure_ascii=False)});"
    )
