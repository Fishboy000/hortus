# Hortus（数字花园）· PROJECT_MAP

> **本文件是全项目唯一权威索引。** 任何"这个文件是干嘛的 / 我要改 X 该动哪里"的问题，从这里起步，不要在代码里翻。
>
> 配套：`项目记录/数字花园v2架构方案.md`（选型与决策）、`docs/`（维护手册）。
> 当前阶段：**P0 骨架 ✅　P1 方案 A ✅　P1.5/P1.6 UI 对齐与窗口外壳 ✅　P2 增强 ✅　P3 园丁第一阶段 ✅　P3.1 园丁第二阶段 ✅　P4 桌宠（大肥鱼）✅　移动端 M1 ✅ / M2 ✅（单栏外壳 + 共享目录同步 + 触控微调）/ M3 ✅（园丁手机端启用）/ M4 ✅（剩余界面巡检与共享存储写盘修复）/ M5 ✅（授权引导 + 切后台自动保存 + 包瘦身）/ M6 ✅（设置→关于 检查更新 + 版本 0.2.1）/ M7 ✅（去登录锁 + 系统栏 inset + 底栏四格 + 边缘跟手抽屉 + 版本 0.2.2）/ M8 ✅（园丁右侧半屏抽屉 + 底栏去设置 + 轨道去 AI 入口 + 版本 0.2.3）/ M9 ✅（App 内下载更新 + 系统安装器覆盖 + 装完自动重启 + 版本 0.2.4）/ M10 ✅（左侧抽屉贴顶 + 与右侧园丁抽屉镜像对齐 + 版本 0.2.5）/ M11 ✅（树状栏单击进入 + 长按高亮弹右键菜单 + 版本 0.2.6）/ M12 ✅（树状栏防误拖 + 长按菜单后继续拖拽 + 版本 0.2.7）**

---

## §〇 维护契约（改代码前必读，违反即视为交付不合格）

本契约来自对一套同款体系的实测评审——那套体系曾一次性还掉 **58 处路径债 + 70 处行号债**，
代价约 45 分钟挂机 + 人工审核。以下三条禁令**直接消灭这两类债**：

| # | 契约 | 理由（有实证） |
|---|---|---|
| **C1** | **本文件及 docs/ 下所有文档，禁止写行号。** 指向代码一律用 `路径::符号名` | 行号随编辑漂移，且**偏移分段不同、不能手算平移**，须逐条 AST 实测 |
| **C2** | **禁止写动态计数**（文件数、行数、备份数等） | 这类数字每次施工都在变，写进文档 = 日常债。改由 `tools/map_check.py` 实测 |
| **C3** | **改完代码必须跑 `python tools/map_check.py`**，不达标不交付 | 把"同步文档"从自觉变成流程 |

**改了以下代码，必须同步本文件：**

| 你改了什么 | 要同步哪几节 |
|---|---|
| 新增 / 删除 / 重命名文件 | §三 模块索引、§十一 状态 |
| 新增 / 改名 / 删除函数或类 | §三 主角符号列、§四 流程链、所有引用该符号的 docs |
| 新增 API 或事件 | §六 / §七 |
| 新增配置项 | §八 |
| 新增数据字段 | §五 |

**本文件不写**：行数（由 checker 回填）、动态数字、行号、代码正文。

---

## §一 全局约定

| 项 | 值 |
|---|---|
| 代码根 | `garden_v2/`（目录名待定；改名只需整体重命名 + 改本节一处） |
| 版本库 | 公开仓库以当前快照维护；`data/ backups/ restore/ logs/ reports/ 工程文档/` 一律不入库 |
| 宿主 | 默认 Tk 原生宿主（自绘边框 + 内置浏览器标签页）；`--window` / `--native` 是同一路径的显式写法；`--app` 走轻量的 Edge 应用窗口（无内置浏览器）；`--browser` 普通浏览器标签；`--pywebview` 独立实验路径 |
| 后端 | Python 3.11+，`logging` + 统一 `AppError` |
| 前端 | 原生普通 script（IIFE 挂 `window.Garden`），**无构建链** |
| 前端加载方式 | 本地 HTTP 服务（`app/platform/http_server.py::WebServer`），只绑 `127.0.0.1`，端口随机 |
| 通信 | 三传输按优先级：pywebview `js_api` → 同源 `WebSocket /ws`（主路径，请求-响应 + 推送）→ `POST /api/<扁平方法名>`（回退）；最终都进 `app/api/bridge.py::Api.invoke`。HTTP / WS 入口统一过 Host、Origin、`Sec-Fetch-Site` 闸；`/api` 只收 JSON |
| 推送 | `app/events.py::emit` → `bridge.attach_hub` → `hub.broadcast`（`/ws`）；仅 pywebview 路径走 `evaluate_js` → `web/js/bus.js` |
| 数据 | `garden.json` + `contents/`（一篇一个文件 + 可重建索引；旧 `node_contents.json` 仅作迁移 / 备份交换格式），经 `app/data/repository.py::GardenStore` 隔离；`GardenStore.lock`（RLock）与 `Api.invoke` 共用，读写不会互相踩 |
| 数据来源 | **首次启动从 `digital_garden/data` 拷副本**，原数据不动（`app/migrations/import_legacy.py::import_if_missing`） |
| 启动 | `python main.py` 默认走 Tk 原生宿主（内置浏览器可用）；`--app` Edge 应用窗口；`--browser` 普通浏览器；`--window` / `--native` 显式原生；`--pywebview` 实验窗口；`--no-open` 只起服务；`--headless` 只读自检 |
| 测试 | `python -m unittest discover -s tests -t .` |
| 自检 | `python tools/map_check.py`（详见 §九） |
| 功能入口 | **设置 → 功能区**是功能按钮与各功能参数页的唯一目录；左轨道只是可选的快捷入口（默认 树/历史/收藏，可增删调序）。注册表项的 `kind: 'view'` 切左栏并保持高亮，`kind: 'command'` 执行一次且不抢高亮；`settings` 指向挂在该页下的参数页（`parent: 'feat'`，不占设置左导航） |

**目录总览**：目录形态见 §三，逐文件职责与设计取舍见 `docs/04-模块手册/逐文件明细/`，本节不再重复目录树。

---

## §二 分层与依赖方向（严格单向，禁止逆向）

```
web  ──►  api  ──►  services  ──►  data  ──►  core
                       │                        ▲
                       └────────►  core ────────┘
  platform（独立，不参与业务依赖）
```

| # | 规则 |
|---|---|
| R1 | `core` 不 import 任何上层——无 IO、无 UI、无框架 |
| R2 | `data` 只依赖 `core`，**不知道业务规则** |
| R3 | **service 之间禁止相互 import**，需协作走 `events` 或由 `api` 编排 |
| R4 | `api` 是唯一暴露面：校验入参 → 调 service → 序列化出参 |
| R5 | **service / data 永不反向调用 UI**（原软件 `XxxManager(main_window)` 的教训） |
| R6 | `platform` 独立，只被 `main.py` 与 `api` 少量使用 |

**豁免（checker 已显式登记，非悄悄放过）**：`config` / `errors` / `events` / `logging_setup` / `bootstrap` 属基础设施，任何层可 import；`api` 内部允许 `bridge → handlers → dto` 同层装配。

---

## §三 模块索引（★核心表）

> 状态：✅ 已实现 / 🚧 进行中 / 📋 规划。「行数」由 `python tools/map_check.py --fill` 回填，人工不填。
> **本表按代码层排，不按功能排。** 问「这块功能怎么改 / 出问题先看哪」走 [docs/04-模块手册/](docs/README.md)；
> 本表只保留登记列（文件路径 / 主角符号 / 行数 / 状态）；逐文件职责与设计取舍见
> `docs/04-模块手册/逐文件明细/`（按代码层 9 页，从本表外迁；公开仓库由各模块页替代索引）。

### core · 领域层

| 文件路径 | 主角符号 | 行数 | 状态 |
|---|---|---|---|
| `app/core/models.py` | `Node` / `Tag` / `SearchHit` | 124 | ✅ |
| `app/core/tree.py` | `build_tree` / `sort_key` / `build_path` / `iter_descendant_ids` / `insert_ordered` | 177 | ✅ |
| `app/core/agent_tree.py` | `closure_ids` / `child_pairs` / `display_paths` / `chain_text` / `build_view` / `resolve_path` | 331 | ✅ |
| `app/core/clock.py` | `now_str` / `TIME_FMT` | 13 | ✅ |
| `app/core/export_names.py` | `safe_name` / `unique_names` / `unique_path` / `unique_dir` | 83 | ✅ |
| `app/core/tag_path.py` | `build_tag_tree` / `match_prefix` | 81 | ✅ |
| `app/core/linktext.py` | `extract_links` / `strip_code` / `name_hints` | 166 | ✅ |
| `app/core/link_offsets.py` | `code_spans` / `mask_text` / `literal_starts` / `link_spans` / `locate_dangling` | 136 | ✅ |
| `app/core/search_text.py` | `normalize` / `clear_normalize_cache` / `NORMALIZE_CACHE_MAX` / `terms_of` / `name_score` / `body_score` / `judge` / `judge_prepared` / `prepare` / `fuzzy_score` / `pinyin_score` / `pinyin_key` | 200 | ✅ |
| `app/core/search_corpus.py` | `CorpusEntry` / `ensure_lock` / `entries` / `drop` / `replace_entry` / `hit_dto` / `hit_prepared` / `make_snippet` | 115 | ✅ |
| `app/core/trashview.py` | `brief` / `detail` / `path_state` | 216 | ✅ |
| `app/core/trash.py` | `snapshot_subtree` | 35 | ✅ |
| `app/core/attachment_kind.py` | `kind_of` / `kind_of_item` / `is_page` / `counts` / `pick` / `page` | 90 | ✅ |
| `app/core/preview_link.py` | `preview_url` / `PREVIEW_PATH` / `SUFFIXES` | 32 | ✅ |
| `app/core/bookmark_tree.py` | `normalize` / `flatten` / `tops` / `find_folder` / `find_icon` / `count` / `fill_stamps` / `new_folder` / `DEPTH_MAX` / `folder_depth` / `subtree_height` / `contains_folder` | 330 | ✅ |
| `app/core/bookmark_ops.py` | `add` / `update` / `remove` / `batch` / `_op_move` / `_op_folder_*` / `_target_list` | 337 | ✅ |
| `app/core/bookmark_rules.py` | `url_key` / `item` / `bookmark_at` / `patch_bookmark` / `batch` / `stamp` / `text` | 55 | ✅ |
| `app/core/url_key.py` | `url_key` | 33 | ✅ |
| `app/core/browser_history.py` | `entry` / `merge` / `prune` / `merge_input` / `prune_inputs` / `cutoff` / `page_key` / `search_key` / `query` / `host_of` / `entry_id` / `KEEP_DAYS` / `MAX_ENTRIES` / `INPUT_CAP` / `RANGES` | 217 | ✅ |
| `app/core/attachment_dup.py` | `AttachmentDuplicates` / `candidate_groups` / `render` / `size_of` | 144 | ✅ |
| `app/core/trashplan.py` | `plan_restore` / `assign_ids` | 100 | ✅ |
| `app/core/crypto.py` | `derive_kek` / `make_metadata` / `unwrap_data_key` / `encrypt_text` / `decrypt_text` | 179 | ✅ |
| `app/core/passwords.py` | `hash_password` / `verify` | 70 | ✅ |
| `app/core/attachment_paths.py` | `PathCache.within` / `clear` | 65 | ✅ |
| `app/core/attachment.py` | `sanitize_folder_name` / `node_folder_map` / `classify` / `cross_check` / `count_by_node` / `in_scope` / `refs_by_node` | 299 | ✅ |
| `app/core/attachment_lookup.py` | `resolve_ref` / `ref_form` / `renderable_ref` / `ref_name_index` / `scan_text_refs` / `strip_code` | 298 | ✅ |
| `app/core/attachment_rewrite.py` | `ref_matches` / `name_is` / `same_path` / `replace_visible` / `rewrite_path` / `new_rel` | 146 | ✅ |
| `app/core/attachment_text.py` | `TEXT_SUFFIXES` / `suffix_of` / `is_text` / `read_text` | 77 | ✅ |
| `app/core/canvas_ref.py` | `is_canvas` / `parse` / `text_of` / `file_ref` / `note_name` / `ref_sources` / `prune` | 186 | ✅ |
| `app/core/canvas_paths.py` | `rewrite_refs` / `_replacer` / `_resolve` | 70 | ✅ |
| `app/core/wander.py` | `Entry` / `verify_entries` / `collect_candidates` / `pick_candidate` | 170 | ✅ |
| `app/core/app_grid.py` | `cell_of` / `upgrade` / `normalize` / `_free` / `COLS` / `Y_MAX` | 125 | ✅ |
| `app/core/quicknote.py` | `DEFAULT_TEMPLATES` / `render_template` / `derive_title` / `tidy` | 133 | ✅ |
| `app/core/agent.py` | `AgentProfile` / `GARDENER` / `plan_guard` / `profile_of` / `tool_allowed` / `validate_profiles` / `system_prompt` | 301 | ✅ |
| `app/core/agent_scope.py` | `AGENT_DEFAULTS` / `AGENT_MAX_SCOPES` / `normalize_policy` / `expand` | 123 | ✅ |
| `app/core/ingest_models.py` | `NoteSpec` / `TreeQuery` / `IngestGuards` | 40 | ✅ |
| `app/core/ingest_read.py` | `IngestReadMixin` / `tree` / `_scoped_tree` / `note_get` / `attachments_of` / `trash_list` / `_scope_root_view` / `_scope_item` / `_annotate` / `readable_roots` | 206 | ✅ |
| `app/core/pet_miss_note.py` | `miss_note` | 32 | ✅ |
| `app/core/pet_self_acts.py` | `SELF_ACTIONS` / `SELF_NOTE` | 31 | ✅ |
| `app/core/pet_persona.py` | `PERSONA` / `ACTIONS` / `build_messages` / `parse_reply` / `normalize_act` / `self_hint` | 398 | ✅ |
| `app/core/dsml.py` | `MARK` / `BAR_ALIAS` / `UNPARSED` / `EMPTY` / `has_markup` / `clean` / `parse` / `landing` / `_from_content` / `_value` | 92 | ✅ |
| `app/core/ai_tools.py` | `READ_SPECS` / `PLAN_SPEC` / `tool_specs` / `parse_args` / `clip` | 472 | ✅ |
| `app/core/board_tools.py` | `sanitize` / `brief` / `run` | 311 | ✅ |
| `app/core/board_edit.py` | `SPEC` / `build_proposal` | 317 | ✅ |
| `app/core/board_ops.py` | `add_card` / `update_card` / `delete_card` / `add_edge` / `update_edge` / `delete_edge` / `classify` / `limit_error` | 375 | ✅ |
| `app/core/tool_guides.py` | `TOOL_USAGE` | 56 | ✅ |
| `app/core/plan_text.py` | `text` / `pos_int` / `clean_name` / `clean_body` | 38 | ✅ |
| `app/core/gardener_plan_edit.py` | `KIND_RENAME_NODE` / `KIND_RENAME_ATT` / `KIND_APPEND` / `shape` / `undo_step` / `_backlink_conflict` | 141 | ✅ |
| `app/core/gardener_backlinks.py` | `prepare` / `rewrite` / `apply` / `undo` / `_write` / `_spans` / `_expected` / `_rebase` / `_guard_limits` | 160 | ✅ |
| `app/core/gardener_context.py` | `GardenerDeps` / `PlanCtx` | 55 | ✅ |
| `app/core/gardener_plan_refs.py` | `KIND_ADD_NODE_REF` / `KIND_ADD_ATT_REF` / `KIND_ADD_ATT_REFS` / `shape` / `undo_step` | 105 | ✅ |
| `app/core/gardener_ref_ops.py` | `GardenerRefOps` / `enrich_node_ref` / `enrich_att_ref` / `enrich_att_refs` | 111 | ✅ |
| `app/core/node_query.py` | `find_nodes` / `descendants` / `overview` / `multi_refs` / `search_filter` | 273 | ✅ |
| `app/core/gardener_plan_batch.py` | `expand_batches` / `_link_create_parents` / `_expand_one` / `_by_attachment` / `_by_node` / `_by_target` / `_by_rename` / `_by_new_names` / `_prune_ancestors` | 188 | ✅ |
| `app/core/gardener_plan_content.py` | `KIND_CREATE` / `KIND_DELETE` / `KIND_REPLACE` / `shape` / `_create_fields` / `_create_body` / `_shape_create` / `dup_reason` / `signature` / `undo_step` | 210 | ✅ |
| `app/core/gardener_plan_patch.py` | `KIND_PATCH` / `shape` / `locate` / `select` / `apply` / `undo_step` | 206 | ✅ |
| `app/core/gardener_plan_links.py` | `KIND_FIX_LINK` / `KIND_ADD_LINK` / `shape` / `fix` / `add` / `enrich` / `undo_step` | 288 | ✅ |
| `app/core/gardener_content_plan.py` | `GardenerContentPlan` / `create` / `delete` / `replace` | 89 | ✅ |
| `app/core/node_naming.py` | `clean_new_name` / `ensure_type` / `confirm_new_node` / `available_untitled_name` / `find_conflict` / `conflict_message` | 78 | ✅ |
| `app/core/gardener_content_ops.py` | `GardenerContentOps` / `create` / `link_children` / `delete` / `replace` / `undo_*` / `delete_conflicts` | 124 | ✅ |
| `app/core/gardener_snapshot.py` | `GardenerSnapshot` / `build` / `move_marks` / `_created_ids` / `_node_states` / `_attachment_states` / `_trash` / `_sibling_changed` | 162 | ✅ |
| `app/core/gardener_preview.py` | `op_size` / `fit_budget` / `render` | 100 | ✅ |
| `app/core/gardener_read.py` | `in_scope` / `walk_tree` / `count_rows` / `ref_preview` / `paginate` / `note_window` / `MAX_NOTE_READ` / `MAX_LIST` / `MAX_ORPHAN` / `MAX_FIND` | 200 | ✅ |
| `app/core/gardener_plan.py` | `sanitize_ops` / `signature` / `decide_undo` / `plan_view` / `_undo_move_node` / `_undo_tag` | 337 | ✅ |
| `app/core/gardener_plan_brief.py` | `plan_brief` / `_op_brief` | 40 | ✅ |
| `app/core/plan_receipt.py` | `plan_brief` / `recent_brief` / `pick_recent` / `_brief_rows` / `_status_bits` / `_undo_bits` | 100 | ✅ |
| `app/core/plan_rejects.py` | `reasons` / `brief` / `groups` / `plan_note` | 117 | ✅ |
| `app/core/ai_session_manager.py` | `SessionManager` / `SESSION_GAP` / `pick` / `list_sessions` / `rename` / `archive` / `restore` / `delete` / `context_rows` / `new_session` / `history` / `clear_history` / `legacy_session` | 279 | ✅ |
| `app/core/ai_state.py` | `state_block` / `context_messages` / `plan_change` / `_plan_lines` / `_fold_lines` | 95 | ✅ |
| `app/core/ai_recall.py` | `recall` / `_hits` / `_row` / `_note` / `_bound` | 70 | ✅ |
| `app/core/ai_turn.py` | `TurnLoop` / `run` / `finish` / `_retry` / `_append` | 100 | ✅ |
| `app/core/ai_compact.py` | `SUMMARY_ROLE` / `latest_summary` / `message_rows` / `covered_count` / `context_rows` / `compact_plan` / `prompt_text` / `clean_summary` / `title_prompt` / `clean_title` | 183 | ✅ |
| `app/core/ai_guard.py` | `collect_ids` / `_take` / `honest_final` / `in_companion` / `plain_quotes` / `plain_history` | 117 | ✅ |
| `app/core/media_compress.py` | `MODES` / `Mode` / `mode_of` / `scale_filter` / `ratio_for` / `IMG_SUFFIXES` / `VID_SUFFIXES` / `suffix` / `media_kind` / `candidate` / `parse_probe` / `recommend` / `video_cmd` / `line_percent` / `done_refusal` | 308 | ✅ |
| `app/core/wallpaper_video.py` | `should_shrink` / `encode_cmd` / `WALL_MODE` | 76 | ✅ |
| `app/core/music_rules.py` | `AUDIO_SUFFIXES` / `stable_id` / `clean_track` / `clean_playlist` / `sort_tracks` / `folder_options` / `folder_track_ids` / `rename_rel` / `remap_refs` / `default_data` | 276 | ✅ |
| `app/core/music_online.py` | `PLATFORMS` / `ONLINE_PREFIX` / `MAX_DOWNLOAD_BYTES` / `online_id` / `parse_online_id` / `platform_name` / `clean_search_songs` / `safe_stem` / `looks_like_audio` / `PINNED_PREFIX` / `MAX_PINNED_PLAYLISTS` / `MAX_SNAPSHOT_TRACKS` / `pinned_ident` / `pinned_id_of` / `clean_snapshot_track` / `clean_snapshot_tracks` / `clean_online_meta` / `clean_pinned_playlist` / `pinned_summary` | 349 | ✅ |
| `app/core/startpage_rules.py` | `DEFAULT_DIM` / `DEFAULT_BLUR` / `INK_MODES` / `ROTATION_MODES` / `WALLPAPER_KINDS` / `suffix_of` / `kind_of` / `background_id` / `find_index` / `dim_of` / `blur_of` / `ink_of` / `wallpaper_block` / `background_block` / `backgrounds_list` / `rotation_block` | 147 | ✅ |
| `app/core/startpage_state.py` | `sync_background_state` / `set_current` / `next_rotation_index` / `forget_missing` / `forget_missing_backgrounds` / `import_patch` | 211 | ✅ |
| `app/core/sync_merge.py` | `merge` / `_collision_kind` / `_plan_remaps` / `_pick_node` / `_pick_content` / `_repair_tree` / `_stats` | 325 | ✅ |
| `app/core/sync_http.py` | `SYNC_PATH` / `DEFAULT_PORT` / `REV_HEADER` / `BASE_REV_HEADER` / `parse_address` / `local_ips` / `SyncHTTPServer` / `start_http_server` / `stop_http_server` / `http_request` | 283 | ✅ |
| `app/core/sync_safety.py` | `validate_snapshot` / `snapshot_fingerprint` / `safety_block` / `push_block` | 114 | ✅ |
| `app/core/sync_crypto.py` | `new_salt` / `new_key` / `derive_kek` / `make_meta` / `parse_meta` / `unwrap_key` / `seal` / `open_sealed` / `sha256_hex` | 231 | ✅ |
| `app/core/sync_cloud.py` | `valid_device_id` / `meta_id_of` / `devices_dir` / `device_dir` / `snapshot_path` / `snapshot_filename` / `parse_snapshot_name` / `device_ids_from_listing` / `latest_snapshot` / `should_skip_replay` / `obsolete_snapshots` / `snapshot_aad` / `normalize_delay_minutes` / `delay_or_default` / `epoch_state` / `encode_snapshot` / `decode_snapshot` | 168 | ✅ |
| `app/core/sync_webdav.py` | `normalize_base_url` / `DavEntry` / `WebDAVClient` | 221 | ✅ |
| `app/core/undo.py` | `UndoStack` / `MAX_STEPS` | 80 | ✅ |

### data · 持久层

| 文件路径 | 主角符号 | 行数 | 状态 |
|---|---|---|---|
| `app/data/json_store.py` | `atomic_write` / `atomic_text_write` / `load_json` / `rewrite_snapshots` / `quarantine_corrupt` | 376 | ✅ |
| `app/data/filecopy.py` | `copy_any` | 24 | ✅ |
| `app/data/repository.py` | `GardenStore` / `NodeRepo` / `_record_parts` | 308 | ✅ |
| `app/data/content_files.py` | `load_all` / `LazyText` / `write_one` / `write_index` / `export_doc` / `snapshot_legacy` | 337 | ✅ |
| `app/data/content_repo.py` | `ContentRepo` / `_content_record` | 140 | ✅ |
| `app/data/content_migrate.py` | `migrate` / `_build_tree` / `_install` | 124 | ✅ |
| `app/data/content_warm.py` | `warm` | 49 | ✅ |
| `app/data/repository_batch.py` | `NodeBatchMixin` / `_place_appended` / `_place_at` | 81 | ✅ |
| `app/data/attachment_files.py` | `scan_disk` / `fingerprint` / `load_index` / `save_index` / `probe_readable` / `place_unique` / `move_tree` / `archive_tree` / `find_archive` / `rewrite_canvas_cards` / `to_recycle_bin` | 311 | ✅ |
| `app/data/recycle_bin.py` | `list_under` / `find` / `restore` / `purge` | 394 | ✅ |
| `app/data/recycle_scan_cache.py` | `load` / `save` / `record` / `rebuild` | 89 | ✅ |
| `app/data/attachment_canvas.py` | `read` / `write` / `create` | 174 | ✅ |
| `app/data/attachment_paths.py` | `safe_name` / `upload_temp` / `new_record` | 43 | ✅ |
| `app/data/settings_store.py` | `SettingsStore` | 39 | ✅ |
| `app/data/quicknote_store.py` | `QuickNoteStore` / `VERSION` / `_clean_list` | 110 | ✅ |
| `app/data/wander_store.py` | `WanderStore` / `as_ids` | 158 | ✅ |
| `app/data/ai_store.py` | `AiConfigStore` / `clean_blocked` / `AiPlanStore` / `AiChatStore` | 228 | ✅ |
| `app/data/ai_conversations.py` | `AiConversationStore` / `TITLE_ROLE` / `ID_RE` / `valid` / `create` / `append` / `read` / `list` / `titles` / `set_title` / `search` / `archive_session` / `restore` / `delete` / `clear` | 312 | ✅ |
| `app/data/ai_tool_log.py` | `AiToolLog` / `MAX_LINES` | 52 | ✅ |
| `app/data/agent_audit.py` | `AgentAudit` / `record` / `recent` / `MAX_ROWS` / `_compact` | 78 | ✅ |
| `app/data/backup_archive.py` | `read_core_backup` / `validate_core_docs` / `CORE_NAMES` / `OPTIONAL_NAMES` / `optional_problem` / `MANIFEST_NAME` | 161 | ✅ |
| `app/data/backup_folder.py` | `FolderBackup` / `missing_core` / `start` / `run` / `_plan` / `_write_package` | 382 | ✅ |
| `app/data/backup_fold.py` | `foldable_problem` / `fold_chain` / `check_name` | 198 | ✅ |
| `app/data/backup_snapshot.py` | `scan_attachments` / `core_files` / `optional_core_files` / `load_index` / `latest_base` / `next_name` / `prune` / `prune_detail` / `parse_name` | 400 | ✅ |
| `app/data/snapshot_store.py` | `SnapshotStore` / `points` / `resolve` / `read_docs` / `summary` / `_scan` / `_choose` / `_point` / `_check_encryption` | 185 | ✅ |
| `app/data/backup_chain.py` | `plan_snapshot` / `plan_restore` / `require_sources` / `ensure_space` / `chain_index` / `descendants` / `bases_map` | 312 | ✅ |
| `app/data/backup_health.py` | `HealthCache` / `sync` / `inspect` / `parse_backup_name` | 120 | ✅ |
| `app/data/backup_import.py` | `plan_import` / `_reconcile` / `_reject` / `FolderImport` / `start` / `run` | 359 | ✅ |
| `app/data/backup_restore.py` | `FolderRestore` / `start` / `run` | 203 | ✅ |
| `app/data/node_history_store.py` | `NodeHistoryStore` / `digest` / `_rows` / `_last_line` | 156 | ✅ |
| `app/data/media_probe.py` | `ffmpeg_exe` / `flags` / `probe_image` / `probe_video` | 66 | ✅ |
| `app/data/media_tmp.py` | `sweep_stale` / `_drop` / `abort` | 54 | ✅ |
| `app/data/media_scan_cache.py` | `signature` / `MediaScanCache` | 68 | ✅ |
| `app/data/media_jobs.py` | `Registry` | 54 | ✅ |
| `app/data/media_done.py` | `signature` / `MediaDoneStore` / `get` / `hit` / `lookup` / `record` / `_copy_ok` | 137 | ✅ |
| `app/data/media_swap.py` | `copy_target` / `temp` / `stage` / `point` / `commit` / `restore` / `replace_retrying` / `discard` / `reason_of` / `_swap_in` / `_is_readonly` / `_set_writable` | 199 | ✅ |
| `app/data/media_encode.py` | `save_image` / `encode` / `_pump` / `_wait` | 86 | ✅ |
| `app/data/wallpaper_encode.py` | `shrink_video` / `compact` | 101 | ✅ |
| `app/data/stats_history.py` | `growth` / `plain_chars` / `_git` / `_blob_chars` | 84 | ✅ |
| `app/data/startpage_store.py` | `StartPageStore` / `VERSION` / `_clean_wallpaper` / `_clean_list` / `_clean_favorite` | 313 | ✅ |
| `app/data/browser_history_store.py` | `BrowserHistoryStore` / `VERSION` / `_clean_entry` / `_clean_inputs` / `_view` | 167 | ✅ |
| `app/data/music_store.py` | `MusicStore` / `transaction` | 161 | ✅ |
| `app/data/music_settings.py` | `read` / `save` / `pick_initial` / `covered` / `_dir_exists` | 72 | ✅ |
| `app/data/music_history.py` | `read` / `save` | 23 | ✅ |
| `app/data/music_online_cache.py` | `PlaylistCache` / `CACHE_VERSION` / `CACHE_MAX_ENTRIES` / `CACHE_MAX_TRACKS_TOTAL` / `MAX_CACHE_TRACKS` | 178 | ✅ |
| `app/data/music_online_loader.py` | `PlaylistLoader` / `CACHE_TTL_MS` | 94 | ✅ |
| `app/data/music_scan.py` | `scan_dirs` / `row_for` / `_classify` / `_scan_dir` / `_collect` / `_index_entry` / `_index_all` | 237 | ✅ |
| `app/data/music_files.py` | `MusicFiles` / `safe_path` / `stream_path` / `rename` / `delete` / `show` | 146 | ✅ |
| `app/data/music_rescan.py` | `MusicScanRunner` / `rescan` / `status` | 86 | ✅ |
| `app/data/music_fetch.py` | `FetchError` / `TRACK_BATCH` / `TRACK_FETCH_WORKERS` / `search_netease` / `netease_stream_url` / `_retry_once` / `_open_head` / `stream_audio` / `netease_playlist` / `_all_songs` | 228 | ✅ |

### services · 业务层

| 文件路径 | 主角符号 | 行数 | 状态 |
|---|---|---|---|
| `app/services/node_service.py` | `NodeService` | 398 | ✅ |
| `app/services/search_service.py` | `SearchService` / `_wire_cache` / `_on_node_updated` / `query` / `_text_hits` / `_loose_hits` / `_entries` / `_path_hits` / `_attachment_path_hits` / `_canvas_hits` / `_canvas_hit` | 400 | ✅ |
| `app/services/tag_service.py` | `TagService` | 191 | ✅ |
| `app/services/trash_service.py` | `TrashService` | 189 | ✅ |
| `app/services/node_batch_service.py` | `NodeBatchService` / `move_nodes` / `delete_nodes` / `star_nodes` | 262 | ✅ |
| `app/services/attachment_linker.py` | `AttachmentLinker` / `resolve` / `resolve_many` / `text_refs` / `preview_rename` / `apply_sync` | 211 | ✅ |
| `app/services/attachment_service.py` | `AttachmentService` / `audit` / `_locate_dirs` | 388 | ✅ |
| `app/services/attachment_maintenance.py` | `AttachmentMaintenance` / `rebuild` / `apply` / `_relink_cards` | 201 | ✅ |
| `app/services/attachment_dir_sync.py` | `AttachmentDirSync` / `sync` / `_rewrite_canvases` / `archive` / `restore` | 184 | ✅ |
| `app/services/attachment_ops.py` | `AttachmentOps` / `open` / `open_path` / `reveal` / `move` / `delete` / `canvas_read` / `canvas_write` / `canvas_create` / `import_file` / `import_upload` / `rename` | 395 | ✅ |
| `app/services/attachment_refs.py` | `AttachmentRefs` / `add` / `add_many` / `remove` / `remove_many` / `locations_of` | 210 | ✅ |
| `app/services/attachment_trash.py` | `AttachmentTrash` / `list_entries` / `restore` / `purge` / `empty` | 309 | ✅ |
| `app/services/reference_service.py` | `ReferenceService` / `add_reference` / `remove_reference` | 300 | ✅ |
| `app/services/settings_service.py` | `SettingsService` | 347 | ✅ |
| `app/services/ui_state_service.py` | `UiStateService` | 31 | ✅ |
| `app/data/backup_fold_task.py` | `BackupFold` / `start` / `run` | 100 | ✅ |
| `app/services/backup_service.py` | `BackupService` / `create` / `delete` / `fold` / `restore` / `import_live` / `_create_core` / `_core_rows` / `_restore_core` | 339 | ✅ |
| `app/services/sync_service.py` | `SyncService` / `status` / `enable` / `new_code` / `local_snapshot` / `export_snapshot` / `apply_snapshot` / `pull` / `auto_pull` / `receive_snapshot` / `record_peer` / `shutdown` | 400 | ✅ |
| `app/services/cloud_sync.py` | `CloudSyncService` / `status` / `pending` / `set_delay` / `configure` / `sync` / `auto_sync` / `pull_if_changed` / `flush_on_exit` | 383 | ✅ |
| `app/core/cloud_sync_support.py` | `device_name` / `configured` / `make_client` / `verify_remote` / `remote_has_changes` / `run_exit_sync` | 82 | ✅ |
| `app/data/backup_inventory.py` | `BackupInventoryMixin` / `stats` / `records` / `snapshots` / `restore_snapshot` / `_apply_snapshot` / `_backups` / `_snapshot_stamps` | 151 | ✅ |
| `app/data/sync_store.py` | `SyncSnapshotStore` / `local_snapshot` / `safety_backup` / `apply` / `_rollback` | 249 | ✅ |
| `app/data/credential_vault.py` | `hydrate_state_secrets` / `protect_state_secrets` / `protect_text` / `unprotect_text` | 145 | ✅ |
| `app/services/data_version.py` | `snapshot_daily` / `_commit_core` / `last_commit_day` | 122 | ✅ |
| `app/services/auth_service.py` | `AuthService` / `check` / `background` / `status` / `change_password` / `set_background` / `set_disabled` | 238 | ✅ |
| `app/services/encryption_service.py` | `EncryptionService` / `setup` / `unlock` / `lock` / `change_password` / `encrypt_node` / `decrypt_node` | 297 | ✅ |
| `app/services/ai_client.py` | `ChatClient` / `chat` / `balance` / `_post` / `_http_error` / `_balance_url` / `_balance_of` | 180 | ✅ |
| `app/services/gardener_tools.py` | `GardenerTools` / `READ_TOOLS` / `in_scope` | 219 | ✅ |
| `app/core/gardener_attach_tools.py` | `AttachmentTools` / `tool_find_duplicates` / `tool_list_attachments` / `tool_attachment_overview` / `_overview_counts` / `_overview_items` / `_subtree_ids` | 244 | ✅ |
| `app/core/gardener_link_tools.py` | `LinkTools` / `tool_get_links` / `tool_find_nodes` / `tool_list_descendants` / `tool_scope_overview` / `tool_link_health` / `tool_check_scope` / `tool_library_stats` | 100 | ✅ |
| `app/services/gardener_service.py` | `GardenerService` / `resolve_scope` / `blocked_reader` / `build_plan` / `_enrich` | 390 | ✅ |
| `app/services/gardener_runner.py` | `GardenerRunner` / `execute` / `undo` / `_apply` / `_revert` / `_refresh_base` | 343 | ✅ |
| `app/services/ingest_service.py` | `IngestService` / `ping` / `tree` / `note_get` / `attachments_of` / `trash_list` / `upsert` / `import_attachment` / `delete_node` / `delete_attachment` / `NoteSpec` / `TreeQuery` | 273 | ✅ |
| `app/services/agent_scope.py` | `AgentScope` / `policy` / `allowed` / `describe` / `writable` / `require_read` / `require_write` / `require_parent` / `require_overwrite` / `require_delete` / `require_attachment_delete` | 147 | ✅ |
| `app/services/ai_service.py` | `AIService` / `start` / `job` / `new_session` / `history` / `_think` / `_propose` | 391 | ✅ |
| `app/services/ai_balance.py` | `AiBalance` / `get` / `BALANCE_TTL_SEC` | 43 | ✅ |
| `app/services/pet_chat_service.py` | `PetChatService` / `start` / `job` / `_run` / `_push` / `_history_for` | 305 | ✅ |
| `app/services/ai_compact.py` | `AiCompactService` / `context` / `after_turn` / `maybe_compact` / `maybe_title` / `_ask` / `_completion` | 105 | ✅ |
| `app/services/graph_service.py` | `GraphService` / `build` | 248 | ✅ |
| `app/services/stats_service.py` | `StatsService` / `kb` / `_summary` / `_lists` / `_shape_label` | 358 | ✅ |
| `app/services/export_service.py` | `ExportService` / `export_nodes` / `export_attachments` / `_node_text` / `_dest_dir` / `_unique_file` / `open_dir` | 160 | ✅ |
| `app/services/media_probe_service.py` | `MediaProbeService` / `scan` / `_collect` / `_scan_one` / `_mark` / `detail` / `_row` / `_probed` / `_remode` | 223 | ✅ |
| `app/services/media_compress_service.py` | `MediaCompressService` / `compress` / `adopt` / `reveal_copy` / `_video` / `_run_encode` / `_image` / `_done` / `_replace` / `_retarget` / `_swap` / `_verify` | 380 | ✅ |
| `app/services/media_job_service.py` | `MediaJobService` / `JobDeps` / `start_scan` / `start_compress` / `start_adopt` / `status` / `_scan_progress` / `_encode_progress` / `_finish` | 119 | ✅ |
| `app/services/quicknote_service.py` | `QuickNoteService` / `snapshot` / `submit` / `save_template` / `set_target` / `delete_template` | 229 | ✅ |
| `app/services/wander_service.py` | `WanderService` / `WanderLimits` | 204 | ✅ |
| `app/services/node_history_service.py` | `NodeHistoryService` / `changed_chars` / `_clamp` / `_fresh` / `_meta` / `guard` | 268 | ✅ |
| `app/services/startpage_service.py` | `StartPageService` / `file_for` / `save_upload` / `temp_path` / `_prune_wallpapers` / `_wallpaper_stamps` / `_is_wallpaper_file` / `_wallpaper_kept` / `_unlink_victims` / `update` / `import_config` / `add_bookmark` / `update_bookmark` / `remove_bookmark` / `_url_key` / `_added` / `_import_wallpaper` | 394 | ✅ |
| `app/services/wallpaper_migration.py` | `migrate_wallpapers` / `_referenced_videos` / `_encode_one` / `_apply_mapping` | 200 | ✅ |
| `app/services/wallpaper_cleanup.py` | `archive_unreferenced` / `_referenced` / `_unreferenced` | 158 | ✅ |
| `app/services/browser_history_service.py` | `BrowserHistoryService` / `read` / `add` / `remove` / `clear` / `_is_search_page` / `_is_internal` | 133 | ✅ |
| `app/services/favicon_service.py` | `FaviconService` / `fetch` / `_download` / `_maybe_prune` / `prune_icons` / `_icon_stamps` / `_unlink_oldest` / `_grab` | 223 | ✅ |
| `app/services/music_service.py` | `MusicService` / `dirs` / `add_dir` / `remove_dir` / `rescan` / `tracks` / `music_folders` / `track_rename` / `playlists` / `playlist_create` / `playlist_import_folder` / `playlist_detail` / `track_delete` / `favorites` / `favorite_set` / `stream_path` / `_pinned_track` | 399 | ✅ |
| `app/services/music_online_service.py` | `MusicOnlineService` / `attach` / `stream_url` / `search` / `import_track` / `_existing` / `_target_dir` / `_find_track` / `_limit` / `_load_playlist` / `_pinned_entry` / `_pinned_ident` / `_snapshot` / `_pinned_rows` / `playlist_detail` / `pin_playlist` / `unpin_playlist` / `rename_playlist` / `refresh_playlist` | 386 | ✅ |
| `app/services/move_undo_service.py` | `MoveUndoService` / `snapshot_node` / `snapshot_nodes` / `record_node` / `snapshot_attachment` / `record_attachment` / `record_attachment_batch` / `record_refs` / `undo` / `redo` | 207 | ✅ |

### ext · 扩展

| 文件路径 | 主角符号 | 行数 | 状态 |
|---|---|---|---|
| `app/ext/music/pet_caps.py` | `MUSIC_ACTIONS` / `NAMED_OPS` / `NAME_MAX` / `_clean` / `build_note` / `finish` | 157 | ✅ |

### api · 接口层

| 文件路径 | 主角符号 | 行数 | 状态 |
|---|---|---|---|
| `app/api/bridge.py` | `Api` / `build_api` / `attach_window` / `attach_hub` / `invoke` / `invoke_agent` / `AGENT_CALLS` | 387 | ✅ |
| `app/api/calls/ai.py` | `AiCalls` | 59 | ✅ |
| `app/api/calls/pet_chat.py` | `PetChatCalls` | 14 | ✅ |
| `app/api/calls/content.py` | `ContentCalls` | 103 | ✅ |
| `app/api/calls/library.py` | `LibraryCalls` | 163 | ✅ |
| `app/api/calls/export.py` | `ExportCalls` | 17 | ✅ |
| `app/api/calls/data.py` | `DataCalls` | 116 | ✅ |
| `app/api/calls/system.py` | `SystemCalls` | 114 | ✅ |
| `app/api/dto.py` | `envelope` / `as_int` / `as_bool` | 103 | ✅ |
| `app/api/handlers/nodes.py` | `NodesApi` / `_clean_patch` | 156 | ✅ |
| `app/api/handlers/search.py` | `SearchApi` / `TagsApi` | 60 | ✅ |
| `app/api/handlers/trash.py` | `TrashApi` | 68 | ✅ |
| `app/api/handlers/references.py` | `ReferenceApi` | 37 | ✅ |
| `app/api/handlers/attachments.py` | `AttachmentsApi` | 187 | ✅ |
| `app/api/handlers/settings.py` | `SettingsApi` | 19 | ✅ |
| `app/api/handlers/graph.py` | `GraphApi` / `data` | 20 | ✅ |
| `app/api/handlers/media_compress.py` | `MediaCompressApi` / `_mode` / `scan` / `scan_start` / `detail` / `run` / `compress_start` | 71 | ✅ |
| `app/api/handlers/stats.py` | `StatsApi` / `kb` | 15 | ✅ |
| `app/api/handlers/export.py` | `ExportApi` / `export_nodes` / `export_attachments` / `export_pick_dir` / `export_open_dir` | 36 | ✅ |
| `app/api/handlers/uistate.py` | `UiStateApi` | 19 | ✅ |
| `app/api/handlers/auth.py` | `AuthApi` | 39 | ✅ |
| `app/api/handlers/encryption.py` | `EncryptionApi` | 65 | ✅ |
| `app/api/handlers/backup.py` | `BackupApi` | 56 | ✅ |
| `app/api/handlers/history.py` | `HistoryApi` | 42 | ✅ |
| `app/api/handlers/quicknote.py` | `QuickNoteApi` | 50 | ✅ |
| `app/api/handlers/wander.py` | `WanderApi` | 24 | ✅ |
| `app/api/handlers/ai.py` | `AiApi` | 131 | ✅ |
| `app/api/handlers/pet_chat.py` | `PetChatApi` / `start` / `job` | 38 | ✅ |
| `app/api/handlers/startpage.py` | `StartPageApi` / `add_bookmark` | 44 | ✅ |
| `app/api/handlers/browser_history.py` | `BrowserHistoryApi` / `get` / `add` / `remove` / `clear` | 31 | ✅ |
| `app/api/handlers/music.py` | `MusicApi` | 166 | ✅ |
| `app/api/calls/music.py` | `MusicCalls` | 107 | ✅ |
| `app/api/calls/agent.py` | `AgentCalls` | 114 | ✅ |
| `app/api/calls/move_undo.py` | `MoveUndoCalls` | 17 | ✅ |
| `app/api/calls/sync.py` | `SyncCalls` / `sync_status` / `sync_enable` / `sync_new_code` / `sync_pull` / `sync_auto` / `cloud_status` / `cloud_configure` / `cloud_set_delay` / `cloud_sync` / `cloud_auto` / `cloud_check` | 39 | ✅ |
| `app/api/handlers/move_undo.py` | `MoveUndoApi` | 22 | ✅ |
| `app/api/handlers/sync.py` | `SyncApi` / `status` / `enable` / `new_code` / `pull` / `auto` / `cloud_status` / `cloud_configure` / `cloud_set_delay` / `cloud_sync` / `cloud_auto` / `cloud_check` | 64 | ✅ |
| `app/api/handlers/attachment_batch.py` | `parse_items` / `move_one` / `move_many` / `rehang_one` | 89 | ✅ |
| `app/api/handlers/ingest.py` | `IngestApi` / `ping` / `tree` / `note_get` / `attachments_of` / `trash_list` / `upsert` / `attachment_import` / `delete` / `detach` | 73 | ✅ |

### platform · 平台层

| 文件路径 | 主角符号 | 行数 | 状态 |
|---|---|---|---|
| `app/platform/http_server.py` | `WebServer` | 150 | ✅ |
| `app/platform/http_handler.py` | `Handler` | 255 | ✅ |
| `app/platform/agent_token.py` | `HEADER` / `token_path` / `ensure` / `check` / `info` / `reset` | 97 | ✅ |
| `app/platform/http_agent.py` | `AGENT_PREFIX` / `ALLOWED` / `serve_agent` / `_deny` | 126 | ✅ |
| `app/platform/http_clientlog.py` | `receive_client_log` / `_read_payload` / `_log` / `_fresh` | 91 | ✅ |
| `app/platform/http_static.py` | `prepare_static` / `etag_of` | 79 | ✅ |
| `app/platform/http_guard.py` | `local_host` / `local_origin` / `cross_site` / `content_security_policy` | 67 | ✅ |
| `app/platform/http_ports.py` | `bind_safe` / `UNSAFE_PORTS` | 46 | ✅ |
| `app/platform/folder_picker.py` | `pick_directory` / `_pick_windows` / `_initial_callback` | 133 | ✅ |
| `app/platform/http_upload.py` | `receive_upload` | 108 | ✅ |
| `app/platform/http_wallpaper.py` | `serve_wallpaper` / `receive_wallpaper_upload` / `serve_wallpaper_progress` / `WALLPAPER_PREFIX` / `WALLPAPER_PROGRESS_PATH` | 178 | ✅ |
| `app/platform/http_login_wallpaper.py` | `receive_login_wallpaper_upload` / `UPLOAD_LOGIN_WALLPAPER_PATH` | 67 | ✅ |
| `app/platform/http_icons.py` | `serve_icon` / `ICON_PREFIX` | 35 | ✅ |
| `app/platform/http_files.py` | `serve_attachment` / `send_file` / `_fail` / `make_thumb` / `prune_thumbs` | 304 | ✅ |
| `app/platform/http_preview.py` | `serve_preview` / `PREVIEW_PATH` / `_read_text` / `_local_only` / `_send_html` | 216 | ✅ |
| `app/platform/window.py` | `enable_dpi_awareness` / `create_window` / `minimize_window` | 259 | ✅ |
| `app/platform/http_covers.py` | `serve_cover` / `receive_cover` / `cover_for` / `save_cover` | 206 | ✅ |
| `app/platform/win_control.py` | `WinControl` | 233 | ✅ |
| `app/platform/lifecycle.py` | `register` / `on_shutdown` | 41 | ✅ |
| `app/platform/ws_protocol.py` | `WsConnection` | 190 | ✅ |
| `app/platform/ws_hub.py` | `Hub` | 113 | ✅ |
| `app/platform/native_host.py` | `NativeHost` / `create_host` / `open_external` / `open_popup` / `focus_browser` | 399 | ✅ |
| `app/platform/hang_watch.py` | `HangWatch` / `WATCH_MS` / `DUMP_GAP_MS` | 66 | ✅ |
| `app/platform/native_corner.py` | `NativeCornerMixin` / `CORNER_DEBOUNCE_MS` | 101 | ✅ |
| `app/platform/reveal.py` | `reveal` | 105 | ✅ |
| `app/platform/browser_tabs.py` | `BrowserTabs` / `Tab` / `destroy_web` / `forget_web` / `MAX_TABS` / `loaded` / `reportRetry` | 399 | ✅ |
| `app/platform/browser_nav.py` | `BrowserNavMixin` / `NAV_DELAY_MS` / `nav` / `retry` | 98 | ✅ |
| `app/platform/browser_order.py` | `move_to` / `BrowserOrderMixin` / `reorder` / `command` / `_click` | 56 | ✅ |
| `app/platform/browser_layout.py` | `BrowserLayoutMixin` / `place` / `set_overlay` / `set_dock` / `refresh` / `schedule_refresh` / `cancel_refresh` | 251 | ✅ |
| `app/platform/browser_report.py` | `REPORT_JS` / `forward_key` | 230 | ✅ |
| `app/platform/browser_loading.py` | `Loading` / `LOAD_GUARD_MS` / `shell` / `fail` | 312 | ✅ |
| `app/platform/webview_power.py` | `get_level` / `set_level` / `TabSleepMixin` / `SLEEP_MS` | 193 | ✅ |
| `app/platform/translators.py` | `ensure_translate_js` / `install_on_tab` / `perform_request` / `translate_tab` | 365 | ✅ |
| `app/platform/translator_boot.py` | `make_inject_script` / `_CONTROLLER_JS` | 343 | ✅ |
| `app/platform/translator_hub.py` | `TranslatorHub` | 241 | ✅ |
| `app/platform/page_skin.py` | `install` / `apply` / `apply_plugin` | 105 | ✅ |
| `app/platform/ndm_extension.py` | `find_extension` / `prepare` / `patch_background` / `patch_content` / `install` | 341 | ✅ |
| `app/platform/webview_download_paths.py` | `safe_filename` / `initial_directory` | 29 | ✅ |
| `app/platform/webview_downloads.py` | `DownloadManager` / `_h_start` / `_install_attempt` / `_query_core4` / `_attach` / `_retry_or_stop` | 397 | ✅ |
| `app/platform/webview_save_as.py` | `SaveAsManager` / `_h_save_as` / `take_path` | 203 | ✅ |
| `app/platform/download_notice.py` | `DownloadNotice` | 97 | ✅ |
| `app/platform/webview_events.py` | `install` / `_h_popup` / `_h_title` / `_sink` / `available` | 264 | ✅ |
| `app/platform/boot_splash.py` | `show` / `hide` / `_ink` | 54 | ✅ |
| `app/platform/win_focus.py` | `grab` / `focus_webview` / `_activate` | 187 | ✅ |
| `app/platform/webview_surface.py` | `create` / `paint` / `loading_hex` / `ensure_env` | 168 | ✅ |
| `app/platform/tk_window.py` | `TkWindow` / `show_in_taskbar` | 297 | ✅ |
| `app/platform/win_shape.py` | `apply_round` / `clear` / `window_size` / `_outline` | 150 | ✅ |
| `app/platform/browser_url.py` | `normalize_url` / `start_url` / `display_url` / `overlay_rect` / `tab_label` / `popup_url` / `local_page` / `openable` / `error_page_url` / `is_error_page` | 252 | ✅ |
| `app/platform/instance.py` | `find_running` / `find_stuck` / `claim_instance` / `release_instance` / `wake_window` | 178 | ✅ |
| `app/platform/instance_wake.py` | `wake_window` / `_own_windows` / `_pick_window` / `_bring_front` | 113 | ✅ |
| `app/platform/instance_lock.py` | `acquire_lock` / `release_lock` / `_lock_name` | 84 | ✅ |
| `app/platform/instance_gate.py` | `guard` / `Hooks` / `BUSY_ALERT` | 74 | ✅ |
| `app/platform/http_music.py` | `serve_music` / `MUSIC_PREFIX` | 87 | ✅ |
| `app/platform/music_cover.py` | `cover_for` / `cover_dir` / `COVER_SUFFIX` / `_shrink` / `_prune` | 158 | ✅ |

### 根与迁移

| 文件路径 | 主角符号 | 行数 | 状态 |
|---|---|---|---|
| `main.py` | `main` / `guard_instance` / `_shell_mode` / `open_app_window` | 390 | ✅ |
| `app/bootstrap.py` | `build` / `_node_fields` / `_side_fields` / `_build_ai` | 400 | ✅ |
| `app/config.py` | `CONFIG` / `data_path` | 306 | ✅ |
| `app/mobile_entry.py` | `start` / `stop` / `selftest` / `main` | 197 | ✅ |
| `app/errors.py` | `AppError` | 87 | ✅ |
| `app/events.py` | `emit` / `subscribe` | 47 | ✅ |
| `app/logging_setup.py` | `setup_logging` | 71 | ✅ |
| `app/migrations/import_legacy.py` | `import_if_missing` | 90 | ✅ |

### web · 前端

> **UI 规格来源**：`重构demo/demo.html`。结构与样式一律以该文件为准（class 名、尺寸、配色、层级一致），
> 改动前端前先看 demo 对应区块，不允许凭感觉重排。
> `web/vendor/d3.v7.min.js` 不进本表：`tools/map_check.py` 的收集器显式跳过 `vendor/` 目录
> （第三方库不参与体量/漂移统计），登记反而会报「登记但不存在」。库是 d3 v7，md5
> `69faba9d2fffc70c04f5620e7076efb0`，**刻意放本地不用 CDN**——v1 引 `https://d3js.org`
> 在断网时直接白屏；⛔ 不许改这个文件、不许换成 npm 包。

| 文件路径 | 主角符号 | 行数 | 状态 |
|---|---|---|---|
| `web/index.html` | （页面骨架） | 778 | ✅ |
| `web/css/tokens.css` | （CSS 变量） | 209 | ✅ |
| `web/css/theme-packs.css` | （主题包色板） | 150 | ✅ |
| `web/css/base.css` | （重置样式） | 153 | ✅ |
| `web/css/pet.css` | （桌宠样式） | 280 | ✅ |
| `web/css/pet-menu.css` | （花朵菜单样式） | 214 | ✅ |
| `web/css/pet-manage.css` | （管理面板样式） | 140 | ✅ |
| `web/css/pet-quick.css` | （快速跳转弹层样式） | 107 | ✅ |
| `web/css/login.css` | （登录门禁样式） | 378 | ✅ |
| `web/css/layout.css` | （布局样式） | 141 | ✅ |
| `web/css/brandflower.css` | （品牌花） | 226 | ✅ |
| `web/css/press.css` | （按压回弹） | 169 | ✅ |
| `web/css/microfx.css` | （微交互） | 101 | ✅ |
| `web/css/icons.css` | （图标样式） | 45 | ✅ |
| `web/css/crumbs.css` | （面包屑样式） | 185 | ✅ |
| `web/css/sidebar.css` | （侧栏样式） | 375 | ✅ |
| `web/css/treedrag.css` | （拖拽视觉） | 189 | ✅ |
| `web/css/caret.css` | （展开箭头） | 112 | ✅ |
| `web/css/sideviews.css` | （左栏视图） | 149 | ✅ |
| `web/css/sidebar-foot.css` | （侧栏底部） | 73 | ✅ |
| `web/css/content.css` | （主区样式） | 278 | ✅ |
| `web/css/welcome.css` | （欢迎页样式） | 290 | ✅ |
| `web/css/welcome-compact.css` | （欢迎页矮窗适配） | 64 | ✅ |
| `web/css/welcome-light.css` | （欢迎页光影背景样式） | 162 | ✅ |
| `web/css/elastic-slider.css` | （弹性滑块样式） | 216 | ✅ |
| `web/css/music-card.css` | （首页音乐卡样式） | 272 | ✅ |
| `web/css/music-card-theme.css` | （音乐卡主题色板） | 105 | ✅ |
| `web/css/music-card-menu.css` | （音乐卡右键菜单样式） | 123 | ✅ |
| `web/css/music-switch.css` | （歌单面板与模式按钮样式） | 343 | ✅ |
| `web/css/encryption.css` | （加密样式） | 129 | ✅ |
| `web/css/gardener.css` | （园丁外壳样式） | 134 | ✅ |
| `web/css/gardener-agents.css` | （助手标签条样式） | 45 | ✅ |
| `web/css/gardener-sessions.css` | （会话标签栏与面板样式） | 320 | ✅ |
| `web/css/gardener-scope.css` | （园丁范围样式） | 172 | ✅ |
| `web/css/gardener-chat.css` | （园丁对话样式） | 297 | ✅ |
| `web/css/gardener-think.css` | （思考行样式） | 217 | ✅ |
| `web/css/gardener-plan.css` | （园丁计划卡样式） | 375 | ✅ |
| `web/css/gardener-pending.css` | （待执行计划清单样式） | 104 | ✅ |
| `web/css/gardener-result.css` | （园丁结果卡样式） | 118 | ✅ |
| `web/css/gardener-input.css` | （园丁输入样式） | 335 | ✅ |
| `web/css/gardener-cap.css` | （园丁能力面板样式） | 99 | ✅ |
| `web/css/gardener-history.css` | （园丁历史样式） | 172 | ✅ |
| `web/css/gardener-config.css` | （园丁设置样式） | 119 | ✅ |
| `web/css/folder-view.css` | （正文概览） | 277 | ✅ |
| `web/css/attachments.css` | （附件左栏） | 379 | ✅ |
| `web/css/whiteboard.css` | （白板视图） | 216 | ✅ |
| `web/css/attgrid.css` | （附件网格） | 65 | ✅ |
| `web/css/attfilter.css` | （附件筛选条） | 81 | ✅ |
| `web/css/filedrop.css` | （系统文件拖入） | 49 | ✅ |
| `web/css/attachinline.css` | （树内附件 / 引用组） | 168 | ✅ |
| `web/css/lightbox.css` | （图片查看器） | 123 | ✅ |
| `web/css/attachaudit.css` | （对账面板） | 325 | ✅ |
| `web/css/markdown.css` | （正文排版） | 271 | ✅ |
| `web/css/preview.css` | （Markdown 预览页） | 114 | ✅ |
| `web/css/panels.css` | （浮层样式） | 343 | ✅ |
| `web/css/rightpanel.css` | （右栏样式） | 356 | ✅ |
| `web/css/settings.css` | （设置面板） | 316 | ✅ |
| `web/css/settings-login.css` | （登录设置分页） | 56 | ✅ |
| `web/css/settings-security.css` | （安全设置分页） | 89 | ✅ |
| `web/css/settings-widgets.css` | （面板小部件） | 265 | ✅ |
| `web/css/settings-data.css` | （数据与备份页） | 389 | ✅ |
| `web/css/settings-sync.css` | （手机 ↔ 电脑互联同步面板：状态 / 二维码 / 扫码按钮 / 手输折叠） | 117 | ✅ |
| `web/css/settings-pet.css` | （桌宠分页） | 300 | ✅ |
| `web/css/settings-petal.css` | （花瓣盘） | 300 | ✅ |
| `web/css/settings-petal-pile.css` | （花瓣堆） | 166 | ✅ |
| `web/css/history.css` | （节点历史面板） | 227 | ✅ |
| `web/css/snapshot.css` | （整库快照面板） | 245 | ✅ |
| `web/css/featurelist.css` | （功能区列表） | 321 | ✅ |
| `web/css/feedback.css` | （反馈与动效） | 129 | ✅ |
| `web/css/trash.css` | （回收站面板） | 380 | ✅ |
| `web/css/trashtabs.css` | （回收站顶部切换） | 44 | ✅ |
| `web/css/titlebar.css` | （窗口外壳样式） | 108 | ✅ |
| `web/css/ctxmenu.css` | （右键菜单） | 128 | ✅ |
| `web/css/ctxmenu-dialogs.css` | （右键弹层） | 367 | ✅ |
| `web/css/tooltip.css` | （悬停提示浮层） | 62 | ✅ |
| `web/css/quicknote.css` | （快捷记录面板） | 256 | ✅ |
| `web/css/quicknote-manage.css` | （快捷记录设置页） | 155 | ✅ |
| `web/css/tagmanage.css` | （标签管理弹层） | 199 | ✅ |
| `web/css/theme-panel.css` | （主题管理弹层） | 204 | ✅ |
| `web/css/feature-settings.css` | （功能区独立设置小窗） | 18 | ✅ |
| `web/css/feature-agent-access.css` | （外部接入管理器） | 333 | ✅ |
| `web/css/toolbox.css` | （拓展工具面板） | 80 | ✅ |
| `web/css/mobile.css` | （手机端外壳样式） | 399 | ✅ |
| `web/css/mobile-panels.css` | （手机端其余面板窄屏适配：历史版本 / 设置按钮 / 快捷记录 / 白板与图谱降载 / 同步表单，全部挂 `html[data-host="mobile"]`） | 366 | ✅ |
| `web/css/graph.css` | （图谱样式） | 379 | ✅ |
| `web/css/graph-edge.css` | （图谱连线样式） | 109 | ✅ |
| `web/js/app.js` | `bootstrap` / `reloadLibrary` / `refreshAfterSync` / `reloadEncryptionView` | 200 | ✅ |
| `web/js/app-shell.js` | `G.shell` / `cacheDom` / `applyTheme` / `applyAccent` / `loadSettings` / `setFontSize` / `setRecentLimit` / `setMode` | 164 | ✅ |
| `web/js/app-data.js` | `reloadTree` / `refreshAttachmentCounts` / `loadTags` / `loadAll` / `scheduleStatsRefresh` | 157 | ✅ |
| `web/js/app-tags.js` | `toggleTagPanel` / `applyTags` / `handleTagsChanged` / `openTagManager` | 116 | ✅ |
| `web/js/app-side.js` | `renderTree` / `applyFilter` / `setSideView` / `enterRecent` / `refreshSide` / `refreshStar` / `starCurrentNode` | 201 | ✅ |
| `web/js/app-rail.js` | `setRailCollapsed` / `settleRail` / `toggleRail` / `isRailCollapsed` / `renderRail` / `toggleMoreMenu` / `featureActions` | 146 | ✅ |
| `web/js/app-node.js` | `createNode` / `deleteSelected` / `beginTitleEdit` / `commitTitle` | 109 | ✅ |
| `web/js/app-keys.js` | `bindKeys` / `onGlobalKey` / `onHostKey` / `pickRow` / `overlayOpen` / `goUp` | 391 | ✅ |
| `web/js/app-tab.js` | `switchTab` / `syncGraphView` / `openGraphFromNote` / `setBackGraphVisible` / `cycleTab` | 79 | ✅ |
| `web/js/app-nav.js` | `jumpNote` / `backNote` / `jumpToNode` / `revealInTree` / `enterNode` / `openAttachments` | 205 | ✅ |
| `web/js/nav-history.js` | `aim` / `arrived` / `restored` / `top` / `sourceFor` | 147 | ✅ |
| `web/js/app-toc.js` | `scrollToHeading` / `settleAfterImages` | 51 | ✅ |
| `web/js/app-bind.js` | `bindActions` / `bindTopbar` / `bindGlobalSearch` / `bindAttachmentEvents` / `bindAgentEvents` | 200 | ✅ |
| `web/js/app-wire.js` | `createEditor` / `createView` / `initCtx` / `bindChrome` / `initPanels` | 123 | ✅ |
| `web/js/bridge.js` | `call` / `caps` | 249 | ✅ |
| `web/js/api.js` | `call` / `api` | 356 | ✅ |
| `web/js/components/gardener.js` | `open` / `close` / `bootLog` / `syncScopeOnNavigate` / `currentNode` | 274 | ✅ |
| `web/js/components/gardener-agents.js` | `meta` / `activeMeta` / `state` / `refreshIdentity` / `tabHtml` / `render` / `syncCatalog` / `switchTo` / `load` / `iconHtml` / `avatar` | 178 | ✅ |
| `web/js/components/gardener-sessions.js` | `barHtml` / `tabHtml` / `render` / `wire` / `pull` / `load` / `loadHistory` / `refresh` / `switchTo` / `create` / `cleanup` / `openPanel` / `tabOpts` | 214 | ✅ |
| `web/js/components/gardener-session-panel.js` | `open` / `close` / `paint` / `paintTabs` / `rowEl` / `rename` / `archive` / `restore` / `askDrop` / `menuFor` / `renameDialog` | 381 | ✅ |
| `web/js/components/gardener-dom.js` | `ensure` / `panelHtml` / `wire` | 259 | ✅ |
| `web/js/components/gardener-composer.js` | `html` / `wire` / `stopDeep` / `completeDeep` / `afterSend` / `setDictate` / `escClose` / `closeMenus` | 363 | ✅ |
| `web/js/components/gardener-scope.js` | `scopePayload` / `refreshScope` / `setScope` / `populateCapabilities` / `applyStatus` / `saveConfig` | 341 | ✅ |
| `web/js/components/gardener-links.js` | `linkifyNodes` / `textNodes` / `nameStartIndex` / `hitOf` / `linkNodeIds` | 96 | ✅ |
| `web/js/components/gardener-listbox.js` | `enhance` / `wrap` / `measure` / `apply` | 98 | ✅ |
| `web/js/components/gardener-think.js` | `mount` / `setSteps` / `settle` | 153 | ✅ |
| `web/js/components/gardener-chat.js` | `renderHistory` / `introCard` / `messageNode` / `send` / `showPendingPlan` | 315 | ✅ |
| `web/js/components/gardener-job.js` | `setBusy` / `renderSteps` / `pollJob` / `finishJob` | 113 | ✅ |
| `web/js/components/gardener-plan.js` | `planBlock` / `editableCard` / `execPlan` / `afterDataChange` / `refreshOpenNote` | 265 | ✅ |
| `web/js/components/gardener-board-proposal.js` | `mount` | 251 | ✅ |
| `web/js/components/gardener-plan-parts.js` | `planMeta` / `badgeText` / `opRow` / `rejectsBlock` / `planCardHtml` | 260 | ✅ |
| `web/js/components/gardener-plan-result.js` | `readonlyCard` / `resultCard` / `wireUndo` / `explainUndo` | 195 | ✅ |
| `web/js/components/gardener-pending.js` | `entry` / `draw` / `drop` / `sync` / `arm` / `reveal` | 181 | ✅ |
| `web/js/components/refinline.js` | `render` / `refresh` / `refsOf` / `add` / `remove` | 338 | ✅ |
| `web/js/components/previewnodes.js` | `rowsHTML` / `bind` | 119 | ✅ |
| `web/js/components/login-gate.js` | （门禁交互） | 289 | ✅ |
| `web/js/features.js` | `all` / `enabled` / `wire` / `reorder` | 348 | ✅ |
| `web/js/icons.js` | `html` / `fill` / `hydrate` / `has` | 191 | ✅ |
| `web/js/lifecycle.js` | `start` / `mark` | 30 | ✅ |
| `web/js/clientlog.js` | `report` | 66 | ✅ |
| `web/js/bootcheck.js` | `REQUIRED` | 52 | ✅ |
| `web/js/boot-theme.js` | （IIFE） | 55 | ✅ |
| `web/js/mobile.js` | `isMobile` / `settingsAllowed` / `featureAllowed` / `init` / `closeDrawer` / `handleBack` / `syncChrome` / `cancelDrag` | 364 | ✅ |
| `web/js/mobile-tree.js` | （手机端树状栏触控：单击有子节点进入并保持抽屉 / 叶子打开正文并收起 / 长按选中高亮弹节点右键菜单并调 `G.treedrag.arm` 待命（不松手继续移动转拖拽）/ 吃掉双击与尾随 click；桌面不生效） | 179 | ✅ |
| `web/js/components/mobile-rpanel.js` | `init` / `isOpen` / `open` / `close` / `toggle` / `cancelDrag`（手机右侧反链抽屉：右缘 24px 跟手滑出、右划收起、遮罩/箭头/条目关闭、多指与浮层让路） | 200 | ✅ |
| `web/js/store.js` | `setTree` / `kidsOfFolder` / `contentOf` / `clearContent` / `clearContents` / `addReferenced` / `removeReferenced` | 277 | ✅ |
| `web/js/bus.js` | `bus` | 39 | ✅ |
| `web/js/ui.js` | `esc` / `fmt` / `el` / `clear` / `debounce` / `on` / `ICONS` / `focusAdjacentRow` / `failCard` / `bodyChars` / `busyScope` / `overlayHold` / `dockHold` | 161 | ✅ |
| `web/js/textstat.js` | `count` / `words` / `flatten` | 131 | ✅ |
| `web/js/components/feedback-toast.js` | `toast` / `actionToast` | 127 | ✅ |
| `web/js/lightbox.js` | `open` / `close` / `isOpen` | 168 | ✅ |
| `web/js/markdown.js` | `renderMarkdown` / `takeCached` / `remember` / `inline` / `linkTag` / `localPath` / `suffixOf` | 375 | ✅ |
| `web/js/preview.js` | `boot` / `applyTheme` / `onClick` | 74 | ✅ |
| `web/js/markdown-media.js` | `imageSrc` / `isImage` / `isVideo` | 66 | ✅ |
| `web/js/markdown-table.js` | `collect` / `isRow` / `isSeparator` | 64 | ✅ |
| `web/js/components/inlineanim.js` | `play` / `slideX` / `fold` / `cancel` / `motionOK` / `MS` / `EASE` | 112 | ✅ |
| `web/js/components/crumbchain.js` | `itemsOf` / `chainOf` | 33 | ✅ |
| `web/js/components/crumbpath.js` | `open` / `close` / `isOpen` / `panelEl` | 98 | ✅ |
| `web/js/components/breadcrumbs.js` | `bind` / `render` / `targetAt` / `hover` / `close` / `isOpen` | 197 | ✅ |
| `web/js/components/sidebar.js` | `renderTree` / `beginRename` / `expandAll` / `reveal` / `scrollToRow` / `expandNode` / `expandId` / `unexpandId` / `isExpanded` | 399 | ✅ |
| `web/js/components/treefilter.js` | `filterRows` / `expandToMatches` / `forget` | 91 | ✅ |
| `web/js/components/encryption.js` | `init` / `state` / `ensureUnlocked` / `promptSetup` / `promptRecoveryUnlock` / `promptReset` / `promptNewRecovery` / `toggleNode` / `lockNow` | 361 | ✅ |
| `web/js/components/encryption-recovery.js` | `G.encryptionRecovery`（`showCode`） | 68 | ✅ |
| `web/js/components/attachinline.js` | `render` | 385 | ✅ |
| `web/js/components/attachdrag.js` | `attach` / `isDragging` / `abort`（手机端 `.sidebar` 树行不挂 `pointerdown`） | 295 | ✅ |
| `web/js/components/draghit.js` | `hitAt` / `fromTarget` | 254 | ✅ |
| `web/js/components/dropfiles.js` | `filesFrom` / `shapeOf` | 59 | ✅ |
| `web/js/components/attachdrop.js` | `pointOf` / `importFiles` / `isDragging` | 269 | ✅ |
| `web/js/components/ctxmenu.js` | `init` / `bind` / `open` | 178 | ✅ |
| `web/js/components/ctxmenu-dialog.js` | `open` / `isOpen` / `build` / `bind` | 163 | ✅ |
| `web/js/components/ctxmenu-export.js` | `openNode` / `openNodes` / `openAttachments` / `pickDir` / `report` | 68 | ✅ |
| `web/js/components/ctxmenu-actions.js` | `bind` / `createIn` / `renameNode` / `toggleStar` / `editTags` / `moveNode` / `addNodeRef` / `trashNode` / `toggleEncryption` / `lockEncryption` / `changeEncryptionPassword` / `moveNodes` / `starNodes` / `trashNodes` / `copyPaths` / `copyNodeRefs` | 288 | ✅ |
| `web/js/components/ctxmenu-node.js` | `items` | 47 | ✅ |
| `web/js/components/ctxmenu-blank.js` | `items` | 23 | ✅ |
| `web/js/components/ctxmenu-read.js` | `bind` / `build` / `selectionText` / `selectBody` / `searchSelected` | 322 | ✅ |
| `web/js/components/ctxmenu-nodes.js` | `items` | 48 | ✅ |
| `web/js/components/ctxmenu-move.js` | `open` / `openNodes` / `openAttachment` / `moveAttachmentHere` / `moveAttachmentsHere` / `openTarget` | 393 | ✅ |
| `web/js/components/scope-picker.js` | `normalizeScope` / `ancestorIds` / `initialOpen` / `scopeAncestor` / `subtreeIds` / `buildScopeBox` / `paintScope` / `bindScopeRow` | 174 | ✅ |
| `web/js/components/movecommit.js` | `run` | 35 | ✅ |
| `web/js/components/nodemulti.js` | `pick` / `range` / `selectAll` / `only` / `clear` / `signature` / `dragSet` / `pruneMissing` / `mark` | 196 | ✅ |
| `web/js/components/treedrop.js` | `zoneAt` / `planOf` / `clampStar` | 275 | ✅ |
| `web/js/components/treedrag.js` | `attach` / `arm` / `isDragging` / `resync` / `abort`（手机端由 `arm` 长按待命，14px 阈值起拖并关菜单） | 339 | ✅ |
| `web/js/components/ctxmenu-tags.js` | `open` | 65 | ✅ |
| `web/js/components/refpicker.js` | `openRefTarget` / `openNodeRef` / `openAttachmentRef` / `openAttachmentRefs` / `removeAttachmentRef` | 196 | ✅ |
| `web/js/components/attmulti.js` | `bind` / `has` / `size` / `list` / `leadId` / `only` / `clear` / `pick` / `selectAll` / `pruneMissing` / `repaint` / `visibleIds` | 199 | ✅ |
| `web/js/components/attachmenu.js` | `reveal` / `quickItems` / `rename` / `remove` / `removeMany` / `bulkMenu` / `hereBulkItem` / `importFile` / `pickFiles` / `importTarget` / `copyLink` | 379 | ✅ |
| `web/js/components/attlinks.js` | `bind` / `hydrate` / `open` / `openFile` / `toFileUrl` / `menu` / `nameOf` / `openImage` / `explain` | 249 | ✅ |
| `web/js/components/attopen.js` | `open` | 54 | ✅ |
| `web/js/components/attachments-refs.js` | `refTag` / `refreshAll` / `dropAfter` / `removeRefAfter` / `addRefAfter` / `rehangRefAfter` | 114 | ✅ |
| `web/js/components/attachscope.js` | `levelId` / `label` / `hereTarget` / `take` / `pinAll` / `isPinnedAll` / `reset` / `get` / `put` / `clear` | 88 | ✅ |
| `web/js/components/attachcover.js` | `fill` / `videoUrl` / `postUrl` | 157 | ✅ |
| `web/js/components/attachlist.js` | `init` / `paint` / `countText` / `isImage` / `isVideo` / `url` / `fillThumb` / `fillVideoThumb` | 192 | ✅ |
| `web/js/components/attfilter.js` | `init` / `render` / `setScope` / `currentKind` / `kindLabel` / `resetKind` | 111 | ✅ |
| `web/js/components/attinsert.js` | `bind` / `open` | 148 | ✅ |
| `web/js/components/ctxmenu-graph.js` | `build` / `nodeItems` / `ghostItems` / `blankItems` / `nodeEl` | 151 | ✅ |
| `web/js/components/leftviews.js` | `renderRecent` / `renderStarred` / `markActive` / `resetOrder` | 185 | ✅ |
| `web/js/components/settings.js` | `init` / `open` / `register` / `show` / `backBar` | 132 | ✅ |
| `web/js/components/welcome-light-prefs.js` | `G.welcomeLightPrefs`（`get` / `set` / `reset` / `summary`） | 86 | ✅ |
| `web/js/components/welcome-light-palette.js` | `G.welcomeLightPalette`（`theme` / `toHex` / `background`） | 41 | ✅ |
| `web/js/components/welcome-light-shaders.js` | `G.welcomeLightShaders` | 261 | ✅ |
| `web/js/components/welcome-light-geometry.js` | `G.welcomeLightGeometry`（`create` / `update` / `sway` / `writeBranch` / `writeLeaves` / `lightState`） | 235 | ✅ |
| `web/js/components/welcome-light-renderer.js` | `G.welcomeLightRenderer.create` | 377 | ✅ |
| `web/js/components/welcome-light.js` | `G.welcomeLight`（`mount` / `unmount` / `refresh` / `stats`） | 399 | ✅ |
| `web/js/components/background-pause.js` | `G.backgroundPause`（`active` / `refresh` / `stats`） | 45 | ✅ |
| `web/js/components/welcome-light-panel.js` | `G.welcomeLightPanel`（`open` / `close` / `sync`） | 212 | ✅ |
| `web/js/components/settings-look.js` | `mount` / `themeGroup` / `backgroundGroup` / `stepperGroup` | 122 | ✅ |
| `web/js/components/settings-login.js` | `mount` / `refresh` / `upload` / `clearBg` | 111 | ✅ |
| `web/js/components/settings-security.js` | `mount` / `refresh` / `refreshAuth` / `refreshEncryption` / `changePassword` / `toggleGate` / `toggleRecovery` | 367 | ✅ |
| `web/js/components/settings-pet.js` | `mount` / `refresh` / `row` / `mkSwitch` / `mkSeg` / `stepBtn` / `save` / `paintSw` / `buildPetals` | 294 | ✅ |
| `web/js/components/stepper-fx.js` | （无导出，副作用脚本） | 70 | ✅ |
| `web/js/components/settings-petal.js` | `G.settingsPetal`（`mount` / `sync`）/ `G.settingsPetalCtx`（`st` / `ids` / `shapeOf` / `colors` / `log` / `setHint` / `defaultHint`） | 398 | ✅ |
| `web/js/components/settings-petal-geom.js` | `deg` / `norm` / `slotCenter` / `pointerAngle` / `nearestSlot` / `inFlower` | 59 | ✅ |
| `web/js/components/settings-petal-drag.js` | `sizeOf` / `faceHtml` / `makeGhost` / `placeGhost` / `flyBack` / `flyTo` | 110 | ✅ |
| `web/js/components/settings-petal-flight.js` | `measureTo` / `startFlight` / `flipSlots` / `flipPile` / `snapshot` | 130 | ✅ |
| `web/js/components/settings-petal-drop.js` | `hitAt` / `resolve` / `clearTargets` / `updateTarget` / `applyDrop` | 211 | ✅ |
| `web/js/components/theme-panel.js` | `open` / `isOpen` | 161 | ✅ |
| `web/js/components/feature-settings.js` | `open` / `close` / `register` / `has` / `shell` | 73 | ✅ |
| `web/js/components/ctxmenu-feature.js` | `items` | 34 | ✅ |
| `web/js/components/toolbox.js` | `open` / `launch` | 121 | ✅ |
| `web/js/components/tooltip.js` | `show` / `hide` / `adopt` / `textOf` | 131 | ✅ |
| `web/js/components/settings-features.js` | `mount` / `renderList` / `section` / `featureRow` / `dots` / `menuOf` / `bindCtx` / `bindDrag` / `onDragUp` | 268 | ✅ |
| `web/js/components/settings-agent-access.js` | `mount` / `refresh` / `renderScopes` / `pickScopes` / `save` / `copyToken` / `resetToken` / `paintRecent` | 518 | ✅ |
| `web/js/components/settings-keys.js` | `mount` / `record` / `onRecordKey` | 136 | ✅ |
| `web/js/components/settings-quicknote.js` | `mount` / `refresh` / `row` / `startEdit` / `editor` / `targetPicker` / `targetLabel` / `saveTemplate` / `removeTemplate` | 246 | ✅ |
| `web/js/components/settings-data.js` | `mount` / `refresh` / `statsGroup` / `recordRow` / `historyGroup` / `clearHistory` | 315 | ✅ |
| `web/js/components/settings-sync.js` | `group` / `refresh` / `renderKv` / `renderActions` / `renderDesktopQr` / `renderPairing` / `renderForm` / `scanQr` / `onScanResult` / `runSync` | 217 | ✅ |
| `web/js/components/settings-sync-auto.js` | `G.settingsSyncAuto`（`init` / `trigger` / `onReady` / `resume` / `refreshState` / `cloudDelayChanged` / `nextUploadAt`；LAN 优先 + 启动/回前台云端轻量检查 + 云端延迟调度） | 349 | ✅ |
| `web/js/components/settings-sync-qr.js` | `G.settingsSyncQr`（`pickAddress` / `buildPayload` / `parsePair` / `renderQr`） | 109 | ✅ |
| `web/js/components/settings-cloud-sync.js` | `G.settingsCloudSync`（`group_` / `refresh` / `buildForm` / `paintStatus` / `cloudTimingText` / `appendCloudError` / `formatDue` / `saveConfig` / `saveDelay` / `syncNow`） | 266 | ✅ |
| `web/js/components/settings-data-actions.js` | `create` / `follow` / `settled` / `lostRestore` / `lostImport` / `remove` / `restore` / `importLive` / `importButton` / `disarmOthers` / `lock` | 393 | ✅ |
| `web/js/components/settings-data-fold.js` | `bind` / `button` / `fold` / `disarm` | 78 | ✅ |
| `web/js/components/settings-data-parts.js` | `group` / `kvRow` / `paramRow` / `attachmentTotal` / `fileBytes` / `num` / `chars` / `bytes` / `path` | 115 | ✅ |
| `web/js/components/settings-about.js` | `mount` / `versionRows` / `kvGroup` | 42 | ✅ |
| `web/js/components/update-check.js` | `mount` / `check` / `onResult` / `openDownload` / `verLabel` / `fmtSize` | 281 | ✅ |
| `web/js/components/quicknote.js` | `open` / `close` / `pickChip` / `applyTemplate` / `submit` | 293 | ✅ |
| `web/js/components/quicknote-dom.js` | `ensure` / `head` / `destRow` / `bind` | 111 | ✅ |
| `web/js/components/quicknote-dest.js` | `inboxId` / `destOf` / `normalize` / `render` / `pick` | 65 | ✅ |
| `web/js/components/quicknote-draft.js` | `attach` / `isDirty` / `schedule` / `save` / `restore` / `clear` | 92 | ✅ |
| `web/js/components/quicknote-keys.js` | `bind` / `onKey` / `trapTab` | 46 | ✅ |
| `web/js/components/wander.js` | `next` / `mount` / `render` / `noticeOf` / `addCurrent` | 213 | ✅ |
| `web/js/components/trashtabs.js` | `init` / `sync` | 42 | ✅ |
| `web/js/components/trashexpand.js` | `toggleRow` | 60 | ✅ |
| `web/js/components/trashskel.js` | `schedule` / `clear` / `consume` / `fadeIn` | 81 | ✅ |
| `web/js/components/trashpanel.js` | `init` / `open` / `reload` / `onClear` | 373 | ✅ |
| `web/js/components/history-panel.js` | `open` / `close` / `reload` / `selectNode` / `selectVersion` / `renderPreview` / `arm` | 251 | ✅ |
| `web/js/components/snapshot-panel.js` | `open` / `close` / `reload` / `renderList` / `select` / `renderDetail` / `onRestore` / `showDone` / `bytes` | 204 | ✅ |
| `web/js/components/trashattach.js` | `section` | 175 | ✅ |
| `web/js/components/headcount.js` | `G.headcount` / `create` | 101 | ✅ |
| `web/js/components/editor.js` | `Editor` | 331 | ✅ |
| `web/js/components/scrollsync.js` | `capturePreview` / `placePreview` / `captureEditor` / `placeEditor` / `caretAtSourceLine` | 186 | ✅ |
| `web/js/components/tagpanel.js` | `render` | 120 | ✅ |
| `web/js/components/tagmanage.js` | `open` | 368 | ✅ |
| `web/js/components/tagdata.js` | `rows` / `impact` / `prune` | 49 | ✅ |
| `web/js/components/hovercard.js` | `show` / `hide` | 99 | ✅ |
| `web/js/components/rightpanel.js` | `init` / `renderToc` / `paintToc` / `renderBacklinks` / `renderOutlinks` | 330 | ✅ |
| `web/js/components/rpcollapse.js` | `settleSection` / `foldSection` / `settlePanel` / `foldPanel` / `paintMobileBtn` | 139 | ✅ |
| `web/js/components/focustrap.js` | `init` / `state` / `topModal` / `focusables` | 109 | ✅ |
| `web/js/components/outlinks.js` | `init` / `render` | 110 | ✅ |
| `web/js/components/persist.js` | `load` / `set` / `readStr` / `readJSON` / `readSession` / `writeSession` | 106 | ✅ |
| `web/js/components/pet-mount.js` | `G.pet`（`S` / `PET_W` / `PET_H` / `boot` / `el` / `video` / `canvas` / `audio` / `place` / `pos` / `appSize` / `panelWidth` / `panelLeft` / `dockDest` / `homeDest` / `setPhase` / `say` / `log` / `later` / `clearTimers` / `watchDrawer` / `isChatInput`） | 400 | ✅ |
| `web/js/components/pet-say.js` | `G.pet.sayRoll` / `G.pet.fitBubble` / `G.pet.splitSay` | 100 | ✅ |
| `web/js/components/pet-assets.js` | `G.pet.assets`（`BASE` / `A` / `srcOf` / `prefetch` / `ensureBlob`） | 105 | ✅ |
| `web/js/components/pet-timing.js` | `G.pet.timing`（`BASE` / `FPS` / `DUR` / `IDLE_POOL` / `CLICK_POOL` / `WORK_POOL` / `NOMIRROR` / `CLICK_END` / `WORK_END` / `WORK_CUTS` / `THINK_CUTS` / `THINK_TAIL_KEY` / `THINK_TAIL_FRAMES` / `SQ_*` / `TRAVEL_END` / `COLLECT_END` / `RATE_MIN` / `RATE_MAX` / `BRAKE_WINDOW` / `CFG` / `SQUASH_*` / `KNOCK_SEQ` / `KNOCK_HIT` / `KS` / `NATIVE_FACE` / `STROKE` / `NAP` / `EVENT` / `BALANCE` / `CHASE` / `CHASE_ACT` / `VISIT` / `SWING` / `WANDER_PACE`） | 463 | ✅ |
| `web/js/components/pet-motion.js` | `play` / `playRange` / `playSeq` / `applyXform` / `registerFits` / `setFit` / `pulseSquash` / `playClickSfx` / `setFace` / `faceOf` / `faceToPanel` / `planRun` / `brakeFactor` / `stride` / `travelEnd` / `armAtFrame` | 396 | ✅ |
| `web/js/components/pet-menu.js` | `G.pet.menu`（`mount` / `open` / `close` / `toggle` / `isOpen` / `onAct` / `PETALS`） | 399 | ✅ |
| `web/js/components/pet-menu-geom.js` | `G.pet.menuGeom`（`PF_SIZE` / `PF_UP` / `PET_H` / `UP_NEED` / `DOWN_NEED` / `PF_EXT` / `PF_MARGIN` / `petScale` / `dir` / `at` / `needDown` / `anchorX` / `fitShift`） | 88 | ✅ |
| `web/js/components/pet-summon.js` | `G.pet.summon`（`RUN_KEY` / `WANDER_MIN` / `summonCtx` / `squatDown` / `collectFeet` / `runTick` / `toWander` / `toSummon` / `enterHold` / `springUp` / `toStand` / `riseFromSquat`） | 376 | ✅ |
| `web/js/components/pet-pace-run.js` | `G.pet.paceRun`（`go` / `ctxFor` / `state`） | 94 | ✅ |
| `web/js/components/pet-teleport.js` | `G.pet.teleport`（`run` / `land` / `toHome` / `minDist`） | 137 | ✅ |
| `web/js/components/pet-perch.js` | `G.pet.perch`（`bind` / `active` / `dest` / `note` / `state` / `WORK_MS` / `PACE`） | 144 | ✅ |
| `web/js/components/pet-chase.js` | `G.pet.chase`（`toChase` / `tryChase` / `available` / `target` / `fresh` / `mouseAt` / `state`） | 201 | ✅ |
| `web/js/components/pet-chase-act.js` | `G.pet.chaseAct`（`beg` / `praise` / `pout` / `forgive` / `end` / `state`） | 312 | ✅ |
| `web/js/components/pet-visit.js` | `G.pet.visit`（`tryVisit` / `destFor` / `state`） | 95 | ✅ |
| `web/js/components/pet-stroke.js` | `G.pet.stroke`（`state` / `setHook` / `_detect` / `_inside`） | 339 | ✅ |
| `web/js/components/pet-stroke-fx.js` | `G.pet.strokeFx`（`enter` / `touch` / `move` / `emit` / `clear` / `inWindow`） | 120 | ✅ |
| `web/js/components/pet-context.js` | `G.pet.context`（`RULES` / `weightOf` / `pickAct` / `describe` / `addBoost`） | 142 | ✅ |
| `web/js/components/pet-swing.js` | `G.pet.swing`（`pool` / `isSwing` / `take` / `canJoin` / `nearTop` / `anchorFor` / `start` / `state` / `level`） | 134 | ✅ |
| `web/js/components/pet-nap.js` | `G.pet.nap`（`state` / `_begin` / `_sleep` / `_wake` / `_tick` / `_reset` / `_free` / `touch` / `cancel`） | 220 | ✅ |
| `web/js/components/pet-event.js` | `G.pet.event`（`state` / `playOnce` / `_shy` / `_gaze` / `_consumeGaze` / `_hoverAt` / `_canOnce` / `cancelGaze`） | 220 | ✅ |
| `web/js/components/pet-balance.js` | `G.pet.balance`（`tryStart` / `state` / `_checkNow`） | 186 | ✅ |
| `web/js/components/pet-react.js` | `G.pet.react`（`toIdle` / `toReact` / `toggleWindow` / `openPanel` / `closePanel` / `playKnock` / `panelOpen` / `afterPanelClosedOutside` / `randomOn` / `pickBranch` + `Object.assign` 转发来的 `G.pet.summon` 全部） | 400 | ✅ |
| `web/js/components/pet-knock.js` | `G.pet.knock`（`knockClose` / `playKnock`） | 84 | ✅ |
| `web/js/components/pet-work.js` | `G.pet.work`（`bind` / `enter` / `leave` / `reset` / `state`） | 208 | ✅ |
| `web/js/components/pet-plandone.js` | `G.pet.planDone`（`bind` / `play` / `state`） | 86 | ✅ |
| `web/js/components/pet-peek.js` | `G.pet.peek`（`OCCLUDERS` / `P` / `tick` / `coverNow` / `targetFor` / `outDest` / `state`） | 238 | ✅ |
| `web/js/components/pet-shake.js` | `G.pet.shake`（`K` / `detect` / `play` / `state`） | 91 | ✅ |
| `web/js/components/pet-chat-act.js` | `G.pet.think`（`begin` / `end` / `cancel` / `state` / `startIntro` / `startLoop`）+ `G.pet.sad`（`play` / `cancel` / `state`） | 271 | ✅ |
| `web/js/components/pet-prefs.js` | `G.pet.prefs`（`DEFAULTS` / `get` / `set` / `reset` / `load` / `ready` / `onChange` / `reactEnd`） | 205 | ✅ |
| `web/js/components/pet-caps.js` | `G.petcapbridge`（`dispatch` / `match` / `decorate`） | 92 | ✅ |
| `web/js/components/pet-focus.js` | `G.petfocus`（`register` / `note` / `active` / `state` / `resolve` / `clear` / `KEEP` / `TTL` / `domainOf`） | 109 | ✅ |
| `web/js/components/music-petcaps-loader.js` | （无导出，副作用脚本） | 28 | ✅ |
| `web/js/components/pet-throw.js` | `G.pet.throw`（`K` / `estimateReleaseVelocity` / `softClampSpeed` / `throwStep` / `isAtRest` / `flightAnimSpeed` / `launch` / `cancel` / `bounds` / `isFlying`） | 238 | ✅ |
| `web/js/components/pet-self.js` | `G.petself`（`run` / `MAP`） | 165 | ✅ |
| `web/js/components/pet-self-loose.js` | `G.petselfloose`（`RULES`） | 89 | ✅ |
| `web/js/components/pet-manage.js` | `G.pet.manage`（`mount` / `open` / `close` / `toggle` / `isOpen` / `state`） | 196 | ✅ |
| `web/js/components/pet-quick-sort.js` | `G.petQuickSort`（`attach` / `state`） | 219 | ✅ |
| `web/js/components/pet-quick.js` | `G.pet.quick`（`open` / `close` / `isOpen` / `state` / `add` / `remove` / `reorder` / `_paint`） | 193 | ✅ |
| `web/js/components/pet-order-extra.js` | `G.petorderextra`（`EXEC`） | 88 | ✅ |
| `web/js/components/pet-order-acts.js` | `G.petorder`（`match` / `dispatch` / `RULES` / `EXEC` / `curTheme`） | 393 | ✅ |
| `web/js/components/pet-order.js` | `G.pet.order`（`open` / `close` / `isOpen` / `match` / `dispatch` / `RULES` / `EXEC`） | 400 | ✅ |
| `web/js/components/pet-handoff.js` | `G.pet.handoff`（`run` / `isRunning`） | 179 | ✅ |
| `web/js/components/pet-route.js` | `G.petroute`（`of` / `decorate` / `rescue` / `handleHandoff`） | 160 | ✅ |
| `web/js/keys-map.js` | `ACTIONS` / `all` / `find` / `set` / `resetAll` | 220 | ✅ |
| `web/js/components/titlebar.js` | `init` / `available` / `requestClose` / `flushBeforeClose` | 343 | ✅ |
| `web/js/components/graphrender.js` | `render` / `canvasOf` / `relayout` / `highlight` / `fit` / `flyTo` / `place` / `zoomBy` / `scale` / `centerOn` / `resize` / `pause` / `applyDepth` / `flight` / `denseAt` / `bindHover` | 383 | ✅ |
| `web/js/components/graphdrag.js` | `wire` / `bindLongPress` / `bindMenuDismiss`（手机端：长按 480ms 才拖节点；拖动画布超 10px 收右键菜单） | 227 | ✅ |
| `web/js/components/graphreheat.js` | `run` / `stop` | 118 | ✅ |
| `web/js/components/graphswap.js` | `clear` / `fade` | 42 | ✅ |
| `web/js/components/graphlabels.js` | `shortName` / `labelText` / `cull` | 129 | ✅ |
| `web/js/components/graphhighlight.js` | `highlight` / `clearHighlight` / `relabel` / `lit` | 61 | ✅ |
| `web/js/components/graphdraw.js` | `build` / `moveOne` / `runLayout` | 310 | ✅ |
| `web/js/components/graphexpand.js` | `build` / `pick` / `withPath` / `hang` / `badges` / `seed` / `toggle` / `reveal` / `clear` / `setFocus` / `focusHas` | 338 | ✅ |
| `web/js/components/graphpanel.js` | `init` / `show` / `sync` / `syncStore` / `legend` / `depthSeg` / `hide` | 306 | ✅ |
| `web/js/components/graphzoom.js` | `bind` / `ensure` / `sync` / `active` / `focusSearch` / `toggleFocusMode` | 169 | ✅ |
| `web/js/components/graphkeys.js` | `bind` / `escapeLayer` | 66 | ✅ |
| `web/js/components/graphfocus.js` | `init` / `on` / `enter` / `exit` / `set` / `click` / `sync` | 90 | ✅ |
| `web/js/components/graphhud.js` | `init` / `count` / `reset` / `hits` | 53 | ✅ |
| `web/js/components/graphbloom.js` | `show` / `hide` / `wrap` | 46 | ✅ |
| `web/js/components/graphhover.js` | `show` / `hide` | 78 | ✅ |
| `web/js/components/gslist.js` | `render` / `hide` / `bindKeys` | 124 | ✅ |
| `web/js/components/gssearch.js` | `init` / `run` / `merge` / `hitView` / `pick` / `refresh` | 211 | ✅ |
| `web/js/components/searchclear.js` | `bind` / `init` | 27 | ✅ |
| `web/js/components/graphentry.js` | `enter` / `pre` / `currentId` | 69 | ✅ |
| `web/js/views/edit.js` | `createView` / `renderPreview` | 392 | ✅ |
| `web/js/views/welcome.js` | `paint` / `beginWelcome` / `restoreChrome` / `bindPanelSwitch` / `recentEntries` / `recentRow` / `paintRecent` / `paintStats` / `repaintStats` / `dateLine` | 215 | ✅ |
| `web/js/views/music-card.js` | `mount` / `destroy` / `shell` / `paintToggle` / `render` / `wire` / `openCard` / `closeCard` / `notifyChange` / `syncClosed` / `pickSource` / `startFromPet` / `play` / `stop` / `setFavorite` / `like` / `watchSharedPlayback` | 399 | ✅ |
| `web/js/views/music-card-like.js` | `G.musicCardLike`（`paint` / `set` / `toggle` / `cancel` / `has` / `ids` / `setApi`） | 104 | ✅ |
| `web/js/views/music-fav.js` | `G.musicFav`（`load` / `ids` / `has` / `set` / `setApi`） | 73 | ✅ |
| `web/js/views/music-fav-api.js` | `wire` | 70 | ✅ |
| `web/js/views/music-card-online.js` | `G.musicCardOnline`（`isOnlineId` / `isOnline` / `isBusy` / `localOf` / `download`） | 107 | ✅ |
| `web/js/views/music-switch-tabs.js` | `G.musicSwitchTabs`（`render` / `remove` / `tabEl`） | 80 | ✅ |
| `web/js/views/music-fail.js` | `G.MusicFail`（`FAIL_LIMIT` / `clear` / `onError`） | 75 | ✅ |
| `web/js/views/music-engine.js` | `G.MusicEngine`（`load` / `setQueue` / `clear` / `playAt` / `next` / `prev` / `toggle` / `setMode` / `cycleMode` / `seek` / `setVolume` / `updateTrack` / `dropTrack` / `softPause` / `destroy`） | 370 | ✅ |
| `web/js/views/music-player.js` | `G.musicPlayer`（`init` / `subscribe` / `loadSource` / `playList` / `setQueue` / `clear` / `list` / `updateTrack` / `dropTrack` / `playAt` / `next` / `prev` / `toggle` / `softPause` / `wantsPlay` / `setMode` / `cycleMode` / `seek` / `setVolume` / `restore` / `isLeader` / `destroy`） | 337 | ✅ |
| `web/js/views/music-prefs.js` | `G.musicPrefs`（`readShared` / `saveQueue` / `saveShared` / `clearPlayback` / `loadBackendPrefs` / `localSource` / `isTemp` / `readSession` / `readSearch` / `rememberSearch` / `recents` / `removeRecent` / `readOnlineCache` / `saveOnlineCache`） | 322 | ✅ |
| `web/js/views/music-media.js` | `G.MusicMedia`（`bind` / `sync` / `clear` / `supported`） | 99 | ✅ |
| `web/js/views/music-menu.js` | `G.musicMode`（`mount` / `unmount`） | 133 | ✅ |
| `web/js/views/music-switch-source.js` | `G.musicSwitchSource`（`switchTo` / `loading`） | 164 | ✅ |
| `web/js/views/music-switch-search.js` | `G.musicTrackFilter`（`norm` / `compact` / `filterTracks`）/ `G.musicTrackSearch`（`mount`） | 101 | ✅ |
| `web/js/views/music-switch.js` | `G.musicSwitch`（`open` / `close` / `toggle` / `syncMore` / `isOpen`） | 379 | ✅ |
| `web/_icon_probe.html` | （本地静态探针，不入库） | 30 | 📋 |
| `web/js/views/music-card-menu.js` | `G.musicCardMenu`（`bind` / `openQueue` / `closeQueue`）+ `menuItems` / `paintQueue` / `picker` / `rename` / `drop` / `openLibrary` | 390 | ✅ |
| `web/js/views/deselect.js` | `bind` / `cancel` | 82 | ✅ |
| `web/js/views/lockedview.js` | `show` / `render` | 48 | ✅ |
| `web/js/views/loadfailview.js` | `show` / `hide` / `isActive` | 51 | ✅ |
| `web/js/views/docview.js` | `render` / `bindTasks` / `flip` | 121 | ✅ |
| `web/js/views/wb-model.js` | `parseCanvas` / `serializeCanvas` / `hitTest` / `magnetic` / `relinkCards` / `resizeBox` | 269 | ✅ |
| `web/js/views/wb-route.js` | `curve` / `curveToPoint` | 248 | ✅ |
| `web/js/views/wb-layout.js` | `estimateSize` / `layoutNewCards` / `sideToward` / `snapBox` | 270 | ✅ |
| `web/js/views/wb-render.js` | `rebuild` / `syncAll` / `hover` / `placeTools` / `syncDock` | 357 | ✅ |
| `web/js/views/wb-menu.js` | `show` / `cardTools` / `newDock` / `colors` / `blankItems` | 235 | ✅ |
| `web/js/views/wb-edge-edit.js` | `directionOf` / `run` | 81 | ✅ |
| `web/js/views/wb-edge-relink.js` | `init` / `sync` / `start` / `move` / `end` / `cancel` | 153 | ✅ |
| `web/js/views/wb-picker.js` | `pickAttachment` | 99 | ✅ |
| `web/js/views/wb-textedit.js` | `open` / `inline` | 123 | ✅ |
| `web/js/views/wb-ref-locate.js` | `noteIdOf` | 61 | ✅ |
| `web/js/views/wb-observe.js` | `snapshot` / `payload` / `brief` / `revOf` / `diffOf` | 240 | ✅ |
| `web/js/views/wb-ai.js` | `bind` / `openPreview` / `confirm` / `cancel` / `clear` / `refresh` / `undoApplied` / `tagOf` / `hitGhostTarget` / `connectFromReal` | 365 | ✅ |
| `web/js/views/wb-ghost.js` | `open` / `close` / `render` / `refresh` / `hitGhostTarget` / `connectFromReal` | 366 | ✅ |
| `web/js/views/wb-ghost-edit.js` | `bind` / `unbind` / `act` / `addEdge` | 369 | ✅ |
| `web/js/views/wb-ghost-marks.js` | `clear` / `apply` | 46 | ✅ |
| `web/js/views/wb-actions.js` | `addNodeRef` / `addAttachmentCard` / `add` / `newAtCenter` / `place` / `paste` / `undo` / `redo` / `hydrateAll` / `hydrateOne` / `run` / `inline` | 362 | ✅ |
| `web/js/views/wb-history.js` | `snapshot` / `undo` / `redo` / `undoTag` / `undoTagged` | 70 | ✅ |
| `web/js/views/wb-view.js` | `zoomIn` / `zoomOut` / `resetZoom` / `fit` / `rail` / `syncRail` | 117 | ✅ |
| `web/js/views/wb-interact.js` | `bind` / `onKey` / `startDrag` / `moveCard` / `resizeCard` / `linkTo` / `finishLink` / `onWheel` / `onClick` | 356 | ✅ |
| `web/js/views/whiteboard.js` | `open` / `save` / `leave` / `unmount` / `createForCurrent` / `chooser` / `relinkRefs` | 320 | ✅ |
| `web/js/views/wb-level.js` | `bind` / `enter` / `syncAfterSave` / `askRemove` / `removeRefCard` | 76 | ✅ |
| `web/js/views/attachview.js` | `bind` / `load` / `reload` / `openWiki` | 396 | ✅ |
| `web/js/views/attachments.js` | `init` / `enter` / `render` / `refresh` / `dropItem` / `setScope` / `openItem` / `click` / `menu` / `hereItem` | 396 | ✅ |
| `web/js/views/attachaudit-scan.js` | `bind` / `release` / `hold` / `showLoading` | 84 | ✅ |
| `web/js/views/attachaudit-rows.js` | `labelBlock` / `jumpable` / `dropButton` | 128 | ✅ |
| `web/js/views/attachaudit.js` | `open` / `close` / `isOpen` / `refresh` / `rescan` / `apply` / `openLibrary` / `jumpToDir` / `targetNode` / `afterDrop` | 322 | ✅ |
| `web/js/views/graph.js` | `open` / `close` / `isOpen` / `invalidate` / `reload` / `toggleExpand` / `pickHit` | 389 | ✅ |
| `web/js/views/browser.js` | `browsertab` / `onUrl` / `watchView` / `handoff` / `externalTarget` | 412 | ✅ |
| `web/js/views/plugin-mgr.js` | `load` / `save` / `setPref` / `renderShortcuts` / `onHostAction` / `syncTheme` | 385 | ✅ |
| `web/js/components/browser-fav.js` | `init` / `current` / `onUrl` / `onClick` / `refresh` / `paint` / `stateOf` / `openPanel` / `closePanel` / `onHostAction` / `onHostGone` / `onTabSwitch` / `submit` / `add` / `move` / `drop` | 400 | ✅ |
| `web/js/components/browser-fav-away.js` | `away` / `init` | 38 | ✅ |
| `web/js/components/browser-bm.js` | `open` / `close` / `toggle` / `isOpen` / `refresh` / `onHostAction` / `onHostGone` | 161 | ✅ |
| `web/js/components/browser-history.js` | `open` / `close` / `toggle` / `isOpen` / `refresh` / `onHostAction` / `onHostGone` / `observe` / `noteInput` | 256 | ✅ |
| `web/js/bm/panel.js` | `open` / `render` / `close` / `alive` | 277 | ✅ |
| `web/js/bm/hover.js` | `reset` / `bind` / `hide` | 61 | ✅ |
| `web/js/bm/history-panel.js` | `render` / `close` / `alive` | 300 | ✅ |
| `web/js/bm/history-model.js` | `groups` / `filterItems` / `dayKey` / `dayLabel` / `fmtTime` / `titleOf` / `metaOf` / `subtitle` / `emptyText` / `hostOf` | 109 | ✅ |
| `web/js/bm/panel-form.js` | `openMenu` / `runMenu` / `menuBtn` / `groupForm` / `editForm` / `runForm` / `cardShell` / `foot` | 159 | ✅ |
| `web/js/bm/save-panel.js` | `open` / `close` / `alive` | 243 | ✅ |
| `web/js/bm/plugin-panel.js` | `open` / `state` / `close` / `alive` | 402 | ✅ |
| `web/css/bm-panel.css` | （浮层样式） | 150 | ✅ |
| `app/platform/browser_panels.py` | `bind` / `BrowserPanelsMixin` / `bm_panel` / `history_panel` / `fav_panel` | 60 | ✅ |
| `app/platform/browser_bm_page.py` | `install` / `show` / `hide` / `fav_show` / `history_show` / `history_hide` / `plugin_show` / `plugin_state` | 122 | ✅ |
| `web/js/components/starfx.js` | `burst` | 52 | ✅ |
| `web/js/views/browser-tabs.js` | `init` / `render` / `onClick` | 209 | ✅ |
| `web/js/components/browser-loading.js` | `browserloading.set` | 47 | ✅ |
| `web/js/components/flower.js` | `flower.svg` | 33 | ✅ |
| `web/js/components/elastic-slider-physics.js` | `clamp` / `rubber` / `snap` / `spring` / `reduced` | 35 | ✅ |
| `web/js/components/elastic-slider.js` | `mount` / `paint` / `frame` / `follow` / `bind` / `iconHtml` | 353 | ✅ |
| `web/css/browser.css` | （浏览器样式） | 372 | ✅ |
| `web/css/browser-plugin.css` | （插件快捷图标样式） | 56 | ✅ |
| `web/css/browser-tabs.css` | （标签条样式） | 183 | ✅ |
| `web/css/browser-loading.css` | （加载页样式） | 60 | ✅ |
| `web/css/browser-error.css` | （失败页样式） | 131 | ✅ |
| `web/start.html` | （起始页文档） | 332 | ✅ |
| `web/browser-error.html` | （内置浏览器失败页文档） | 105 | ✅ |
| `web/js/start/core.js` | `DGStart.api` / `DGStart.check` | 23 | ✅ |
| `web/js/start/dragorder.js` | `bind` / `cellAt` / `start` / `move` / `end` / `THRESHOLD` | 179 | ✅ |
| `web/js/start/keynav.js` | `bind` / `colsOf` / `moveIndex` / `isTyping` / `paint` / `arm` / `fromSearch` / `focusAt` | 258 | ✅ |
| `web/js/start/apps-drag.js` | `bind` / `onStart` / `onMove` / `onDrop` | 120 | ✅ |
| `web/js/start/appcard.js` | `initial` / `inkOn` / `isDarkInk` / `darkInk` / `iconBox` / `card` | 129 | ✅ |
| `web/js/start/bmmenu.js` | `folderItems` / `itemItems` / `factory` / `walkFind` | 95 | ✅ |
| `web/js/start/bmmove.js` | `visibleRows` / `bannedFromTargets` / `keepSet` / `build` / `open` / `fromBookmark` | 300 | ✅ |
| `web/js/start/menu.js` | `place` / `cardItems` / `blankItems` / `open` / `close` / `isOpen` / `bind` / `setEntryMenu` | 290 | ✅ |
| `web/js/start/apps.js` | `render` / `card` / `openEditor` / `commit` / `save` / `withCells` / `bindDrag` / `bindKeys` / `removeById` / `newId` / `keepAt` | 388 | ✅ |
| `web/js/start/bmfolder.js` | `folderOf` / `findFolder` / `childrenOf` / `breadcrumb` / `resolveView` / `search` / `count` / `folderOptions` / `folderMoveTargets` / `folderName` | 173 | ✅ |
| `web/js/start/bmform.js` | `build` / `open` / `close` / `isOpen` / `hint` | 225 | ✅ |
| `web/js/start/bmrows.js` | `crumb` / `folderRow` / `itemRow` / `initial` / `hostOf` | 134 | ✅ |
| `web/js/start/bmhover.js` | `reset` / `bind` / `hide` | 66 | ✅ |
| `web/js/bm/model.js` | `groupNames` / `sideRows` / `filterItems` / `sortItems` / `visible` / `resolveScope` / `selToggle` / `selRange` / `urlsOf` / `moveKeys` / `removeKeys` / `applyDisplayOrder` / `orderAfterDrop` / `byId` / `urlKey` / `hostOf` / `isInternal` / `folderRows` / `panelSpot` | 258 | ✅ |
| `web/js/start/bookmarks.js` | `render` / `browseRows` / `searchRows` / `load` / `run` / `openItemForm` / `openFolderForm` / `moveTo` / `bindDrop` / `bindKeys` / `paintGate` | 399 | ✅ |
| `web/js/start/search.js` | `target` / `sync` / `submit` / `bind` | 108 | ✅ |
| `web/js/start/focusfx.js` | `shouldOn` / `within` / `apply` / `bind` | 108 | ✅ |
| `web/js/start/searchlook.js` | `normalize` / `varsOf` / `clamp` / `paint` / `bind` / `peek` | 193 | ✅ |
| `web/js/start/glassoff.js` | `shotMs` / `offShot` / `onWallMove` / `onWallEnd` / `offRise` / `bindRise` / `bindScroll` / `boot` | 121 | ✅ |
| `web/css/start-apps.css` | （图标盘样式） | 361 | ✅ |
| `web/css/start-menu.css` | （右键菜单样式） | 86 | ✅ |
| `web/css/start-bookmarks.css` | （收藏夹样式） | 383 | ✅ |
| `web/css/start-bm-hover.css` | （收藏夹悬停滑块） | 36 | ✅ |
| `web/css/start-move.css` | （移动选择器样式） | 138 | ✅ |
| `web/css/start-search.css` | （搜索样式） | 164 | ✅ |
| `web/js/start/config.js` | `shape` / `exportPayload` / `importPatch` / `fileName` / `summary` | 183 | ✅ |
| `web/css/start-config.css` | （配置导入导出样式） | 54 | ✅ |
| `web/js/start/wallpaper.js` | `applyData` / `play` / `resetMedia` / `save` / `queueSave` / `applySelected` / `toggle` / `bindDrawer` / `bindControls` / `bindMedia` / `bindList` / `boot` | 400 | ✅ |
| `web/js/start/wallpaper-media.js` | `init` / `apply` / `paint` / `blur` / `sample` / `tone` / `watch` / `stopWatch` | 169 | ✅ |
| `web/js/start/wallpaper-list.js` | `init` / `row` / `rowLead` / `rowThumb` / `rowCopy` / `render` / `select` / `sync` / `preview` / `add` / `remove` / `move` / `reorder` / `menu` / `onMenu` | 399 | ✅ |
| `web/js/start/wallpaper-thumb.js` | `get` / `shoot` | 59 | ✅ |
| `web/js/start/wallpaper-upload.js` | `isVideo` / `task` / `toast` | 267 | ✅ |
| `web/js/start/wallpaper-drag.js` | `bind` / `start` / `indexAt` / `shift` / `onUp` / `settle` / `swallowClick` | 207 | ✅ |
| `web/css/start-wallpaper.css` | （起始页壁纸样式） | 291 | ✅ |
| `web/css/start-backgrounds.css` | （背景管理抽屉：外壳与预览） | 329 | ✅ |
| `web/css/start-backgrounds-rows.css` | （背景管理抽屉：列表行与拖拽） | 313 | ✅ |
| `web/css/start-backgrounds-controls.css` | （背景管理抽屉：控件与底栏） | 283 | ✅ |
| `web/css/start.css` | （起始页样式） | 237 | ✅ |
| `web/js/components/moveundo.js` | `init` / `refresh` / `notify` / `undo` / `redo` / `canUndo` / `canRedo` | 86 | ✅ |

### tests · 单测

---

| 文件路径 | 主角符号 | 行数 | 状态 |
|---|---|---|---|
| `tests/test_boot_load_order.py` | `BootLoadOrderTest` | 51 | ✅ |
| `tests/test_core.py` | `TestTree` / `TestTagPath` / `TestModels` | 131 | ✅ |
| `tests/test_services.py` | `TestNodeCrud` / `TestSearch` / `TestTags` / `TestTagManage` | 300 | ✅ |
| `tests/test_search_corpus.py` | `TestPreparedJudge` / `TestSearchCorpus` | 170 | ✅ |
| `tests/test_move_index.py` | `TestMoveIndex` | 105 | ✅ |
| `tests/test_node_naming.py` | `TestPureRule` / `TestCreateNode` / `TestQuickNoteUnchanged` / `TestRenameUnchanged` / `TestPlanTimeRejects` / `TestTrashRestoreNotBlocked` | 243 | ✅ |
| `tests/test_batch_move.py` | `TestBatchMove` / `TestBatchDelete` / `TestBatchStar` / `TestOneWrite` | 204 | ✅ |
| `tests/test_trash.py` | `TestListEntries` / `TestRestore` | 262 | ✅ |
| `tests/test_trashview.py` | `TestBrief` / `TestPath` / `TestPlanRestore` | 214 | ✅ |
| `tests/test_failure_paths.py` | `TestDetailFailureIsNotBlank` / `TestTrashFailureNotSuccess` / `TestSearchFailureNotEmpty` / `HandlerCase` | 334 | ✅ |
| `tests/test_editor_exit_save.py` | `TestPagehideBeacon` / `TestFlushTailRetry` / `TestDraftRecoveryBehaviour` | 250 | ✅ |
| `tests/test_reference.py` | `TestExtractLinks` / `TestBacklinks` | 274 | ✅ |
| `tests/test_reference_write.py` | `TestReferenceWrite` / `TestDeletePrunesRefs` | 115 | ✅ |
| `tests/test_gardener_create_tree.py` | `TestShapeLink` / `TestExecuteTree` | 238 | ✅ |
| `tests/test_gardener_create_body.py` | `TestShape` / `TestCreateWithBody` / `TestUndoCreate` / `TestLibraryGuardStillBlocks` | 213 | ✅ |
| `tests/test_gardener_undo_traces.py` | `TestTracesBlockUndo` / `TestSameBatchTracesIgnored` | 135 | ✅ |
| `tests/test_gardener_undo_guard.py` | `TestMoveSiblingOrder` / `TestTagUndoPresent` / `TestUndoStatus` | 212 | ✅ |
| `tests/test_gardener_patch.py` | `TestPatchShape` / `TestPatchLocate` / `TestPatchSelectAndApply` / `TestPatchEnrich` | 198 | ✅ |
| `tests/test_gardener_links.py` | `TestFixLink` / `TestAddLink` / `TestLinkPlan` / `TestLinkEnrich` | 300 | ✅ |
| `tests/test_gardener_backlinks.py` | `TestPrepare` / `TestRewriteAndWrite` / `TestUndoConflict` / `TestBuildPlanRename` | 297 | ✅ |
| `tests/test_link_offsets.py` | `TestMask` / `TestLinkSpans` / `TestDanglingLocations` | 142 | ✅ |
| `tests/test_gardener_preview.py` | `TestBudget` / `TestRender` / `TestBuildPlanPersist` / `TestOpLimits` | 256 | ✅ |
| `tests/test_gardener_attachment_plan.py` | `TestAttachmentShape` / `TestAttachmentEnrich` / `TestAttachmentUndo` | 185 | ✅ |
| `tests/test_ai_refs.py` | `TestVirtualRefRows` / `TestGetNoteLinksAndRefs` / `TestGetLinks` / `TestContentLenConsistency` | 306 | ✅ |
| `tests/test_gardener_plan_brief.py` | `TestFieldContract` / `TestClipBoundary` / `TestNonStringAndEmpty` / `TestUndoSummary` / `TestPassthrough` / `TestPureFunction` | 199 | ✅ |
| `tests/test_search_modes.py` | `TestSearchModes` / `TestPathSearch` / `TestSnippetCase` / `TestTagExcluded` / `TestSpecDeclarations` | 208 | ✅ |
| `tests/test_search_cache.py` | `TestNormalizeCache` | 93 | ✅ |
| `tests/test_search_upgrade.py` | `TestTermsAnd` / `TestNamePrecision` / `TestFuzzyFallback` / `TestPinyinFallback` / `TestSnippet` | 157 | ✅ |
| `tests/test_recent.py` | `TestTouchRecent` | 109 | ✅ |
| `tests/test_attachment.py` | `TestJudge` / `TestAudit` | 215 | ✅ |
| `tests/test_attachment_dup.py` | `TestBriefSize` / `TestShallowGroups` / `TestDeepGroups` / `TestPureGroups` | 154 | ✅ |
| `tests/test_attachment_canvas.py` | `TestCanvasRead` / `TestCanvasWrite` / `TestCanvasCreate` | 313 | ✅ |
| `tests/test_board_tools.py` | `SanitizeCase` / `BriefCase` / `RunCase` / `WiringCase` | 190 | ✅ |
| `tests/test_board_edit.py` | `TextCardCase` / `RefCardCase` / `EdgeCase` / `EditCase` / `LimitsAndBoardCase` / `ToolInjectionCase` | 257 | ✅ |
| `tests/test_wb_observe.py` | `ObserveCase` | 31 | ✅ |
| `tests/test_canvas_refs.py` | `TestCanvasCore` / `TestReferences` / `TestSearch` / `TestPrune` / `TestRenameRelink` | 599 | ✅ |
| `tests/test_graph_boards.py` | `TestBoardNodes` | 123 | ✅ |
| `tests/test_attachment_flow.py` | `TestFolderMap` / `TestMaintenance` / `TestDirSync` / `TestOps` / `TestNodeServiceWiring` / `TestAttachmentRefsMany` | 351 | ✅ |
| `tests/test_attachment_move_refs.py` | `TestMoveRefs` | 155 | ✅ |
| `tests/test_attachment_ownership.py` | `TestOwnership` | 111 | ✅ |
| `tests/test_attachment_kind.py` | `TestKindOf` / `TestCounts` / `TestServiceFilter` | 109 | ✅ |
| `tests/test_attachment_upload.py` | `TestImportUpload` / `TestUploadEndpoint` | 164 | ✅ |
| `tests/test_attachment_upload_edge.py` | `TestTempIdentity` / `TestUploadNameSanitizing` / `TestUploadTransportEdges` | 300 | ✅ |
| `tests/test_attachment_edge.py` | `TestNaming` / `TestScanDisk` / `TestApplyGuards` / `TestMergeRealign` / `TestOpsEdges` | 280 | ✅ |
| `tests/test_attachment_restore.py` | `TestRestoreRoundTrip` / `TestRestoreGuards` | 188 | ✅ |
| `tests/test_attachment_ref.py` | `TestAddRef` / `TestRemoveRef` / `TestDeleteSemantics` / `TestRefFlag` | 249 | ✅ |
| `tests/test_attachment_ref_edges.py` | `TestRefOwnerBoundary` / `TestRefDirtyData` / `TestMoveKeepsRefs` | 215 | ✅ |
| `tests/test_attachment_lookup.py` | `TestRefForm` / `TestRenderable` / `TestResolveId` / `TestResolveName` / `TestResolveBracket` / `TestResolvePath` / `TestScanTextRefs` | 262 | ✅ |
| `tests/test_attachment_linker.py` | `TestResolveMany` / `TestTextRefs` / `TestPreviewRename` / `TestApplySync` / `TestRewritePath` | 216 | ✅ |
| `tests/test_attachment_rename_sync.py` | `RenameSyncFlow` | 124 | ✅ |
| `tests/test_attachment_rename_edge.py` | `RenameEdge`（17 例） | 264 | ✅ |
| `tests/test_attachment_linktext_boundary.py` | `TestScanBoundary` / `TestRenameBoundary` | 200 | ✅ |
| `tests/test_attachment_trash.py` | `FakeBin` / `TestAttachmentTrash` / `RealBinSmoke` / `TestRecycleBinParse` | 465 | ✅ |
| `tests/test_attachment_claim.py` | `TestClaimEvidence` / `TestZeroIno` / `TestFirstScanClaim` / `TestApplyConflict` | 285 | ✅ |
| `tests/test_attachment_write_safety.py` | `TestDeleteTargetSafety` / `TestRenameMoveTargetSafety` | 155 | ✅ |
| `tests/test_attachment_unreadable.py` | `TestSendFileErrors` / `TestOpenUnreadable` | 252 | ✅ |
| `tests/test_video_cover.py` | `TestSuffixGate` / `TestSaveCover` / `TestFfmpegFallback` | 102 | ✅ |
| `tests/test_video_cover_edge.py` | `TestDirtyFiles` / `TestSizeBoundary` / `TestDiskFailures` / `TestConcurrency` / `TestCacheLifecycle` | 205 | ✅ |
| `tests/test_attachment_thumb.py` | `TestThumb` / `TestServe` / `TestThumbPrune` | 204 | ✅ |
| `tests/test_client_log.py` | `TestClientLog` | 110 | ✅ |
| `tests/test_static_etag.py` | `TestStaticEtag` | 101 | ✅ |
| `tests/test_static_range.py` | `TestStaticRange` | 115 | ✅ |
| `tests/test_media_compress.py` | `TestRules` / `TestImageCompress` / `TestVideoCompress` / `TestReplace` / `TestDoneLedger` / `TestAdopt` | 574 | ✅ |
| `tests/test_media_modes.py` | `TestModes` / `TestHandlers` | 165 | ✅ |
| `tests/test_wallpaper_video.py` | `TestShouldShrink` / `TestEncodeCmd` | 75 | ✅ |
| `tests/test_wallpaper_migrate.py` | `TestMigrate`（13 例） | 196 | ✅ |
| `tests/test_wallpaper_cleanup.py` | `TestArchive`（10 例） | 157 | ✅ |
| `tests/test_startpage_video.py` | `TestUploadShrink` / `TestCompact` | 176 | ✅ |
| `tests/test_http_wallpaper_progress.py` | `TestWallpaperProgress` | 84 | ✅ |
| `tests/test_wallpaper_upload_ui.py` | `TestWallpaperUploadUi` | 147 | ✅ |
| `tests/test_browser_media.py` | `TestMediaFollow` | 168 | ✅ |
| `tests/test_wallpaper_awake.py` | `TestWallpaperAwake` | 65 | ✅ |
| `tests/test_media_replace_readonly.py` | `TestReadonlyReplace` / `Case` | 123 | ✅ |
| `tests/test_media_swap.py` | `TestCommit` / `TestReason` / `TestDiscard` / `TestRestore` / `TestStage` | 155 | ✅ |
| `tests/test_media_jobs.py` | `TestScanCache` / `TestRegistry` / `TestJobService` | 152 | ✅ |
| `tests/test_stats_history.py` | `TestPlainChars` / `TestGrowth` | 68 | ✅ |
| `tests/test_api_wiring.py` | `TestEndpointWiring` | 122 | ✅ |
| `tests/test_map_check.py` | `TestPackedLines` / `TestFileTiers` | 49 | ✅ |
| `tests/test_ai_dsml.py` | `TestParse` / `TestLanding` / `TestWhitelist` / `TestWiring` | 210 | ✅ |
| `tests/test_ai_read_range.py` | `TestNoteWindow` / `TestToolGetNote` | 186 | ✅ |
| `tests/test_ai_attachment_read.py` | `TestReadText` / `TestFormatBoundary` / `TestScopeAndDisk` | 230 | ✅ |
| `tests/test_gardener_routing_cases.py` | `TestRoutingCases` | 56 | ✅ |
| `tests/test_ai_tool_scope.py` | `TestOverviewTotal` / `TestAttachmentNamesMatchCount` / `TestRecursiveVia` / `TestScopeFiltering` / `TestLinkHealthSingleScan` / `TestTruncationTotals` | 393 | ✅ |
| `tests/test_ai_blocked_nodes.py` | `TestConfig` / `TestResolveScope` / `TestDeepFilter` / `TestFrontendWiring` | 199 | ✅ |
| `tests/test_gardener_session_tabs.py` | `TestTabHasNoCloseButton` / `TestTabMenuReusesPanelMenu` / `TestActionsTakeDoneCallback` | 100 | ✅ |
| `tests/test_plan_drop.py` | `TestDiscardPlan` / `TestDropFromChat` / `TestToolWiring` / `TestFrontendEntry` | 187 | ✅ |
| `tests/test_ai_tool_log.py` | `TestAiToolLog` | 104 | ✅ |
| `tests/test_ai_state.py` | `TestStateBlock` / `TestPlanChange` / `TestContextMessages` | 117 | ✅ |
| `tests/test_ai_recall.py` | `TestRecall` | 90 | ✅ |
| `tests/test_ai_turn.py` | `TestStopAndRetry` / `TestToolRounds` | 156 | ✅ |
| `tests/test_ai_client.py` | `TestChatClientNetworkRetry` | 54 | ✅ |
| `tests/test_mobile_touch_hover.js` | `countHover` / `手机触控 hover 守卫` | 54 | ✅ |
| `tests/test_scrollsync.js` | `renderMarkdown` / `切换编辑/预览走 scrollsync` | 68 | ✅ |
| `tests/test_ai_setup.py` | `TestStateInjection` / `TestDeepChat` / `TestRecallTool` | 261 | ✅ |
| `tests/test_ai_balance.py` | `TestBalanceUrl` / `TestBalanceOf` / `TestChatClientBalance` / `TestServiceCache` | 140 | ✅ |
| `tests/test_ai_conversations.py` | `TestConversationStore` / `TestPagedSessions` / `TestSessionEndpoints` | 291 | ✅ |
| `tests/test_ai_deep_prompt.py` | `TestDeepPromptWording` / `deep_prompt` | 54 | ✅ |
| `tests/test_ai_compact.py` | `TestSummaryRows` / `TestContextRows` / `TestCompactPlan` / `TestPromptAndClean` / `TestCompactService` / `TestContextInjection` | 272 | ✅ |
| `tests/test_ai_titles.py` | `TestGuessTitle` / `TestTitleRows` / `TestCleanTitle` / `TestTitlePrompt` / `TestAutoTitle` / `TestListCache` / `TestSearch` | 311 | ✅ |
| `tests/test_ai_titles_edge.py` | `TestTitleRowsEdge` / `TestCacheEdge` / `TestSearchEdge` / `TestRenameService` / `TestAutoTitleEdge` | 306 | ✅ |
| `tests/test_ai_conversations_edge.py` | `StoreEdge` / `ServiceEdge` / `ApiEdge` / `ScaleEdge` | 378 | ✅ |
| `tests/test_ai_agents.py` | `TestAgentCatalog` / `TestChatPartition` / `TestPlanPartition` / `TestProfileValidation` | 589 | ✅ |
| `tests/test_ai_quotes.py` | `TestPlainQuotes` / `TestFinalText` / `TestHistoryDisplay` | 175 | ✅ |
| `tests/test_settings.py` | `TestSettings` | 280 | ✅ |
| `tests/test_auth.py` | `TestAuthService` | 403 | ✅ |
| `tests/test_passwords.py` | `TestPasswords` | 61 | ✅ |
| `tests/test_crypto.py` | `TestMetadata` / `TestText` | 155 | ✅ |
| `tests/test_encryption_service.py` | `TestPassword` / `TestEncryptNode` / `TestIndexesExcludeCiphertext` / `TestTrash` / `TestHandler` | 476 | ✅ |
| `tests/test_encryption_ui_guards.py` | `TestLockClearsAllCache` / `TestEnsureContentGuard` / `TestHovercardGuard` / `_func` | 78 | ✅ |
| `tests/test_settings_security_ui.py` | `TestSettingsSplit` | 75 | ✅ |
| `tests/test_backup_service.py` | `TestBackupService` | 321 | ✅ |
| `tests/test_backup_folder_restore.py` | `TestFolderRestore` | 339 | ✅ |
| `tests/test_backup_restore_edges.py` | `TestFolderRestoreEdges` | 115 | ✅ |
| `tests/test_backup_import.py` | `TestFolderImport` | 263 | ✅ |
| `tests/test_backup_import_edges.py` | `TestImportEdges` | 155 | ✅ |
| `tests/test_backup_full.py` | `TestFolderBackup` / `TestShardModeFull` | 437 | ✅ |
| `tests/test_backup_fold.py` | `TestFold` / `TestCascadeDelete` / `TestRecords` | 149 | ✅ |
| `tests/test_backup_startpage.py` | `TestStartPageBackup` | 192 | ✅ |
| `tests/test_backup_chain_health.py` | `TestBackupChainHealth` | 240 | ✅ |
| `tests/test_backup_resilience.py` | `TestPackageResilience` | 284 | ✅ |
| `tests/test_backup_records.py` | `TestRecordsHealth` / `TestSnapshotEdges` | 146 | ✅ |
| `tests/test_backup_restore.py` | `TestBackupRestore` | 274 | ✅ |
| `tests/test_content_files.py` | `ContentFilesTest` / `GardenStoreFileModeTest` / `BackupAfterMigrationTest` / `LegacyImportTest` | 236 | ✅ |
| `tests/test_content_warm.py` | `TestContentWarm` | 66 | ✅ |
| `tests/test_recycle_scan_cache.py` | `TestRecycleScanCache` / `TestScanCacheRoundTrip` | 152 | ✅ |
| `tests/test_export_service.py` | `ExportNamesTest` / `ExportServiceTest` / `ExportApiTest` | 230 | ✅ |
| `tests/test_ws.py` | `TestHandshake` / `TestFrames` / `TestHubOverSocket` / `TestServerEndToEnd` | 371 | ✅ |
| `tests/test_concurrency.py` | `TestApiLock` / `TestWsSendLock` | 106 | ✅ |
| `tests/test_http_guard.py` | `TestHttpGuard` | 180 | ✅ |
| `tests/test_http_stream_abort.py` | `TestStreamAbort` | 107 | ✅ |
| `tests/test_snapshot.py` | `SnapshotPathTest` / `PruneTest` / `TierTest` / `CorruptQuarantineTest` / `AtomicWriteSnapshotTest` / `SnapshotLinkTest` / `DayOfTest` | 308 | ✅ |
| `tests/test_data_version.py` | `DataSnapshotTest` | 118 | ✅ |
| `tests/test_win_control.py` | `TestSetRectFlags` / `TestClamp` | 147 | ✅ |
| `tests/test_tree_boundary.py` | `TestSortKey` / `TestStarredPinned` / `TestSameOrderByName` / `TestEmptyChildren` / `TestDeepNesting` / `TestInsertOrdered` | 218 | ✅ |
| `tests/test_linktext_boundary.py` | `TestCodeFenceBoundary` / `TestDedup` / `TestAlias` / `TestEmptyAndLength` | 178 | ✅ |
| `tests/test_recent_boundary.py` | `BaseRecent` / `TestOrderWithoutRecentAt` / `TestLimit` / `TestDeletedIds` / `TestDirtyInput` | 138 | ✅ |
| `tests/test_audit_report.py` | `AuditHygieneFixture` / `AuditReportsDelivered` | 165 | ✅ |
| `tests/test_native_host.py` | `TestNormalizeUrl` / `TestOverlayRect` / `TestStartPage` / `TestTkWindow` / `TestWakeWindow` / `TestDragUnitDeclaration` / `TestPopupUrl` / `TestReportJsPopup` / `TestEventsGuid` / `TestEventsComAccess` / `TestNativeHostRouting` / `TestConfigureLayout` | 515 | ✅ |
| `tests/test_web_keys.py` | `TestWebKeydownForward` | 339 | ✅ |
| `tests/test_attach_delete_keys.py` | `TestSyntax` / `TestDeleteSmoke` | 43 | ✅ |
| `tests/test_browser_tabs.py` | `TestTabLabel` / `TestBrowserTabs` / `TestBrowserTabsSync` | 598 | ✅ |
| `tests/test_browser_layout.py` | `TestScheduledLayout` | 32 | ✅ |
| `tests/test_browser_tabs_reorder.py` | `TestMoveTo` / `TestBrowserTabsReorder` / `TestFrontendWiring` | 140 | ✅ |
| `tests/test_browser_tabs_panels.py` | `TestPanelsFollowTheTab` | 63 | ✅ |
| `tests/test_browser_tabs_ui.py` | `TestReportLinkGate` / `TestFullNoticeOnStrip` | 109 | ✅ |
| `tests/test_browser_loading_ui.py` | `TestLoadingPageWiring` | 52 | ✅ |
| `tests/test_browser_nav.py` | `TestFirstNavigation` | 41 | ✅ |
| `tests/test_browser_power.py` | `TestHiddenTabMemory` | 101 | ✅ |
| `tests/test_browser_loading_guard.py` | `TestLoadingGuardReload` / `TestFirstFrameHealthLog` | 156 | ✅ |
| `tests/test_browser_empty_page.py` | `TestEmptyPageRule` / `TestErrorPageUrl` / `TestShellDocumentsInTabs` | 162 | ✅ |
| `tests/test_external_open.py` | `TestOpenExternal` / `TestOpenPopup` / `TestFocusBrowser` | 194 | ✅ |
| `tests/test_translators.py` | `TestInjectScript` / `TestInstallOnTab` / `TestPerformRequest` / `TestAutoTranslate` / `TestTranslateTab` | 324 | ✅ |
| `tests/test_page_skin.py` | `TestInstall` / `TestApply` / `TestHubRoute` / `TestPluginsRoute` | 208 | ✅ |
| `tests/test_ndm_extension.py` | `TestFind` / `TestPatch` / `TestContentPatch` / `TestPrepare` / `TestStatus` / `TestEnv` | 271 | ✅ |
| `tests/test_attachment_open_page.py` | `TestPageSuffix` / `TestOpenInApp` / `TestHandlerPassesFlag` | 196 | ✅ |
| `tests/test_markdown_preview.py` | `TestPreviewLink` / `TestOpsBranches` / `TestHandlerPassesFlag` / `TestPreviewEndpoint` | 385 | ✅ |
| `tests/test_markdown_tasks.py` | `TestToggleTask` / `TestApplyText` / `TestWiring` | 236 | ✅ |
| `tests/test_textstat.py` | `TestTextCount` / `TestLiveRefresh` / `TestWiring` | 381 | ✅ |
| `tests/test_file_link.py` | `TestLocalPage` / `TestOpenPath` | 152 | ✅ |
| `tests/test_webview_downloads.py` | `TestHelpers` / `TestDownloadManager` | 401 | ✅ |
| `tests/test_webview_save_as.py` | `TestSaveAsCallback` / `TestSaveAsManager` | 268 | ✅ |
| `tests/test_webview_teardown.py` | `TestDestroyWebClearsHandle` / `TestIsAlive` / `TestRetryChainStops` / `TestCloseGuard` | 253 | ✅ |
| `tests/test_json_store_retry.py` | `TestLoadJsonRetry` | 99 | ✅ |
| `tests/test_filecopy.py` | `TestCopyAny` / `TestSnapshotFallback` | 83 | ✅ |
| `tests/test_boot_splash.py` | `TestInk` / `TestShowHide` | 59 | ✅ |
| `tests/test_win_focus.py` | `TestGrab` / `TestForceWindow` / `TestInputRank` | 95 | ✅ |
| `tests/test_wander.py` | `TestCollect` / `TestPick` / `TestService` | 196 | ✅ |
| `tests/test_wander_edges.py` | `Library` / `TestBoundary` | 138 | ✅ |
| `tests/test_wander_scope.py` | `ScopeLib` / `TestMigration` / `TestFingerprint` / `TestWipeGuard` | 259 | ✅ |
| `tests/test_wander_hooks.py` | `HookLib` / `TestDeleteHook` / `TestIdempotent` / `TestHistoryFingerprint` | 184 | ✅ |
| `tests/test_quicknote.py` | `TestRender` / `StoreCase` / `ServiceCase` / `ApiCase` | 287 | ✅ |
| `tests/test_instance_guard.py` | `MarkerReading` / `GuardState` / `ClaimAndRelease` / `NamedLock` / `LaunchGate` / `LaunchMode` | 353 | ✅ |
| `tests/test_startpage_prune.py` | `TestAcceptance` / `TestProtect` / `TestKeepDays` / `TestFailureIsolation` / `TestScope` | 242 | ✅ |
| `tests/test_favicon_prune.py` | `TestPrune` / `TestSampling` / `TestRegression` | 175 | ✅ |
| `tests/test_startpage_import.py` | `Case` | 225 | ✅ |
| `tests/test_startpage_app_slots.py` | `Case` | 137 | ✅ |
| `tests/test_startpage_config_js.py` | `TestConfigJs` | 134 | ✅ |
| `tests/test_startpage_bookmarks_js.py` | `TestModule` / `TestChildren` / `TestCrumb` / `TestSearch` / `TestFolders` / `TestName` | 152 | ✅ |
| `tests/test_startpage_glassoff_js.py` | `DomSmoke` / `Wiring` | 62 | ✅ |
| `tests/test_bookmark_menu_ui.py` | `TestWhiteBar` / `TestNoRowButtons` / `TestOpenRoute` / `TestMenuWiring` | 380 | ✅ |
| `tests/test_browser_bm_js.py` | `TestSyntax` / `TestDomSmoke` | 46 | ✅ |
| `tests/test_browser_history.py` | `_Case` / `TestBackup` | 187 | ✅ |
| `tests/test_browser_history_js.py` | `TestSyntax` / `TestSmoke` | 39 | ✅ |
| `tests/test_browser_fav_js.py` | `TestSyntax` / `TestDomSmoke` / `TestPluginMgrSmoke` / `TestPanelProbe` | 83 | ✅ |
| `tests/test_bookmark_tree.py` | `TestMigration` / `TestProjection` / `TestFind` / `TestOps` / `TestBatch` | 405 | ✅ |
| `tests/test_bookmark_batch.py` | `TestFields` / `TestMove` / `TestRemove` / `TestGroups` / `TestReorder` / `TestLimit` / `TestBatchShape` | 282 | ✅ |
| `tests/test_startpage_keynav_js.py` | `TestModuleSurface` / `TestColsOf` / `TestMoveIndex` / `TestIsTyping` | 162 | ✅ |
| `tests/test_startpage_appcard_js.py` | `TestSurface` / `TestIsDarkInk` / `TestDarkInkSampling` | 121 | ✅ |
| `tests/test_startpage_focusfx_js.py` | `ShouldOn` / `Within` / `DomSmoke` | 105 | ✅ |
| `tests/test_startpage_searchlook_js.py` | `Normalize` / `VarsOf` / `DomSmoke` | 137 | ✅ |
| `tests/test_startpage_group.py` | `TestStore` / `TestService` | 164 | ✅ |
| `tests/test_startpage_bookmark_edit.py` | `TestUpdate` / `TestRemove` | 230 | ✅ |
| `tests/test_startpage_bookmark_add.py` | `TestAdd` / `TestDuplicate` / `TestReject` / `TestLimit` / `TestUrlKey` | 236 | ✅ |
| `tests/test_startpage_backgrounds.py` | `TestBackgrounds` | 290 | ✅ |
| `tests/test_pet_music_caps.py` | `CapsCase` / `ServiceCase` / `HistoryCase` / `HandlerCase` / `FallbackCase` | 540 | ✅ |
| `tests/test_music.py` | `RulesCase` / `StoreCase` / `ApiCase` | 545 | ✅ |
| `tests/test_music_favorite.py` | `OnlineFavoriteCase` | 106 | ✅ |
| `tests/test_music_online.py` | `FakeFetch` / `IdCase` / `TextCase` / `ServiceCase` / `ApiCase` | 564 | ✅ |
| `tests/test_music_pinned.py` | `IdCase` / `StoreCase` / `ServiceCase` / `ApiCase` | 474 | ✅ |
| `tests/test_music_online_cache.py` | `CountingFetch` / `PlaylistCacheCase` / `ParallelFetchCase` | 241 | ✅ |
| `tests/test_music_scan.py` | `IncrementalScanCase` / `TransactionCase` | 134 | ✅ |
| `tests/test_music_player.js` | `MusicEngine` / `FakeAudio` / `FakeLocks` / `FakeChannel` | 560 | ✅ |
| `tests/test_music_card.js` | `makePlayer` / `load` | 84 | ✅ |
| `tests/test_music_card_online.js` | `loadOnline` / `loadLike` / `loadMenu` | 371 | ✅ |
| `tests/test_music_switch_tabs.js` | `FakeNode` / `loadTabs` | 119 | ✅ |
| `tests/test_music_session.js` | `vm` / 假 window 与持久化 | 532 | ✅ |
| `tests/test_music_search.js` | Node 测试 + vm 假 window | 75 | ✅ |
| `tests/test_background_pause.js` | Node 测试 + vm 假 document / window | 105 | ✅ |
| `tests/test_mobile_shell.js` | Node 测试 + 最小假 DOM（vm；手机端外壳） | 462 | ✅ |
| `tests/test_mobile_tree.js` | Node 测试 + 最小假 DOM（vm；手机端树状栏单击 / 长按 / 双击 / `treedrag.arm` 待命口径，叶子打开后抽屉保持） | 199 | ✅ |
| `tests/test_mobile_graph.js` | Node 测试（手机端图谱密集阈值 / 关 hover / 手势中不 cull / CSS 降载 / 长按拖拽 / 拖动 10px 收右键菜单守卫） | 58 | ✅ |
| `tests/wb-layout.test.js` | Node 测试（白板 AI 排版求解：估尺寸 / 向右与向下自动布局 / 中心参考点 / 避让 / 锚定 / 吸附 / 朝向） | 88 | ✅ |
| `tests/wb-route.test.js` | Node 测试（白板连线避障路由：背向端口保留并大曲线绕行 / 无遮挡沿用贝塞尔 / 中间与边角遮挡绕行 / 分组不挡 / 自环 / 自由光标预览） | 140 | ✅ |
| `tests/test_settings_sync.js` | Node 测试（互联同步面板 API 与静态接线守卫） | 37 | ✅ |
| `tests/test_sync_auto.js` | Node 测试（自动同步调度：防抖 / flush / 隐藏与编辑跳过 / 坏码暂停 / 手动同步） | 209 | ✅ |
| `tests/test_sync_qr.js` | Node 测试（二维码载荷往返解析 / SVG 生成 / 扫码接线与图标静态守卫） | 84 | ✅ |
| `tests/test_cloud_auto.js` | Node 测试（云端同步面板接线 / LAN 优先 / 云端延迟重置与自定义 / pending 检查 / 忙碌重试 / 关闭前保存挂钩） | 520 | ✅ |
| `tests/sync_fakes.py` | `LocalDavServer`（云端同步测试用的本地 WebDAV 替身） | 225 | ✅ |
| `tests/test_sync_webdav.py` | `TestBaseUrl` / `TestWebDAVAgainstLocalServer` / `TestMultistatusParse` | 136 | ✅ |
| `tests/test_cloud_sync.py` | `TestCloudLayout` / `TestCloudSync` / `TestCloudApi`（含延迟/待上传/轻量检查/凭据落盘/关闭兜底超时） | 595 | ✅ |
| `tests/test_credential_vault.py` | `TestCredentialVault`（本地凭据保护：DPAPI / 本地密钥回退 / 状态信封迁移 / 坏密文降级） | 62 | ✅ |
| `tests/test_editor_retry.js` | Node 测试（编辑器保存失败只提示一次 / 2.5 秒自动重试 / 成功后清脏） | 68 | ✅ |
| `tests/test_mobile_preload.js` | Node 测试（手机目录缓存预加载 / 欢迎页最近打开重绘 / 原生 onResume 接线） | 176 | ✅ |
| `tests/test_mobile_backlinks.js` | Node 静态 + vm 假 DOM（M25 手机右侧跟手抽屉 + M26 双端大纲→反链→引用顺序守卫：右缘手势 / 遮罩 / rpcollapse / 默认收起 / 视觉顺序） | 195 | ✅ |
| `tests/test_sync_merge.py` | `TestMerge` / `TestSyncMergeSafety` | 202 | ✅ |
| `tests/test_sync_service.py` | `TestSyncService` / `TestSyncSafetyAndAuto` | 443 | ✅ |
| `tests/test_sync_crypto.py` | `TestKeyWrap` / `TestSeal` | 128 | ✅ |
| `tests/test_mobile_update.js` | Node 测试 + 最小假 DOM（vm；设置→关于 检查更新与 App 内更新前端） | 263 | ✅ |
| `tests/test_pet_track_pick.js` | `makePlayer` / `mount` | 94 | ✅ |
| `tests/test_pet_route.js` | `boot` / `main` | 105 | ✅ |
| `tests/test_pet_roll.js` | `boot` / `pick` | 69 | ✅ |
| `tests/test_pet_music_dance.js` | `bootAll` / `main` | 106 | ✅ |
| `tests/test_move_undo.py` | `TestNodeUndo` / `TestAttachmentUndo` | 288 | ✅ |
| `tests/test_import_legacy.py` | `ImportLegacyTest` | 71 | ✅ |
| `tests/test_http_agent.py` | `TestAuth` / `TestWhitelist` / `TestBody` / `TestTokenFile` | 196 | ✅ |
| `tests/test_agent_scope.py` | `TestNormalize` / `TestExpand` / `TestService` / `TestTrashFilter` / `TestAudit` / `TestReferenceScope` | 519 | ✅ |
| `tests/test_agent_api.py` | `TestAgentInvoke` / `TestAccessApi` | 161 | ✅ |
| `tests/test_agent_audit.py` | `TestAgentAudit` | 45 | ✅ |
| `tests/test_agent_tree.py` | `TestResolvePath` / `TestBuildView` / `TestReferenceView` / `TestService` / `TestHandler` | 285 | ✅ |
| `tests/test_ingest_service.py` | `TestUpsert` / `TestEvents` / `TestRollback` / `TestAttach` / `TestDelete` / `TestDetach` | 291 | ✅ |
| `tests/test_mobile_entry.py` | `TestMobileEntry` | 76 | ✅ |

---

## §四 关键流程（索引）

> 调用链正文已迁入 `docs/04-模块手册/` 对应页；本节只留索引，编号固定 1–26，不重排、不重编号。
> 「入口 API」写 §六 的逻辑名；没有新增接口的流程写「—」。

| 编号 | 流程名 | 入口 API | 一句话 | 详见页 |
|---|---|---|---|---|
| 1 | 打开节点 | `nodes.get` | 取节点、正文与面包屑；正文按节点 id 单取 | [节点与标签](docs/04-模块手册/节点与标签.md) §二 |
| 2 | 编辑并自动保存 | `nodes.save_content` | 输入防抖 800ms，原子写 + `.bak` 轮转；切走前必须 flush | [节点与标签](docs/04-模块手册/节点与标签.md) §二 |
| 3 | 标签筛选（多选 AND） | `tags.filter` / `tags.rename` / `tags.delete` / `tags.delete_many` | 标签路径按段匹配；改名与删除按子树一次落盘 | [节点与标签](docs/04-模块手册/节点与标签.md) §三 |
| 4 | 删除（软删 + 子树快照） | `nodes.delete` | 子树每个节点各存元数据 + 正文快照，再从树上移除 | [节点与标签](docs/04-模块手册/节点与标签.md) §四 |
| 5 | 回收站列表 → 展开全文 | `trash.list` / `trash.detail` | 列表给摘要与四态原位置；详情懒加载并按上限截断 | [节点与标签](docs/04-模块手册/节点与标签.md) §四 |
| 6 | 回收站恢复（两种结构分流） | `trash.restore` | 嵌套 / 扁平结构在 core 分流；id 冲突整批重编号 | [节点与标签](docs/04-模块手册/节点与标签.md) §四 |
| 7 | 反链 | `ref.backlinks` | `[[名字]]` 与 `referenced_node_ids` 都算；一次扫全库、跳过围栏代码 | [节点与标签](docs/04-模块手册/节点与标签.md) §五 |
| 8 | 最近访问回写（带写盘节流） | `nodes.touch_recent` | 置顶 + 截断到 `recent_limit`；写盘按 `recent_write_gap` 节流 | [节点与标签](docs/04-模块手册/节点与标签.md) §五 |
| 9 | 自绘边框拖动 / 缩放 | `win_get_rect` / `win_set_rect` | 仅原生壳：热区拖动与缩放，逻辑像素一次原子设定 | [窗口与启动](docs/04-模块手册/窗口与启动.md) §六 |
| 10 | 右键菜单（节点 / 空白区） | —（前端 ctxmenu，动作复用 `nodes.*` / `tags.*` / `attachments.*`） | 只在树容器拦 contextmenu；贴鼠标 + 视口夹取 + 键盘导航 + 六种关闭时机 | [节点与标签](docs/04-模块手册/节点与标签.md) §六之二 |
| 11 | 打开知识图谱 | `graph.data` | 两份 JSON mtime + 三开关命中缓存；树 / 正文 / 标签 / 开关变化置 stale | [知识图谱](docs/04-模块手册/知识图谱.md) §九 |
| 12 | 内置浏览器 | —（宿主全局 `hostTab` / `hostGo` / `hostNav`） | 仅原生宿主：第二块 WebView2 覆盖层，页面不新增接口 | [内置浏览器](docs/04-模块手册/内置浏览器.md) §八 |
| 13 | 附件对账与写操作 | `attachments.audit` / `attachments.apply` / `attachments.*` | 磁盘目录为准、`garden.json` 是投影；动盘全在 `attachment_ops` 安全边界内 | [附件系统](docs/04-模块手册/附件系统.md) §三–§五 |
| 14 | 登录门禁 | `auth.check` / `auth.background` / `auth.status` / `auth.set_disabled` | 同窗口覆盖层；`auth_check` 只回 accepted，通过后摘 `data-locked`；顶层 `login_disabled` 时启动直接放行 | [登录门禁](docs/04-模块手册/登录门禁.md) §九 |
| 15 | 全量 / 增量备份与合并 | `backup_create` / `backup_fold` | 后台 job + 900ms 轮询；先规划再原子落盘，按保留份数轮转；合并先把链抄成一份新全量、校验通过才删旧链 | [备份与还原](docs/04-模块手册/备份与还原.md) §四 |
| 16 | 全量 / 增量还原到文件夹 | `backup_restore` | 先链式规划与全量校验，再写 `restore/<备份名>/`，绝不覆盖现用库 | [备份与还原](docs/04-模块手册/备份与还原.md) §五 |
| 17 | 全量 / 增量导回当前库 | `backup_import` | 只补缺失附件，核心 JSON 最后原子覆盖；写盘前先做安全备份 | [备份与还原](docs/04-模块手册/备份与还原.md) §六 |
| 18 | 随机漫游 | `wander.next` / `wander.scope` / `wander.scope_set` | 范围按 `{id,name,created_at}` 指纹自愈；候选过筛加密 / 空正文，MRU 随机 | [漫游](docs/04-模块手册/漫游.md) §二–§四 |
| 19 | 整库加密 | `encryption.setup` / `encryption.unlock` / `encryption.encrypt_node` / `encryption.decrypt_node` | 主密码派生 KEK 包裹数据密钥；单篇 Fernet，改密只重包不重写正文 | [登录门禁](docs/04-模块手册/登录门禁.md) §八 |
| 20 | 拖拽移动节点 | `nodes.move` | 位移 > 5px 起拖，行三段判落点；`insert_ordered` 夹进星标组；成功后进会话撤销栈（见 [节点与标签](docs/04-模块手册/节点与标签.md) §六之一） | [节点与标签](docs/04-模块手册/节点与标签.md) §六 |
| 21 | 移动附件 | `attachments.move` / `attachments_move_many` | 拖拽与右键共用同一后端；默认 relocate，引用一并改归属；批量只记一条撤销，撤销 / 重做见 [节点与标签](docs/04-模块手册/节点与标签.md) §六之一 | [附件系统](docs/04-模块手册/附件系统.md) §六 |
| 22 | 多选与批量移动 / 删除 / 收藏 | `nodes.move_many` / `nodes.delete_many` / `nodes.star_many` | 选择时先剪祖先；批量各一次事务、一次写盘 | [节点与标签](docs/04-模块手册/节点与标签.md) §七 |
| 23 | 点空白取消选择 | —（前端） | 只认树空白与 `#body` 本身；编辑中不参与，取消不重排树 | [节点与标签](docs/04-模块手册/节点与标签.md) §八 |
| 24 | 启动时序 | —（启动流程） | 窗框 → 骨架 → 应用页 → 导航 → 焦点；硬抢前台只在前 8 轮 | [窗口与启动](docs/04-模块手册/窗口与启动.md) §七 |
| 25 | 系统文件拖入导入附件 | `attachments.import_upload`（经 `POST /upload/attachment`） | File 字节流式落系统临时文件再搬进附件目录，不把 base64 塞进 `/api` | [附件系统](docs/04-模块手册/附件系统.md) §七 |
| 26 | 打开 / 保存白板（`.canvas`） | `attachments.canvas_read` / `.canvas_write` / `.canvas_create` | 节点下的 `.canvas` 附件当白板；只替换 `#body`；引用只写 `.canvas` 不进 `garden.json`；切节点前 `canLeave` 统一写回 | [附件系统](docs/04-模块手册/附件系统.md) §十四 |

> 入口实现：节点与反链 `app/api/handlers/nodes.py::NodesApi`；标签 `app/api/handlers/search.py::TagsApi`；回收站 `app/api/handlers/trash.py::TrashApi`；附件 `app/api/handlers/attachments.py::AttachmentsApi`；备份 `app/api/handlers/backup.py::BackupApi`；加密 `app/api/handlers/encryption.py::EncryptionApi`；外部 agent `app/api/handlers/ingest.py::IngestApi`（只走 `/agent/*`，见 [外部agent接口](docs/04-模块手册/外部agent接口.md)）。

## §五 数据模型

| 模型 | 关键字段 | 说明 |
|---|---|---|
| `Node` | `id` / `name` / `parent_id` / `type` / `order` / `tags` / `is_starred` / `is_encrypted` / `created_at` / `updated_at` / `attachment_ids` / `referenced_node_ids` | `type` ∈ `folder` / `note`；`attachment_ids` 是附件挂载清单、`referenced_node_ids` 是引用（反向链接）清单，都是列表；未知字段进 `extra` |
| 正文 | `contents[id] = {c, e}` | `c` 正文；`e=1` 表示 Fernet 密文（读侧跳过密文） |
| `trash` 项 | `root_id` / `items[{node, content}]` / `deleted_at` / `count` | 子树逐个快照，可恢复 |
| 标签 | 路径字符串 `情绪/正面/愉悦` | 三级以 `/` 分隔 |
| 附件记录 | `id`(`att_xxx`) / `original_name` / `relative_path` / `node_id` / `source_node_id` / `backups` / `created_at` | `garden.json.attachments` 的投影缓存：路径可变，id 不变。详见 [附件系统](docs/04-模块手册/附件系统.md) §二 |
| `attachments.index.json` | `root` / `built_at` / `entries{id: {fingerprint, rel, name, node_id}}` | 派生索引，由 `app/services/attachment_maintenance.py::rebuild` 生成；可删可重建，不进 git / `garden.json`。详见 [附件系统](docs/04-模块手册/附件系统.md) §二 |
| `wander_config.json` | v2：`scope_items[{id,name,created_at}]` / `history_items[...]` / `selected_node_ids` / `wander_history` / `version` | 漫游范围与历史；v2 每条带 `created_at` 指纹，v1 读时升级。详见 [漫游](docs/04-模块手册/漫游.md) §五 |
| `garden.json` 顶层保留键 | `password_hash` / `password` / `login_background` / `login_disabled` / `bg_image` / `settings` / `trash` / `favorites` / `recent_nodes` / `recent_at` / `attachments` / `button_layout` / `encryption` / … | v2 只认一部分，其余原样保留；`password_hash` 优先于旧明文 `password`；`encryption` 元数据随核心备份。详见 [登录门禁](docs/04-模块手册/登录门禁.md) §八 |

> 真实库体量随施工变化，由 `python tools/map_check.py` 与统计接口实测，本文不写死（C2）。

---

## §六 接口清单（JS → Python）

统一信封 `{ok:true,data}` / `{ok:false,error:{code,message}}`。

| 接口 | 处理者 | 状态 |
|---|---|---|
| `nodes.get_tree` | `app/api/handlers/nodes.py::NodesApi.get_tree` | ✅ |
| `nodes.get` | `app/api/handlers/nodes.py::NodesApi.get` | ✅ |
| `nodes.stats` | `app/api/handlers/nodes.py::NodesApi.get_stats` | ✅ |
| `nodes.create` | `app/api/handlers/nodes.py::NodesApi.create` | ✅ |
| `nodes.update` | `app/api/handlers/nodes.py::NodesApi.update` | ✅ |
| `nodes.save_content` | `app/api/handlers/nodes.py::NodesApi.save_content` | ✅ |
| `nodes.move` | `app/api/handlers/nodes.py::NodesApi.move` | ✅ |
| `nodes.delete` | `app/api/handlers/nodes.py::NodesApi.delete` | ✅ |
| `nodes.star` | `app/api/handlers/nodes.py::NodesApi.star` | ✅ |
| `nodes.move_many` | `app/api/handlers/nodes.py::NodesApi.move_many` | ✅ |
| `nodes.delete_many` | `app/api/handlers/nodes.py::NodesApi.delete_many` | ✅ |
| `nodes.star_many` | `app/api/handlers/nodes.py::NodesApi.star_many` | ✅ |
| `nodes.set_tags` | `app/api/handlers/nodes.py::NodesApi.set_tags` | ✅ |
| `nodes.recent` | `app/api/handlers/nodes.py::NodesApi.recent` | ✅ |
| `nodes.touch_recent` | `app/api/handlers/nodes.py::NodesApi.touch_recent` | ✅ |
| `search.query` | `app/api/handlers/search.py::SearchApi.query` | ✅ |
| `tags.tree` | `app/api/handlers/search.py::TagsApi.tree` | ✅ |
| `tags.filter` | `app/api/handlers/search.py::TagsApi.filter` | ✅ |
| `tags.counts` | `app/api/handlers/search.py::TagsApi.counts` | ✅ |
| `tags.rename` | `app/api/handlers/search.py::TagsApi.rename`（bridge 方法名 `tags_rename`） | ✅ |
| `tags.delete` | `app/api/handlers/search.py::TagsApi.delete`（bridge 方法名 `tags_delete`） | ✅ |
| `tags.delete_many` | `app/api/handlers/search.py::TagsApi.delete_many`（bridge 方法名 `tags_delete_many`） | ✅ |
| `trash.list` | `app/api/handlers/trash.py::TrashApi.list`（可选 `nodes` / `attachments` 子集：首屏只取节点，附件随后补扫） | ✅ |
| `trash.detail` | `app/api/handlers/trash.py::TrashApi.detail` | ✅ |
| `trash.restore` | `app/api/handlers/trash.py::TrashApi.restore` | ✅ |
| `trash.purge` | `app/api/handlers/trash.py::TrashApi.purge` | ✅ |
| `trash.empty` | `app/api/handlers/trash.py::TrashApi.empty` | ✅ |
| `trash.attachment_restore` | `app/api/handlers/trash.py::TrashApi.attachment_restore`（bridge 方法名 `trash_attachment_restore`）——附件回收站条目按 `$I` 文件名 `key` 恢复 | ✅ |
| `trash.attachment_purge` | `app/api/handlers/trash.py::TrashApi.attachment_purge`（bridge 方法名 `trash_attachment_purge`）——按 `$I` 文件名 `key` 彻底删除 | ✅ |
| `trash.attachment_empty` | `app/api/handlers/trash.py::TrashApi.attachment_empty`（bridge 方法名 `trash_attachment_empty`）——清空附件根下全部系统回收站条目，返回 `count` 与逐条失败的 `failed` | ✅ |
| `ref.backlinks` | `app/api/handlers/references.py::ReferenceApi.backlinks` | ✅ |
| `ref.outlinks` | `app/api/handlers/references.py::ReferenceApi.outlinks` | ✅ |
| `ref.dangling` | `app/api/handlers/references.py::ReferenceApi.dangling` | ✅ |
| `ref.stats` | `app/api/handlers/references.py::ReferenceApi.stats` | ✅ |
| `ref.add` | `app/api/handlers/references.py::ReferenceApi.add`（bridge 方法名 `ref_add`）——入参 `{source_id,target_id}`，把 source 挂进 target 的 `referenced_node_ids`（去重幂等）；引用自己报 `INVALID_ARG` | ✅ |
| `ref.remove` | `app/api/handlers/references.py::ReferenceApi.remove`（`ref_remove`）——从 target 摘掉 source 的关联引用，幂等 | ✅ |
| `graph.data` | `app/api/handlers/graph.py::GraphApi.data`（bridge 方法名 `graph_data`） | ✅ |
| `stats.kb` | `app/api/handlers/stats.py::StatsApi.kb`（bridge 方法名 `stats_kb`）——无入参，一次返回概览 / 节奏 / 结构 / 待处理四块的全部数据 | ✅ |
| `export_nodes` | `app/api/handlers/export.py::ExportApi.export_nodes`——入参 `{ids,dest}`，逐个节点只写 `<dest>/<节点名>.md`，不递归子节点；加密锁定 / 无正文项进 `skipped`，不影响其余项 | ✅ |
| `export_attachments` | `app/api/handlers/export.py::ExportApi.export_attachments`——入参 `{ids,dest}`，逐个把附件原件复制到 `dest`，保留原文件名；同名加 `(2)`，缺失项进 `skipped` | ✅ |
| `export_pick_dir` | `app/api/handlers/export.py::ExportApi.export_pick_dir`——弹系统文件夹选择器；取消回 `{path:"",cancel:true}`，不占整库锁 | ✅ |
| `export_open_dir` | `app/api/handlers/export.py::ExportApi.export_open_dir`——在资源管理器打开导出目录；不存在回 `INVALID_ARG` | ✅ |
| `media.scan` | `app/api/handlers/media_compress.py::MediaCompressApi.scan`（bridge 方法名 `media_scan`）——扫描全库附件，只列「值得压且不伤画质」的，按可省体积排序；跳过 <10MB 与低码率二次压缩件 | ✅ |
| `media.detail` | `app/api/handlers/media_compress.py::MediaCompressApi.detail`（`media_detail`）——入参 `{id}`，单个附件的探测详情（编码 / 尺寸 / 码率 / 是否值得压） | ✅ |
| `media.compress` | `app/api/handlers/media_compress.py::MediaCompressApi.run`（`media_compress`）——入参 `{id, replace}`，默认生成副本落 `data/compressed/`；`replace=true` 则校验通过后写回原附件并同步引用，失败回滚 | ✅ |
| `media.scan_start` | `app/api/handlers/media_compress.py::MediaCompressApi.scan_start`（`media_scan_start`）——入参 `{force}`，后台起扫描任务只回 `job_id`；带缓存时只探测变动文件 | ✅ |
| `media.compress_start` | `app/api/handlers/media_compress.py::MediaCompressApi.compress_start`（`media_compress_start`）——入参 `{id, replace}`，后台起压缩任务只回 `job_id` | ✅ |
| `media.job` | `app/api/handlers/media_compress.py::MediaCompressApi.job`（`media_job`）——入参 `{job_id}`，回任务状态 / 阶段 / 百分比 / 结果或错误，供前端轮询 | ✅ |
| `media.adopt_start` | `app/api/handlers/media_compress.py::MediaCompressApi.adopt_start`（`media_adopt_start`）——入参 `{id}`，用已压副本替换原件（不重新编码），后台起任务只回 `job_id`；副本不在 / 原件改过 / 已是替换版都会明确拒绝 | ✅ |
| `media.reveal_copy` | `app/api/handlers/media_compress.py::MediaCompressApi.reveal_copy`（`media_reveal_copy`）——入参 `{id}`，在系统文件管理器里选中这份副本；没有副本回 `NOT_FOUND` | ✅ |
| `settings.get` | `app/api/handlers/settings.py::SettingsApi.get` | ✅ |
| `settings.set` | `app/api/handlers/settings.py::SettingsApi.update` | ✅ |
| `startpage.get` | `app/api/handlers/startpage.py::StartPageApi.get` | ✅ |
| `startpage.set` | `app/api/handlers/startpage.py::StartPageApi.update` | ✅ |
| `startpage.bookmark_add` | `app/api/handlers/startpage.py::StartPageApi.add_bookmark` | ✅ |
| `startpage.bookmark_update` | `app/api/handlers/startpage.py::StartPageApi.update_bookmark`（改名 / 换分组；地址是身份，找不到回 `updated:false`） | ✅ |
| `browser_history.get` | `app/api/handlers/browser_history.py::BrowserHistoryApi.get`（全量 + `limits`，200 条以内不分页） | ✅ |
| `browser_history.add` | `app/api/handlers/browser_history.py::BrowserHistoryApi.add`（去重合并 / 30 天 / 200 条 / 搜索页与内部页过滤） | ✅ |
| `browser_history.remove` | `app/api/handlers/browser_history.py::BrowserHistoryApi.remove`（幂等；同时清指向它的输入历史） | ✅ |
| `browser_history.clear` | `app/api/handlers/browser_history.py::BrowserHistoryApi.clear`（hour / day / week / all） | ✅ |
| `startpage.bookmark_remove` | `app/api/handlers/startpage.py::StartPageApi.remove_bookmark`（按地址删一条，本来不在回 `removed:false`，幂等） | ✅ |
| `startpage.bookmark_batch` | `app/api/handlers/startpage.py::StartPageApi.batch_bookmarks`（管理页批量写：move / remove / group_add / group_rename / group_remove / group_order / reorder；一次读一次写，返回落盘后的完整列表） | ✅ |
| `ui_state.get` | `app/api/handlers/uistate.py::UiStateApi.get` | ✅ |
| `ui_state.set` | `app/api/handlers/uistate.py::UiStateApi.update` | ✅ |
| `backup_stats` | `app/api/handlers/backup.py::BackupApi.stats`（只读盘点：备份份数 / 体积、快照、data 文件） | ✅ |
| `backup_records` | `app/api/handlers/backup.py::BackupApi.records`（真实 `backups/*.zip` 列表） | ✅ |
| `backup_open_dir` | `app/api/handlers/backup.py::BackupApi.open_dir`（目录不存在报 `STORE_FAILED`，不代建） | ✅ |
| `backup_create` | `app/api/handlers/backup.py::BackupApi.create`（支持 `core` / `full` / `incr`：core 同步落盘，full / incr 起后台 job；并发 `BUSY`。详见 [备份与还原](docs/04-模块手册/备份与还原.md) §三–§四） | ✅ |
| `backup_delete` | `app/api/handlers/backup.py::BackupApi.delete`（只接受 `backups/` 下的文件名，越界报 `INVALID_ARG`，不存在报 `NOT_FOUND`；有增量依赖且未给 `cascade=true` 时回「N 份增量」的确认文案，确认后从最新往回删整条依赖链） | ✅ |
| `backup_fold` | `app/api/handlers/backup.py::BackupApi.fold`（把「全量 + 后面的增量」合并成一份新全量；只接受链尾，非链尾 / 单份全量把原因直接回给界面；写入与删旧链都在后台 job，进度走 `backup_stats.job`） | ✅ |
| `backup_restore` | `app/api/handlers/backup.py::BackupApi.restore`（core 覆盖当前库；full / incr 链式还原到 `restore/<备份名>/`，绝不覆盖现用库。详见 [备份与还原](docs/04-模块手册/备份与还原.md) §三 / §五） | ✅ |
| `backup_import` | `app/api/handlers/backup.py::BackupApi.import_live`（全量 / 增量导回当前库：只补缺失附件，核心 JSON 最后覆盖；写盘前先做安全备份。详见 [备份与还原](docs/04-模块手册/备份与还原.md) §六） | ✅ |
| `backup_snapshots` | `app/api/handlers/backup.py::BackupApi.snapshots`（只读盘点 `data/*.bak-*`：按秒聚成可恢复时点倒序，附覆盖文件数 / 体积 / 是否含核心两份） | ✅ |
| `backup_snapshot_inspect` | `app/api/handlers/backup.py::BackupApi.inspect_snapshot`（选中时点前整包校验：JSON 结构、节点形状、加密标记一致性；返回节点 / 正文 / 字数读数） | ✅ |
| `backup_snapshot_restore` | `app/api/handlers/backup.py::BackupApi.restore_snapshot`（整包复验 → 恢复前核心备份 → 原子覆盖 `CORE_NAMES + OPTIONAL_NAMES` → `store.load()`；返回 `safety_backup` / `needs_reload`。不碰附件、AI 计划与界面设置） | ✅ |
| `history_stats` | `app/api/handlers/history.py::HistoryApi.stats`——节点历史总览：版本数 / 覆盖节点 / 占用 / 最近一次 / 目录 / 当前阈值与保留数 | ✅ |
| `history_nodes` | `app/api/handlers/history.py::HistoryApi.nodes`——全局浏览：有历史的节点清单（id / 名字 / 版本数 / 最近时间 / 体积） | ✅ |
| `history_versions` | `app/api/handlers/history.py::HistoryApi.versions`——入参 `{id}`，回该节点版本的**元信息**（不含正文） | ✅ |
| `history_content` | `app/api/handlers/history.py::HistoryApi.content`——入参 `{id,seq}`，回单版完整正文；密文版本一律拒绝预览 | ✅ |
| `history_flush` | `app/api/handlers/history.py::HistoryApi.flush`——入参 `{id}`，离开节点收口：与上一版不同就写一版，不看阈值 | ✅ |
| `history_restore` | `app/api/handlers/history.py::HistoryApi.restore`——入参 `{id,seq}`，先把当前正文存成新版本再覆盖，回 `backup_seq` | ✅ |
| `history_delete` | `app/api/handlers/history.py::HistoryApi.delete`——入参 `{id,seq}`，只删这一版（完整快照，不破坏恢复链） | ✅ |
| `history_clear` | `app/api/handlers/history.py::HistoryApi.clear`——`{id}` 可选，缺省清空全部节点的历史文件 | ✅ |
| `win_get_rect` | `app/api/bridge.py::Api.win_get_rect`（仅 `--window` 壳，浏览器返回 `NO_WINDOW`） | ✅ |
| `win_move` | `app/api/bridge.py::Api.win_move` | ✅ |
| `win_set_rect` | `app/api/bridge.py::Api.win_set_rect` | ✅ |
| `win_minimize` | `app/api/bridge.py::Api.win_minimize` | ✅ |
| `win_toggle_max` | `app/api/bridge.py::Api.win_toggle_max` | ✅ |
| `win_close` | `app/api/bridge.py::Api.win_close` | ✅ |
| `ping` | `app/api/bridge.py::Api.ping` | ✅ |
| `attachments.of` | `app/api/handlers/attachments.py::AttachmentsApi.of_node`（bridge 方法名 `attachments_of`）——节点名下附件（主归属 ∪ 引用） | ✅ |
| `attachments.resolve` | `app/api/handlers/attachments.py::AttachmentsApi.resolve`（引用解析。详见 [附件系统](docs/04-模块手册/附件系统.md) §八） | ✅ |
| `attachments.counts` | `app/api/handlers/attachments.py::AttachmentsApi.count_map`（按节点计数，含引用） | ✅ |
| `attachments.list` | `app/api/handlers/attachments.py::AttachmentsApi.list_all`（全库附件列表（含 `total`）） | ✅ |
| `attachments.audit` | `app/api/handlers/attachments.py::AttachmentsApi.audit`（对账提案。详见 [附件系统](docs/04-模块手册/附件系统.md) §三） | ✅ |
| `attachments.rebuild` | `app/api/handlers/attachments.py::AttachmentsApi.rebuild`（重建派生索引） | ✅ |
| `attachments.apply` | `app/api/handlers/attachments.py::AttachmentsApi.apply`（应用提案，只改映射不动文件） | ✅ |
| `attachments.open` | `app/api/handlers/attachments.py::AttachmentsApi.open`（打开附件：后缀闸门 + 限流） | ✅ |
| `attachments.reveal` | `app/api/handlers/attachments.py::AttachmentsApi.reveal`（在资源管理器中定位） | ✅ |
| `open_path` | `app/api/handlers/attachments.py::AttachmentsApi.open_path`（正文 `.md-filelink` 里非网页后缀的本地文件：绝对路径 + 存在性 + 后缀闸门，交系统默认程序；不走附件库） | ✅ |
| `attachments.move` | `app/api/handlers/attachments.py::AttachmentsApi.move`（库内移动，默认 relocate。详见 [附件系统](docs/04-模块手册/附件系统.md) §六） | ✅ |
| `attachments.move_many` | `app/api/handlers/attachment_batch.py::move_many`（一批附件串行搬、只记一条撤销；中途失败把已搬的也压栈） | ✅ |
| `attachments.rehang` | `app/api/handlers/attachment_batch.py::rehang_one`（引用从 A 改挂到 B，一次落盘，不再先加后摘） | ✅ |
| `move_undo_state` | `app/api/handlers/move_undo.py::MoveUndoApi.state`——只读 `can_undo/can_redo` 与栈顶标签 | ✅ |
| `move_undo` | `app/api/handlers/move_undo.py::MoveUndoApi.undo`——撤销最近一次节点 / 附件移动或引用改挂；失败把条目放回栈并报错 | ✅ |
| `move_redo` | `app/api/handlers/move_undo.py::MoveUndoApi.redo`——重做刚撤销的移动；执行后清空 redo 分支 | ✅ |
| `attachments.add_ref` | `app/api/handlers/attachments.py::AttachmentsApi.add_ref`（bridge 方法名 `attachments_add_ref`）——把附件作为引用挂到目标节点，不动盘 / 不改主归属 | ✅ |
| `attachments.remove_ref` | `app/api/handlers/attachments.py::AttachmentsApi.remove_ref`（`attachments_remove_ref`）——只摘引用，文件与记录都保留 | ✅ |
| `attachments.references` | `app/api/handlers/attachments.py::AttachmentsApi.references`（bridge 方法名 `attachments_references`）——列出引用某附件的节点 | ✅ |
| `attachments.delete` | `app/api/handlers/attachments.py::AttachmentsApi.delete`（主归属删除连带清引用，返回 `refs`） | ✅ |
| `attachments_canvas_read` | `app/api/handlers/attachments.py::AttachmentsApi.canvas_read`（JS 侧 `attachmentsCanvasRead`；读白板原文） | ✅ |
| `attachments_canvas_write` | `app/api/handlers/attachments.py::AttachmentsApi.canvas_write`（JS 侧 `attachmentsCanvasWrite`；原样文本写回、限 4MB、不留快照） | ✅ |
| `attachments_canvas_create` | `app/api/handlers/attachments.py::AttachmentsApi.canvas_create`（JS 侧 `attachmentsCanvasCreate`；空白 JSON Canvas 挂当前节点） | ✅ |
| `attachments.import` | `app/api/handlers/attachments.py::AttachmentsApi.import_file`（按路径导入） | ✅ |
| `attachments.import_upload` | `app/api/handlers/attachments.py::AttachmentsApi.import_upload`（bridge 方法名 `attachments_import_upload`）——只由 `app/platform/http_upload.py::receive_upload` 内部调用；`temp` 走服务侧身份闸。详见 [附件系统](docs/04-模块手册/附件系统.md) §七） | ✅ |
| `attachments.rename` | `app/api/handlers/attachments.py::AttachmentsApi.rename`（改名并按需同步正文引用。详见 [附件系统](docs/04-模块手册/附件系统.md) §八） | ✅ |
| `attachments.resolve_many` | `app/api/handlers/attachments.py::AttachmentsApi.resolve_many`（bridge 方法名 `attachments_resolve_many`，批量解析正文引用） | ✅ |
| `attachments.text_refs` | `app/api/handlers/attachments.py::AttachmentsApi.text_refs`（bridge 方法名 `attachments_text_refs`，反查引用某附件的笔记） | ✅ |
| `attachments.rename_preview` | `app/api/handlers/attachments.py::AttachmentsApi.rename_preview`（bridge 方法名 `attachments_rename_preview`，改名影响预览） | ✅ |
| `auth.check` | `app/api/handlers/auth.py::AuthApi.check`（bridge 方法名 `auth_check`）——入参 `{password}`，只回 `{accepted}` | ✅ |
| `auth.background` | `app/api/handlers/auth.py::AuthApi.background`（bridge 方法名 `auth_background`）——只回 `{uri}`，空串表示没有可用壁纸 | ✅ |
| `auth.status` | `app/api/handlers/auth.py::AuthApi.status`（bridge 方法名 `auth_status`）——只读回 `{password_configured,min_password,has_background,disabled}`，不回口令或哈希 | ✅ |
| `auth.change_password` | `app/api/handlers/auth.py::AuthApi.change_password`（`auth_change_password`）——入参 `{old_password,new_password}`，旧口令复用门禁校验，新口令只写哈希并清旧明文快照 | ✅ |
| `auth.set_background` | `app/api/handlers/auth.py::AuthApi.set_background`（`auth_set_background`）——入参 `{path}`，空串恢复默认；只认登录壁纸专用目录下的真实图片 | ✅ |
| `auth.set_disabled` | `app/api/handlers/auth.py::AuthApi.set_disabled`（`auth_set_disabled`）——入参 `{disabled}` 必须是布尔；写顶层 `login_disabled`，口令本体不动；门禁启动时认它自动放行 | ✅ |
| `wander.next` | `app/api/handlers/wander.py::WanderApi.next`（bridge 方法名 `wander_next`）——挑一篇并记历史，回 `{id,name,type,parent_id,scope,candidates,excluded_recent}`；无候选报 `NO_CANDIDATE` | ✅ |
| `wander.scope` | `app/api/handlers/wander.py::WanderApi.scope`（`wander_scope`）——范围 + 候选统计 + 已选起点 + 失效起点（`dropped` / `stale`）。详见 [漫游](docs/04-模块手册/漫游.md) §三） | ✅ |
| `wander.scope_set` | `app/api/handlers/wander.py::WanderApi.scope_set`（`wander_scope_set`）——入参 `{ids}`，按当前节点重写 `created_at` 指纹后返回新范围 | ✅ |
| `encryption.status` | `app/api/handlers/encryption.py::EncryptionApi.status`（`encryption_status`）——回 `{configured,unlocked,encrypted_nodes,min_password,hint,has_recovery,recovery_pending}`，不含密钥 | ✅ |
| `encryption.setup` | `app/api/handlers/encryption.py::EncryptionApi.setup`（`encryption_setup`）——入参 `{password,recovery?}`；首次设置主密码，默认同时生成恢复码（只回一次）；已设置报 `ENCRYPTION_CONFIGURED`（详见 [登录门禁](docs/04-模块手册/登录门禁.md) §八） | ✅ |
| `encryption.unlock` | `app/api/handlers/encryption.py::EncryptionApi.unlock`（`encryption_unlock`）——错口令报 `ENCRYPTION_BAD_PASSWORD` | ✅ |
| `encryption.unlock_recovery` | `app/api/handlers/encryption.py::EncryptionApi.unlock_recovery`（`encryption_unlock_recovery`）——忘记口令时用恢复码解锁，成功后 `recovery_pending=true`，只能接着 `encryption.reset` | ✅ |
| `encryption.set_hint` | `app/api/handlers/encryption.py::EncryptionApi.set_hint`（`encryption_set_hint`）——改口令提示语，明文存顶层 `encryption`（提示不是秘密） | ✅ |
| `encryption.reset` | `app/api/handlers/encryption.py::EncryptionApi.reset`（`encryption_reset`）——恢复码解锁后重设主密码：正文保留、不重写，旧密码与旧恢复码作废，回一把新恢复码；非恢复码会话报 `ENCRYPTION_LOCKED` | ✅ |
| `encryption.new_recovery` | `app/api/handlers/encryption.py::EncryptionApi.new_recovery`（`encryption_new_recovery`）——已解锁时补发 / 轮换恢复码，旧恢复码立即失效，正文不重写 | ✅ |
| `encryption.discard_unused` | `app/api/handlers/encryption.py::EncryptionApi.discard_unused`（`encryption_discard_unused`）——仅当全库没有任何密文时清除未使用的 `encryption` 元数据，回到「未设置」；仍有加密内容则拒绝 | ✅ |
| `encryption.lock` | `app/api/handlers/encryption.py::EncryptionApi.lock`（`encryption_lock`）——丢弃内存里的数据密钥 | ✅ |
| `encryption.change` | `app/api/handlers/encryption.py::EncryptionApi.change`（`encryption_change`）——只重新包裹数据密钥，不重写正文 | ✅ |
| `encryption.encrypt_node` | `app/api/handlers/encryption.py::EncryptionApi.encrypt_node`（`encryption_encrypt_node`）——单篇正文转密文并置 `is_encrypted` | ✅ |
| `encryption.decrypt_node` | `app/api/handlers/encryption.py::EncryptionApi.decrypt_node`（`encryption_decrypt_node`）——还原明文并清标记 | ✅ |
| `quicknote.open` | `app/api/handlers/quicknote.py::QuickNoteApi.open`（bridge 方法名 `quicknote_open`）——回 `{templates, destinations, inbox}`，每条模板带后端渲染好的 `skeleton` / `caret` / `title_index` / `resolved_target_id` / `target_ok` / `target_name` | ✅ |
| `quicknote.templates` | `app/api/handlers/quicknote.py::QuickNoteApi.templates`（`quicknote_templates`）——只回模板快照（设置页用） | ✅ |
| `quicknote.submit` | `app/api/handlers/quicknote.py::QuickNoteApi.submit`（`quicknote_submit`）——入参 `{template_id,title,body,parent_id}`；建节点 + 写正文，回 `{id,name,parent_id,destination,fallback}`；空正文报 `INVALID_ARG` | ✅ |
| `quicknote.template_save` | `app/api/handlers/quicknote.py::QuickNoteApi.template_save`（`quicknote_template_save`）——入参 `{template}`，id 缺失按新增生成稳定 id；目标失效回落到默认收件箱 | ✅ |
| `quicknote.template_set_target` | `app/api/handlers/quicknote.py::QuickNoteApi.template_set_target`（`quicknote_template_set_target`）——入参 `{id,target_node_id}`；只改该模板的目标文件夹（面板里「更换」即落盘），模板不存在报 `NOT_FOUND` | ✅ |
| `quicknote.template_delete` | `app/api/handlers/quicknote.py::QuickNoteApi.template_delete`（`quicknote_template_delete`）——入参 `{id}`；删到只剩一个时报错拒绝 | ✅ |
| `ai.status` | `app/api/handlers/ai.py::AiApi.status`（`ai_status`）——回 `{agent(档案: tagline/capabilities/refuse/can_write；refuse 来自档案字段), agents(档案目录: id/name/icon/tagline/can_write；当前只有 gardener 一项；不含 persona), default_agent(仍为 gardener), model(configured/model/base_url/key_hint), plans(最近计划摘要；按 agent_id 过滤，属展示层，执行/撤销接口不变)}`；每条 op 的 diff 长文本截到 160 字并标 `truncated`，撤销明细收口成 `undo_summary`；需要全文用 `ai.plan_detail`；密钥只回尾号 | ✅ |
| `ai.chat_start` | `app/api/handlers/ai.py::AiApi.chat_start`（`ai_chat_start`）——入参 `{agent_id,text,scope:{mode:current|all|custom,ids:[int]},session_id?}`；`session_id` 指定这一轮落在哪个标签（缺省或显式空串时后端自动开一段并建文件），归档中的会话拒绝继续；**立刻**回 `{job_id,session,agent}`，模型调用在后台线程跑（WS 单次 15 秒超时，同步等必被掐断）；未配密钥报 `AI_NOT_CONFIGURED` | ✅ |
| `ai.job` | `app/api/handlers/ai.py::AiApi.job`（`ai_job`）——入参 `{job_id}`，回 `{status:running|done|error,steps,tool_calls,result:{text,plan},error}`；前端每 ~700ms 轮询，`done` 后结果不再变 | ✅ |
| `ai.history` | `app/api/handlers/ai.py::AiApi.history`（`ai_history`）——入参 `{limit,agent_id,session_id?}`；**标签页模式**（传 `session_id`）只读 `ai_conversations/<id>.jsonl` 这一段，活动区没有才找归档区（同名双区时活动区优先），段与段之间完全隔离；不传则保留旧行为：读 `ai_chat.jsonl` 先按 `agent_id` 过滤，再只取最后一条 `role=session` 分界标记之后的行；默认 `ai_history_limit` 条，负数 `limit` 按缺省回退（否则 `rows[-(-1):]` 会丢掉最早一条），坏行跳过；每行带 `ts/session/agent_id/role/text/plan_id/error` | ✅ |
| `ai.session_new` | `app/api/handlers/ai.py::AiApi.session_new`（`ai_session_new`）——入参 `{agent_id}`；标签页模式建一个空会话文件并回 `{session,agent_id,entry}`（`entry` 可直接插进标签栏），旧模式仍只写一条 `role=session` 分界标记、**旧流水一行不删**；旧模式该档案有任务在跑时报 `INVALID_ARG` | ✅ |
| `ai.session_list` | `app/api/handlers/ai.py::AiApi.session_list`（`ai_session_list`）——入参 `{keyword?:string}`；不传关键词回 `{sessions:[{id,title,title_kind,archived,updated,messages}],archived:[…]}`，两段都按文件 mtime 倒序；传了 `keyword` 则把活动区与归档区**合成一份**搜索结果放在 `sessions` 里（每条自带 `archived`、正文命中时带 `snippet`），按最近使用排序、上限 40 条，`archived` 回空数组；`title_kind` 区分 `manual`（用户改的）/ `auto`（模型起的）/ `guess`（临时取的首条有意义消息）；未注入会话存储时回两个空数组（旧链路兼容） | ✅ |
| `ai.session_archive` | `app/api/handlers/ai.py::AiApi.session_archive`（`ai_session_archive`）——入参 `{session_id}`；把文件从 `ai_conversations/` 移到 `archive/`，回 `{session,archived}`；id 不合法报 `INVALID_ARG`，该会话还有任务在跑时拒绝（防后台收尾写回） | ✅ |
| `ai.session_restore` | `app/api/handlers/ai.py::AiApi.session_restore`（`ai_session_restore`）——入参 `{session_id}`；把归档文件搬回活动区，回 `{session,restored}`；活动区已有同名时不覆盖、回 `false` | ✅ |
| `ai.session_delete` | `app/api/handlers/ai.py::AiApi.session_delete`（`ai_session_delete`）——入参 `{session_id,archived?:bool}`；真删文件、不保留数据，回 `{session,deleted}`；`archived` 只认真布尔 / `true` / `1` 字符串，避免 `bool("false")` 把归档区误删；`archived:true` 删归档区那份；id 校验与跑任务守卫同归档 | ✅ |
| `ai.session_rename` | `app/api/handlers/ai.py::AiApi.session_rename`（`ai_session_rename`）——入参 `{session_id,title}`；追加一行 `role=title`（**不重写会话文件、不新建索引**），回 `{session,entry}`，`entry` 即新的列表项可直接刷进标签栏；空白名字报 `INVALID_ARG`，名字截到 40 字；只在活动区改名，已归档的会话要 `ai.session_restore` 之后再改；手动名一旦写入，自动起名再也不会覆盖它 | ✅ |
| `ai.history_clear` | `app/api/handlers/ai.py::AiApi.history_clear`（`ai_history_clear`）——入参 `{agent_id}`；旧模式只清对话流水，**计划与撤销快照保留**，给定 `agent_id` 只清该档案；标签页模式下旧 `ai_chat.jsonl` 只读留档、不删不改（回包仍为 `{cleared:true}`），清理当前对话请走 `ai.session_archive` / `ai.session_delete` | ✅ |
| `ai.config_get` | `app/api/handlers/ai.py::AiApi.config_get`（`ai_config_get`）——同 `status` 的 `model` 段，不含明文密钥 | ✅ |
| `ai.config_set` | `app/api/handlers/ai.py::AiApi.config_set`（`ai_config_set`）——入参可含 `{base_url,model,api_key}`；`api_key` 留空或空串均表示不改，不会重置回配置默认值；回新的 `model` 段 | ✅ |
| `ai.balance` | `app/api/handlers/ai.py::AiApi.balance`（`ai_balance`）——无入参，回 `{available,currency,total,granted,topped_up,checked_at}`；走 DeepSeek 官方 `GET /user/balance`（60s 缓存），**只对 `api.deepseek.com` 有效**，中转 / 代理报 `AI_BALANCE_UNSUPPORTED`；桌宠的余额事件调用它，失败静默不打断闲聊 | ✅ |
| `ai.plan_detail` | `app/api/handlers/ai.py::AiApi.plan_detail`（`ai_plan_detail`）——入参 `{plan_id}`，回该计划的完整视图（含每条 op 的完整长文本与撤销快照），供「要看全文」的场合按需拉取；计划不存在或已被清理报 `AI_PLAN_NOT_FOUND` | ✅ |
| `ai.plan_exec` | `app/api/handlers/ai.py::AiApi.plan_exec`（`ai_plan_exec`）——入参 `{plan_id,op_ids:[str]}`，只执行勾选项，逐条独立成败（一条失败不挡后面），回 `{plan,executed,errors}`；计划不存在或状态不是 pending 统一报 `AI_PLAN_STALE`；`AI_PLAN_CONFLICT` 目前未使用 | ✅ |
| `ai.plan_undo` | `app/api/handlers/ai.py::AiApi.plan_undo`（`ai_plan_undo`）——入参 `{plan_id}`；先把计划的反向动作全部预检，任一现场对不上就**整批中止**（回 `{aborted:true,conflicts,undone:0}`，不写盘），否则按相反顺序回滚并回 `{aborted:false,undone,plan}`；计划不存在、尚未执行或无可撤销条目报 `AI_PLAN_STALE` | ✅ |
| `ai.plan_drop` | `app/api/handlers/ai.py::AiApi.plan_drop`（`ai_plan_drop`）——入参 `{plan_id}`；丢弃一份**还没执行**的计划（不执行任何条目，直接从 `ai_plans.json` 移除），回 `{id,title,dropped:true,ops}`；只有 `status=pending` 且 `executed_op_ids` 为空才放行，已执行 / 已撤销的报 `AI_PLAN_STALE`（撤销快照存在计划里，丢掉等于丢回滚依据），不存在或已被清理报 `AI_PLAN_NOT_FOUND`；园丁的 `discard_plan` 工具走同一个服务方法（多一道 `agent_id` 归属校验） | ✅ |
| `agent.ping` | `app/api/handlers/ingest.py::IngestApi.ping`（`agent_ping`）——**不走 `/api`**，只认 `POST /agent/agent_ping` + `X-Garden-Token`；回 `{nodes,content_nodes,content_records,attachments,agent:true,scope:{empty,roots,read,write}}`，给外部 agent 第一步确认「服务在跑、口令对、连的是哪个库、范围开了几棵」 | ✅ |
| `agent.tree` | `app/api/handlers/ingest.py::IngestApi.tree`（`agent_tree`）——入参 `{under?, path?, depth=2, folders_only=true}`，`under` 与 `path` 二选一（都给报 `INVALID_ARG`）；无参时回「范围合成根」，`items` 只列可读范围根，空范围回空；`depth` 夹 1–4，`path` 按「草稿箱 / 2026-12」逐段解析（`app/core/agent_tree.py::resolve_path`，每层把引用目标也当子项匹配，纯数字段同时当 id 与名字，断链 `NODE_NOT_FOUND`、同层重名 `INVALID_ARG` 并在消息里列候选 `#id 名称`；有范围时还经 `app/core/agent_tree.py::path_reaches` 确认是可见来路，范围外真实路径按断链报 `NODE_NOT_FOUND`）。回 `{parent,items,total,shown,depth,folders_only,cut,scope?}`，条目带 `id/name/type/path/children_count/notes_count/writable`，引用节点与真实子节点并列、多一个 `via:"ref"`（计数与 `total` 含引用闭包；有范围时 `path` 走 `app/core/agent_tree.py::display_paths` 可见位置链，只经引用可见的挂在引用方名下）；层数用完标 `has_more`，单次上限 500 条；**替代 `nodes_get_tree` 进白名单**——那个是给左树渲染的，783 个节点实测 98 KB | ✅ |
| `agent.nodes_get` | `app/api/handlers/ingest.py::IngestApi.note_get`（`nodes_get`）——入参 `{id}`，回 `{id,name,type,path,content,content_len,...}`；**只走 `/agent/nodes_get`**，经 `AgentScope.require_read`（引用闭包内的被引节点及其子树同样可读），范围外报 `AGENT_OUT_OF_SCOPE`；有范围时 `path` / `node.parent_id` 按可见位置写（引用进来的挂在引用方名下，不露范围外祖先）；`/api/nodes_get` 仍是页面用的全库读 | ✅ |
| `agent.attachments_of` | `app/api/handlers/ingest.py::IngestApi.attachments_of`（`attachments_of`）——入参 `{node_id}`，回该节点名下附件（含引用标记），删附件前从这里认 `att_` id；范围外拒绝 | ✅ |
| `agent.trash_list` | `app/api/handlers/ingest.py::IngestApi.trash_list`（`trash_list`）——无参，回 `{items,total}`；`TrashService.list_entries(allowed)` 只列碰到可读范围的条目、保留原 `index`；附件回收站不开放 | ✅ |
| `notes.upsert` | `app/api/handlers/ingest.py::IngestApi.upsert`（`notes_upsert`）——入参 `{name, content?, parent_id, type?, tags?, reuse?}`；一次调用「建节点 + 写正文 + 打标签」，内部走 `NodeService.create_node` / `save_content` / `update_node`，命名判重、id 分配、分片落盘、正文历史、事件广播全部沿用界面那条路；**`parent_id` 必须有且落在可写范围**（不再默认根目录），`reuse=true` 还要过「允许覆盖」；同名同父同类型默认报 `NODE_NAME_EXISTS`；写正文失败补偿删掉刚建的节点（软删进回收站）。回 `{id,name,type,parent_id,path,content_len,reused}` | ✅ |
| `notes.attach` | `app/api/handlers/ingest.py::IngestApi.attachment_import`（`notes_attach`）——入参 `{node_id, source, name?}`，把本机文件复制进该节点的附件目录并建记录（`AttachmentOps.import_file`），落位与界面上拖进去完全一致、文件管理器立刻可见；目标节点必须可写；`name` 缺省用原文件名（既有 `attachments_import` 不转发这个名字，所以这里另开一条） | ✅ |
| `notes.delete` | `app/api/handlers/ingest.py::IngestApi.delete`（`notes_delete`）——入参 `{id, dry_run?}`；真删走 `NodeService.delete_node` 软删整棵子树进 `garden.json` 的 `trash`（附件目录移进 `_trash/`），与界面删除同路、可在回收站恢复；必须「目标可写 + 允许删除」且不是范围根（`AGENT_SCOPE_ROOT`）；`dry_run=true` 只回 `{id,name,path,removed_count}`，不碰库。**不接批量、不按名删、不提供 purge**——删到头只能是回收站 | ✅ |
| `notes.detach` | `app/api/handlers/ingest.py::IngestApi.detach`（`notes_detach`）——入参 `{id: "att_…", dry_run?}`；真删走 `AttachmentOps.delete`（文件进系统回收站、记录删除、各节点与白板引用一并清），必须「所属节点可写 + 允许删除」；`dry_run` 只回 `{id,name,rel,node_id}`；附件 id 从 `attachments_of` 拿。不提供「仅移除引用」`remove_ref`——那是另一套语义，不在外部入口 | ✅ |
| `agent.access_get` | `app/api/calls/agent.py::AgentCalls.agent_access_get`（`agent_access_get`）——只走 `/api`；回 `{scopes:[{id,read,write,valid,name,type,path}],allow_overwrite,allow_delete,empty,recent}`，`valid=false` 是范围根已被用户删掉 | ✅ |
| `agent.access_save` | `app/api/calls/agent.py::AgentCalls.agent_access_save`（`agent_access_save`）——只走 `/api`；入参 `{patch:{scopes?,allow_overwrite?,allow_delete?}}`，缺字段沿用当前值；合并后交给 `SettingsService.update`，回新快照；空 `scopes` 保存后即全拒绝 | ✅ |
| `agent.token_get` | `app/api/calls/agent.py::AgentCalls.agent_token_get`（`agent_token_get`）——只走 `/api`；回 `{token,hint,created_at}` 供管理器复制，完整串不落日志 | ✅ |
| `agent.token_reset` | `app/api/calls/agent.py::AgentCalls.agent_token_reset`（`agent_token_reset`）——只走 `/api`；吊销旧串、写新串，回 `{token,hint,created_at}`；正在跑的 agent 下次调用即 401 | ✅ |

| `sync.status` | `app/api/handlers/sync.py::SyncApi.status`（`sync_status`）——回 `{enabled,running,name,device_id,port,addresses,code,peer_address,paired,auto_sync,last_sync,peer_name,last_result,last_error,base_ready}`；不返回 `peer_code` / 密钥 | ✅ |
| `sync.enable` | `app/api/handlers/sync.py::SyncApi.enable`（`sync_enable`）——入参 `{on}`，按需启停 `0.0.0.0:8787` 起的局域网同步服务，回最新状态 | ✅ |
| `sync.new_code` | `app/api/handlers/sync.py::SyncApi.new_code`（`sync_new_code`）——轮换 6 位配对码，旧码立即失效 | ✅ |
| `sync.pull` | `app/api/handlers/sync.py::SyncApi.pull`（`sync_pull`）——入参 `{address,code}`，按配对码拉对端快照，与本地 + 上次基点三份合并，写回并推回对端；本机地址 / 错码 / 不可达分别报 `INVALID_ARG` / `SYNC_BAD_CODE` / `SYNC_UNREACHABLE` | ✅ |
| `sync.auto` | `app/api/handlers/sync.py::SyncApi.auto`（`sync_auto`）——入参 `{force?}`，用记住的配对地址 + 配对码做一次自动双向合并（先推对端带修订号校验、再写回本机；撞 id 重映射 / 防误删护栏 / 失败回滚）；未配对 / 未开启 / 已暂停回 `{attempted:false,reason}`，错码暂停自动同步并回 `{ok:false,error:SYNC_BAD_CODE}`；可报 `SYNC_SAFETY_BLOCK` / `SYNC_STALE` / `SYNC_WRITE_FAILED` | ✅ |
| `cloud.status` | `app/api/handlers/sync.py::SyncApi.cloud_status`（`cloud_status`）——回 `{configured,url,user,has_password,has_passphrase,device_id,rev,auto_sync,peers,last_sync,last_result,last_error,delay_minutes,pending}`；`pending` = 本机快照指纹 ≠ `last_pushed`；不返回网盘密码与同步口令（状态文件中二者为 `app/data/credential_vault.py` 密文信封，不回显） | ✅ |
| `cloud.configure` | `app/api/handlers/sync.py::SyncApi.cloud_configure`（`cloud_configure`）——入参 `{url,user,password,passphrase}`；校验地址/账号/应用密码/口令（≥6 位）后保存到本机 `cloud_sync_state.json`（明文只留内存，落盘经 `credential_vault` 加密并清空明文字段）；换地址或换口令会重置本机云端身份与修订号，不改 `delay_minutes` | ✅ |
| `cloud.set_delay` | `app/api/handlers/sync.py::SyncApi.cloud_set_delay`（`cloud_set_delay`）——入参 `{minutes}`（0–1440 整数，默认 15，0 = 改后立即上传）；写入 `cloud_sync_state.json` 并回最新 status | ✅ |
| `cloud.sync` | `app/api/handlers/sync.py::SyncApi.cloud_sync`（`cloud_sync`）——读云端 meta 解数据密钥 → 读其他设备最新快照 → 三方合并 + 护栏 → 写回本机 → 推送本机新修订；失败不改本地（错口令 `CLOUD_BAD_PASS`、网盘密码错 `CLOUD_AUTH_FAILED`、篡改/损坏 `CLOUD_BAD_DATA`、护栏 `CLOUD_SAFETY_BLOCK`、忙 `CLOUD_BUSY`）；手动「立即同步」入口，不受延迟限制 | ✅ |
| `cloud.auto` | `app/api/handlers/sync.py::SyncApi.cloud_auto`（`cloud_auto`）——入参 `{force?}`，自动同步入口；未配置/已暂停/忙回 `{attempted:false,reason}`，口令或网盘密码错会暂停自动同步；前端只在「最后改动 + delay_minutes 延迟到点且 pending」时触发，不做轮询；正常关闭软件由 lifecycle `flush_on_exit` 在有待上传改动时补传一次（硬超时 4 秒） | ✅ |
| `cloud.check` | `app/api/handlers/sync.py::SyncApi.cloud_check`（`cloud_check`）——无入参，启动/回前台轻量检查；后端只读 `meta.json` 与设备/对端目录最新修订号，无对端新修订或云端为空回 `{attempted:true,ok:true,changed:false,skipped:"unchanged"|"empty"}`（不下载快照、不解密、不合并、不上传）；有变化才走整轮 `sync` 并回 `{attempted:true,ok:true,changed,…}`；未配置/暂停/忙回 `{attempted:false,reason}`；由前端 `trigger('boot'|'foreground')` 在 LAN 之后调用，`poll` 不调用 | ✅ |
| `pet.chat_start` | `app/api/handlers/pet_chat.py::PetChatApi.start`（`pet_chat_start`）——入参 `{text}`（上限 200 字）、`{theme:dark\|light}` 环境态、可选 `{candidates:[节点名…],fragment:"摘出来的名字"}`；**立刻**回 `{job_id}`，模型调用在后台线程跑；不建会话、不写流水、不调工具，历史只在服务端内存里留 3 轮；未配密钥报 `AI_NOT_CONFIGURED`（前端据此提示「先去设置里填 Key」）。`candidates` **出现即表示「本地把这句话当成跳节点但没对上」**（空列表也算，意思是连相近的都没有）：这一轮让模型先判这句是不是真在找节点，是的话 `ui.navigate` 的 value 只能从候选里逐字挑（`parse_reply` 复核，挑不中就把动作丢掉），`say` 缺不确定语气时自动补「，你看对不对？」 | ✅ |
| `pet.chat_job` | `app/api/handlers/pet_chat.py::PetChatApi.job`（`pet_chat_job`）——入参 `{job_id}`，回 `{status:running|done|error,result:{say,act},error:{code,message}}`；`say` ≤60 字，`act` 为 `{op,value}` 且已过后端白名单、无动作时为 null；前端每 ~700ms 轮询，20 秒兜底报「走神了」 | ✅ |

| `music.dirs` | `app/api/handlers/music.py::MusicApi.dirs`（`music_dirs`）——回已登记目录列表，每条带 `path` / `exists` | ✅ |
| `music.add_dir` | `app/api/handlers/music.py::MusicApi.add_dir`（`music_add_dir`）——入参 `{path}`，添加本机音乐目录（只登记不扫；调用方再点 music_rescan） | ✅ |
| `music.remove_dir` | `app/api/handlers/music.py::MusicApi.remove_dir`（`music_remove_dir`）——入参 `{path}`，移除目录并级联摘掉其曲目；歌单引用保留，重扫回来可复活 | ✅ |
| `music.rescan` | `app/api/handlers/music.py::MusicApi.rescan`（`music_rescan`）——扫描所有登记目录建索引，回 `{started,tracks,skipped_dirs,dirs,reused,added,removed,elapsed,status}`。**增量**：同 size 同 mtime 的行复用、不读标签；并发点按返回 `started:false` + 当前进度；**不占整库锁**（在 `Api.invoke` 免锁名单里，否则 2 万首扫一分钟会把笔记保存一起冻住） | ✅ |
| `music.scan_status` | `app/api/handlers/music.py::MusicApi.scan_status`（`music_scan_status`）——回 `{status:{running,done,total,phase,elapsed,tracks,reused,added,removed,skipped_dirs,error}}`，前端扫描时约 500ms 轮询画进度条；只读，同样免整库锁 | ✅ |
| `music.tracks` | `app/api/handlers/music.py::MusicApi.tracks`（`music_tracks`）——入参 `{q?,limit?}`，曲库列表（按歌手/专辑/标题排序，q 模糊搜标题/歌手/专辑） | ✅ |
| `music.folders` | `app/api/handlers/music.py::MusicApi.folders`（`music_folders`）——从曲库推导可导入文件夹（扫描根 + 每级子目录，各带曲目数），供歌单页「从文件夹导入」列选项 | ✅ |
| `music.track_rename` | `app/api/handlers/music.py::MusicApi.track_rename`（`music_track_rename`）——入参 `{id,name}`，改曲目文件名：磁盘 rename（同目录保留扩展名）+ 曲库 id/rel/title 更新 + 所有歌单引用重映射（id 由 rel 派生，不改会断链）；非法名/同名文件拒绝，写库失败回滚磁盘 | ✅ |
| `music.track_delete` | `app/api/handlers/music.py::MusicApi.track_delete`（`music_track_delete`）——入参 `{id}`，删除登记目录内的曲目文件并摘掉曲库与歌单引用；文件已缺席仍清理索引，删除失败不写索引 | ✅ |
| `music.track_reveal` | `app/api/handlers/music.py::MusicApi.track_reveal`（`music_track_reveal`）——入参 `{id}`，在系统文件管理器里翻到曲目所在文件夹并选中高亮（Windows 走 Shell32 `SHOpenFolderAndSelectItems`，失败回退 `explorer /select`；macOS `open -R`）；路径只认 `_safe_path`，曲目不存在 / 文件已不在 / 目录未登记一律拒绝；平台调用 `platform.reveal` 由 bootstrap 注入 | ✅ |
| `music.favorites` | `app/api/handlers/music.py::MusicApi.favorites`（`music_favorites`）——无入参，回内置收藏歌单中的曲目 id 列表 | ✅ |
| `music.favorite_set` | `app/api/handlers/music.py::MusicApi.favorite_set`（`music_favorite_set`）——入参 `{id,liked}`，收藏或取消收藏曲目，回 `{id,liked}` | ✅ |
| `music.playlists` | `app/api/handlers/music.py::MusicApi.playlists`（`music_playlists`）——回 `{playlists, online_playlists, tracks}`：本地歌单列表、固定在线歌单摘要、曲库曲目数 | ✅ |
| `music.playlist_create` | `app/api/handlers/music.py::MusicApi.playlist_create`（`music_playlist_create`）——入参 `{name}`，建空歌单回 `{playlist,playlists}` | ✅ |
| `music.playlist_rename` | `app/api/handlers/music.py::MusicApi.playlist_rename`（`music_playlist_rename`）——入参 `{id,name}` | ✅ |
| `music.playlist_delete` | `app/api/handlers/music.py::MusicApi.playlist_delete`（`music_playlist_delete`）——入参 `{id}` | ✅ |
| `music.playlist_add` | `app/api/handlers/music.py::MusicApi.playlist_add`（`music_playlist_add`）——入参 `{id,track_id}`，曲目须在曲库中，重复加入不生效 | ✅ |
| `music.playlist_import_folder` | `app/api/handlers/music.py::MusicApi.playlist_import_folder`（`music_playlist_import_folder`）——入参 `{id,dir,prefix}`，把该文件夹（含子目录，prefix 空=整棵）下曲库曲目批量加入歌单，已存在的跳过，回 `{added,matched}`；空文件夹拒绝 | ✅ |
| `music.playlist_remove` | `app/api/handlers/music.py::MusicApi.playlist_remove`（`music_playlist_remove`）——入参 `{id,track_id}` | ✅ |
| `music.playlist_reorder` | `app/api/handlers/music.py::MusicApi.playlist_reorder`（`music_playlist_reorder`）——入参 `{id,track_ids}`，只重排已有条目，不凭空加入新 id | ✅ |
| `music.playlist_detail` | `app/api/handlers/music.py::MusicApi.playlist_detail`（`music_playlist_detail`）——入参 `{id}`，回歌单 + 解析后的曲目详情（失效引用自动过滤） | ✅ |
| `music.online_search` | `app/api/handlers/music.py::MusicApi.online_search`（`music_online_search`）——入参 `{q,limit?}`，搜在线音源（当前只有网易云），回统一 song 形状列表；id 形如 `online_wy_<数字>`，**不入本地曲库** | ✅ |
| `music.online_import` | `app/api/handlers/music.py::MusicApi.online_import`（`music_online_import`）——入参 `{id}`，下载到设置里的下载位置（没设 / 失效回退第一个可用扫描目录）并 rescan，回 `{track}`（已入库的曲库曲目，id 是本地稳定 id）；无版权 / 上游错误页报 `ONLINE_UNAVAILABLE`，下载超时报 `ONLINE_FAILED`，没有可用目录报 `INVALID_ARG` |
| `music.online_playlist_search` | `app/api/handlers/music.py::MusicApi.online_playlist_search`（`music_online_playlist_search`）——入参 `{q,limit?}`（上限 30），搜网易云歌单，回 `{playlists:[{playlist_id,name,cover,track_count,creator,play_count}],total,provider,provider_name}`；id 非纯数字的条目直接丢弃 | ✅ |
| `music.online_playlist_detail` | `app/api/handlers/music.py::MusicApi.online_playlist_detail`（`music_online_playlist_detail`）——入参 `{playlist_id, refresh?}`，回 `{playlist,tracks,total,provider,cached,stale}`；曲目 id 仍是临时的 `online_wy_<数字>`，可整单试听但不入本地曲库。v3 详情只给 10 首曲目本体，全量靠 `trackIds` + `song/detail` 每批 40 首并发补齐，缺 `trackIds` 时退回那 10 首（不假装拿全）；后端有持久缓存（最多 30 张 / 10 分钟 stale-while-revalidate）与同歌单单飞，`refresh:true` 强刷且失败时有旧缓存则降级返回旧缓存并标 `stale:true`；歌单 id 非纯数字报 `INVALID_ARG`，无缓存且上游失败报 `ONLINE_FAILED`；响应额外带 `pinned` / `pinned_name` 供 ☆ 星标回显 | ✅
| `music.online_playlist_pin` | `app/api/handlers/music.py::MusicApi.online_playlist_pin`（`music_online_playlist_pin`）——入参 `{playlist_id}`，固定在线歌单并落本地快照到 `music.json` 的 `online_playlists`，幂等；默认名取在线原名，上限 100 条；回 `{pinned,online_playlists}` | ✅ |
| `music.online_playlist_unpin` | `app/api/handlers/music.py::MusicApi.online_playlist_unpin`（`music_online_playlist_unpin`）——入参 `{id}`，取消固定（`id` 支持 `online:<pid>` 或纯数字 pid），不存在报 `NOT_FOUND` | ✅ |
| `music.online_playlist_rename` | `app/api/handlers/music.py::MusicApi.online_playlist_rename`（`music_online_playlist_rename`）——入参 `{id,name}`，改固定歌单显示名并置 `renamed=True`（保留 `origin_name`），空名报 `INVALID_ARG` | ✅ |
| `music.online_playlist_refresh` | `app/api/handlers/music.py::MusicApi.online_playlist_refresh`（`music_online_playlist_refresh`）——入参 `{id}`，重新拉取在线歌单并更新本地快照，未改名时同步 `name`；拉取失败不改旧快照；回 `{tracks,online_playlists,provider,provider_name}` | ✅ |
| `music.settings` | `app/api/handlers/music.py::MusicApi.settings`（`music_settings`）——回 `{settings:{download_dir,search_limit,name_format}}`；下载位置空串表示跟随第一个曲库目录 |
| `music.settings_save` | `app/api/handlers/music.py::MusicApi.settings_save`（`music_settings_save`）——入参三项白名单同上的任意子集，回 `{settings, added_dir}`；下载位置不存在报 `INVALID_ARG`，不在扫描范围内时自动补进音乐目录并在 `added_dir` 里说明 |
| `music.pick_dir` | `app/api/handlers/music.py::MusicApi.pick_dir`（`music_pick_dir`）——入参 `{initial?,title?}`，弹系统「选择文件夹」，起点优先当前下载位置 / 第一个曲库目录，回 `{path,cancel}`；这条**不持整库锁**（对话框可能停很久），同 `export_pick_dir` | ✅ |
| `music.history` | `app/api/handlers/music.py::MusicApi.history`（`music_history`）——回 `{history:[词…]}`，最多 8 条、最新在前；存在 `data/music.json` 的 `history`，**不放浏览器 localStorage**（端口每次启动都可能是新的，origin 隔离会让记录随重启一起没） | ✅ |
| `music.history_save` | `app/api/handlers/music.py::MusicApi.history_save`（`music_history_save`）——入参 `{history:[…]}` 整表写回：去空白、去重（保留首次出现）、截到 8 条；坏值一律当空，不让一条记录拖垮整个 music.json | ✅ |

另：`GET /music/<track_id>` 不走 `/api` POST 分派——它是 `platform/http_music.py` 的专用 GET 路由，带 Range 206，给 `<audio>` 播放用；`/music/<id>/cover` 是封面路由（`platform/music_cover.py`），没内嵌图回 404。本地 id 走 `stream_path` + `send_file`；`online_` 前缀的 id 交给 `MusicService.online_resolver` 解析上游直链，回 302 让浏览器自己去拉（不代理流量、不吃本项目带宽）。

内置浏览器（流程 12）不新增 JS → Python 接口：前端 → 宿主走 tkwebview 的 `bindjs` 全局
（`hostTab` / `hostLayout` / `hostGo` / `hostNav` / `hostOpen`），宿主 → 前端走 `eval` 调
`window.Garden.browsertab.onUrl`。这五个全局只在原生宿主（`--window` / `--native`）里存在，
`web/js/views/browser.js` 以 `typeof window.hostGo === 'function'` 判定可用性。
`hostOpen(url)` 只用来送「点中的网页链接」：宿主侧 `openurl` 先 `focus_browser`（eval
`Garden.apptab.switchTab('browser')`）再另开标签——**tab 高亮永远归前端**，宿主只铺覆盖层。

---

## §七 事件清单（Python → JS）

| 事件 | 发送者 | 前端接收 | 状态 |
|---|---|---|---|
| `node:created` | `app/services/node_service.py::NodeService.create_node` | 有发无收 ⚠️ —— 前端操作后主动重拉，不订阅推送 | ⚠️ |
| `node:updated` | `NodeService.save_content` / `NodeBatchService.star_nodes` / `EncryptionService._flag`（加解密） | 有发无收 ⚠️ —— 前端操作后主动重拉，不订阅推送 | ⚠️ |
| `node:deleted` | `NodeService.delete_node` / `NodeBatchService.delete_nodes` | 有发无收 ⚠️ —— 前端操作后主动重拉，不订阅推送 | ⚠️ |
| `tree:reloaded` | `NodeService` / `NodeBatchService`（移动、批量删、星标）/ `TrashService`（restore）/ `EncryptionService` | 有发无收 ⚠️ —— 前端操作后主动重拉；旧 `reloadTree` 未订阅推送 | ⚠️ |
| `encryption:changed` | `app/services/encryption_service.py::EncryptionService`（setup / unlock / lock / 单篇加解密） | 前端刷新加密状态与锁定态编辑器 | ✅ |
| `trash:changed` | `TrashService.restore` / `purge` / `empty`；`AttachmentTrash.attachment_restore` / `attachment_purge` | 未接 —— 前端不订阅推送，靠每次打开回收站重拉列表 | ⚠️ |
| `attachments:changed` | `app/services/attachment_maintenance.py::AttachmentMaintenance`（仅 `apply()` 应用提案后有更新时；`rebuild()` 只重写索引、不推送）/ `app/services/attachment_ops.py::AttachmentOps`（写操作；`_commit` 里 persist → rebuild 之后由它 emit）/ `app/services/attachment_refs.py::AttachmentRefs`（加/摘引用）/ `app/services/attachment_trash.py::AttachmentTrash`（回收站恢复/彻底删）/ `app/services/attachment_dir_sync.py::AttachmentDirSync`（节点写路径的目录同步） | `web/js/app-bind.js::bindAttachmentEvents` → 树 `📎N` 徽标 + 附件左栏重拉 | ✅ |
| `references:changed` | `app/services/reference_service.py::ReferenceService`（add_reference / remove_reference） | 未接 —— 前端在操作后主动 `graphview.invalidate()` / 重拉反链，不订阅推送 | ⚠️ |
| `sync:applied` | `app/services/sync_service.py::SyncService.apply_snapshot`（本机同步写入或收到对端 `/apply`） | `web/js/components/settings-sync.js` → toast + `flushEditor` + `refreshAfterSync` / `reloadLibrary` + 刷新面板；`settings-sync-auto.js` → 记录触发来源 | ✅ |
| `agent:changed` | `app/services/ingest_service.py::IngestService`（外部 `upsert` / `delete_node` 成功后） | `web/js/app-bind.js::bindAgentEvents` → 清正文缓存、重拉树 / 统计 / 附件计数；当前这篇被改且无草稿时 `editView.reload()`，有草稿只 toast | ✅ |

---

## §八 配置与常量

全部在 `app/config.py::CONFIG`，新增项必须同步本表。

路径类环境变量覆盖（`app/config.py` 顶层读取）：`GARDEN_HOME`（可写根：data / logs / backups）、`GARDEN_DATA_DIR`、`GARDEN_LEGACY_DATA_DIR`、`GARDEN_ATTACHMENTS_DIR`、`GARDEN_WEB_DIR`（前端静态目录；安卓嵌入版把 `web/` 解压到应用目录后经它指过来）。`WEB_DIR` 默认仓库内 `web/`。

| 键 | 默认值 | 说明 |
|---|---|---|
| `data_dir` | `garden_v2/data` | 运行时数据目录 |
| `export_dir` | `garden_v2/exports` | 系统「选择导出位置」的初始目录（用户副本不是库数据；`/exports/` 已进 `.gitignore`，每次导出仍可改选） |
| `garden_json` / `contents_json` | `garden.json` / `node_contents.json` | `garden.json` 是树与设置；`contents_json` 只是旧格式迁移 / 备份交换路径，正文真身在 `contents/` |
| `ui_state_json` | `ui_state.json` | 纯界面偏好，可随时重建 |
| `legacy_data_dir` | `C:\数字花园\digital_garden\data` | 旧数据来源（只读，首次拷副本） |
| `backup_keep` | 10 | `.bak` 保留份数 |
| `history_dir` | `node_history` | 节点内容历史目录（`data_dir` 下），不在备份白名单里、不产生 `.bak` |
| `history_min_chars` | 50 | 累计改动字符阈值（0–500，0 = 关闭门控退回 v1 行为）；可在设置 → 数据与备份里调 |
| `history_keep` | 20 | 每节点保留版本数（5–100），可在设置里调 |
| `history_keep_days` | 30 | 超过该天数的历史版本在轮转时清掉（当前不开放设置） |
| `attachments_dir` | `legacy_data_dir/attachments` | 附件根目录（暂留 legacy，只读引用）。详见 [附件系统](docs/04-模块手册/附件系统.md) §二 |
| `attachments_index_json` | `attachments.index.json` | 派生投影索引，可删可重建，绝不进 `garden.json`。详见 [附件系统](docs/04-模块手册/附件系统.md) §二 |
| `trash_scan_json` | `recycle_scan.json` | 系统回收站的扫描缓存（读过的 `$I` 不再重读）。可丢：坏了 / 删了下次全量重建。位置在 `data_dir` 下，不写 legacy 目录 |
| `trash_state_json` | `trash_restored.json` | 「已还原但条目被安全软件锁着清不掉」的 `$I` 清单，列表据此跳过。可丢：丢了那几条会重新出现一次 |
| `attachment_archive_dir` | `.trash` | 删除节点时附件目录的归档子目录。详见 [附件系统](docs/04-模块手册/附件系统.md) §五 |
| `attachment_dup_suffix` | `({n})` | 同名节点建目录时追加的后缀。详见 [附件系统](docs/04-模块手册/附件系统.md) §三 |
| `attachment_open_deny_suffixes` | exe/bat/cmd/ps1/lnk/scr/msi/vbs/js/wsf | 打开·定位的后缀闸门。详见 [附件系统](docs/04-模块手册/附件系统.md) §四 |
| `attachment_open_gap` | 2.0 | 同一附件两次打开的最小间隔（秒）。详见 [附件系统](docs/04-模块手册/附件系统.md) §四 |
| `attachment_max_preview` | 6 | 正文概览最多展示几张缩略图。详见 [附件系统](docs/04-模块手册/附件系统.md) §九 |
| `attachment_thumb_dir` | `cache/thumbs` | 列表缩略图缓存目录（`data_dir` 下）。详见 [附件系统](docs/04-模块手册/附件系统.md) §九 |
| `attachment_thumb_widths` | `(96, 320)` | 缩略图宽度白名单。详见 [附件系统](docs/04-模块手册/附件系统.md) §九 |
| `attachment_thumb_quality` | 82 | 缩略图 JPEG 质量。详见 [附件系统](docs/04-模块手册/附件系统.md) §九 |
| `attachment_thumb_max_files` | 3000 | 缩略图缓存份数上限，超出按 mtime 淘汰最旧（约 40MB）。详见 [附件系统](docs/04-模块手册/附件系统.md) §九 |
| `compress_dir` | `compressed` | 附件压缩副本目录（`data_dir` 下），与只读的 legacy 附件目录隔离；不改原件与索引。详见 [拓展工具与统计](docs/04-模块手册/拓展工具与统计.md) §二 |
| `upload_temp_prefix` / `upload_temp_suffix` | `dg-upload-` / `.part` | 拖拽上传临时文件的身份标识；服务侧 `app/data/attachment_paths.py::upload_temp` 只放行系统临时目录 + 该前缀。详见 [附件系统](docs/04-模块手册/附件系统.md) §七 |
| `autosave_delay_ms` | 800 | 编辑防抖 |
| `window.*` | 1280×820，最小 900×600 | 窗口 |
| `window.corner` | `{"x": 22, "y": 14}` | 窗口圆角（CSS px，椭圆角）。原按 `.topbar` padding 8/16 + logo 22px 圆角 6px 推得圆心 (22,14)；logo 已于 2026-11-14 改为 24px 带底板图标，rx/ry 沿用未重算（弧线不切图标），推导见 `app/platform/win_shape.py` 头注。物理像素由 `NativeHost.apply_corner` 按 DPI 缩放后交给 `win_shape`；最大化时自动清掉。设 0 恢复直角 |
| `http.host` / `http.port` | `127.0.0.1` / `0` | 0 = 系统分配空闲端口 |
| `log_level` / `log_dir` | `INFO` / `logs/` | 日志 |
| `search_snippet_len` | 80 | 搜索片段长度 |
| `recent_limit` | 20 | 最近访问的库里上限 |
| `recent_write_gap` | 60 | 最近访问的最小写盘间隔（秒） |
| `trash_snippet_len` | 200 | 回收站列表的正文摘要长度 |
| `trash_detail_max` | 20000 | 回收站详情正文上限 |
| `trash_path_max` | 3 | 回收站原位置最多显示几层，超出折首部 |
| `encryption_kdf_iterations` | 600000 | PBKDF2-HMAC-SHA256 迭代次数。详见 [登录门禁](docs/04-模块手册/登录门禁.md) §八 |
| `encryption_min_password` | 6 | 主密码最短长度。详见 [登录门禁](docs/04-模块手册/登录门禁.md) §八 |
| `emotion_order` | 正面 / 中性 / 负面 | 情绪子类固定排序 |
| `wander_json` | `wander_config.json` | 漫游范围与历史文件。详见 [漫游](docs/04-模块手册/漫游.md) §五 |
| `wander_history` | 10 | 最近漫游不重复的篇数窗口。详见 [漫游](docs/04-模块手册/漫游.md) §五 |
| `wander_scope_rows` | 50 | 范围页最多列出的已选起点数。详见 [漫游](docs/04-模块手册/漫游.md) §五 |
| `quick_note_json` | `quick_note.json` | 快捷记录模板所在文件（`data_dir` 下）；独立成文件，改模板不触发整库原子写 |
| `quick_note_inbox_id` | 650 | 默认收件箱（草稿箱）节点 id；失效时提交落根目录并回 `fallback` |
| `quick_note_title_len` | 48 | 「记一条」时从正文派生标题的最大长度（超出截断加省略号） |
| `quick_note_name_len` | 40 | 设置页里模板名称的最大长度 |
| `window.start_x` / `window.start_y` | 80 / 40 | 原生宿主窗口初始位置（逻辑像素；Tk geometry 用物理像素，代码里 × DPI） |
| `window.loading_background` | `#2B2B2B` | 原生宿主首帧/销毁瞬间露出的表面色：Tk 根窗底色 + WebView2 `DefaultBackgroundColor`（白底会闪） |
| `backups_dir` | `<仓库根>/backups` | 手动备份落点（含真实笔记，已 `.gitignore`）。详见 [备份与还原](docs/04-模块手册/备份与还原.md) §四 |
| `restore_dir` | `<仓库根>/restore` | 全量 / 增量还原的落点，不覆盖现用库。详见 [备份与还原](docs/04-模块手册/备份与还原.md) §五 |
| `backup_keep_manual` | 20 | 手动备份保留份数。详见 [备份与还原](docs/04-模块手册/备份与还原.md) §四 |
| `backup_keep_full` | 2 | 全量备份保留份数。详见 [备份与还原](docs/04-模块手册/备份与还原.md) §四 |
| `backup_keep_incr` | 10 | 增量备份保留份数。详见 [备份与还原](docs/04-模块手册/备份与还原.md) §四 |
| `browser.home_url` | `about:blank` | 空地址的兜底目标。详见 [内置浏览器](docs/04-模块手册/内置浏览器.md) §五 |
| `browser.search_url` | `https://www.bing.com/search?q=` | 搜索词跳转地址。详见 [内置浏览器](docs/04-模块手册/内置浏览器.md) §五 |
| `ai_config_json` | `ai_config.json` | 园丁模型配置（base_url / model / api_key），含密钥故**不进备份** |
| `ai_chat_jsonl` | `ai_chat.jsonl` | 园丁对话流水（JSONL 追加），属缓存，可随时清空 |
| `ai_plans_json` | `ai_plans.json` | 园丁计划 + 撤销快照；撤销必须跨重启存活，所以独立落盘 |
| `ai_default_base_url` / `ai_default_model` | `https://api.deepseek.com/v1` / `deepseek-chat` | 未配置时的兜底；接口走 OpenAI 兼容 `/chat/completions` + `tools` |
| `ai_timeout` / `ai_max_rounds` | 120 / 10 | 单次模型调用超时（秒）/ 工具循环轮数上限（复杂任务需要多轮检索与校验） |
| `ai_max_ops` | 60 | 单个计划最多多少条变更（`sanitize_ops` 截断） |
| `ai_note_read_chars` / `ai_tool_result_chars` | 5000 / 8000 | 单篇正文喂给模型的字符上限 / 单个工具结果回灌上限（超长包成合法 JSON） |
| `ai_history_messages` / `ai_history_limit` | 30 / 120 | 每次请求带上的历史消息条数 / 会话面板一次读多少条 |
| `ai_plan_keep` / `ai_plan_keep_days` | 20 / 7 | 保留最近多少个计划（可撤销）/ 计划与撤销快照的保留天数 |
| `ai_scope_max_ids` / `ai_job_keep` | 200 / 30 | 自定义范围最多选几个根 / 内存里保留多少个后台任务 |

| `agent_enabled` | `true` | 外部 agent 接口（`/agent/*`）总开关；关掉后整条路按 404 处理，与没实现一样 |
| `agent_token_json` | `agent_token.json` | 口令文件（`data_dir` 下），首次启动自动生成；删掉会在下次启动重建，旧口令立即失效 |
| `agent_max_body_bytes` | 8MB | `/agent/*` 请求体上限，超限读完即断连接再回 413 |
| `agent_note_max_title` / `agent_note_max_body` | 200 / 200000 | 外部写入的单篇标题与正文字数上限（超了报错要求拆篇，不静默截断） |
| `agent_tag_max_count` | 20 | 单次写入最多接受的标签数，超出部分丢弃（逐个过 `clean_tag`） |
| `agent_audit_jsonl` | `agent_audit.jsonl` | 外部写入 / 删除流水（`data_dir` 下），只记写不记读，保留 200 条；不进备份 |
| `settings.agent` | `{scopes:[],allow_overwrite:false,allow_delete:false}` | 外部 Agent 的持久范围（`garden.json` 设置层，不是顶层键）：`scopes` 为空即全拒绝，`write` 自动含 `read`，范围根整棵子树生效；两个开关默认关。管理器 `设置 → 功能区 → 外部接入` 读写它。**`agent_enabled` 仍是静态默认值，没有 UI 总开关**——进程活着接口才可用，关窗退出即停 |

> 登录门禁的常量**不进本表**：默认口令 `123456`、壁纸最长边 1920 / JPEG 质量 85、无 Pillow 时的
> 原图上限 6MB（编码后 8MB 字符）全部定义在 `app/services/auth_service.py` 顶部，属该模块内部契约，
> 目前没有第二个模块要读。口令与壁纸的文件来源见 §五「garden.json 顶层保留键」。

---

## §九 计数口径与自检

**唯一判定工具**：`python tools/map_check.py`（体量 / 依赖 / 漂移 / 锚点 / 日志索引 / 符号提及 / 禁区）。
本节的体量、依赖、漂移、锚点与禁区实测值一律以该脚本输出为准，文档里不写死任何动态数字（C2）。

**两条新增的自检口径（2026-12-18）**：
- `[日志]`：`docs/05-施工日志/*.md` 每一篇都必须出现在同目录 `README.md` 的索引表里，漏一篇即 FAIL（防反向漏索引）。
- `[符号]`：每个源文件（`app/**/*.py`、`web/js/**/*.js`、`main.py`、`tests/*.py`）的顶层公开函数 / 类，至少要在文档（本图 / `docs/` / 根说明）里出现过一次；未提及只报 WARN，不阻断——用来提示「加了符号但一个字没写」，防语义债。

**测试分快慢两组跑**：`python tools/run_tests.py`（快组，实测 2600+ 用例、约 60 秒出结论）；
`--gui` 只跑很慢那几个，`--all` 全跑，`tests.test_xxx` 跑指定模块，`--list` 看分组。
分组是按**逐个文件计时**定的（用一次性探针 `tools/_test_probe.py` 量一轮，`tools/_*` 不入库、按需重建），不按名字猜——
实测 `native_host`、`webview_*` 这些「看着像要真窗口」的只要 1 秒级；现在剩下的慢用例只有
`media_compress` / `media_jobs`（真媒体子进程），整组一分钟出头。
直接 `python -m unittest discover -s tests` 会把这几个拖进来，别拿它当日常门禁。

**`attachment_trash` 已经不再慢**（2026-12-11）：原用例真的往系统回收站扔文件再枚举，
本机回收站有十几万条、一次枚举十秒级，跑一轮八分钟且会被 `WinError 5` 打断。现在业务链路走
`tests/test_attachment_trash.py::FakeBin`（内存版回收站，毫秒级），Windows 那一层单留
`RealBinSmoke` 一条，默认跳过——要验真机路径：`GARDEN_SLOW_TESTS=1 python -m unittest tests.test_attachment_trash`。
同一批还给 `AttachmentTrash.list_entries` 的缓存从 3 秒放到 120 秒（`CACHE_TTL`，本服务写操作会立刻失效），
并让还原 / 彻底删除复用刚扫到的那一条，不再二次全扫——用户点「附件回收站」的十秒卡顿就是这么来的。
次年 12-12 又查到「复用那一条」并不够：缓存一过期就得重扫，而重扫要逐个读 8.9 万个 `$I`（20 秒）。
现在读出来的结果本身也落了盘（`app/data/recycle_scan_cache.py`），二次打开只 `scandir` 一遍名字 + 解析 2.2 MB，
1 秒级；`data/recycle_scan.json` 可随时删，删了下次全量重建。

**安全软件锁回收站时的退路**（2026-12-11 真机冒烟发现）：装了卡巴斯基的机器上，它的「回收站保护」
会拦掉一切对 `$Recycle.Bin` 内部文件的 move / unlink（`app/data/recycle_bin.py::restore` 和
`::purge` 全部 `WinError 5`），只放行读；`SHFileOperationW` 与 `IFileOperation` 还会**假报成功**
（返回 0、文件不动）。所以 `restore` 搬不动时退化成 `copy2` 并返 `residue=True`，业务层
（`app/services/attachment_trash.py::restore`）把这些 key 记进 `data/trash_restored.json`，
列表跳过、回收站里真没了以后自动修剪。`purge` 在这类机器上必然失败，原因里提示「去资源管理器清空」。

**图谱交互的回归**：`python tools/smoke_graph.py`（`--start` 服务没起时自己起，`--shots` 留图到 `logs/smoke/`）。
起 headless Edge 走「打开图谱 → 键盘缩放 → 聚焦 → Esc 退回 → 搜索选中」五条，逐条打印实际值与期望，失败返回 1。
改过任何 `web/js/components/graph*`、`web/js/views/graph.js` 或 `web/css/graph.css` 后先跑它，再跑 `map_check`——
聚焦视图那两次「节点挤一角、长线射出屏幕」都是纸面看不出来、只有真浏览器才现形的。
它复用 `tools/cdp_shot.py` 的 CDP 客户端与 target 发现，跑完自己关浏览器。

**logs 目录约定**：根下只放正在用的运行日志（`garden.log` / `garden.log.1` / `crash.log`）。
其余按主题分目录：`logs/graph/` 图谱验证图、`logs/smoke/` 冒烟留图、`logs/_shots/`、`logs/verify/`、`logs/_enc_verify/`、`logs/tabpill/`；
一次性探针截图与旧记录一律进 `logs/_archive/<YYYY-MM>/`（按月份分袋，只移动不删除）。
`cdp_shot.py` 的 `shot graph/xxx.png` 写的就是 `logs/graph/`。

**附件打不开时的两把探针**（都在 tools/，只读、不碰 data/）：
`attachments_audit.py` 查「记录 ↔ 文件」对不上（路径漂移 / 丢失 / 同名多义）；
`attachment_readcheck.py` 查「文件在、但 open 被拒」——NTFS ACL 被改过的文件
`exists/stat/is_file` 全都正常，只有真读才报 PermissionError，页面表现是破图 +
点了没反应，只能靠它一条条试读出来。

查出不可读后的修法：`attachment_fix_read.py --apply`（只改 ACL 不动内容）。
不给可直接粘贴的 `takeown`/`icacls` 单行命令，是踩过的坑：`/f`、`/grant` 在
Git Bash / MSYS 里会被当成路径改写（`/f`→`F:/`、`/grant`→`.../PortableGit/grant`），
报「无效参数」；而管理员**账户**的终端在 UAC 过滤令牌后仍会报
「当前登录的用户没有系统管理权限」——两种错都不指向真正的权限问题。
该工具用参数列表直接 CreateProcess（不经 shell），非管理员时自己 ShellExecute
`runas` 提权，逐条回显 takeown / icacls 的原始输出与修复后试读结果。

| 指标 | 建议值（WARN） | 硬红线（FAIL） |
|---|---|---|
| 单文件行数 | > 200 | **> 400**（业务逻辑）；声明/规格表 **> 500**，测试 **> 600** |
| 单函数行数 | > 30 | **> 50** |
| 编排函数行数 | > 25 | **> 30** |
| 单函数参数 | > 4 | **> 5** |
| 嵌套层级 | > 2 | **> 3** |
| 圈复杂度 | > 8 | **> 10** |
| 同行多语句 | 一行 ≥ 2 条语句 | 不设（先只 WARN） |

文件行数按角色分档，只调 FAIL、WARN 恒 200：起因是八个文件长期挤在 299–300，
闸门在塑形代码（`import` 收成一行、整行替换塞逻辑）而不是测量代码。A 类（纯声明 /
规格表）的豁免清单集中在 `tools/map_check.py` 的 `DECLARATION_FILES`，每条必须写明理由；
拿不准的角色按 B 类（业务逻辑）处理，更严的一侧兜底。**禁止靠压缩行数过关**：
同一行出现 ≥2 条语句（`;` 分隔或同行堆叠）会被 `[体量-压缩]` 报出（先只 WARN）；
判据用 AST 的 `lineno`，单行复合语句（`for i in x: pass` / `def f(): return 1`）不算。

**两条防静默要求**：① 未登记的 `kind` 直接 fatal，杜绝"计入 fails 却不打印"；② 范围类检查超界一律 FAIL，杜绝 vacuous pass。

**入口清单文件的行数口径**：`web/index.html` 是资源标签的装载清单（样式 + 脚本体），
行数随「模块数量」线性长，跟「单文件塞了多少逻辑」不是一回事；而拆它要动的恰好是两件不能动的事——
① 登录门禁必须是**静态 HTML**（等脚本建 DOM 会闪一下，`autofocus` 也抢不到焦点，注释写在文件里「约 3 秒差在这里」）；
② 全部 `<script>` 必须保持**同步顺序**（`tools/_load_order.js` 就是按这个文件的真实顺序逐个跑的）。
所以只对**这一个文件**按「有效行」判体量：剔除以 `<link>` / `<script>` 开头的单行标签行，注释与空行照算
（当前总行数与有效行数由 `python tools/map_check.py` 的 `[体量]` 段每次打印，本文不写死）。白名单 `MANIFEST_FILES`（在 `tools/map_check.py` 里）按完整路径精确匹配——
另存一个同名结构的文件照样判红线（按总行数判定超过 400 行阈值，具体行数见 `[体量]` 段）；条目改名或移走时打印「口径已不再命中」，
该文件同时退回总行数判定，不会静默豁免。豁免内容每次运行都打进 `[体量]` 段，不藏在 WARN 明细里。

**锚点校验作用域**：✅/🚧 模块的锚点必须真实存在；📋 模块跳过并计入 `skipped`。
**漂移口径**：📋 模块的文件尚不存在 → 计"待建"，不算失效；`__init__.py` 不要求登记。

---

## §十 禁区与约束

| # | 禁区 | 判定 |
|---|---|---|
| 1 | `core`/`data` import 上层；`services` import `api` | FAIL |
| 2 | service 之间相互 import | FAIL |
| 3 | 业务层持有窗口 / DOM 引用 | FAIL |
| 4 | 硬编码路径（`app/config.py` 是唯一豁免处） | FAIL |
| 5 | `print()` 调试残留 | FAIL |
| 6 | 散落 `except: pass` | FAIL |
| 7 | 无语义文件名 `utils.py` / `helpers.py` / `common.py` / `misc.py` | FAIL |
| 8 | 单文件超角色红线（业务 400 / 声明 500 / 测试 600）、单函数 > 50 行 | FAIL |
| 9 | 文档写行号、写动态计数 | review 打回 |
| 10 | 绕过 Repository 直接读写 JSON | FAIL |
| 11 | **用节点 `type` 决定行为**（能否展开 / 能否写正文 / 能否当移动目标） | review 打回（2026-10-28 统一节点后立；checker 暂未自动扫，人工把关） |
| 12 | **叠层弹层不消费 Esc**（一次 Esc 关掉两层） | review 打回（弹层捕获阶段 `preventDefault + stopPropagation`；下层用 `G.ctxmenuDialog.isOpen()` 让位） |
| 13 | **另写一套「选文件夹」列表**（不调 `G.ctxmenuMove.openTarget`） | review 打回（入口只加选项，不复制列表） |

---

## §十一 施工状态

| 阶段 | 内容 | 状态 |
|---|---|---|
| 文档体系 | PROJECT_MAP + 分块规范 + 手册 + checker | ✅ |
| **P0 骨架** | 配置 / 日志 / 错误 / 事件 / core / data / platform / 窗口 + 前端骨架 | ✅ |
| **P1 方案 A** | 进入式树导航 + 面包屑、正文读写、编辑/预览 + 位置同步、自动保存、全局搜索、标签三级树多选筛选 | ✅ |
| **P1.5 UI 对齐** | 停止自造排版，改为按 `重构demo/demo.html` 逐块移植：顶栏 tabs / 侧栏图标轨道 / 悬停预览 / 右栏大纲 / 欢迎页统计 | ✅ |
| **P1.6 窗口外壳** | frameless 自绘边框（`--window` 模式）：顶栏拖动 + 八向边缘缩放 + 最小化/最大化/关闭；窗口尺寸夹进工作区 | ✅ |
| **P2 增强** | 附件（ID 寻址）、回收站 UI、引用/反链、设置面板、大纲 | ✅ |
| **知识图谱** | 父子 + 双链 + 断链幽灵节点装配、d3 力导向画布、详情/图例/搜索定位、双击回笔记、进入缓存复用、画布与节点右键菜单 | ✅ |
| **内置浏览器** | 顶栏第三个 tab：同窗口两层 WebView2（原生宿主 + 覆盖层），地址栏 / 前进后退 / 起始页 / 单实例唤醒 | ✅（仅 `--window` / `--native`；Edge 模式只有提示） |
| **登录门禁** | 同窗口覆盖层（不另起窗口）：壁纸 + 暗角 + 玻璃卡，口令校验在 Python，通过后摘 `data-locked` 露出应用；自绘最小化/关闭仅原生窗口可用 | ✅ |
| **P3 高级 · 园丁一阶段** | AI 助手（园丁）：9 个只读工具（含附件分布）、移动笔记/文件夹、移动附件、加/摘标签；逐条勾选确认、计划级撤销、DeepSeek 接入、右侧抽屉、会话分段、Markdown 链接、长列表收纳 | ✅ |
| **P3.1 园丁二期 · 编辑动作** | 改名笔记/文件夹、改名附件（保留扩展名、正文引用同步）、追加正文（任意节点，含文件夹）、把节点（笔记或文件夹）或整组附件引用到指定节点（原件与主归属不动、批量一次写完）；全部走计划确认 + 计划级撤销，撤销按名字 / 正文哈希 / 引用是否仍在预检；每轮对话注入最近计划执行回执（已执行 / 已撤销 / 失败 / 撤销中止） | ✅ |
| **隐私加密** | 整库主密码（PBKDF2-HMAC-SHA256 + Fernet）、单篇加解密、锁定态占位、备份随行 | ✅ |
| **随机漫游** | 范围（子树并集、丢已删 id）、候选过滤（正文走 `ContentRepo`、加密认 `is_encrypted`）、MRU 不重复、设置 → 功能区「试一下」/ 可选轨道 🎲 /「更多」菜单、设置 → 功能区 → 漫游范围管理 | ✅ |
| **快捷记录** | 输入优先面板：模板条（两击确认）、后端渲染骨架、目标位置复用右键「移动到…」选择器（仅文件夹、当前目标置灰、带搜索/折叠）、sessionStorage 草稿、Ctrl+Enter 提交后关闭 + toast；入口 = 设置 → 功能区「试一下」/ 可选轨道按钮 / Ctrl+Shift+N；模板管理收在 设置 → 功能区 → 快捷记录，模板目标与面板共用同一个选择器（首行默认收件箱） | ✅ |
| **节点内容历史** | 按节点 `data/node_history/<id>.jsonl` 存完整版本（不进备份、不产生 `.bak`）；门控 = 累计改动 ≥ `history_min_chars`（默认 50，可调，0 = 关闭）+ 有改动离开节点自动收口；首改补「编辑前」基线、sha256 去重；三栏面板（节点 / 版本 / 差异预览）+ 恢复前留档 + 二次确认；入口 = 树节点右键 / 编辑器内右键 / 「更多」里的全部历史浏览；设置 → 数据与备份里读数 + 阈值 / 保留数。加密节点跳过（密文不可比），且节点转加密时 `guard` 立刻抹掉加密前的明文历史 | ✅ |
| **意外情况预防（整库 `.bak` 恢复）** | 按秒盘点可恢复时点 → 取每个文件 ≤T 的最近一份 → 整包校验（结构 + 加密标记一致）→ 恢复前核心备份 → 原子覆盖节点 / 正文 / 漫游配置 → `store.load()`；坏快照、加密错配、伪造时点一律拒绝且不写盘；两栏面板二次确认，成功后报安全备份名并交用户刷新。与节点内容历史分列，附件 / AI 计划 / 界面设置不参与 | ✅ |
| **起始页与图标盘** | 独立文档 `web/start.html`（内置浏览器新标签页）：图片 / 视频壁纸 + 暗度模糊墨色 + 轮换与淘汰、12 列自由摆位图标盘（存 `x/y`、同格先到先得、不做交换）、三引擎搜索与聚焦沉浸、背景抽屉（预热 / 滑出摘模糊 / 拖动调序）、收藏树 3 层 24 字只收 http(s)、浏览历史 30 天 200 条 + adaptive 输入历史。收藏 / 历史 / 收藏至 / 插件管理**画在网页内部 shadow DOM**（原生 WebView2 压层会让网页消失） | ✅ |
| **音乐** | 曲库（id = 相对路径 sha1 前 16 位，换盘不失效）+ 歌单 + 收藏歌单；三级播放 engine（纯内核）→ player（Web Locks 选 leader + BroadcastChannel 同步）→ card（首页卡）；播放态持久化与 `softPause` 意图模型；音乐卡明暗配色跟随主题；桌宠「音乐」花瓣与按需能力注入 | ✅ |
| **白板** | `.canvas` 卡片与连线、缩放吸附、两栏引用、改名 / 移动补链、图谱里的白板节点与返回；读写口径在 `app/core/canvas_ref.py` / `canvas_paths.py`，详见 [附件系统](docs/04-模块手册/附件系统.md) | ✅ |
| **附件压缩** | 拓展工具面板入口：图片 / 视频按门槛筛选、ffmpeg CRF18 压副本落 `data/compressed/`、替换开关下原子换原件并可回滚、已压台账防重复、后台任务与增量扫描 | ✅ |
| **知识库统计** | 字数 / 时间 / 层级 / 形态分档 / 静置条目 / 累计字数曲线（读 `data/` 独立仓库的每日快照）；三份数据文件 + 仓库 HEAD 的 mtime 做进程内缓存 | ✅ |
| **正文分片存储** | `contents/` 一篇一个文件 + 可重建索引，旧 `node_contents.json` 降级为迁移 / 备份交换格式 | ✅ |
| **文档补页（2026-12-11）** | 新增 [桌宠](docs/04-模块手册/桌宠.md) / [起始页与图标盘](docs/04-模块手册/起始页与图标盘.md) / [音乐](docs/04-模块手册/音乐.md) 三本入库手册：补的是「有代码、有 §三 长条目、但 `docs/` 没有入口」的窟窿；`项目记录/` 里的原始取证手册不入库，长期结论回写 `docs/` | ✅ |
| **回收站与翻译修复（2026-12-11）** | 回收站：`purge` 退避重试、枚举只扫相关盘、`CACHE_TTL` 3→120 秒、还原 / 彻底删除复用刚扫到的条目；真机冒烟发现卡巴斯基锁回收站，`restore` 改为 copy 回退 + 已还原清单（`data/trash_restored.json`）；测试拆 `FakeBin`（业务，毫秒级）与 `RealBinSmoke`（真机，默认跳过）。翻译：冷却三轮递增、第四轮起本次会话停用，两处 `CERT_NONE` 去掉。备份：还原目录只留最近一份。详见 [日志](docs/05-施工日志/2026-12-11-回收站翻译与备份清理.md) | ✅ |
| **回收站枚举提速与按钮反馈（2026-12-12）** | 枚举本身 27.8 秒 → 首次 19.8–21.5 秒 / 之后 0.88–1.19 秒：`find` 改按 `$I` 名直接取（3.7 ms，原来先全扫再线性查）、`$R` 存在性用 `scandir` 名字集合判（省 19.8 秒 `stat`）、`$I` 8 线程并行（杀软把 open 串行化了，超 8 线程无收益）、新增 `recycle_scan_cache` 分堆缓存（`items` + `skip`，2.2 MB；全存大表要解析 18.5 MB，二次打开仍 4.8 秒）。前端 `web/js/ui.js::busyScope`：恢复 / 删除 / 清空按钮在操作期间显示「恢复中… / 删除中…」并锁住这一片按钮，不再点完毫无反馈。另修：`AttachmentTrash` 的两份旁路状态从 legacy 附件目录改落本程序 `data/`。验收：全量 2800 例、`tools/_trash_busy_probe.py` 18 项、真机服务层 917 ms / 0 ms。详见 [日志](docs/05-施工日志/2026-12-12-回收站枚举提速与按钮反馈.md) | ✅ |
| **外部 agent 写入接口（2026-12-14）** | `POST /agent/*`：口令（`data/agent_token.json`，头 `X-Garden-Token`）+ 白名单（`agent_ping` / `agent_tree` / `nodes_get` / `attachments_of` / `trash_list` / `notes_upsert` / `notes_attach` / `notes_delete` / `notes_detach`）+ **`settings.agent` 范围**（空范围全拒绝、范围根整棵子树、覆盖/删除默认关、范围根禁删）。写路径全走 `NodeService` / `AttachmentOps`（判重、分片落盘、正文历史、事件广播、附件投影一致），`reuse` 显式且允许覆盖才改写，写正文失败补偿软删；认路走 `agent_tree`（按层取、可按路径定位），无参回范围合成根、节点带 `writable`。**删除**只到回收站为止：`notes_delete` 软删整棵子树（`dry_run` 先报 `removed_count`）、`notes_detach` 删附件（文件进系统回收站、引用一并清），彻底删 / 清空 / 批量一律不开放；`trash_list` 只读复核并按范围过滤。管理器在 `设置 → 功能区 → 外部接入`，与园丁范围/屏蔽名单独立。配 `tools/garden_cli.py`（9 命令）与 `tools/GARDEN_AGENT.md`（提示词契约）。详见 [外部agent接口](docs/04-模块手册/外部agent接口.md) | ✅ |
| **P4 打磨** | 桌宠（大肥鱼）：人格 / 闲聊 / 吩咐 / 动作链 / 气泡，多轮验收通过；移动端未排期 | 桌宠 ✅ / 移动端 📋 |
| **移动端 M1 · 嵌入入口（2026-12-19）** | 安卓路线起步（WebView 薄壳 + 内嵌 CPython）：`app/mobile_entry.py` 提供不给窗口的启动链（`start` / `stop` / `selftest` / `main`），桌面可用 `python -m app.mobile_entry --home <临时目录> --selftest` 自检（首页 200 + `nodes_get_tree` 信封 ok）；`app/config.py` 增 `GARDEN_WEB_DIR` 覆盖；`app/platform/folder_picker.py` 无 `wintypes` 的平台仍可导入；`tests/test_mobile_entry.py` 2 例。安卓壳（Chaquopy + WebView）脚手架在 `android/`，2026-12-20 已在 D 盘命令行工具链实编出 APK 并在 BlueStacks 跑通冷启动 / 登录 / 建笔记 / 杀进程重开，步骤见 `android/README.md` | ✅ |
| **移动端 M2 · 手机端外壳（2026-12-20）** | `app/mobile_entry.py::start` 返回的页面地址带 `?host=mobile`；`web/js/boot-theme.js` 首帧给 `<html>` 挂 `data-host="mobile"`；新增 `web/css/mobile.css`（全部规则挂 `html[data-host="mobile"]`：顶栏收窄、侧栏变左侧抽屉 + 遮罩、底部导航、主区铺满、设置面板全屏且导航横向、登录卡适配、桌宠 / 音乐卡 / 右栏 / 标签下拉 / AI / 拓展工具藏掉）与 `web/js/mobile.js`（底部导航 目录/笔记/新建/图谱/设置、抽屉开合与点节点/动作自动收起、`handleBack` 返回键先收抽屉与设置、`settingsAllowed` 藏桌宠/快捷键/登录页、`featureAllowed` 藏附件/AI/外部接入）；`web/js/features.js` 与 `web/js/components/settings.js` 接手机端过滤；`web/js/components/hovercard.js` 手机端不显示悬停卡；`MainActivity.kt::onBackPressed` 先问 `Garden.mobile.handleBack`；`tests/test_mobile_shell.js` 5 例（Node + 最小假 DOM）。BlueStacks 720×1520 竖屏实测：单栏首页 / 抽屉侧栏 / 搜索下拉 / 新建并编辑保存 / 杀进程重开两篇笔记都在。**数据目录共享化 + 触控微调（同日追加）**：`MainActivity.kt::resolveHome` 数据根优先外部共享目录 `Documents/Hortus`（`AndroidManifest.xml` 声明 `WRITE/READ_EXTERNAL_STORAGE`（maxSdk 29）+ `MANAGE_EXTERNAL_STORAGE` + `requestLegacyExternalStorage`；Android 6–10 启动时申请一次运行时权限、拒绝也回退私有目录，Android 11+ 需用户给「所有文件访问」否则回退；首次启用共享目录时 `migrateTo` 把私有旧库整棵拷过去；WebView 禁缩放 / overscroll）；`web/css/mobile.css` 加触控与字号微调（40–46px 点击区、欢迎页两格主按钮铺满、星标 / 编辑预览切换放大、设置与 .ctxdlg 弹窗字号与内边距、树行 44px、底栏图标 22px、`#navBack[hidden]` 守卫），`web/index.html` viewport 加 `viewport-fit=cover`；`tests/test_mobile_shell.js` 6 例。BlueStacks 竖屏实测：权限授予后日志 `home: /storage/emulated/0/Documents/Hortus` + `migrated private home -> shared`，旧库两篇迁移进共享目录，编辑正文写入 `Documents/Hortus/data/node_contents.json`，重装 + 杀进程重开仍在 | ✅ |
| **移动端 M3 · 园丁手机端启用（2026-12-20）** | `web/js/mobile.js`：`HIDE_FEATURES` 去掉 `ai`（附件 / 外部接入仍藏），`handleBack` 先关园丁抽屉（`G.gardener.close`）再关设置；`web/css/mobile.css`：放开顶栏 `#aiBtn`、园丁抽屉手机端满屏（`.gd` 宽 100vw 去左边框 + 底部安全区）、头部图标 40px / 标题 16px / 输入区 16px 与 44px 高 / 工具栏按钮 38px / 模型设置表单输入 16px 44px 高、按钮 40px、选择节点按钮 36px、「能力」弹层改 `position:fixed` 贴屏幕左右 12px（桌面 `right:0` 向左伸出 352px 在窄屏会挤出左边界被裁）、范围菜单 width auto；`tests/test_mobile_shell.js` 更新口径（`ai` 放行、返回键园丁优先）仍 6 例。BlueStacks 720×1520 实测：顶栏叶子按钮打开园丁（`rect=[0,0,480,990]`，状态行 `deepseek-chat · 未配置密钥`），点 ⚙ 打开模型设置（输入框 44px / 16px、取消保存 40px），填 Key 保存后状态变 `deepseek-chat · 云端已配置` 且写入 `Documents/Hortus/data/ai_config.json`；能力弹层 `rect=[12,64,456,520]` 全在屏内、清单完整；返回键先关园丁进程不退；真实模型对话未测（无可用 Key / 模拟器外网不稳），API Key 仍随 `data/ai_config.json` 落在共享目录未接系统安全存储 | ✅ |

| **移动端 M4 · 剩余界面巡检与共享存储写盘修复（2026-12-20）** | 新增 `app/data/filecopy.py::copy_any`（`shutil.copy2` 在 Android 共享存储 `copystat` 报 EPERM 时退回 `shutil.copyfile`），替换 `app/data/attachment_files.py::copy_file` / `move_file`、`app/data/json_store.py::_guard_shrink` / `_snapshot`、`app/data/media_swap.py::stage`、`app/services/export_service.py::export_attachments` 的 copy2——修复新建白板 INTERNAL 报错与 `.bak` 快照每次写盘失败；新增 `web/css/mobile-panels.css`（每条规则挂 `html[data-host="mobile"]`，`web/index.html` 在 `mobile.css` 后引入）：历史版本面板 `.hp` 满屏 + `.hp-body` 上排两列下排整行预览、`.settings .btn` 40px / `.btn.sm` 38px、快捷记录 `.qn-*` 按钮与输入放大、白板 `.wb-rail` / `.wb-dock` / `.wb-tools` 按钮 40px；`web/css/whiteboard.css` 的 `.wb-tools` / `.wb-edge-tools` 改 `calc(var(--z-menu) - 1)`、`.wb-menu` 改 `var(--z-menu)`，修白板里开弹窗时卡片工具条浮在遮罩上；新增 `tests/test_filecopy.py`、`tests/test_mobile_shell.js` 加 mobile-panels 静态守卫、`tests/test_media_swap.py` 改 patch `ms.copy_any`。BlueStacks 720×1520 竖屏实测：共享目录下新建白板成功并存盘重开（`.canvas` 含节点）、日志不再有「快照失败」、历史版本 / 快捷记录 / 主题管理在屏内、白板弹窗层级正确；全量 pytest 3214 passed / 1 skipped、Node 84、`smoke_test` PASS、`map_check` 存量 FAIL 15 | ✅ |

| **移动端 M5 · 授权引导 / 切后台自动保存 / 包瘦身（2026-12-20）** | `android/app/src/main/java/com/hortus/mobile/MainActivity.kt`：Android 11+ 未给「所有文件访问」时弹引导（去授权跳系统页、回来 `onResume` 复查、可暂用私有目录）；`onPause` 调 `Garden.mobile.flush()`；`web/js/views/whiteboard.js`：1.5s 心跳自动存盘（连续失败只提示一回）；`web/js/mobile.js`：导出 `flush()`（白板 save + 编辑器 flush）并挂 `visibilitychange`/`pagehide`；`android/app/build.gradle.kts`：版本 0.2.0，`-PhortusAbi=<abi>` 单 ABI 构建 + `packaging.jniLibs.useLegacyPackaging = true` 压缩原生库，产物 `android/apk/hortus-0.2.0-arm64-v8a.apk` / `hortus-0.2.0-x86_64.apk`（各约 20 MB，原双 ABI 包约 46 MB，`/android/apk/` 已入 `.gitignore`）；`tests/test_mobile_shell.js` 加 flush 用例。BlueStacks 720×1520 实测：白板不离开 3s 内落盘、立刻按 Home 也落盘、杀进程重开 3 卡都在；编辑器打字后立刻按 Home 即保存；引导弹窗用临时强制分支在 API 28 验显示与两按钮后已还原；单 ABI 包只含对应 `lib/<abi>`；Node 85 例、`map_check` 存量 FAIL 15 | ✅ |

| **移动端 M6 · 检查更新（2026-12-20）** | `android/app/src/main/java/com/hortus/mobile/MainActivity.kt`：`NativeBridge` 注入 `window.HortusNative`（`versionName` / `versionCode` / `updateUrl` / `setUpdateUrl` 存 SharedPreferences / `checkUpdate` 后台拉 `latest.json` 比 `versionCode` / `openUrl` 只放行 http(s) 交系统浏览器），`fetchUpdate` 8s 超时 + 最多 3 次重定向 + 兼容 snake_case，结果经 `deliverUpdateResult` 调 `Garden.update.onResult(<JSON>)`；`android/app/build.gradle.kts`：版本 0.2.1（versionCode 3）、`buildConfig = true`、`-PhortusUpdateUrl` 写 `BuildConfig.UPDATE_URL`（默认空）；`network_security_config.xml` 放开明文（局域网 http 更新源）；新增 `web/js/components/update-check.js`（`G.update`：桌面无桥早退；手机端「关于」页挂「更新」组——地址输入框 change 即存、检查更新按钮、结果卡片 is-new/is-ok/is-info/is-error，有新版给「打开下载链接」+ 版本 / 大小 / 说明）；`settings-about.js` 应用版本读真值并调 `G.update.mount(host)`；`index.html` 引入脚本；`mobile-panels.css` 加 `.upd-*` 触控样式；`tests/test_mobile_shell.js` 加 4 例。BlueStacks 实测：空地址提示、有新版弹卡片并拉起 Chrome 下载页、已是最新、404 / 坏 JSON / 缺字段 / 连不上、杀进程重开地址仍在；产物 `android/apk/hortus-0.2.1-arm64-v8a.apk` / `hortus-0.2.1-x86_64.apk`；Node 89 例、pytest 3214 passed / 1 skipped、`map_check` 存量 FAIL 15 | ✅ |
| **移动端 M7 · 去登录锁 / 底栏四格 / 边缘跟手抽屉（2026-12-20）** | 用户真机 0.2.1 截图反馈三条：登录卡被裁、底栏「笔记」点了没反应且底栏被系统三键栏压住、侧栏是突兀长方形 → ① 去登录锁：`web/js/boot-theme.js` 在 `host=mobile` 首帧 `removeAttribute('data-locked')`，`web/js/components/login-gate.js` 手机端移除 `#loginGate` 后早退（不绑事件 / 不请求 auth），`web/css/mobile.css` 藏 `#loginGate`；② 系统栏：`activity_main.xml` 根布局 `id=root`，`MainActivity.kt` API 35+ 用 `OnApplyWindowInsetsListener` 按 `systemBars() or displayCutout()` 与 `ime()` 垫 `root` padding（Android 15 强制 edge-to-edge；API < 35 不动），`NativeBridge.setChromeColor(css, dark)` 设 `root` 底色并切状态栏 / 导航栏图标明暗，`web/js/mobile.js::syncChrome` 启动与 `MutationObserver` 监听 `data-theme` 上报；③ 底栏 5 → 4 格（目录 / ＋新建 / 图谱 / 设置；「笔记」＝`switchTab('edit')` 人已在编辑页故点了没反应，图谱页回笔记走 `#gvClose`），`mobile.css` `--mnav-h: 54px`、`:active` 反馈、新建图标缩小；④ 抽屉：`mobile.css` `--mdrawer-w: min(82vw,320px)`、圆角 `0 18px 18px 0` + 阴影 + `var(--panel)`、`.mdrawer-drag` 关过渡，顶部轨道横排（`.sidebar > .rail` row、隐藏 `.rail-hl` 与 `::before`、`.rbtn` 40×40、`.rbtn.active` 用 `--accent-soft`）、`.tb-brand` 40×40 可点开合；`mobile.js` 触摸手势：左缘 24px 右划跟手拉出（`sidebar.style.transform` 跟手指 + 遮罩 `opacity`）、松手过 32% 宽或速度 > 0.35px/ms 展开、抽屉面左划 28% 宽 / −0.35px/ms 收起、竖向让滚动、设置 / 园丁开着不抢、`touchcancel` 复原；⑤ 版本升 0.2.2（versionCode 4），产物 `android/apk/hortus-0.2.2-arm64-v8a.apk`（20,619,110 B）/ `hortus-0.2.2-x86_64.apk`（20,970,113 B）；`tests/test_mobile_shell.js` 假 DOM 补能力并新增/改动用例（Node 92 例）。BlueStacks 720×1520 实测：直达首页无登录卡、4 格底栏、左缘 swipe 开抽屉、CDP 触摸半途 `mdrawer-drag=true` / `translateX(-128px)` / `opacity=0.6`、松手展开清行内样式、抽屉面左划收起、点花朵开合、图谱 ↔ 笔记往返、设置可开；Android 15 真机 edge-to-edge 待在真机复验；`map_check` 存量 FAIL 15 | ✅ |
| **移动端 M8 · 园丁右侧半屏抽屉 / 底栏去设置 / 轨道去 AI 入口（2026-12-20）** | 用户真机 0.2.2 反馈：AI 入口不要放树状栏、园丁不要全屏要像桌面一样右侧滑出半屏、底栏去掉设置（右上角已有）、树状栏观感待讨论 → ① `web/js/mobile.js`：`HIDE_FEATURES` 加回 `ai`（`features.js` 过滤轨道与设置功能区的 AI 项，顶栏 `#aiBtn` 照常开园丁）；`build()` 底栏 4 → 3 格（目录 / ＋新建 / 图谱）；② `web/css/mobile.css`：根变量 `--gdrawer-w: min(76vw, 370px)`，`html[data-host="mobile"] .gd` 由 `100vw` 全屏改右侧半屏（宽 `var(--gdrawer-w)`、左缘 `border-radius: 18px 0 0 18px`、阴影、`.26s var(--ease-std)`、`overflow:hidden`），`.gd-scrim` 加深 `rgba(15,17,22,.34)`，`.gd-cap-pop` 改 `left:auto; right:12px; width:min(352px, calc(var(--gdrawer-w) - 24px))`；③ 版本 0.2.3（versionCode 5），产物 `android/apk/hortus-0.2.3-arm64-v8a.apk`（20,619,418 B）/ `hortus-0.2.3-x86_64.apk`（20,976,145 B）；④ `tests/test_mobile_shell.js` 改底栏 3 格 / `ai` 隐藏断言并补 css 守卫（Node 92 例）。BlueStacks 720×1520 实测：底栏 `目录/新建/图谱`、轨道只剩 `tree/recent/fav`、点叶子开园丁 `rect=[115,0,365,990]`、圆角 18px、遮罩 show、点遮罩关闭；树状栏美观第三条未动，回复给讨论稿待拍板；`map_check` 存量 FAIL 15 | ✅ |
| **移动端 M9 · App 内更新（2026-12-20）** | 用户真机 0.2.3 反馈「检查更新下载的是一个压缩包，能不能直接检测更新 + 直接更新覆盖重启」→ 新增 `android/app/src/main/java/com/hortus/mobile/UpdateInstaller.kt`（后台下载 latest.json 的 url 到 `filesDir/update/hortus-update.apk`，进度 / 校验包名·版本码·总长 / Android 8+ 未开「安装未知应用」先跳系统授权页、`onResume` 自动续弹安装器 / `ACTION_VIEW` + content:// + `FLAG_GRANT_READ_URI_PERMISSION` 调系统安装页）、`ApkProvider.kt`（只读 ContentProvider，不引 AndroidX）、`UpdateRestartReceiver.kt`（`MY_PACKAGE_REPLACED` 拉起 `MainActivity`）；`MainActivity.kt` 加 `installer`、`NativeBridge.downloadAndInstall`、`evalUpdate`（`onProgress` / `onInstallState`）、启动清残留安装包；`AndroidManifest.xml` 加 `REQUEST_INSTALL_PACKAGES` + provider + receiver；`web/js/components/update-check.js` 主按钮改「立即更新」+ 进度条 + 等待授权/安装器/重试/失败阶段提示 + 「用浏览器下载」兜底；`mobile-panels.css` 补 `.upd-alt` / `.upd-progress*`；版本 0.2.3 → 0.2.4（versionCode 6）；`tests/test_mobile_update.js`（从 `test_mobile_shell.js` 拆出）更新有新版断言并加进度/阶段/旧壳回退用例（Node 93 例）。BlueStacks 用临时 versionCode 7 测试包端到端验证：下载 4%→33%→66%→96% → 授权页 → 返回自动弹安装页 → 安装成功 → 自动拉回 MainActivity（pid 换新、笔记仍在）；产物 `hortus-0.2.4-arm64-v8a.apk`（20,630,170 B）/ `-x86_64.apk`（20,981,237 B）；更新清单 https://aka.doubaocdn.com/s/PFoKRevqKq | ✅ |
| **移动端 M10 · 左侧抽屉贴顶 + 与右侧园丁镜像对齐（2026-12-20）** | 用户真机 0.2.4 两张截图：「左侧树状栏改为贴顶 顶部不要空一块 右侧ai窗口和左侧对齐 尺寸和位置都对齐」→ 根因：`.sidebar` 是 absolute 挂在 `.workspace` 里（被顶栏/底栏夹住），`.gd` 是 fixed 全高，且宽度/层级各一套 → ① `web/css/mobile.css`：根变量统一 `--drawer-w: min(76vw, 360px)`（`--mdrawer-w` / `--gdrawer-w` 都指向它）；`.sidebar` 改 `position: fixed; left:0; top:0; bottom:0; height:auto` + `z-index: var(--z-gd)`(81) 盖住顶栏底栏；`.mdrawer-mask` 改 `fixed; inset:0; z-index: var(--z-gd-scrim)`(80) + 底色 `rgba(15,17,22,.34)`；左右圆角 `0 18px 18px 0` ↔ `18px 0 0 18px`、阴影 `10px 0 38px rgba(0,0,0,.26)` ↔ `-10px 0 38px rgba(0,0,0,.26)` 镜像；`mobile.js` 无需改；② 版本 0.2.4 → 0.2.5（versionCode 7），产物 `hortus-0.2.5-arm64-v8a.apk`（20,630,342 B）/ `-x86_64.apk`；③ `tests/test_mobile_shell.js` CSS 守卫随变量更新（Node 93 例）。BlueStacks 1080×2400（CSS 720×1416）CDP 实测：左 sidebar 与右 .gd 均 fixed top 0 / bottom 1416 / width 360 / z 81 / 圆角 18px 镜像、遮罩同 80 与底色；树状栏视觉重做仍待拍板 | ✅ |
| **移动端 M11 · 树状栏单击进入 / 长按菜单（2026-12-20）** | 用户真机 0.2.5 反馈：点树节点抽屉就缩回去、跳不了子节点；手机双击太机械，要单击进入、长按选中高亮弹右键菜单 → 根因：`web/js/mobile.js::onClick` 对 `.sidebar .node` 一律 `closeDrawer()`，单击只走桌面 `onSelect`，进入节点绑在 `dblclick`。改法：新增 `web/js/mobile-tree.js`（174 行，`G.mobileTree.init()` 由 `web/js/mobile.js::init` 调用）——capture 阶段拦树行 click 并阻止冒泡：有子节点 → 清多选 + `shell.view.navigate(id)` 进下一层且抽屉保持打开；叶子 → `shell.view.select(node)` 打开正文 + `closeDrawer()`、`currentId` 留父层；`.chev` / 改名框不拦；长按 480ms（位移 ≤10px，超阈值取消）→ `nodemulti.only` + `store.setSelected` + `refreshActive` 高亮 + 桌面同源 `ctxmenuNodes`/`ctxmenuNode` 数据 `G.ctxmenu.open(items,x,y,liveRow)`，抽屉不关，700ms 内尾随 click 被吞，`G.mobile.cancelDrag()` 防抽屉拖动接管；手机端 `dblclick` / `isTrusted` 原生 `contextmenu` 在树内被吃，桌面端 `isMobile()` 为 false 不挂监听。`mobile.js` 导出 `cancelDrag()`；`mobile-panels.css` 加树行禁选/禁 touch-callout/`touch-action: manipulation` 与 `.node.ctx-on` 高亮加强（`mobile.css` 仍 400 行）；`index.html` 在 `mobile.js` 后引入 `mobile-tree.js`；版本 0.2.6（versionCode 8）。验证：新增 `tests/test_mobile_tree.js` 3 例，Node 96 / pytest 3214 passed 1 skipped / smoke PASS / `map_check` 存量 FAIL 15；BlueStacks 0.2.6 x86_64 真触摸实测单击文件夹进入子层抽屉不关、单击叶子打开正文并收抽屉、长按高亮并弹 13 项节点菜单且抽屉不关、尾随 click 被吞；产物 `hortus-0.2.6-arm64-v8a.apk`（20,633,424 B，`https://aka.doubaocdn.com/s/2gnpQ0I0VL`）/ `hortus-0.2.6-x86_64.apk`（20,984,531 B），清单 `https://aka.doubaocdn.com/s/16TVm8IX05`；未 commit |
| **移动端 M13 · 窄屏巡检收尾（2026-12-20）** | `web/css/mobile-panels.css`（228 行）补园丁右抽屉 / 设置分页 / 数据与备份统计与备份卡 / 顶栏搜索下拉 / 节点右键菜单 / 图谱详情浮层六类窄屏问题；`gardener-composer.js` / `gardener-agents.js` 手机端短占位符「让园丁做点什么…」；`tests/test_mobile_shell.js` 加守卫；0.2.8 x86_64 实测 | ✅ |
| **移动端 M14 · 叶子打开保持树状抽屉（2026-12-20）** | `web/js/mobile-tree.js` 删除叶子分支 `closeDrawer()`：打开正文后左侧抽屉保持，改为点遮罩 / 左滑关闭；`tests/test_mobile_tree.js` 叶子用例断言 `mdrawer-open`；0.2.9 模拟器实测 | ✅ |
| **移动端 M15 · 图谱手机端降载（2026-12-20）** | `web/js/components/graphrender.js`：手机端 `DENSE_MOBILE=200` 密集阈值、`bindHover` 手机不挂 mouseenter、手势中跳过标签避让 cull 由 `markPan` 收尾；`mobile-panels.css`：`touch-action:none`、label 去 stroke/paint-order、node `filter:none`、panning 时藏 badge；新增 `tests/test_mobile_graph.js` 3 例；0.2.9 模拟器 782 节点库实测降载生效 | ✅ |
| **移动端 M16 · 手机 ↔ 电脑互联同步（2026-12-20）** | 新增 `app/core/sync_merge.py`（三份快照纯函数合并：单边采纳 / 双改按 `updated_at` 新者胜 / 删改冲突保留改过方 / 并行新建同 id 重映射）、`app/core/sync_http.py`（stdlib 局域网 HTTP：`/hortus-sync/ping|snapshot|apply`，`X-Hortus-Code` 6 位配对码校验）、`app/services/sync_service.py`（`data/sync_state.json`、`data/sync_backups/` 写前备份留 5 份、应用后 emit `tree:reloaded`/`sync:applied`、两端记共同基点）、`app/api/handlers/sync.py` + `app/api/calls/sync.py`；`bridge.py`/`bootstrap.py` 接线；`mobile_entry.py` 设 `GARDEN_DEVICE_KIND=mobile`；AndroidManifest 加网络权限；前端 `settings-sync.js`/`settings-sync.css` 在设置→数据与备份接「互联同步」面板；同步范围仅节点树与正文，不含密码 / 回收站 / 设置 / 附件。pytest 11 例、Node 静态守卫 3 例通过；0.2.9 BlueStacks 实测双向同步成功、二次幂等、错码 / 本机地址保护与面板按钮均验证 | ✅ |
| **移动端 M17 · 二维码配对同步 + 启动图标（2026-12-20）** | 同步配对从手输地址/配对码改为扫二维码：`web/vendor/qrcode.js`（qrcode-generator 1.4.4 MIT，56,694 B）；新增 `web/js/components/settings-sync-qr.js`（`hortus-sync://pair?address=<ip:port>&code=<6位>` 构建/解析、优先 192.168 地址、SVG 生成）；`settings-sync.js` 电脑端运行中显示 176×176 二维码，手机端显示「扫码配对电脑」，原生回传后自动填地址/码并立即 `syncPull`，手动输入折叠到 `details.sync-manual`；`settings-sync.css` / `mobile-panels.css` 加二维码与扫码按钮样式；Android 新增 `ScanActivity.kt`（原生 Camera API 预览 + ZXing 核心解 QR，连续对焦/手电/取消），`MainActivity.kt` 加 `REQ_CAMERA=42` / `REQ_SCAN=43`、`NativeBridge.scanQr`、`onActivityResult` 回传 `Garden.settingsSync.onScanResult`，`AndroidManifest.xml` 声明 CAMERA 权限（camera.any required=false）与 ScanActivity；`build.gradle.kts` 版本 0.3.0（versionCode 12）+ `com.google.zxing:core:3.5.3`；同时补上 App 启动图标：`web/assets/favicon.png` 生成 mipmap-mdpi~xxxhdpi `ic_launcher.png` / `ic_launcher_round.png` / `ic_launcher_foreground.png` + `mipmap-anydpi-v26` 自适应 XML + 背景色 `#141826`，清单加 `android:icon` / `android:roundIcon`（此前清单未声明图标，装出来是默认安卓机器人）。验证：新增 `tests/test_sync_qr.js` 3 例、Node 105 全过、pytest 3225 passed / 1 skipped / 89 subtests、smoke PASS、map_check 存量 FAIL 15；BlueStacks 0.3.0 实测设置同步面板 360 宽无溢出、真实点击「扫码配对电脑」拉起 ScanActivity 原生相机预览、返回取消静默回设置；隔离数据桌面端实测开启互联出二维码（192.168.0.100:8787 / 158718），用二维码载荷 `onScanResult` 模拟扫码成功同步（updated 3 / conflicts 10）；原生扫码解码真二维码待真机复验；产物 `hortus-0.3.0-arm64-v8a.apk`（21,086,627 B，`https://aka.doubaocdn.com/s/UPCLC1oXt8`）/ `hortus-0.3.0-arm64-v8a-apk.zip`（`https://aka.doubaocdn.com/s/E8AVBMUuPI`）/ 清单 `https://aka.doubaocdn.com/s/XQ36FGhvI8` | ✅ |
| **移动端 M18 · 自动同步 + 数据安全加固（2026-12-20）** | 在 M17 扫码配对成功并记住对方地址/6 位码（`sync_state.json` 的 `peer_address` / `peer_code` / `auto_sync`，`status` 不暴露 `peer_code`）基础上开启自动同步：新增 `web/js/components/settings-sync-auto.js`（回前台 / 本地改动停顿 3 秒 / 前台每 45 秒 / 打开后 boot 触发 `syncAuto`；触发前先 flush 白板与编辑器；远程/轮询中正在输入框编辑时跳过；配对码失效提示一次并暂停；手动「立即同步」走 `force:true`）；`settings-sync.js` 增加「自动同步」状态行与「立即同步」按钮，`web/js/app.js::refreshAfterSync` 同步后保留当前标签/正文只刷新数据。后端新增 `app/api/calls/sync.py::sync_auto` + `app/api/handlers/sync.py::SyncApi.auto` + `SyncService::auto_pull(force?)`；`sync_pull` 成功后自动记配对。数据安全加固：① `sync_merge.py` 撞 id 判定改为基于基点 + created_at + 正文：基点之后两边新建同 id（含同一秒同名不同正文）必错开保留；删除后复用旧 id 新建与另一边编辑旧节点时两者都保留；时间戳并列按 device_id 字典序兜底使双向合并对称；合并后悬空 parent/自环/环挂回根层不丢节点；② 新增 `app/core/sync_safety.py`：快照形状/重复 id/正文形状校验，`safety_block` 拦截空对端快照清库、一次删除 ≥25 个且 ≥30% 节点（整库清空必拦），`snapshot_fingerprint` 计算修订号；③ `sync_http.py` 响应头 `X-Hortus-Rev` / 请求头 `X-Hortus-Base-Rev`，`/apply` 改为 `receive_snapshot` 校验修订号（数据刚变返回 `SYNC_STALE` 让发起端自动重试最多 3 次，避免覆盖对端刚保存的修改）；`pull` 改为先带修订号推对端再写回本机，本机在推送期间又有改动则跳过写回并重试（`SYNC_LOCAL_CHANGED`），任一侧失败都不丢数据；④ 新增 `app/data/sync_store.py`（从 service 拆出）：写前备份保留 15 份，应用快照失败（如正文写盘异常）回滚旧节点/正文并抛 `SYNC_WRITE_FAILED`，写前校验，保留顶层 settings/password/trash 等键；⑤ 加锁 `_pull_lock` / `_apply_lock` / `store.lock` 串行化并发同步。验证：`tests/test_sync_merge.py` 增 9 个安全边界用例（同秒同名撞 id、id 复用、孤儿挂根、并列时间对称、空基点首同步等）；`tests/test_sync_service.py` 增 12 个端到端用例（配对记忆与后续自动同步、暂停/错码/关闭、修订号过期重试、推送期间本机编辑保留、写盘失败回滚、空远端/大删拦截、坏快照拒绝、同秒撞 id 自动同步、冲突旧文进备份、顶层键保留、空快照拒绝、忙时跳过、备份轮转）；新增 `tests/test_sync_auto.js` 5 例。Node 110 全过、pytest 3247 passed / 1 skipped / 89 subtests、smoke PASS、map_check 存量 FAIL 15；BlueStacks 0.3.1 x86_64 实测与隔离桌面服务配对后：新建节点停顿约 3 秒自动同步到桌面（桌面 garden.json 出现新节点），桌面新建节点后前台触发自动同步拉回且刷新手机树；设置→数据与备份显示「自动同步 · 已配对 … · 自动同步开」与「立即同步」按钮。产物 `hortus-0.3.1-arm64-v8a.apk`（21,105,367 B，`https://aka.doubaocdn.com/s/bEf4WKyYQV`）/ `hortus-0.3.1-arm64-v8a-apk.zip`（`https://aka.doubaocdn.com/s/XN8JUEpI1V`）/ 清单 `https://aka.doubaocdn.com/s/n7AVDGMmzK`；真机 ColorOS 前台/后台切换与真实相机扫码解码待复验 | ✅ |
| **移动端 M21 · 同步即时刷新 + 手机首屏预加载（2026-12-20，未发版）** | 用户反馈电脑同步的日记要重启手机才出现、手机启动前几秒树与最近打开空白。根因：① 安卓切回前台 WebView visibilitychange 不可靠 + 45 秒轮询后台挂起；② 手机 WebView 本地服务端口随机导致 localStorage 按 origin 隔离丢缓存；首屏 HTML 空树/空最近占位，欢迎页 recentLib 更新不重绘。改法：`app/services/sync_service.py::info` ping 返回 rev，`app/core/sync_http.py::peer_unchanged` + `app/services/sync_service.py::auto_pull` 双端未变跳过整包（`skipped: unchanged`），`last_peer_rev` 同步后记录；`web/js/components/settings-sync-auto.js` 手机 8 秒轻量轮询 + `resume`/`onReady`，`MainActivity.kt::onResume` 调 `Garden.settingsSyncAuto.resume()`；`web/js/app-data.js::preloadCache` / `saveCacheNow` 把不含正文的树/最近/统计/附件计数防抖缓存到 localStorage，`web/js/app.js::bootstrap` 先画缓存再真实覆盖、不把预加载期间已点进节点的用户拉回欢迎页；`web/js/views/welcome.js::repaintRecent` 与 `refreshAfterSync` 同步后重绘最近打开；`app/mobile_entry.py::MOBILE_WEB_PORT` 固定 17321 回环端口（占用回退随机）；`web/index.html` 首屏改加载占位。验证：新增 `tests/test_mobile_preload.js` 2 例、扩充 `test_sync_auto.js` / `test_sync_service.py` / `test_mobile_entry.py`；无头 Edge 双端实测手机 8 秒轮询 6.45s 拉回新日记、resume 0.04s、缓存更新；手机宿主刷新预加载实测通过；BlueStacks 0.3.3 x86_64 实测固定端口 17321、onResume 调 resume 1 次、force-stop 冷重启缓存 92336 B 保留且树/最近打开正常。另修手机端保存失败但稍后落盘：`app/api/bridge.py::Api.invoke` 将 sync 系列移出整库锁、`web/js/api.js::syncAutoHttp` 自动同步改独立 HTTP 线程、`app/mobile_entry.py::start` 预热正文、`web/js/components/editor.js::Editor.flush` 失败 2.5 秒自动重试且只提示一次；慢同步 4 秒实测保存 11ms 返回并落盘；另修长按树状栏空白误选「新建」按钮文字：`web/css/mobile-panels.css` 整条 `.sidebar` 禁选（输入框放开）+ `web/js/components/ctxmenu.js::clearMobileSelection` 打开菜单清选区，BlueStacks 实测通过；按用户要求本轮不打包、不升版本号、不发更新链接 | ✅ |
| **移动端 M23 · 手机右侧双链栏 + 桌面右栏回滚（2026-12-20）** | 用户纠正上一轮误改桌面端：回滚 M22 桌面改动，桌面右栏恢复原设计（`web/css/tokens.css` `--rp-w:152px`、`rightpanel.css` 轨道 28px/按钮 22×28/section 内边距 12px、`web/index.html` 删 `#rpNoteBtn`、`#rpBody` 恢复 `tocSection→blSection→olSection`、`content.css` 删 `.rp-head-btn`、`web/js/components/rightpanel.js::loadPrefs` 恢复桌面默认收起并删 `dg-rp-v2`、`rpcollapse.js` 删 `paintNoteBtn`）。手机端新增：`web/index.html` `.chead-right` 加 `#rpMobileBtn`「反链」按钮（桌面隐藏）；`mobile-panels.css` `--rp-w: clamp(112px,33vw,140px)`、`.right-panel` 流内 flex 挤压正文、`.collapsed display:none`、`#blSection/#olSection/#tocSection` 视觉 order 1/2/3、触控与空态样式，手机视觉双链排在大纲前；`web/js/components/rightpanel.js::loadPrefs` 手机默认面板收起 + 反链/引用展开；`web/js/components/rpcollapse.js::paintMobileBtn` 同步按钮 `.on`/aria 并在手机宿主展开时给 `<html>` 挂 `mrpanel-open`，`mobile-panels.css` 下头部改两行并收紧按钮防止 220px 窄正文标题竖排/溢出；`app-bind.js` 绑 `#rpMobileBtn` 走 `rightpanel.togglePanel()`；`web/js/components/ctxmenu-actions.js::showBacklinks` 改 `toggleSection('bl')`。新增 `tests/test_mobile_backlinks.js` 4 例，删除 `tests/test_rightpanel_twins.js` 并还原 `_sb_rp_anim.js` / `_layout_tokens.js` / `_motion_a11y_probe.py` / `_rp_arrow_probe.py` 桌面期望。验证 Node 121、pytest 3250 passed 1 skipped 89 subtests、smoke PASS、`_sb_rp_anim.js` 92/92、`map_check` 无本改动新增 FAIL；隔离 Edge 实测手机 360×780（收起正文 360；展开主体 118.8+轨道 20、正文 220.2、非遮盖、反链/引用/大纲顺序、跳转保持展开、箭头关闭、刷新记住、头部标题单行正文首屏可见）与桌面 1280×800（152px、28px 轨道、无标题栏双链按钮、DOM 顺序原样、双链默认收起、收起后正文变宽）PASS。修正发版 0.3.5（versionCode 17）覆盖 0.3.4 错误发版：arm64 APK 21,120,787 B，清单 `https://aka.doubaocdn.com/s/XUqxmgRXuE` / APK `https://aka.doubaocdn.com/s/s9VNscj7Da` / zip `https://aka.doubaocdn.com/s/MYZziPhJ6P` | ✅ |
| **移动端 M24 · 图谱节点长按后才可拖拽（2026-12-20）** | 用户反馈手机端图谱平移/缩放都是手指滑动、容易误拖节点，要求节点长按后才可拖。`web/js/components/graphdrag.js::wire` 手机宿主下给 `d3.drag().filter` 跳过 `touchstart`，普通滑动让给 `d3.zoom`；新增 `bindLongPress`（480ms / 10px 容差）长按节点才进入拖拽并 `stopPropagation()` 拦住 touchmove，松手钉住交 `G.graphreheat.run`；挂 `.gv-node.gv-dragging` / `svg.gv-long-drag` 反馈，松手 600ms 内捕获阶段拦截节点 click 防误触高亮；svg 捕获阶段监听多指 `touchstart`，第二指落下立即取消长按/拖拽保证双指捏合；桌面端鼠标拖拽仍按下即拖。`web/css/mobile-panels.css` 加拖拽反馈样式与 `-webkit-touch-callout:none`；`tests/test_mobile_graph.js` 增静态守卫。验证：隔离 Edge 手机 360×780 CDP 真实触摸实测节点上滑动只平移视图、长按 620ms 后拖动只移动节点且视图不动、拖后再滑动恢复平移、轻点高亮、一指按节点+二指捏合不误拖且缩放 1.35→1.676 全 PASS；桌面 1280×800 鼠标拖拽回归 PASS；Node 122 全过；按用户偏好普通改动暂不打包（版本仍 0.3.5/17） | ✅ |
| **移动端 M25 · 右侧反链栏改为右缘跟手抽屉（2026-12-20）** | 用户反馈手机上点标题栏「反链」没有显示，决定改成和左树一样的手指滑动。新增 `web/js/components/mobile-rpanel.js::init`：右缘 24px 热区向左划跟手拉出、位移超 1/3 宽或速度够展开否则回弹；栏面上右划过 1/4 宽或速度够收起；竖向让给滚动；多指/设置/园丁/左树开着时让路；点遮罩、轨道箭头、反链/引用/大纲条目跳转自动关闭；Esc 与 `web/js/mobile.js::handleBack` 先收右抽屉。`web/css/mobile-panels.css` 换成 fixed 右缘全高抽屉（同 `--drawer-w`、`translateX(100%)+visibility:hidden` 收起、`.mrpanel-open` 滑入+遮罩、`.mrpanel-drag` 关过渡、`.collapsed .rp-body` 保持 flex、`display:flex !important` 接管初始 inline display:none，删除 M23 挤压窄栏与头部两行规则）；`web/js/components/rpcollapse.js::foldPanel` 手机分支直接切 class 不走 slideX，`paintMobileBtn` 维护 `html.mrpanel-open` 并互斥关左抽屉；`web/js/components/rightpanel.js::setPanelCollapsed` 供手势落点置开合并持久化，手机 `loadPrefs` 每次启动都收起；保留标题栏「反链」按钮为备用入口；桌面右栏原设计不动。`tests/test_mobile_backlinks.js` 更新 5 例含右缘手势静态守卫。验证 Node 123 通过，隔离 Edge 360×780 CDP 真实触摸 11 场景（初始隐藏/竖划让路/小划回弹/跟手拉出与展开/右划跟手关闭/遮罩关闭/箭头关闭/备用按钮/左右互斥/安卓返回/反链跳转自动收/重进默认收起）全 PASS，桌面 1280×800 挤压式与 rpToggle 原动画回归 PASS；按偏好普通改动暂不打包（版本仍 0.3.5/17） | ✅ |
| **移动端 M26 · 右栏板块顺序统一 + 图谱拖拽收起右键菜单（2026-12-20）** | 双端右侧板块顺序统一为大纲→反链→引用：手机 `web/css/mobile-panels.css` `#tocSection/#blSection/#olSection` 的 `order` 改 1/2/3；桌面 `web/index.html` DOM 原本就是大纲→反链→引用。手机图谱新增 `web/js/components/graphdrag.js::bindMenuDismiss`：svg 捕获阶段跟踪单指位移，达到 `MENU_DRAG_PX=10` 才收 `G.ctxmenu`，轻抖动不关；空白拖动画布与长按节点拖拽均收起菜单，d3.zoom 不受影响。`tests/test_mobile_backlinks.js` 与 `tests/test_mobile_graph.js` 更新断言。验证全量 Node 124 通过、隔离 Edge 手机 360×780 与桌面 1280×800 顺序/交互回归、M26 菜单拖拽收起与 M24 长按回归全部 PASS；按偏好暂不打包（仍 0.3.5/17）。 | ✅ |
| **移动端 M20 · 同步不再打断编辑 + 时间戳空转（2026-12-20）** | 电脑端编辑时长笔记每 45 秒弹出「已收到对方同步的数据」并刷新编辑器。根因：分片存储正文保存只刷 `contents/index.json` 的 `u`，`app/data/sync_store.py::local_snapshot` / `apply` 用 `garden.json` 旧 `updated_at` 比较，内容没变也误判远端改动；`web/js/components/settings-sync.js` 收到 `sync:applied` 固定 toast 并 flush 编辑器，`web/js/app.js::refreshAfterSync` 无条件 `store.clearContents()` + `editView.reload()` 换掉 textarea。改法：`app/data/sync_store.py::_stamp_nodes` 在快照/写回前按正文记录或分片索引 `u` 对齐节点时间，使仅时间戳漂移的推回返回 `changed:false` 不再备份；`web/js/store.js::clearContents(keepId)` 支持保留正在编辑篇；`web/js/app.js::refreshAfterSync` 用 `editorBusy()` 检测编辑模式/脏稿/输入焦点，只刷新树/统计/标签、不 flush、不 reload 正文；`settings-sync.js` 移除远程同步 toast 与强制 flush；`settings-sync-auto.js` 走同一刷新入口。验证：`tests/test_sync_service.py::TestSyncService.test_content_edit_does_not_trigger_timestamp_only_apply`、`tests/test_settings_sync.js` 无气泡与编辑态保护断言；Node 111、pytest 3249 passed / 1 skipped / 89 subtests、smoke PASS、map_check 存量 FAIL 15；未改真实 data，电脑端运行中进程需重启生效；未 commit | ✅ |
| **移动端 M19 · 启动首帧主题防闪白（2026-12-20）** | 深色主题进入 App 首帧先白再黑修复。根因：手机端本地服务每次随机端口，WebView localStorage 按 origin 隔离读不到上次 `dg-theme`，首帧按浅色渲染后才被 `settings_get` 覆盖；同时 WebView 未设初始背景色。改法：`app/services/settings_service.py::boot_theme` 读取库主题，`main.py::start_server` 与 `app/mobile_entry.py::_mobile_url` 在启动 URL 追加 `theme=light|dark`；`web/js/boot-theme.js` 首帧按 URL `theme` > 原生 `HortusNative.bootTheme()` > localStorage 取主题；`MainActivity.kt` 新增 `applyBootColors`，`onCreate` 按 SharedPreferences 缓存（首次无缓存用中性 `#2B2B2B`）铺窗口/根布局/WebView/启动文字，`boot()` 从 Python 返回 URL 解析 `theme` 并在 `loadUrl` 前更新底色与缓存，`NativeBridge.setChromeColor` 持久化 `boot_dark` / `boot_bg` 并新增 `bootTheme()`；版本 0.3.2（versionCode 14）。验证：`tests/test_mobile_shell.js` 增首帧主题优先级 7 断言、`tests/test_settings.py` 增 `boot_theme` 读取、`tests/test_mobile_entry.py` 断言 URL 带 `host=mobile&theme=light`；Node 111、pytest 3248 passed / 1 skipped / 89 subtests、smoke PASS；BlueStacks 0.3.2 x86_64 深色冷启动连抓 16 帧无白色帧；产物 `hortus-0.3.2-arm64-v8a.apk`（21,107,259 B，`https://aka.doubaocdn.com/s/qU6YUMiSwO`）/ zip（`https://aka.doubaocdn.com/s/pMO7tVZ5Ef`）/ 清单 `https://aka.doubaocdn.com/s/AwnkU4BcQU`；未 commit | ✅ |
| **移动端 M12 · 树状栏防误拖 / 长按菜单后继续拖拽（2026-12-20）** | 用户真机 0.2.6 反馈：手机滑动看树状栏极易误拖拽；讨论确认「长按弹右键菜单，不松手继续移动则收起菜单、节点跟手拖拽」。根因：`treedrag.js` / `attachdrag.js` 行上 `pointerdown` 5px 即起拖（小于安卓触摸 slop），纵向滚动与拖拽同轴 → ① `web/js/components/treedrag.js`（339 行，导出加 `arm`）：新增 `TOUCH_THRESHOLD=14`、`isMobile()`；手机端 `attach` 直接 return；`arm(row,node,x,y)` 校验筛选/标签态、清旧 drag、`bindWindow` 建 `armed` 态、`lockTouch()` 非 passive `touchmove` 在 armed||active 时 `preventDefault()`；`onMove` 阈值按 armed 取 14/5；`startDrag` 置 `armed=false` 并 `G.ctxmenu.close()`；`onUp` 未 active 保留菜单直接收摊、active 则 `swallowClick` 并走 `movecommit.run`；`endDrag` 解锁 touchmove；② `web/js/mobile-tree.js`（179 行）：`firePress` 在 `highlight` + `openMenu` 后调 `G.treedrag.arm`；尾随 click 抑制由时间戳改布尔 `suppressClick`（`onTouchStart` 开头复位）；长按前位移 >10px 仍取消允许滚动；③ `web/js/components/attachdrag.js`（295 行）：手机端 `.sidebar` 内不挂 `pointerdown`，正文卡片/桌面不变；④ `tests/test_mobile_tree.js`（189 行）加 `G.treedrag.arm` 记录与断言（1 次 / node.id=5 / x=80 / y=200）；版本 0.2.7（versionCode 9）。验证：BlueStacks 0.2.7 x86_64 真滑动 `adb input swipe` 150px 后 `isDragging=false`、无 ghost/菜单、顺序不变；真长按 600ms 弹 13 项 `.ctx`、`ctx-on=1119`、抽屉不关；CDP `Input.dispatchTouchEvent` 分步触摸 650ms 菜单开未拖 → 7px 仍开未拖 → 22px 菜单收起/`dragging=true`/ghost 出现 → 跟手移动 `.td-line.on` → 抬手根顺序 `[1119,21,1038,501,111…]` 变 `[1119,21,501,1038,111…]`；模拟器库测前 760 文件备份、测后 tar 恢复并重启确认；`node --test tests/*.js` 96 全过、`pytest tests -q --ignore=tests/test_attachment_trash.py` 3214 passed / 1 skipped / 89 subtests、`smoke_test` PASS、`map_check` 存量 FAIL 15；产物 `hortus-0.2.7-arm64-v8a.apk`（20,634,192 B，`https://aka.doubaocdn.com/s/pMvNS3c9bp`）/ `hortus-0.2.7-x86_64.apk`（20,985,559 B），更新清单 `https://aka.doubaocdn.com/s/pbae3dlEoD`；未 commit | ✅ |

> 变更记录已整段迁入 `docs/05-施工日志/变更记录.md`（开发日志不随公开仓库分发）。

