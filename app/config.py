"""集中配置：路径、常量、默认值。

禁区 4：任何魔法值（路径 / 超时 / 尺寸 / 重试次数）都必须在这里登记，
其他模块一律引用 CONFIG，不得硬编码。
"""

from __future__ import annotations

import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent      # 源码/资源根：garden_v2/
ROOT = Path(os.environ.get("GARDEN_HOME") or APP_ROOT)  # 可写根：data / logs / backups


def env_path(name: str, default: str) -> Path:
    """允许环境变量覆盖路径；未设置或空串时回落到默认值。"""
    raw = os.environ.get(name)
    return Path(raw) if raw else Path(default)


DATA_DIR = env_path("GARDEN_DATA_DIR", str(ROOT / "data"))
LEGACY_DATA_DIR = env_path(
    "GARDEN_LEGACY_DATA_DIR", str(APP_ROOT.parent / "digital_garden" / "data")
)
ATTACHMENTS_DIR = env_path(
    "GARDEN_ATTACHMENTS_DIR", str(LEGACY_DATA_DIR / "attachments")
)
# 公开仓库的默认附件根：没有显式配置、且相邻旧库不存在时，落到项目自己的 data/attachments。
# 作者本机的旧库仍在原位，所以这条不会改变现有数据位置。
if (not os.environ.get("GARDEN_ATTACHMENTS_DIR")
        and not os.environ.get("GARDEN_LEGACY_DATA_DIR")
        and not ATTACHMENTS_DIR.is_dir()):
    ATTACHMENTS_DIR = DATA_DIR / "attachments"
# 前端静态目录。安卓嵌入版把 web/ 解压到可执行目录后经 GARDEN_WEB_DIR 指过来；
# 桌面默认仍是仓库内 web/。
WEB_DIR = env_path("GARDEN_WEB_DIR", str(APP_ROOT / "web"))
LOG_DIR = ROOT / "logs"
# 右键导出的初始落点：系统「选择导出位置」从这个目录开始；
# 这是用户导出的副本，不是库数据，单独目录且不进 git（.gitignore 已列 /exports/）。
EXPORTS_DIR = ROOT / "exports"

CONFIG: dict = {
    # ---- 数据 ----
    "data_dir": DATA_DIR,
    "garden_json": "garden.json",
    "contents_json": "node_contents.json",
    "contents_index_json": "contents/index.json",
    "ui_state_json": "ui_state.json",
    # 系统回收站里的附件：扫描缓存（读过的 `$I` 不再重读）与「已还原但条目清不掉」清单。
    # 都是可丢的旁路状态，跟 attachments.index.json 一起放本程序的 data/，
    # 不写 legacy 附件目录（那边只读）。
    "trash_scan_json": "recycle_scan.json",
    "trash_state_json": "trash_restored.json",
    # 右键导出默认目录（用户副本，不进 data/ 库，也不提交）
    "export_dir": EXPORTS_DIR,
    # 漫游范围与漫游历史。沿用旧软件（digital_garden/data）的同名文件，
    # 结构与旧版一致，旧配置可原样接管。独立成文件的两个理由见 wander_store.py。
    "wander_json": "wander_config.json",
    # 快捷记录模板。独立成文件：模板是用户编辑的业务配置，改一次不该触发整库写盘。
    "quick_note_json": "quick_note.json",
    # 「什么都不选」时的落点：legacy 的草稿箱（650）。找不到时继续往根目录回落。
    "quick_note_inbox_id": 650,
    # ---- 浏览器起始页（web/start.html）----
    # 壁纸 / 图标 / 收藏夹独立成文件：它们是用户内容且会频繁写盘，不该连带整库快照。
    # 壁纸原件放 data/wallpapers，只把文件名记进 startpage.json，原件不进备份；
    # 图标 / 收藏 / 壁纸参数在 startpage.json，属可选核心文件，随核心包一起走。
    # 抓回来的站点图标在 cache 下，丢了能重抓，不算用户数据。
    "startpage_json": "startpage.json",
    "browser_history_json": "browser_history.json",
    "wallpapers_dir": "wallpapers",
    "startpage_wallpaper_max_mb": 200,
    "startpage_wallpaper_suffixes": (".jpg", ".jpeg", ".png", ".webp",
                                     ".gif", ".mp4", ".webm"),
    "startpage_image_suffixes": (".jpg", ".jpeg", ".png", ".webp", ".gif"),
    # 旧壁纸淘汰：每次上传成功后，除「当前引用」外只留最近 keep 份未引用文件，
    # 按 mtime 删最旧的。keep_days > 0 再加年龄门槛（只删 N 天前的）；0 = 关闭，
    # 纯按数量即时淘汰——验收的「连传 6 次只剩当前 + 3 份」跑的就是这一档。
    "startpage_wallpaper_keep": 3,
    "startpage_wallpaper_keep_days": 0,
    # ---- 登录背景图 ----
    # 独立于起始页壁纸：起始页按 keep 淘汰旧文件，登录图不能被顺手清掉；
    # 原图经 AuthService 缩图后传给登录页，20MB 上限只挡离谱的大文件。
    "login_wallpapers_dir": "login_wallpapers",
    "login_wallpaper_suffixes": (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"),
    "login_wallpaper_max_mb": 20,
    "login_min_password": 6,
    # 站点图标缓存：抓一次存本地，可随时重建，不进备份。
    "favicon_cache_dir": "cache/icons",
    # 媒体压缩副本：web/ext/compress 生成的副本落这里，绝不写回只读的 legacy 附件目录。
    "compress_dir": "compressed",
    # 全库扫描缓存：只存每个附件的 stat 指纹 + 上次探测结果，文件没变就直接复用，
    # 不再对 700 个视频逐个跑 ffmpeg。缓存可随时删，删了下轮全量重建。
    "media_scan_cache_json": "media_scan_cache.json",
    # 已压台账：记下哪些附件压过（原件指纹 + 结果摘要），扫描时据此跳过，避免同一份
    # 原件被反复推荐、反复压。原件改动或副本被删就自动失效；删掉本文件等于全部重来。
    "media_done_json": "media_done.json",
    # 音乐曲库与歌单。独立成文件而非并进 garden.json：重扫 / 加歌 / 拖动排序
    # 都会频繁写，并进整库会每次触发主库原子写 + .bak 快照轮转。
    "music_json": "music.json",
    # 后台任务：扫描 / 压缩都开在独立线程池，接口只回 job_id，前端轮询状态。
    # 完成态保留 10 分钟，够前端取结果；过期即清，不让内存里的结果无限堆积。
    "media_job_ttl": 600,
    "media_job_poll_ms": 400,
    # 图标缓存上限与抽检：每 prune_every 次「成功写入」才扫一次目录（照
    # http_files._maybe_prune 的 1/64 抽样），命中缓存的请求完全不进抽检。
    # 抽检清到 cap-prune_every 留一批余量，保证两次抽检之间目录不会涨过 cap。
    "favicon_cache_max_files": 500,
    "favicon_prune_every": 64,
    "quick_note_title_len": 48,
    "quick_note_name_len": 40,
    "legacy_data_dir": LEGACY_DATA_DIR,
    "backup_keep": 10,
    # 节点内容历史：按节点一个 jsonl，append-only，不在备份白名单里也不产生 .bak。
    # min_chars=0 表示关闭门控（退回 v1「每次改动都留一版」）；keep 与 days 双重收口。
    "history_dir": "node_history",
    "history_min_chars": 50,
    "history_keep": 20,
    "history_keep_days": 30,
    # 手动备份（核心备份 zip）落点与保留份数。目录里是真实笔记，不进 git。
    "backups_dir": ROOT / "backups",
    "backup_keep_manual": 20,
    # 全量带着 17GB 附件，每份都一样大：只留最新一份，旧包在写完新包后删掉。
    # 曾留两份，实测盘上堆着一份 12-05 的旧全量（15.5 GiB），占掉 C 盘一半余量。
    "backup_keep_full": 1,
    "backup_keep_incr": 10,
    # 全量 / 增量的还原落点：每份备份还原成 restore/<备份名>/，不覆盖现用数据，
    # 也不写 legacy 附件目录（那边只读）。目录是运行时产物，不进 git。
    "restore_dir": ROOT / "restore",
    # 附件根目录。**当前暂不搬**：17GB / 1089 个文件仍留在 legacy，等附件功能
    # 再优化一轮之后统一迁移（不是永不搬）。
    #
    # 为了将来搬的时候只改这一行，配套约束：
    #   1. 一律用 CONFIG["attachments_dir"] / <relative_path> 拼路径；
    #   2. 除本文件集中登记的 LEGACY_DATA_DIR / ATTACHMENTS_DIR 外，任何地方都不许
    #      硬编码 legacy 绝对路径（两者均可由环境变量覆盖，便于无 legacy 的干净安装）；
    #      AttachmentService 的 root 只走构造参数注入，tools/attachments_audit.py 支持 --root 覆盖）；
    #   3. relative_path 换根后应可重建，不要把它当成绝对身份。
    # 迁移前这段时期 legacy 目录是附件功能的生命线，它被改名/移走会让记录全失效，
    # 用 tools/attachments_audit.py 体检。只读——legacy 有自己的程序在用，别往那写。
    "attachments_dir": ATTACHMENTS_DIR,
    # ---- 附件系统（docs/08）----
    # 派生索引：att_id → 指纹 + rel 的投影，可删可重建，绝不进 garden.json。
    "attachments_index_json": "attachments.index.json",
    # 删除节点时附件目录归档到 <attachments_dir>/<archive_dir>/<时间戳>_<名字>。
    "attachment_archive_dir": ".trash",
    # 同名节点建目录时第二个起追加的后缀（决策 7）。
    "attachment_dup_suffix": "({n})",
    # 打开/定位的后缀闸门：这些类型绝不交给 startfile（防被前端点开执行）。
    "attachment_open_deny_suffixes": ["exe", "bat", "cmd", "ps1", "lnk",
                                      "scr", "msi", "vbs", "js", "wsf"],
    # 同一附件两次打开之间的最小间隔（秒），防误连击拉起多个外部进程。
    "attachment_open_gap": 2.0,
    # 正文概览最多展示几张缩略图，超出只显示「查看全部」。
    "attachment_max_preview": 6,
    # 拖拽上传的临时文件身份：传输层用这一对名字在系统临时目录落盘，
    # 服务侧（attachment_ops 的 import_upload）只受理「同目录 + 同前缀」的文件。
    # 必须配套：`attachments_import_upload` 也挂在 /api 上，temp 参数由调用方给，
    # 不设身份就得让任意页面 POST 一个真实路径就能把用户磁盘上的文件搬进库。
    "upload_temp_prefix": "dg-upload-",
    "upload_temp_suffix": ".part",
    # 列表缩略图：/attachment/<id>?w=<宽>。按「路径+宽+size+mtime」落盘，源文件换了自动换 key。
    # 缓存放 data/cache/thumbs（attachments_dir 是只读的 legacy 库，绝不往那边写）。
    "attachment_thumb_dir": "cache/thumbs",
    # 只认白名单宽度：38px 行缩略图用 96，正文 148px 卡片用 320（含 DPR 2）。
    "attachment_thumb_widths": (96, 320),
    "attachment_thumb_quality": 82,
    # 缓存上限（份数，按 mtime 淘汰最旧）。键里带 size+mtime，改一次图就多一个新键，
    # 旧图再没人取；不设上限实测攒到 1370 张 / 17MB 且永不回收。3000 张约 40MB。
    # 淘汰后不影响显示：下一次请求按同一个键重新生成。
    "attachment_thumb_max_files": 3000,

    # ---- 编辑器 ----
    "autosave_delay_ms": 800,

    # ---- 窗口 ----
    "window": {
        "title": "Hortus · 数字花园",
        "width": 1280,
        "height": 820,
        "min_width": 900,
        "min_height": 600,
        "background": "#F7F8FA",        # = 默认主题包「峡湾」的浅色 --bg
        # 首帧底色：WebView2 导航前和销毁瞬间露出的是它自己的表面，白底会闪。
        # 用深灰压住（登录门禁本身就是深色），关窗时宿主还会先 withdraw。
        "loading_background": "#2B2B2B",
        "start_x": 80,          # 原生宿主的初始位置（逻辑像素）
        "start_y": 40,
        # 窗口圆角（CSS px，椭圆角，rx/ry 可不等）。rx=22、ry=14 是该口径下与顶栏 logo
        # 圆角同心的取值（padding 8 + 22px 图标）。logo 2026-11-14 短暂换过无底板的 SVG
        # 像素花（圆心没了），当晚换回带底板的图标、尺寸 22→24；实测图标盒 (16, 11.5)、
        # 顶栏实际高 48.5px，比理论口径低了 3.5px，但椭圆弧在 x=16 处落到 y≈0.53，
        # 不会切到图标，数值沿用未重算——推导见 app/platform/win_shape.py 头注。
        # 改顶栏内边距或 logo 尺寸要同步这里。设 0 恢复直角。
        "corner": {"x": 22, "y": 14},
    },

    # ---- 内置浏览器（--native 的原生宿主用）----
    "browser": {
        "home_url": "about:blank",
        # 地址栏输入不是网址也不是本地路径时当搜索词
        "search_url": "https://www.bing.com/search?q=",
    },

    # ---- 前端本地服务（ES Module 需要 http:// 才能加载，file:// 会被 CORS 拦）----
    "http": {"host": "127.0.0.1", "port": 0},   # 0 = 系统分配；撞浏览器封禁端口会自动换（见 http_ports）

    # ---- 日志 ----
    "log_level": "INFO",
    "log_dir": LOG_DIR,

    # ---- 业务 ----
    "recent_limit": 20,
    "search_snippet_len": 80,
    # 最近访问写盘的最小间隔（秒）。persist_nodes 每次都留 .bak 且只保留
    # backup_keep 份，每开一篇就写一次会在几十次操作内把有价值的历史快照
    # 全部轮转掉（garden.json 实测 700KB，写一次连带一次快照）。
    "recent_write_gap": 60,
    "emotion_order": ["正面", "中性", "负面"],   # 情绪子类固定排序
    # 回收站：列表只带正文预览，全文按需取（实测最长一篇 22 万字，全返会卡）
    "trash_snippet_len": 200,
    "trash_detail_max": 20000,
    "trash_path_max": 3,                          # 原位置最多显示几层，超出折首部
    # ---- 加密（整库主密码）----
    # 主密码只派生出包裹数据密钥的 KEK，正文永远用随机数据密钥加密；
    # 改密只重新包裹，不重写正文（细节见 app/core/crypto.py）。
    # 600k 次是 OWASP 2023 对 PBKDF2-HMAC-SHA256 的建议量级，单次派生约 0.2 秒，
    # 只在设置 / 解锁 / 改密时发生，正文读写全部走内存里的数据密钥。
    "encryption_kdf_iterations": 600_000,
    "encryption_min_password": 6,
    # ---- 园丁（AI 助手）----
    # 三个文件都不进备份：对话是缓存，计划/撤销快照是运行时状态，配置含密钥。
    "ai_config_json": "ai_config.json",
    "ai_chat_jsonl": "ai_chat.jsonl",
    "ai_tools_jsonl": "ai_tools.jsonl",
    "ai_plans_json": "ai_plans.json",
    # 多对话分页：一个标签页一个 .jsonl，归档落在同目录 archive/ 下。
    # 旧 ai_chat.jsonl 是只读留档，新流水不再往里写，也不迁移、不删除。
    "ai_conversations_dir": "ai_conversations",
    # DeepSeek 走 OpenAI 兼容协议；base_url 末尾不带 /，客户端自己拼 /chat/completions
    "ai_default_base_url": "https://api.deepseek.com/v1",
    "ai_default_model": "deepseek-chat",
    "ai_timeout": 120,                 # 单次模型调用超时（秒）
    "ai_max_rounds": 10,               # 工具循环上限：复杂任务需要多轮检索 / 校验
    # 深聊固定按全库查：人格库在根目录，跟着「当前节点」收窄时，一提到人名就查不到，
    # 检索落空之后模型只会顺着聊（2026-11-19 用户报的表现）。置 False 可恢复旧行为。
    "ai_deep_scope_all": True,
    "ai_max_ops_structure": 200,       # 结构类（移动/标签/引用/改名）单计划上限
    "ai_max_ops_content": 60,          # 正文类（追加/改写/定点/链接）单计划上限
    "ai_plan_max_bytes": 2000000,      # 单计划 JSON 字节预算（含撤销快照估算）
    "ai_note_read_chars": 5000,        # 单篇正文喂给模型的字符上限
    "ai_tool_result_chars": 8000,      # 单个工具结果回灌上限（超长会包成合法 JSON）
    # 条数上限只是防爆保护：真正的闸门是下面的字符预算。2026-11-13 实测一个 20 轮
    # 深聊会话只用了 35% 字符预算，却因为 30 条上限把开场 5 轮挤掉了，模型开始重复论点。
    "ai_history_messages": 200,        # 每次请求带上的历史消息条数
    "ai_history_chars": 20000,         # 历史消息总字符上限（超了从最早丢弃，最新一条永远保留）
    "ai_compact_trigger_chars": 12000, # 未压缩部分超过这个字数就压一批梗概
    "ai_compact_keep_messages": 8,     # 最近几条消息永远保留原文，不进梗概
    "ai_compact_batch_chars": 16000,   # 单次压缩最多喂这么多字，剩下的下次接着压
    "ai_compact_summary_chars": 1000,  # 梗概长度上限（每轮都注入，必须短）
    # 自动起名：聊够几条才请模型给这段对话起名。太早起名判断不准（第一句常是寒暄），
    # 太晚又赶不上用户在标签栏里认它。只起一次，之后用户改了就再也不自动覆盖。
    "ai_auto_title_messages": 6,       # 会话里累计多少条消息后自动起名
    "ai_auto_title_rows": 8,           # 起名时最多喂最近几条消息
    "ai_history_limit": 120,           # 会话面板一次读多少条
    "ai_plan_keep": 20,                # 保留最近多少个计划（可撤销）
    "ai_plan_keep_days": 7,            # 计划与撤销快照的保留天数
    "ai_scope_max_ids": 200,           # 自定义范围最多选几个根
    "ai_job_keep": 30,                 # 内存里保留多少个任务
    # ---- 外部 agent 入口（/agent/*，见 docs/04-模块手册/外部agent接口.md）----
    # 口令文件落在 data/ 下：首次调用自动生成，删掉它等于吊销，下次调用自动重建。
    # /api 的边界只有「回环 + 同站」，挡的是浏览器；给本机脚本用的写入口必须认口令，
    # 否则等于把写库权限开放给整台机器。
    "agent_enabled": True,
    "agent_token_json": "agent_token.json",
    # 外部 agent 写操作流水（旁路状态，不进备份）；管理器「最近写入/删除」读这里
    "agent_audit_jsonl": "agent_audit.jsonl",
    "agent_max_body_bytes": 8 * 1024 * 1024,   # 请求体上限：附件走路径不走字节，只收 JSON
    "agent_note_max_title": 200,               # 与快捷记录同口径，撞上明确报错、不静默截断
    "agent_note_max_body": 200_000,
    "agent_tag_max_count": 20,                 # 单次写入最多带几个标签
    # ---- 随机漫游 ----
    # 最近漫游过多少篇内不重复。旧软件是 10，保持一致（用户的使用习惯不因重构而变）。
    # 候选池比这个数还小时，排除量会自动收窄到「至少留 1 篇」，不会出现无候选。
    "wander_history": 10,
    # 漫游范围设置页最多列出多少个已选根节点（防止手滑选了整棵树后列表卡顿）
    "wander_scope_rows": 50,
}


def data_path(key: str) -> Path:
    """按配置键取数据目录下的绝对路径。"""
    return Path(CONFIG["data_dir"]) / CONFIG[key]


def ensure_dirs() -> None:
    """确保运行时目录存在。"""
    Path(CONFIG["data_dir"]).mkdir(parents=True, exist_ok=True)
    Path(CONFIG["log_dir"]).mkdir(parents=True, exist_ok=True)
    # 新用户默认走 data/attachments；旧库存在时这里只是 no-op，不会写入 legacy。
    Path(CONFIG["attachments_dir"]).mkdir(parents=True, exist_ok=True)


def win(key: str):
    """取窗口配置单项。"""
    return CONFIG["window"][key]
