# 外部 agent 接口（`/agent/*`）

> 给「不打开软件」的自动化用：外部 agent（脚本、CLI、别的 AI）调本机 HTTP，把**合规的节点写进库**。
> 写什么内容、什么时候写由用户自己发起，agent 不主动整理、不主动删改。

## 一、定位：为什么另开一条路

界面上所有写操作都走 `/api`，那条路的闸门是登录门禁（页面级），**`Api.invoke` 本身不校验登录态**。
把 `/api` 整条暴露给本机进程，等于把 190 多个接口（含删除、备份恢复、换壁纸）一起交出去。
所以这里只开读写删的基本面：

| 方法 | 干什么 | 处理者 |
|---|---|---|
| `agent_ping` | 连通性自检：服务在不在、口令对不对、连的是哪个库 | `ingest.py::IngestApi.ping` |
| `agent_tree` | 认路：按层读结构，可按「A / B / C」路径直接落到某个节点；无参时只返回已授权范围根 | `IngestApi.tree` |
| `nodes_get` | 回读单篇正文；范围外报 `AGENT_OUT_OF_SCOPE` | `IngestApi.note_get` |
| `attachments_of` | 读某节点名下的附件（删附件前认 `att_` id）；范围外拒绝 | `IngestApi.attachments_of` |
| `trash_list` | 读回收站（只列根或原父节点在可读范围的条目，避免范围外父目录被连带暴露） | `IngestApi.trash_list` |
| `notes_upsert` | 建节点 + 写正文 + 打标签（一篇） | `IngestApi.upsert` |
| `notes_attach` | 把本机文件导进该节点的附件目录 | `IngestApi.attachment_import` |
| `notes_delete` | 删节点：软删进回收站，`dry_run` 只报会删什么 | `IngestApi.delete` |
| `notes_detach` | 删附件：文件进系统回收站，记录与引用一并清 | `IngestApi.detach` |

**白名单之外一律 404**；彻底删（`trash_purge` / `trash_empty`）、批量删、移动、改名、设置都没有入口——
删到头只能是回收站。

**九条接口全部先过 `AgentScope`**：读要看范围，写要可写父节点，删还要单独的删除开关。
`/api` 侧的 `nodes_get` 仍是全库读，给页面用；`/agent/nodes_get` 在 `api.invoke_agent` 里
映射到 `agent_nodes_get`，不会走错方法。

**`AGENT_ONLY` 只列真正只给 Agent 的方法**（`agent_*` 与 `notes_*`），不要把
`nodes_get` / `attachments_of` / `trash_list` 这些公开名一起封掉：它们同时是页面读正文、
附件和回收站的入口，封掉会让正文读取失败并触发 `loadfailview` 锁编辑。
`/agent/*` 的范围校验由 `invoke_agent` 的白名单映射保证，不靠封 `/api` 的同名方法。

## 二、口令

- 文件：`<data>/agent_token.json`，内容 `{token, created_at}`，首启由 `platform/agent_token.py::ensure()` 生成（32 字节随机串，`chmod 600` 尽力而为）。
- 请求头：`X-Garden-Token: <token>`；比较用 `hmac.compare_digest`。
- 删掉文件、下次启动会重建，旧口令立即失效；`agent_enabled=false` 时整条路回 403 `AGENT_DISABLED`。
- 管理器提供「复制口令」「复制接入提示词」「重置口令」：口令行只显示尾号，完整值通过本机 `/api` 复制；提示词告诉 Agent 先读 skill、只走 CLI，不包含口令；CLI 自己读 `agent_token.json`。重置后旧脚本手里的串立刻失效，正在挂机的 Agent 要重新读一次。
  完整口令不写日志、不进备份，管理器界面不展示完整值。

## 二之一、范围与开关（管理器）

外部入口和园丁是**两套权限**：园丁按对话选 `current / all / custom`，有计划和撤销兜底；
外部 agent 直接落库，所以范围持久化、默认更保守，且**不读** `ai_config.json` 的屏蔽名单。

**设置落点**：`garden.json` 的 `settings.agent`：

```json
"agent": {
  "scopes": [
    {"id": 650, "read": true, "write": true},
    {"id": 721, "read": true, "write": false}
  ],
  "allow_overwrite": false,
  "allow_delete": false
}
```

- `scopes` 空 = 全拒绝；`write` 必须同时 `read`（写入时自动补）。
- 范围语义是「根节点 + 整棵子树」；不定义「全库」档，要全库就把顶层目录逐个加进来。
- **引用节点算子节点**：节点上右键「添加到其他列表（引用）」写进 `referenced_node_ids` 的节点，
  在外部入口里就是引用方的子节点（存储位置在别处，不是副本）。子树展开沿「真实子节点 + 引用」
  两条边走闭包：引用目标、它自己的真实子树、它再引用的节点都在范围内（多层引用、成环按闭包
  处理，悬空引用不进范围）；可写范围的闭包同理，所以没授权的旁支 / 祖先仍被拒。只经引用
  可见的节点，`path` / `parent_id` 按引用方名下的映射位置给，不暴露范围外的真实祖先。
- `allow_overwrite` 默认关：`reuse=true` 撞到已存在节点时报 `AGENT_OVERWRITE_DENIED`。
- `allow_delete` 默认关：`notes_delete` 与 `notes_detach` 都受它管；范围根永远不能由外部删。
- 范围根被用户删掉后，管理器标「已失效」，接口按越界拒绝；写入时保留这行，方便用户看见并移除。

**判定落点**：`app/services/agent_scope.py::AgentScope`，纯函数展开在
`app/core/agent_scope.py`（闭包走 `app/core/agent_tree.py::closure_ids`）。每次请求现读设置 + 当前节点列表，保存后下一次调用即生效，不重启。
`IngestService` 只拿到一个 `scope` 钩子；`tree`、`note_get`、`attachments_of`、`trash_list`、
`upsert`、`import_attachment`、`delete_node`、`delete_attachment` 各自在入口处过闸。

**管理器入口**：`设置 → 功能区 → 外部接入`（右键「功能设置」；加到左栏后点按钮也能开）。
`web/js/components/settings-agent-access.js` 负责范围表、覆盖/删除开关、口令、接入提示词与最近流水；
`agent_access_get` / `agent_access_save` / `agent_token_get` / `agent_token_reset` 只在 `/api` 侧，
不进 `/agent` 白名单。它和园丁范围**管理独立**：不复用园丁的屏蔽名单，也不把园丁的
`current / all` 语义强加给外部。

管理器**没有手动保存键**：范围表勾选、添加/移除范围、覆盖/删除开关每次变更都直接调用
`agent_access_save`；顶部状态显示「保存中… / 已自动保存 / 保存失败，点击重试」。保存失败
不会丢掉当前界面状态，下一次改动或点击状态文字会重试。最近写入不常驻，由「最近记录」
按钮打开弹窗查看。

**流水**：`data/agent_audit.jsonl`，只记写入 / 导入 / 删除（不记读），保留最近 200 条；
弹窗显示最近 20 条。文件是旁路状态，不进备份，损坏行跳过。

**空范围下的 `agent_tree`**：返回 `{parent:null, items:[...已授权根...], scope:{empty,roots}}`；
每个节点多一个 `writable` 布尔，agent 不用猜哪里能落笔。`under` / `path` 指到范围外报
`AGENT_OUT_OF_SCOPE`。

## 三、调用

小工具 `tools/garden_cli.py` 已经把这套封好（地址读单实例标记、口令读 `agent_token.json`）：

```bash
python tools/garden_cli.py ping
python tools/garden_cli.py tree                          # 顶层：只列目录、2 层
python tools/garden_cli.py tree --path "草稿箱/2026-12" --depth 3
python tools/garden_cli.py tree --under 650 --all         # --all 连笔记一起列
python tools/garden_cli.py find --path "草稿箱/2026-12"    # 只要那个 id
python tools/garden_cli.py cat --node 1134                # 读正文（只读）
python tools/garden_cli.py cat --path "草稿箱/今天的点（待整理）"
python tools/garden_cli.py note --parent 650 --title "标题" --content "正文" --tags 甲,乙
python tools/garden_cli.py note --parent 650 --title "标题" --file draft.md
python tools/garden_cli.py note --parent 650 --title "新目录" --type folder
python tools/garden_cli.py attach --node 1151 --file "D:/x/报告.pdf" --name "报告.pdf"
python tools/garden_cli.py rm --node 1152                 # 预览：会连带删几个节点
python tools/garden_cli.py rm --path "草稿箱/旧稿" --yes    # 软删进回收站
python tools/garden_cli.py trash                          # 回收站现状（只读）
python tools/garden_cli.py ls --node 1151                 # 该节点的附件（认 att_ id）
python tools/garden_cli.py detach --id att_xxx --yes       # 删附件（进系统回收站）
```

`cat` 走 `/agent/nodes_get`，只返回已授权范围内的正文；`tree` / `find` / `ls` 只给元数据，
不代替正文读取。加密笔记未解锁时返回 `locked=true`，CLI 会报错退出，不把密文当正文打出来。

裸 HTTP 也行：

```
POST http://127.0.0.1:<port>/agent/notes_upsert
X-Garden-Token: <token>
{"name":"标题","content":"正文","parent_id":650,"type":"note","tags":["甲"],"reuse":false}
```

给模型看的契约（何时调用、命名规则、错误码怎么处理）在 `tools/GARDEN_AGENT.md`，与本节分开：
那份是给 agent 的提示词，这份是给维护者的实现说明。

## 四、认路：`agent_tree` 为什么不复用 `nodes_get_tree`

`nodes_get_tree` 是给左树渲染的：一次给全库、每个节点带 `tags` / `is_starred` / `is_encrypted`，783 个节点实测 **98 KB**。外部 agent 要的只是「我该把东西挂到哪个 id 下」，所以另做一条按层取的路：

| 入参 | 默认 | 说明 |
|---|---|---|
| `under` | 无 | 从某个节点往下看；缺省返回范围合成根（不是全库根） |
| `path` | `""` | 「草稿箱 / 2026-12」，与 `under` 二选一，都给报 `INVALID_ARG` |
| `depth` | 2 | 往下几层，夹在 1–4 |
| `folders_only` | true | 只列目录；笔记只进计数，不占行 |

返回 `{parent, items, total, shown, depth, folders_only, cut, scope?}`：`total` 是这棵子树的全部后代数（引用闭包一并算），`shown` 是这次真给出去的条目数，`cut` 表示还有没展开的部分——三个数一起看就知道自己看到的是不是全貌。条目只带 `id / name / type / path / children_count / notes_count / writable`，层数用完时标 `has_more`，单次最多 500 条（`agent_tree.VIEW_MAX_ITEMS`）。有范围时每个可访问根还会带 `scope_root:true`。

**引用节点在视图里**（`app/core/agent_tree.py::build_view`）：引用目标与真实子节点并列排在后面，条目多一个 `via:"ref"`；它的 `children_count` / `notes_count` / `children` / `total` 同样把引用算进去，往下展开就能读到被引用节点自己的子节点和它再引用的节点。范围模式下 `path` 由 `app/core/agent_tree.py::display_paths` 给：真实可读子树里的节点仍走真实路径，只经引用可见的节点挂在引用方名下（`tree` 每行带 `[引用]` 标记，CLI `_walk` 渲染），`nodes_get` 返回的 `path` 与 `node.parent_id` 同一口径。引用成环时展开会掐掉回到祖先的那一支、`total` 去重。

路径解析在 `app/core/agent_tree.py::resolve_path`：按 `/`、`／`、`\` 分段，逐段在同一层里按名字找（不区分大小写），每一层把引用目标也当子项参与匹配（所以引用路径 `引用方/被引节点/它自己的子笔记` 也认），**纯数字段同时当 id 也当名字**——库里真有个目录叫「11」，只按 id 查会找不到它。断链报 `NODE_NOT_FOUND`；同层重名不替调用方挑一个，报 `INVALID_ARG` 并把候选 `#id 名称` 列在消息里（挂错父节点比多问一句贵）。

有范围时 `tree --path` 只认可见树里的来路（`app/core/agent_tree.py::path_reaches`）：自己那条可见位置链，或经任一可见引用方挂过来的链都算——同一节点被两个可见引用方挂着时两条路都认；但只经引用可见的节点，用范围外真实祖先名拼出的真实路径不算来路，和断链一样报 `NODE_NOT_FOUND`。引用方下面看条目时 `path` 跟着所在层拼（`_entry_path`），不会出现挂在第二个引用方名下却写着另一个引用方路径的情况。

## 五、写 / 删：和界面共用一条

`IngestService.upsert` 只用 `NodeService.create_node` / `save_content` / `update_node`：

- 命名判重（`NODE_NAME_EXISTS`）、`next_id` 分配、正文分片落盘（`data/contents/`）、正文历史、事件广播**全部沿用**，写进来的节点与界面里点「新建」没有区别；
- 同名同父同类型默认**报错**，`reuse=true` 才改写那篇——静默覆盖是最坏的默认；
- 正文写失败补偿软删刚建的节点（进回收站，可还原），不留空壳；
- 文件夹也能带正文：界面上「文件夹笔记」正文优先于子项概览（`web/js/views/docview.js` 的三态渲染），所以外部写入不额外拦 folder + content；`type=folder` 只决定节点类型，不决定能不能写。
- 标题 / 正文 / 标签数上限见 §八 的 `agent_*` 键，超了明确报错、不静默截断。

附件走 `AttachmentOps.import_file`（既有接口不转发 `name`，所以另开一条）：目标目录就是节点在树上的投影，导完文件管理器里立刻可见。

删除同样不另造一套：

- `notes_delete` → `NodeService.delete_node`，整棵子树打成快照进 `garden.json` 的 `trash`、附件目录移进 `_trash/`，与界面删除完全同路；恢复只能在界面点，外部入口没有 `trash_restore` / `purge`。
- 引用与删除的边界：删引用方只按真实 `parent_id` 子树走，**不连带删被引用的原件**；对带 `[引用]` 的节点 `notes_delete` 删的是原节点本身（同为软删），`_prune_references` 会把其它节点里指向它的引用 id 一并清掉。`removed_count` 仍是真实子树大小，预览的 `path` 走可见位置。
- `dry_run=true` 先算 `removed_count`（根 + 全部后代，`ingest_service._subtree_ids`），让调用方看清「删一个父目录会带走多少」再落手；CLI 的 `rm` 默认就是预览，`--yes` 才真删。
- `notes_detach` → `AttachmentOps.delete`：文件进系统回收站，记录与各节点引用一起清；返回 `refs` 告诉调用方连带清了几处引用。删除前先用 `attachments_of` 认 id，`dry_run` 只回名字与落点。**`attachments_of` 里 `is_ref=true` 的是别处的附件挂到这个节点，不能当删除目标**——删的是原件，只想移除引用应在界面点（外部入口不开 `remove_ref`）。
- 两个删除接口都**不接受批量**、不接受按名删除——id 是唯一身份，避免「同名删错」。

**写完之后界面怎么跟上**：`IngestService` 在 `upsert` / `delete_node` 成功后发 `agent:changed`（带 `ids` / `parent_id` / `deleted`）。前端 `web/js/app-bind.js::bindAgentEvents` 收到后清掉这些 id 的正文缓存、重拉树 / 统计 / 附件计数；当前打开的正是被改的那篇时，没有未保存草稿就 `editView.reload()`，有草稿只 toast 提示（`openNode` 会先 flush，直接重载会把刚写进来的正文盖掉）。**不复用 `node:updated`**：界面自己的自动保存也发那条，全局订阅会形成刷新回路。

**刻意不做**：不接园丁的计划层（`propose_plan` → 用户勾选 → `GardenerRunner`）。那套是「模型提议、用户审批」，而这里由用户主动发起、内容由用户指定，语义上等于用户自己点界面；要撤销删节点即可。也不做正文按树状落地——2026-12-09 的决定仍是「正文按 id 分片，树只在 `garden.json`」。

## 六、拒绝码

| HTTP | code | 场景 |
|---|---|---|
| 401 | `AGENT_UNAUTHORIZED` | 没带 / 带错 `X-Garden-Token` |
| 403 | `AGENT_DISABLED` | `agent_enabled=false` |
| 404 | `NO_SUCH_AGENT_API` | 方法不在白名单（例如 `nodes_delete`） |
| 413 | `PAYLOAD_TOO_LARGE` | 请求体超 `agent_max_body_bytes` |
| 415 | `BAD_REQUEST` | `Content-Type` 不是 `application/json` |
| 400 | `BAD_REQUEST` | body 不是合法 JSON / 入参不对（业务错另有 code，如 `NODE_NAME_EXISTS`、`INVALID_ARG`） |
| 200 | `AGENT_OUT_OF_SCOPE` | 节点不在可读写范围，或范围为空 |
| 200 | `AGENT_SCOPE_ROOT` | 想删的是范围根，外部永远不能删 |
| 200 | `AGENT_OVERWRITE_DENIED` | `reuse=true` 撞名，但「允许覆盖」没开 |
| 200 | `AGENT_DELETE_DENIED` | 删除节点 / 附件，但「允许删除」没开 |

选 404 而不是 403 是有意的：不让调用方探出「这个接口存在但没授权」。

## 七、请求体读取的顺序（别改）

`http_agent.serve_agent` **先把 body 读完**，再判开关 / 口令 / 白名单：

- 客户端还在发大 body 时直接回信关连接，Windows 上会吃 TCP reset，前端只看到 `Failed to fetch`，中文错误送不回去（同 `http_wallpaper` 的教训）；
- 超限时 `close_connection = True` 再回 413。

## 八、自检

```bash
python tools/map_check.py                 # 体量 / 依赖 / 漂移 / 接口 / 索引
python -m pytest tests/test_ingest_service.py -q   # 写入链路（真库临时目录）
python -m pytest tests/test_http_agent.py -q       # 安全边界：401 / 403 / 404 / 413 / 415 / 400
python -m pytest tests/test_agent_tree.py -q       # 认路：按层取 / 只列目录 / 路径解析 / 重名 / 引用节点当子项
python -m pytest tests/test_agent_scope.py -q      # 范围：空范围 / 子树 / 引用闭包 / 覆盖 / 删除 / 回收站过滤
python -m pytest tests/test_agent_api.py -q        # `/agent` 公开名 → 带范围方法；管理器读写
python -m pytest tests/test_agent_audit.py -q      # 写操作流水：追加 / 倒序 / 压缩 / 坏行
```

`test_http_agent.py` 是这条路的门锁：它逐条断言「拒绝时 `api.invoke` 一次都没被调用」——判定顺序一旦被改成先放行后校验，这个测试会立刻红。动 `serve_agent` 的读 body / 判开关 / 判口令 / 查白名单顺序前，先看那 15 例。

接口在 `PROJECT_MAP §六`（`agent.ping` / `agent.tree` / `notes.upsert` / `notes.attach` / `notes.delete` / `notes.detach`），配置在 §八，文件在 §三。