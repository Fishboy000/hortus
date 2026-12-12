# 模块速查（对外版）

> 按「我要改什么 → 从哪进」组织。完整逐文件索引在 `PROJECT_MAP.md` §三。
> 本文不写行号、不写动态计数，指向代码一律 `路径::符号名`。

## 改 X 从哪进

| 我要改 | 先看 |
|---|---|
| 节点增删改查、正文读写、星标 | `app/services/node_service.py`；正文分片在 `app/data/content_files.py`，仓储入口 `app/data/content_repo.py::ContentRepo`；纯逻辑在 `app/core/tree.py` |
| 全局搜索 / 路径搜索 | `app/services/search_service.py` |
| 标签树、多选筛选、标签改名合并 | `app/services/tag_service.py` + `app/core/tag_path.py` |
| 双链解析、断链推荐、引用与反链 | `app/core/linktext.py` + `app/services/reference_service.py` |
| 回收站与恢复 | `app/services/trash_service.py` + `app/core/trash.py` / `trashplan.py` |
| 附件归属、链接、改名同步、安全边界 | `app/services/attachment_*.py` + `app/core/attachment*.py`；详见 `docs/04-模块手册/附件系统.md` |
| 备份与整包恢复 | `app/services/backup_service.py` + `app/core/backup_snapshot.py` |
| 节点内容历史 | `app/services/node_history_service.py` |
| 登录门禁与整库加密 | `app/services/auth_service.py` / `encryption_service.py` + `app/core/crypto.py` / `passwords.py` |
| 设置项 | `app/services/settings_service.py`，配置项登记在 `app/config.py::CONFIG` |
| AI 助手（园丁）对话与计划 | `app/services/ai_service.py` / `gardener_service.py` + `app/core/ai_*.py` / `gardener_*.py` |
| 桌宠（大肥鱼）人格与闲聊 | `app/core/pet_persona.py`（人格唯一位置）+ `app/services/pet_chat_service.py` |
| 桌宠动作 / 吩咐框 | `web/js/components/pet-order*.js` / `pet-handoff.js` + `app/core/pet_self_acts.py` |
| 内置浏览器与起始页 | `app/platform/browser_tabs.py` + `app/services/startpage_service.py` |
| 书签 / 音乐 / 漫游 / 快捷记录 | 各自的 `app/services/*_service.py` + `app/core/*` |
| 新增后端接口 | `docs/04-常见任务how-to.md` §二：`app/api/handlers/` + `app/api/calls/` + `web/js/api.js` |
| 新增前端交互 | `web/js/components/`，共享状态只放 `G.gardenerKit` 一类命名空间 |

## core · 纯计算层

不碰 IO / UI / 框架，可独立单测。

| 方面 | 主要文件 |
|---|---|
| 数据类与树 | `app/core/models.py`、`app/core/tree.py`、`app/core/node_query.py`、`app/core/node_naming.py` |
| 标签与搜索口径 | `app/core/tag_path.py` |
| 链接解析 | `app/core/linktext.py`、`app/core/link_offsets.py` |
| 回收站 | `app/core/trash.py`、`app/core/trashview.py`、`app/core/trashplan.py` |
| 附件规则 | `app/core/attachment.py`、`attachment_kind.py`、`attachment_paths.py`、`attachment_lookup.py`、`attachment_rewrite.py`、`attachment_text.py`、`attachment_dup.py`、`preview_link.py` |
| 收藏 | `app/core/bookmark_tree.py`、`bookmark_ops.py`、`bookmark_rules.py` |
| 加密与口令 | `app/core/crypto.py`、`app/core/passwords.py` |
| 漫游 / 快捷记录 / 图标盘 | `app/core/wander.py`、`quicknote.py`、`app_grid.py` |
| 助手档案与人格 | `app/core/agent.py`、`pet_persona.py`、`pet_self_acts.py` |
| 工具声明与计划校验 | `app/core/ai_tools.py`、`tool_guides.py`、`gardener_plan.py`、`gardener_plan_*.py`、`plan_text.py` |
| 会话与上下文 | `app/core/ai_session_manager.py`、`ai_state.py`、`ai_recall.py`、`ai_turn.py`、`ai_compact.py`、`dsml.py` |

详细手册见 `docs/04-模块手册/`。

## data · 存储层

`app/data/repository.py::GardenStore` 是唯一入口；`app/data/json_store.py::atomic_write` 负责原子写与 `.bak`。
正文默认在 `node_contents.json`；若库中已有 `contents/index.json`（旧库或手动迁移），
`app/data/content_files.py` 走 `contents/<id//100>/<id>.md|.enc` + 可重建索引，
`ContentRepo` 已拆到 `app/data/content_repo.py`。两种模式都由 `GardenStore` 选择。
附件索引、统计历史、AI 配置、界面状态各在独立文件里。**绕过 Repository 直接读写 JSON 是禁区。**

## services · 用例层

一个领域一个文件，禁止相互 import。主要分组：

- 笔记与结构：`node_service.py`、`node_batch_service.py`、`search_service.py`、`tag_service.py`、
  `trash_service.py`、`reference_service.py`、`graph_service.py`、`stats_service.py`
- 附件：`attachment_service.py`、`attachment_ops.py`、`attachment_maintenance.py`、
  `attachment_linker.py`、`attachment_refs.py`、`attachment_dir_sync.py`、`attachment_trash.py`
- 安全：`auth_service.py`、`encryption_service.py`、`settings_service.py`、`ui_state_service.py`
- 数据与备份：`backup_service.py`、`data_version.py`、`node_history_service.py`
- 助手与桌宠：`ai_service.py`、`gardener_service.py`、`gardener_tools.py`、`ai_client.py`、
  `pet_chat_service.py`
- 功能扩展：`startpage_service.py`、`favicon_service.py`、`music_service.py`、`wander_service.py`、
  `quicknote_service.py`、`media_*_service.py`

## api · 暴露层

`app/api/bridge.py::Api.invoke` 是唯一入口。`handlers/` 按域校验参数，`calls/` 是按域拆分的扁平方法表
（`ai.py` / `content.py` / `library.py` / `data.py` / `system.py` / `pet_chat.py`），统一信封在
`app/api/dto.py`。新增接口时方法名与前端 `web/js/api.js` 一一对应。

## platform · 宿主层

HTTP/WS 服务与入口守卫、窗口与自绘边框、单实例、外部打开、系统交互。
不参与业务依赖。入口安全边界在 `app/platform/http_guard.py`。

## web · 前端

- `web/js/api.js`：统一调用封装，不自己 `fetch`
- `web/js/store.js`：前端共享状态
- `web/js/bus.js`：接收后端推送
- `web/js/components/`：按功能拆分的交互组件
- `web/js/views/`：视图与加载失败占位
- `web/css/`：样式；配色只走 tokens

前端无构建链，改完刷新即可。注意本地 HTTP 服务是必需条件，不能用 `file://` 直开。
