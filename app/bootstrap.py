"""装配容器：把各层对象拼起来，返回给 main 使用。

只做装配，不含业务逻辑。main.py 因此可以薄到 40 行以内。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from app.api.bridge import Api, Services, build_api
from app.config import CONFIG, data_path
from app.core.agent import validate_profiles
from app.core.tree import build_index
from app.data import content_files
from app.data.ai_conversations import AiConversationStore
from app.data.ai_store import AiChatStore, AiConfigStore, AiPlanStore
from app.data.ai_tool_log import AiToolLog
from app.data.node_history_store import NodeHistoryStore
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.data.quicknote_store import QuickNoteStore
from app.data.settings_store import SettingsStore
from app.data.browser_history_store import BrowserHistoryStore
from app.data.startpage_store import StartPageStore
from app.data.wander_store import WanderStore
from app.events import subscribe
from app.migrations.import_legacy import import_if_missing
from app.platform import agent_token, lifecycle
from app.platform.folder_picker import pick_directory
from app.platform.reveal import reveal
from app.services.node_service import NodeService
from app.services.node_batch_service import NodeBatchService
from app.services.quicknote_service import QuickNoteService
from app.services.attachment_dir_sync import AttachmentDirSync
from app.services.attachment_linker import AttachmentLinker
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_refs import AttachmentRefs
from app.services.attachment_service import AttachmentService
from app.services.move_undo_service import MoveUndoService
from app.data.media_done import MediaDoneStore
from app.data.media_scan_cache import MediaScanCache
try:                                    # 音乐扩展可整块摘掉：缺文件不算启动失败
    from app.data.music_store import MusicStore
    from app.services.music_service import MusicService
    from app.services.music_online_service import attach as attach_music_online
    from app.ext.music import pet_caps as music_pet_caps
except ImportError:
    MusicStore = MusicService = attach_music_online = music_pet_caps = None
from app.services.media_compress_service import MediaCompressService
from app.services.media_job_service import JobDeps, MediaJobService
from app.services.media_probe_service import MediaProbeService
from app.services.attachment_trash import AttachmentTrash
from app.services.ai_client import ChatClient
from app.services.ai_compact import AiCompactService
from app.services.ai_balance import AiBalance
from app.services.ai_service import AIService
from app.services.auth_service import AuthService
from app.services.backup_service import BackupService
from app.services.encryption_service import EncryptionService
from app.services.export_service import ExportService
from app.services.favicon_service import FaviconService
from app.services.gardener_runner import GardenerRunner
from app.services.gardener_service import GardenerDeps, GardenerService
from app.services.gardener_tools import GardenerTools
from app.services.graph_service import GraphService
from app.services.node_history_service import NodeHistoryService
from app.services.pet_chat_service import PetChatService
from app.services.reference_service import ReferenceService
from app.services.search_service import SearchService
from app.services.settings_service import SettingsService
from app.services.sync_service import SyncService
from app.services.cloud_sync import CloudSyncService
from app.services.browser_history_service import BrowserHistoryService
from app.services.startpage_service import StartPageService
from app.services.stats_service import StatsService
from app.services.tag_service import TagService
from app.services.trash_service import TrashService
from app.services.ui_state_service import UiStateService
from app.services.wander_service import WanderLimits, WanderService

logger = logging.getLogger(__name__)


@dataclass
class Container:
    store: GardenStore
    node_service: NodeService
    search_service: SearchService
    tag_service: TagService
    trash_service: TrashService
    reference_service: ReferenceService
    attachment_service: AttachmentService
    graph_service: GraphService
    encryption_service: EncryptionService
    api: Api
    startpage_service: StartPageService
    browser_history_service: BrowserHistoryService
    favicon_service: FaviconService
    music_service: MusicService
    imported: bool = False
    stats: dict = field(default_factory=dict)


def build(import_legacy: bool = True) -> Container:
    """构建全部依赖并加载数据。编排只写"调谁"，细节在各步骤函数。"""
    imported = _maybe_import(import_legacy)
    store = _load_store()
    services = _build_services(store)
    api = build_api(services, CONFIG["search_snippet_len"], lock=store.lock, agent_token=agent_token)
    return Container(
        store=store,
        node_service=services.node,
        search_service=services.search,
        tag_service=services.tag,
        trash_service=services.trash,
        reference_service=services.reference,
        attachment_service=services.attachments,
        graph_service=services.graph,
        encryption_service=services.encryption,
        api=api,
        startpage_service=services.startpage,
        browser_history_service=services.browser_history,
        favicon_service=FaviconService(data_path("favicon_cache_dir")),
        music_service=services.music,
        imported=imported,
        stats=_collect_stats(store, services.tag),
    )


def _maybe_import(flag: bool) -> bool:
    """首次运行时从旧目录拷一份副本（只拷不迁，原数据不动）。"""
    if not flag:
        return False
    return import_if_missing(Path(CONFIG["legacy_data_dir"]), Path(CONFIG["data_dir"]))


def _load_store() -> GardenStore:
    store = GardenStore(
        garden_path=data_path("garden_json"),
        contents_path=data_path("contents_json"),
        backup_keep=CONFIG["backup_keep"],
    )
    store.load()
    _snapshot_contents(store, force=False)
    # 分片模式没有「每次保存整写正文」的快照触发点：启动补一份（超过 6 小时才写），
    # 关窗再补一份。整库快照点从「每次自动保存」变成「每次开 / 关」，正文逐篇历史
    # 仍由 node_history 负责，不丢编辑粒度。
    lifecycle.register("content_snapshot",
                       lambda: _snapshot_contents(store, force=True))
    return store


def _snapshot_contents(store: GardenStore, force: bool) -> None:
    if not getattr(store, "file_mode", False):
        return
    data_dir = store.garden_path.parent
    if not force and not content_files.snapshot_due(data_dir):
        return
    try:
        content_files.snapshot_legacy(data_dir, store.contents, store.backup_keep)
    except Exception:                       # noqa: BLE001 - 快照失败不挡开库 / 关窗
        logger.warning("正文自动快照失败", exc_info=True)


def _build_services(store: GardenStore) -> Services:
    node_repo = NodeRepo(store)
    content_repo = ContentRepo(store)
    attachments = _build_attachments(store)
    encryption = _build_encryption(store, node_repo, content_repo)
    node_service = NodeService(node_repo, content_repo, attachments["dir_sync"], encryption)
    parts = {"store": store, "node_repo": node_repo, "content_repo": content_repo,
             "attachments": attachments, "encryption": encryption}
    fields = _node_fields(node_repo, content_repo, node_service, attachments)
    fields.update(_side_fields(dict(parts, node_service=node_service)))
    lifecycle.register("cloud_sync_exit", fields["cloud"].flush_on_exit)
    fields["move_undo"] = MoveUndoService(
        fields["node_batch"], fields["attachments_ops"], fields["attachments_refs"])
    fields["history"] = _build_history(content_repo, node_repo, fields["settings"])
    node_service.history = fields["history"]      # 挂载而非加构造参数（参数红线）
    fields.update(_build_ai({"deps": fields, "store": store}))
    return Services(**fields)

def _build_history(content_repo, node_repo, settings_service):
    """历史服务只读 settings，不反向依赖 SettingsService 类型（R3 service 互引禁令）。"""
    service = NodeHistoryService(NodeHistoryStore(data_path("history_dir")), content_repo,
                                 lambda: settings_service.read()["settings"])
    service.nodes = node_repo
    # 节点转加密时抹掉加密前的明文历史，避免旧版本把用户刚加密的内容留在盘上
    subscribe("node:updated", service.guard)
    return service


def _node_fields(node_repo: NodeRepo, content_repo: ContentRepo,
                 node_service: NodeService, attachments: dict) -> dict:
    """节点域 + 附件读侧/写侧：这些服务之间不互相依赖，一次建完。"""
    return {
        "node": node_service,
        "node_batch": NodeBatchService(node_repo, content_repo, attachments["dir_sync"]),
        "search": SearchService(node_repo, content_repo, attachments["service"]),
        "tag": TagService(node_repo, CONFIG["emotion_order"]),
        "trash": TrashService(node_repo, content_repo, attachments["dir_sync"]),
        "reference": ReferenceService(node_repo, content_repo),
        "graph": GraphService(node_repo, content_repo),
        **_attachment_fields(attachments),
    }


def _side_fields(parts: dict) -> dict:
    """旁路服务：鉴权 / 设置 / UI 状态 / 备份 / 漫游 / 加密 / 快捷记录。"""
    music, music_online = _music_bundle(parts["store"])
    sync = SyncService(parts["store"], parts["node_repo"], parts["content_repo"])
    lifecycle.register("sync_service", sync.shutdown)
    return {
        "auth": AuthService(parts["node_repo"]), "settings": SettingsService(SettingsStore(parts["store"])),
        "uistate": UiStateService(data_path("ui_state_json")),
        "backup": _build_backup(parts["store"]),
        "wander": _build_wander(parts["node_repo"], parts["content_repo"]), "encryption": parts["encryption"],
        "quicknote": _build_quicknote(parts["node_service"]),
        "startpage": _build_startpage(),
        "browser_history": _build_browser_history(),
        "stats": StatsService(parts["node_repo"], parts["content_repo"],
                              parts["attachments"]["service"]),
        "music": music,
        "music_online": music_online,
        "export": ExportService(parts["node_repo"], parts["content_repo"],
                                 parts["attachments"]["service"],
                                 {"encryption": parts["encryption"]}),
        "folder_picker": pick_directory, "sync": sync,
        "cloud": CloudSyncService(parts["store"], parts["node_repo"], parts["content_repo"]),
        **_media_fields(parts),
    }


def _music_bundle(store: GardenStore):
    """(曲库, 在线源)；扩展 / 开关缺席时都是 None，主体照常起。"""
    if MusicService is None or MusicStore is None:
        return None, None
    music = MusicService(MusicStore(data_path("music_json")),
                         lambda: SettingsStore(store).read(), reveal=reveal)
    return music, attach_music_online(music)


def _media_fields(parts: dict) -> dict:
    """媒体压缩：副本服务 + 扫描缓存 + 已压台账 + 后台任务，写侧依赖只给替换模式用。"""
    bundle = parts["attachments"]
    attachments = bundle["service"]
    done = MediaDoneStore(data_path("media_done_json"))
    probe = MediaProbeService(attachments, done)
    compress = MediaCompressService(attachments, data_path("compress_dir"), done)
    cache = MediaScanCache(data_path("media_scan_cache_json"))
    store_lock = parts["store"].lock
    deps = JobDeps(probe, compress, cache, store_lock, _media_rename(parts))
    jobs = MediaJobService(deps, CONFIG["media_job_ttl"])
    compress.with_deps(bundle["maintenance"], deps.renamer, store_lock, reveal)
    return {"media_probe": probe, "media_compress": compress, "media_jobs": jobs}


def _media_rename(parts):
    """替换模式改名：与附件 API 的改名同步口径一致（记录 + 正文引用）。"""
    bundle = parts["attachments"]
    ops = bundle["ops"]
    linker = bundle["linker"]
    attachments = bundle["service"]

    def rename(att_id: str, name: str) -> dict:
        entry = attachments.index_by_id().get(att_id) or {}
        old_name = str(entry.get("original_name") or "")
        old_rel = str(entry.get("relative_path") or "")
        result = ops.rename(att_id, name)
        if result.get("changed"):
            linker.apply_sync(att_id, old_name, result.get("name") or name,
                              old_rel=old_rel)
        return result

    return rename


def _build_startpage() -> StartPageService:
    """浏览器起始页：配置独立成文件，壁纸原件放 data/wallpapers（同目录一起进备份）。"""
    return StartPageService(StartPageStore(data_path("startpage_json")),
                            data_path("wallpapers_dir"))

def _build_browser_history() -> BrowserHistoryService:
    """浏览历史：独立文件、独立 `--fill` 口径；30 天 / 200 条由 service 现裁。"""
    return BrowserHistoryService(BrowserHistoryStore(data_path("browser_history_json")))

def _build_backup(store: GardenStore) -> BackupService:
    """恢复后要让 GardenStore 重读内存；构造函数已有 5 个参数，改为建好后再挂依赖。"""
    backup = BackupService(CONFIG["data_dir"], CONFIG["backups_dir"],
                           CONFIG["attachments_dir"], CONFIG["backup_keep_manual"])
    backup.store = store
    lifecycle.register("backup_job", backup._folder.stop)   # 关窗前叫停，别留半截 tmp
    return backup

def _build_quicknote(node_service: NodeService) -> QuickNoteService:
    return QuickNoteService(node_service, QuickNoteStore(data_path("quick_note_json")),
                            CONFIG["quick_note_inbox_id"])

def _build_encryption(store: GardenStore, node_repo: NodeRepo,
                      content_repo: ContentRepo) -> EncryptionService:
    """主密码服务 + 重读回锁：备份恢复 / 导回换库后，旧库的数据密钥立刻作废。"""
    encryption = EncryptionService(node_repo, content_repo)
    store.on_reload = encryption.lock
    return encryption


def _build_wander(node_repo: NodeRepo, content_repo: ContentRepo) -> WanderService:
    """漫游配置独立成文件；删除事件当场摘掉失效起点，读时再按指纹兜底。"""
    wander = WanderService(node_repo, content_repo,
                           WanderStore(data_path("wander_json")),
                           WanderLimits(CONFIG["wander_history"],
                                        CONFIG["wander_scope_rows"]))
    subscribe("node:deleted", wander.on_nodes_deleted)
    return wander


def _build_attachments(store: GardenStore) -> dict:
    """附件四件套：读侧 / 索引维护 / 目录同步 / 写操作。

    目录同步的回调指向 maintenance.rebuild——节点改名后立刻重扫投影，
    不用等下次手动对账；重扫失败只记日志，不影响节点本身落盘。
    """
    options = {
        "archive_dir": CONFIG["attachment_archive_dir"],
        "dup": CONFIG["attachment_dup_suffix"],
        "deny_suffixes": CONFIG["attachment_open_deny_suffixes"],
        "open_gap": CONFIG["attachment_open_gap"],
        # 扫描缓存与「已还原清单」落在本程序 data/（legacy 附件目录只读）；都可丢，跟着索引走
        "state_path": data_path("trash_state_json"), "scan_cache_path": data_path("trash_scan_json"),
    }
    service = AttachmentService(store, CONFIG["attachments_dir"],
                                data_path("attachments_index_json"),
                                {CONFIG["attachment_archive_dir"]})
    maintenance = AttachmentMaintenance(service)
    dir_sync = AttachmentDirSync(store, CONFIG["attachments_dir"], options,
                                 on_changed=maintenance.rebuild)
    refs = AttachmentRefs(store, service)
    ops = AttachmentOps(store, service, maintenance, {**options, "reveal": reveal})
    trash = AttachmentTrash(service, maintenance, options)
    linker = AttachmentLinker(store, service)
    return {"service": service, "maintenance": maintenance,
            "dir_sync": dir_sync, "ops": ops, "refs": refs, "trash": trash,
            "linker": linker}


def _attachment_fields(attachments: dict) -> dict:
    """把 _build_attachments 的扁平 dict 映射到 Services 的 attachments_* 字段。"""
    return {
        "attachments": attachments["service"],
        "attachments_ops": attachments["ops"],
        "attachments_maint": attachments["maintenance"],
        "attachments_refs": attachments["refs"],
        "attachments_trash": attachments["trash"],
        "attachments_linker": attachments["linker"],
    }


def _build_ai(parts: dict) -> dict:
    """园丁三件套：读工具 + 计划服务 + 执行器 + 对话编排，共享同一个计划仓库。

    `parts["deps"]` 是已建好的服务字段（node / attachments / attachments_ops），
    GardenerDeps 吃它来做依赖注入；模型客户端在这里注入，service 之间不互相 import。
    """
    for issue in validate_profiles():
        logger.warning("助手档案校验：%s", issue)
    plan_store = AiPlanStore(data_path("ai_plans_json"),
                             CONFIG["ai_plan_keep"], CONFIG["ai_plan_keep_days"])
    deps = GardenerDeps(parts["deps"])
    tools = GardenerTools(parts["deps"])
    config = AiConfigStore(data_path("ai_config_json"))
    # 屏蔽名单跟配置同居 ai_config.json；传读取器而非快照，改完下次对话即生效。
    gardener = GardenerService(deps, plan_store, tools, config.blocked)
    runner = GardenerRunner(deps, plan_store)
    ai = AIService(config, AiChatStore(data_path("ai_chat_jsonl")), gardener, ChatClient)
    ai.tool_log = AiToolLog(data_path("ai_tools_jsonl"))
    # 多对话分页：新流水按标签页各存一份；旧 ai_chat.jsonl 整份留档、只读不迁。
    ai.conversations = AiConversationStore(data_path("ai_conversations_dir"))
    # 会话内滚动梗概：复用同一份会话存储与模型凭据，任务终态之后才真正调用。
    ai.compact = AiCompactService(ai.conversations, ChatClient, ai.credentials)
    return {"ai": ai, "gardener": gardener, "garden_runner": runner,
            # 桌宠闲聊共用凭据，人设 / 历史 / 工具分开（见 pet_chat_service）
            "pet_chat": PetChatService(ai.credentials, ChatClient, music_pet_caps),
            # 桌宠「报余额」：与对话同源凭据，但走独立缓存链路，查失败不影响闲聊
            "balance": AiBalance(ai.client_factory, ai.credentials)}


def _collect_stats(store: GardenStore, tag_service: TagService) -> dict:
    nodes = store.nodes
    index = build_index(nodes)
    return {
        "nodes": len(nodes),
        "notes": sum(1 for n in nodes if n.type == "note"),
        "folders": sum(1 for n in nodes if n.type == "folder"),
        "roots": sum(1 for n in nodes if n.parent_id is None or n.parent_id not in index),
        "tagged": sum(1 for n in nodes if n.tags),
        "tags": len(tag_service.all_tags()),
        "contents": len(store.contents),
    }
