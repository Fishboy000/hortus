# 园丁与 AI 助手 · 模块手册

> 状态：草稿。园丁功能仍在开发，作者将统一重写本页，暂不维护。

> 入口：左栏轨道「园丁」（`web/js/features.js` 的 `gardener`）→ 右侧抽屉 `web/js/components/gardener.js::open`。
> 地图位置：`PROJECT_MAP.md` §三（core / data / services / api / web）、§四 流程 26（正文在本页）、§六 `ai.*`、§八 `ai_*`。
> 一句话：**只读工具随便用；写操作必须先出计划，用户勾选后才执行；撤销按计划整批预检。**

---

## 一、它是什么 / 不是什么

| 是 | 不是 |
|---|---|
| 一个带工具调用的对话助手：检索、读笔记与 .md / .txt 附件正文、看树 / 标签 / 附件 / 双链 / 统计，再把整理动作写成待确认计划 | 不是自动改库的机器人：模型永远碰不到写接口，只能 `propose_plan` |
| 一次对话 = 一个后台任务（`job_id`），前端轮询进度与结果 | 不是同步请求：模型调用常超过 WS 的 15 秒超时，同步等必被掐断 |
| 计划的执行与撤销都复用既有 service 写路径（`NodeService` / `AttachmentOps` / 标签更新） | 不是第二套写规则：园丁不直接改 JSON，也不绕过校验 |
| 计划与撤销快照独立落盘（`ai_plans.json`），跨重启可撤 | 不是聊天记录：`ai_chat.jsonl` 只是可清空的缓存 |
| 档案层（`AgentProfile`）只决定身份 / 工具子集 / 开场文案 / 拒绝清单 | 不是多套执行引擎：计划、校验、撤销、卡片渲染全档案共享 |

⛔ 密钥只进不出：`ai_config_get` / `ai_status` 只回「有没有配」和末四位，前端拿不到明文。

---

## 二、入口与抽屉

```
左栏轨道「园丁」（web/js/app-rail.js::renderRail 按 featureActions 分派）
  → web/js/features.js 的 gardener 项 → G.gardener.open()
    → web/js/components/gardener.js::open
      首次：gardener-dom.js 建 DOM → ai_status（档案 / 模型 / 最近计划）→ ai_history（按 12 小时切段）
      之后：只刷新状态；切文件夹 / 打开笔记时 syncScopeOnNavigate 重算「当前文件夹」范围
```

抽屉是覆盖层：宽 404px，层次 `80 遮罩 < 81 抽屉 < 90 设置 < 95 弹层 < 100 toast`（`web/css/gardener.css`）；头部入口：能力面板（🧰，默认收起）、模型设置、关闭；新开对话在会话标签栏的 ＋。
输入区在对话区底部（`web/js/components/gardener-composer.js`）：`＋` 打开工作范围；模式按钮在工作 / 深聊之间切换，深聊仍只把贤者提示词逐字填进输入框、不自动发送；思考程度目前只存本机 `localStorage`，不传给后端，也不影响模型调用；语音按钮只保留 `K.composer.setDictate(fn)` 接口，未接入前点击只给占位提示。
能力面板按 `app/core/agent.py::TOOL_LABELS` 生成三组（只读 / 写操作 / 拒绝清单）；改工具必须同时改这张标签表，否则面板说明会说谎。

---

## 三、工作范围：三档

| 档位 | 前端载荷 | 含义 |
|---|---|---|
| 当前文件夹（默认） | `{mode:'current', ids:[currentId]}` | 当前打开的文件夹及其全部子树；根目录时 `ids: []`，等于全库 |
| 全库 | `{mode:'all', ids:[]}` | 所有节点 |
| 自定义 | `{mode:'custom', ids:[...]}` | 用节点选择器逐个点选的若干根节点（文件夹或笔记，各含子树）；父子同选自动收敛到最上层；最多 `ai_scope_max_ids`（200）个，上限由选择器拦截并提醒 |

范围入口在输入条左侧的 `＋`（原来的独立范围条已撤掉），选中状态在浮层头部显示当前档位摘要。

自定义档复用「移动到…」的节点选择器：吸顶搜索 + 可折叠树，点一行纳入一个范围、可连续点多次；弹层内的范围管理器列出已选范围，支持单个移除与清空。管理器常驻显示 `N / 200`，满额或超限时给红色提醒，超限还会禁用「应用范围」直到移回限额内。被上层范围包含的子节点行标「已包含」且不再可选；反过来选父节点会把它下面已选的根合并进来。确定才写回状态，取消（× / Esc / 遮罩 / 取消按钮）一律不改。

```
web/js/components/gardener-scope.js::scopePayload（只产出 allowed 集合）→ ai_chat_start（scope 随请求带上）
  → app/services/gardener_service.py::GardenerService.resolve_scope（越界一律拒）
    范围外节点在工具层再被 GardenerTools.in_scope 拦一次
```

**深聊例外**：识别到「贤者时间」暗号后，范围一律按全库解析（`ai_deep_scope_all`，默认开、可关）。
不是一个偏好问题：人格库在根目录，跟着「当前文件夹」收窄时，一提到人名检索必然落空，
落空之后模型只会顺着话聊——2026-11-19 用户报的「深聊下不主动检索」就是这么来的。
切换只影响读，深聊里本来也不出计划。

**前端范围只是「告诉后端允许看哪里」，不是安全边界。** 真正的越界判定在 `resolve_scope`
与每个工具的 `in_scope` 里各做一次：模型即使编造出范围外的 id，工具也只回一句拒绝。

---

## 四、一次对话：后台任务 + 轮询

```
web/js/components/gardener-chat.js::send → api.aiChatStart（ai_chat_start，入参 {agent_id, text, scope, at}；`at` 是他眼下开着哪个节点，只告知位置、不参与范围）
  → AIService.start：文本非空、≤4000 字；生成 job_id，起 daemon 线程，立刻回 {job_id, session, agent}
  → web/js/components/gardener-job.js::pollJob（700ms 一次）→ api.aiJob（ai_job）→ AIService.job
      回 {status: running|done|error, steps, result:{text, plan}, error}
      连续 6 次拿不到状态 → 停止轮询并报错（模型卡住时不能一直转圈）
  → 每轮把 steps 交给思考行（`web/js/components/gardener-think.js::setSteps`）；done 后思考行收口，再把文本与计划卡插进对话
```

后端线程里跑的是「系统提示 + 最近历史 + 工具循环」：

```
app/services/ai_service.py::AIService._think → app/services/ai_client.py::ChatClient.chat（OpenAI 兼容 /chat/completions + tools）
  读工具：app/services/gardener_tools.py 直接执行；写工具：只执行 propose_plan → GardenerService.build_plan
  轮数上限 ai_max_rounds（4）：读 → 再读 → 出计划
```

历史写 `data/ai_conversations/<id>.jsonl`：一个标签一个文件，`＋` 建新文件，`×` 归档或彻底删除。
旧 `ai_chat.jsonl` 整份留档、只读不迁（`role=session` 分界标记与 12 小时切段只对它还有解释力）。
`ai_history` 按 `session_id` 只读单个文件，最多 `ai_history_limit`（120）条，坏行跳过而不是整份报错。

### 标签多了之后：标签栏 + 全部对话面板

抽屉固定 404px、一个标签最大 136px，**第三个就开始横向滚**——这是标签栏的物理天花板，
不是样式没调好。所以按角色分开，而不是把标签栏加宽（加宽会直接挤掉对话区）：

| 位置 | 管什么 |
|---|---|
| 顶部标签栏 | 最近几段之间快速切：`＋` 新建、`×` 归档或彻底删除 |
| `☰` 全部对话面板 | 找得到、管得住：搜索、分组、改名、归档、还原、删除 |

面板按今天 / 昨天 / 最近七天 / 更早分组；搜索走 `ai_session_list` 带 `keyword`，一次把活动区
与归档区合成一份结果（正文命中带一小段原文，按最近使用排序）。删除是两步确认：点一次变
「确认删除」，3 秒内再点才真删——面板本身就是弹层，404px 抽屉里再叠一个确认框很难看。

会话名跟梗概一样是**追加行**：会话文件里写一行 `role=title`（`auto` 标记来源）。读取时
**手动 > 自动 > 临时猜**，用户改过的名字自动起名再也顶不掉。没有名字时临时取「第一条有信息量的
用户消息」——跳过「现在进入贤者时间」这种深聊开场，也跳过「我」「嗯」这类过短回复；它只是过渡，
几轮之后会被自动起名盖掉。

自动起名同样在任务终态之后跑，条件是「一条名字都没有」且消息达到 `ai_auto_title_messages`（6）条：
每个会话**只问一次**模型，问出来写 `role=title` 并标 `auto`。重起会让标签在眼皮底下自己改名，
比没有名字更让人摸不着头脑，所以宁可只起一次。

标签一多还有个隐形开销：`list()` 原来每次都要把每个会话文件完整读一遍才算出标题与条数，
而切换标签、新建、任务收尾都会刷新列表——60 段对话实测 **171ms**。现在按 (mtime, size) 缓存
解析结果，命中直接复用，降到 **6ms**；追加 / 改名 / 归档 / 删除都会让它失效，读不到旧内容。

### 会话变长之后：滚动梗概

一次请求带的是「前情梗概 + 最近若干条原文」，梗概是一段随对话增长不断重写的摘要：

```
data/ai_conversations/<id>.jsonl 里追加 role=summary 的独立行（append-only，不重写文件）
  upto 记「已经压到第几条消息」；读取时只取最后一条 summary，注入其后仍未压缩的消息
  触发：未压部分超过 ai_compact_trigger_chars（12000 字）→ 任务终态之后异步压一批
```

| 层 | 进上下文的内容 | 成本 |
|---|---|---|
| 最近 `ai_compact_keep_messages`（8）条 | 原文逐字 | 约 6 千字 |
| 更早的 | 六个小节的梗概：他在说什么 / **当前模式** / 提到的人与事 / 已经说定的 / 没接的话头 / 我的判断线 | `ai_compact_summary_chars`（1000 字）以内 |
| 全部 | 原文永远在磁盘，梗概漏了可以回查 | 不进上下文 |

「我的判断线」是给深层聊天专门加的一节：模型重复论点的根源是忘了上一轮已经推出过什么结论，
把判断写进梗概，下一轮才有「我上轮说到这了」的坐标。

压缩由 `app/services/ai_compact.py::AiCompactService` 调一次无工具补全完成，模型返回空 / 报错 /
超时都只记日志、不写梗概——它是锦上添花，不能拖垮一轮对话，所以调用点放在任务置 done 之后。

### 每轮注入的【当前状态】

系统提示是静态文案，而这一轮的真实处境每轮都在变。所以另起一条 system 消息，
**放在历史之后、用户这一句之前**（`app/core/ai_state.py::state_block`）：

```
【当前状态】
- 范围：全库（771 个节点）
- 他正开着这一页：人格库 / 小岚（id 42）
- 深聊：开着。这一轮按知心朋友说话；他提到具体的人、事、时间、作品，先查一次再开口…
- 计划：gp-ab12「整理情绪标签」已执行 · 执行 3 条 · 15:20
- 变化：gp-ab12 从「待确认」变成「已执行」，改动已经生效，不用再提交一次
- 更早的 24 条已折叠：要原话就用 recall_history 查，不要凭梗概猜
```

三条口径：

- **空项整行不出现**，不写「无」。它是一张现状快照，不是表单。
- **位置只告知，不附加要求**。`at` 由前端 `K.currentNode()` 给，服务端换成「A / B / C（id N）」；
  id 不存在就整行不出现（`app/core/tree.py::focus_text`），宁可不说，也不给假位置。
- **「变化」只在真变过时说**。`ai_service._save` 把当时的 `plan_status` 写进 assistant 行，
  下一轮 `app/core/ai_state.py::plan_change` 拿它跟最新状态比：同一条计划、状态确实不同、
  老行确实记过状态，三条全中才出这一行。老流水没有 `plan_status` 字段时保持沉默。

为什么回执要从 `system_prompt` 搬到这儿：位置太靠前会被当成背景略过。2026-11-19 用户点完「执行」，
下一轮它仍然说计划没提交——同一条事实，写在开头和写在他这句话前面，效果完全不同。

为什么必须异步：`web/js/bridge.js::WS_TIMEOUT_MS` 是 15000ms，一次检索加出计划常要 10–40 秒。
`ai_job` 的轮询走普通请求，WS 断开也照常工作。

---

## 五、工具清单与分页

工具栏分三类命名：**检索**（`search_notes` / `find_by_tag` / `find_nodes`）、
**读取**（`get_note` / `read_attachment`）、**盘点**（`list_*` / `*_overview` / `*_stats` / `*_health`）。
同一件事只留一个入口；`app/core/tool_guides.py::TOOL_USAGE` 给每个工具补一句「何时不该用」，
`tool_specs` 把它拼在声明末尾，模型看到的是「能力 + 边界」一整段。

| 工具 | 面板文案 | 说明 |
|---|---|---|
| `search_notes` | 检索节点 | 标题 + 正文关键词（空格分词、全部命中；严格为零才降级近似 / 拼音首字母），带 tags 与四项指标，分页 |
| `get_note` | 读节点 | 正文片段上限 `ai_note_read_chars`（5000），按字符区间续读 |
| `list_tree` | 看目录 | 层级结构与每行指标，`depth` 最多 2 |
| `list_tags` | 看标签 | 全库标签与使用次数 |
| `find_by_tag` | 按标签筛 | 指定标签（可排除子树）下的节点，分页 |
| `list_attachments` | 查附件 | 按节点 / 名称；`orphan_only` 只看游离附件 |
| `read_attachment` | 读附件 | **只读 .md / .markdown / .txt**，按 att id 单条读，默认 4000 字、最多 6000 |
| `attachment_overview` | 附件分布 | 按节点统计附件数，可排除子树；`orphans` 独立分页 |
| `find_duplicate_attachments` | 重复附件 | 只读候选，`deep=true` 才算哈希 |
| `get_links` | 查链接 | 反链与出链，两侧独立分页 |
| `library_stats` | 全库规模 | 节点数、有正文的节点数（原 `node_stats`） |
| `find_nodes` | 按指标筛 | 正文 / 附件 / 子项 / 引用数区间 |
| `list_descendants` | 列后代 | 不限深度扁平列出全部后代 |
| `scope_overview` | 范围总览 | 当前范围的层级 / 正文 / 附件分布（原 `node_overview`） |
| `link_health` | 链接体检 | 断链、歧义与孤立节点 |
| `check_scope` | 查范围 | id 是否存在、是否在工作范围 |
| `recall_history` | 回看对话 | 翻这段对话自己的原文（不碰库），按关键词从新到旧，`n` 是会话内序号 |
| `board_read` | 看白板 | 读用户**此刻开着**那块板的只读快照（未存盘改动也算）；`outline` / `cards` / `links` / `refs` 四模式 |
| `propose_plan` | 提议变更 | 只生成计划，不执行 |
| `discard_plan` | 丢弃计划 | 扔掉一份**还没执行**的计划（不执行任何条目）；执行过的要回退走卡片上的撤销，一律 `AI_PLAN_STALE` |

### 白板快照：只看眼前这块板

`board_read` 的数据不是磁盘上的 `.canvas`，而是前端每轮随 `ai_chat_start` 传上来的
`board`（`web/js/views/wb-observe.js::payload` 生成）。用户没存盘时磁盘那份是旧的，
AI 只能靠这份快照说对话。它**只读**：没有写模式，也不进 `propose_plan` 的 op 列表。

- `outline`：卡片清单（id / 标签 / 出入度 / 引用状态）+ 前 40 条连线 + 分组；
- `cards`：按 `ids` 取正文，每张最多 300 字、一次最多 5 张；
- `links`：单卡的出链入链，`dir` 只有 `forward` / `both` / `none`；
- `refs`：引用断了或没法核对的卡（默认只看断的）。

三条口径写死在工具说明里：**方向报 `dir` 而不是 from/to；连线没有语义类型、只有
`label`；分组是矩形包含的派生关系，不是 edge。** 常驻状态块只放一行摘要（卡数 /
方向 / 断链 / 孤立 / 未存盘），明细靠模型按需翻。板归属节点在园丁工作范围之外时
`run()` 直接拒绝，与附件 / 节点的范围口径一致。

### 附件正文：被动读取

`read_attachment` 是**按需能力**，不是第二个正文库：

- 只认 `.md` / `.markdown` / `.txt`；PDF、图片、Office 一律回「只能读纯文本」，
  不做 OCR、不做格式转换。
- 只有一个入口参数 `attachment_id`（`att_` 开头，从 `list_attachments` 取），
  **没有目录级或批量读取**；想读整批附件必须由模型显式多次调用，用户看得见每一步。
- 系统提示写明：只在任务确需或用户明确要求时读，不要预读、不要挨个读完，
  只取与当前任务相关的片段。
- 单次默认 4000 字、最多 6000 字，用 `offset` / `next_offset` 续读；
  单文件最多读前 2MB（`app/core/attachment_text.py::MAX_BYTES`），超出标 `file_truncated`。
- 附件名与 `list_attachments` 行上的名字都限长 60 字（超出以 `…` 收尾），防止一个畸形长文件名
  把整个结果挤成截断预览；后缀在限长前取，`suffix` 仍准确。
- 范围与 `list_attachments` 同口径：附件主归属在范围内，或范围内某个节点引用了它；
  游离附件在「当前文件夹」范围下不可读。

> 这一层只保证「能力不开大口子」与「按需读」的规则；**任务相关性由模型判断**，
> 工具无法知道某段文字是否与当前任务有关，所以提示词里的那句约束不能删
> （`tests/test_ai_agents.py::TestGardenerPrompt::test_attachment_reading_is_opt_in` 钉着）。

分页口径统一为 `{total, offset, limit, has_more, items}`（`app/core/gardener_read.py::paginate`），
搜索 / 标签 / 按标签找 / 附件列表都声明了 `limit` + `offset`。系统提示明确要求：
统计 / 分布类问题优先用聚合工具，不许拿 `list_*` 的抽样当全库结果；翻不完就明说限制。

单个工具结果回灌上限 `ai_tool_result_chars`（8000），防止一轮把上下文撑爆。

---

## 六、计划：模型提议不等于执行

```
模型 tool_calls 里的 propose_plan
  → app/services/gardener_service.py::GardenerService.build_plan
    ① app/core/gardener_plan.py::sanitize_ops
       七类操作：move_node / move_attachment / add_tag / remove_tag
                  + rename_node / rename_attachment / append_content（形状在 gardener_plan_edit.py::shape）
       形状校验（必填、类型、标签清洗、去重、单计划 ≤ ai_max_ops=40）
       被拒条目不丢弃，原样回给前端（否则用户以为模型少给了东西）
    ② 本地校验：节点是否存在、目标是否是文件夹、防成环、是否原地、
       标签已存在 / 不存在、附件归属
    ③ _enrich：给每条补 label / from_text / to_text / undo
    ④ 落盘 app/data/ai_store.py::AiPlanStore.add
```

**模型说的不算，校验过了才算。** 一次对话最多一个计划；所有条目都被拒时，
空计划直接 `AiPlanStore.drop`，拒绝原因回给模型让它下轮修正。

计划卡（`web/js/components/gardener-plan.js::editableCard`）只在 `pending` 时可勾选：
支持逐条勾选、全选 / 全不选、取消原因与路径展示。已执行 / 已撤销的卡片转只读
（`web/js/components/gardener-plan-result.js::readonlyCard`），只剩状态与撤销入口。

计划对外形状统一走 `app/core/gardener_plan.py::plan_view`，前端只认这一种。

**提交回执写在工具结果里**，不只写在正文：`propose_plan` 成功返回带
`state: 「已提交。计划卡已经给他了，等他逐条勾选执行——此刻还没有任何改动生效」`。
少了这句，模型会把「我写出了计划」当成「已经改好了」。

**假提交由 `app/core/ai_turn.py::TurnLoop` 兜一次**：正文写了「计划已提交 + 计划码」
但本轮 `job["plan"]` 为空时，把那条回复与一句事实（「你并没有调用 propose_plan，
那个计划码不存在」）塞回上下文再问一次；只补一次，第二次仍这么说就按事实收尾，
结果里标 `plan_missing` 让前端提示。

---

## 七、执行与计划级撤销

```
勾选后点执行
  → ai_plan_exec {plan_id, op_ids}
    → app/services/gardener_runner.py::GardenerRunner.execute
       只跑勾选项，逐条调既有 service：
         移动节点 / 改名节点 → NodeService.move_node / update_node
         移动 / 改名附件 → AttachmentOps.move / rename
         加 / 摘标签、追加正文 → NodeService.update_node / append_content
       一条失败不挡后面，记进 errors；回 {plan, executed, errors}

点撤销（两次点击确认 → 预检 → 整批回滚）
  → ai_plan_undo {plan_id}
    → GardenerRunner.undo
       → app/core/gardener_plan.py::decide_undo
          逐条检查现场是否还是自己改的样子：
            移动：当前 parent 是否仍是 to_parent_id
            附件：当前归属是否仍是 to_node_id
            标签：按原状加回 / 摘掉
            改名联动：比「该篇最后一次写下的哈希」（plan["content_base"]）
          任一冲突 → 整批中止，回 {aborted:true, conflicts, undone:0}，一个字节都不写
          全部通过 → 按相反顺序回滚，回 {aborted:false, undone, plan}
```

**改名联动的比对基准（2026-12-01 修）**：一批里多条改名命中同一篇索引正文时，
逐条拿「计划生成那一刻」的哈希去比，会把同批前一条写下的结果算成「用户手改」——
真实库三份计划 34 条失败全是这一种。现在按计划内累进：某篇**第一次**被本计划碰到
才比计划时刻的哈希（「不覆盖手工改动」这一条没松），之后比「上一条写下的结果」，
基线落盘在计划的 `content_base` 里（撤销预检读的就是这份）。区间同理：执行时按
当前正文重扫 `[[要替换的名字]]` 定位，不写计划里那份会随前一条改名漂移的旧区间。

**`AI_PLAN_STALE` 的统一语义**：计划不存在、状态不是 `pending`（执行时）、
尚未执行或没有可撤销条目（撤销时）、已执行过还想丢弃（丢弃时），一律报这个码，
前端提示「计划已过期，请重新发起」。`AI_PLAN_NOT_FOUND` 用于「这条计划不在列表里」
（`plan_detail` / `plan_drop`）。`AI_PLAN_CONFLICT` 常量保留但当前未使用——撤销冲突走
`aborted + conflicts` 的返回，不抛错。

计划**不会自动清理**：撤销快照必须跨重启存活，所以计划独立落 `ai_plans.json`；
`AiPlanStore.prune`（`ai_plan_keep` 20 个 / `ai_plan_keep_days` 7 天）写好了但全仓没有
调用点，`recent()` 又「pending 一律保留」，所以未执行的计划会一直留在列表里——
这也是必须能手动丢的原因。

### 丢弃一份计划（2026-11-22）

「全部取消」只是把勾去掉（`cancelAll` 改内存里的 `item.canceled`），**不落盘、不改状态**；
要让计划彻底消失只能丢：

```
用户视角                                 园丁视角（工具）
计划卡「丢弃」/ 清单行「丢弃」              用户说「那个废案别要了」
  → 两步确认（2.2s 内再点一次）              → discard_plan {plan_id}
  → ai_plan_drop {plan_id}                       （会校验 agent_id 归属）
    → GardenerService.discard_plan
       只放行 status=pending 且 executed_op_ids 为空
       执行过的一律 AI_PLAN_STALE（撤销快照就在计划里，删计划=删回滚依据）
       → AiPlanStore.drop（整文件原子写，该条从 ai_plans.json 消失）
    → 前端 forget：从 st.plans 与 status.plans 摘掉，
       已画出来的卡原地换成「已丢弃这份计划 · 标题」，清单计数跟着减
```

**待执行计划清单**（`web/js/components/gardener-pending.js`）：开场卡上的入口。
以前只揭示 `pending[0]`，更早的 pending（跨会话、没有 session 字段）在界面上没有
任何入口，既执行不了也删不掉；现在两份以上列成清单（时间 / 标题 / 条数 + 查看 / 丢弃），
只剩一份时退回「继续上一段」直接揭示卡片。点「查看」走 `K.chat.showPendingPlan`，
把老计划按 plan_id 插回当前流水——全仓只有这一处。

园丁自己丢的那条路（`discard_plan`）没有前端事件，所以 `applyStatus` 收尾会调
`K.pending.sync()`：状态里已经不存在的待执行卡就地换成「这份待执行计划已不在列表里」，
避免用户再去点执行、只拿到一句「计划不存在」。

---

## 八、模型与密钥配置

| 键 | 值 | 说明 |
|---|---|---|
| `ai_config_json` | `ai_config.json` | `base_url` / `model` / `api_key`；含密钥，**不进备份** |
| `ai_default_base_url` | `https://api.deepseek.com/v1` | 未配置时的兜底 |
| `ai_default_model` | `deepseek-chat` | 未配置时的兜底 |
| `ai_timeout` | 60 | 单次模型调用超时（秒） |
| `ai_max_rounds` | 4 | 工具循环轮数上限 |

`ai_config_set` 只接受 `base_url` / `model` / `api_key` 三个键；**`api_key` 留空或空串均表示不改**，
不会重置回默认。返回的仍是 `AiConfigStore.public` 形状：`configured` + `key_hint`（末四位）。

`ChatClient` 用标准库 urllib，不引第三方 SDK；401 / 402 / 429 映射成中文原因，
其余 HTTP 错与网络错统一 `AI_REQUEST_FAILED`；未配密钥调 `chat_start` 报 `AI_NOT_CONFIGURED`。

---

## 九、流程 26：园丁对话 → 计划 → 执行 → 撤销

```
① 打开抽屉
  轨道「园丁」→ gardener.js::open → ai_status + ai_history
    → 档案、模型状态（configured / model / key_hint）、最近计划（含 ops）

② 选范围
  gardener-scope.js::scopePayload → {mode: current|all|custom, ids}

③ 发一句话
  api.aiChatStart（ai_chat_start）
    → AiApi.chat_start（只校验）→ AIService.start
      建 job → daemon 线程 → 立刻回 job_id
    → 线程内：system_prompt(profile, scope) + 历史 + 工具循环
      读工具（GardenerTools）直接跑 → propose_plan → GardenerService.build_plan
      sanitize_ops + 本地校验 + _enrich + AiPlanStore.add
      空计划丢弃并把拒绝原因回给模型
      每步写进 job.steps；结果 text / plan

④ 轮询
  gardener-job.js::pollJob 每 700ms → ai_job → steps 交给 gardener-think 渲染
  连续 6 次失败 → 停止并报错；done → 思考行收口 + 文本 + 计划卡

⑤ 勾选执行
  gardener-plan.js::editableCard → ai_plan_exec {plan_id, op_ids}
    → GardenerRunner.execute → NodeService / AttachmentOps（移动 / 改名 / 标签 / 追加正文）
      逐条独立成败 → {plan, executed, errors}
      既有 service 照常发 node:updated / tree:reloaded / attachments:changed
    → 卡片转只读结果卡（gardener-plan-result.js::resultCard）

⑥ 撤销
  gardener-plan-result.js::wireUndo（两次点击确认）
    → ai_plan_undo {plan_id}
      → GardenerRunner.undo → decide_undo 预检
        冲突 → aborted + conflicts，不写盘
        通过 → 逆序回滚 → {undone, plan}
    → 卡片标「已撤销」；失败行原样列出，不覆盖手工改动

⑦ 历史与新开对话
  ai_history（最后一条新开对话标记之后；无标记时按 12 小时分段展示）
  ai_session_new 只写 role=session 分界标记，旧流水一行不删
  ai_history_clear 只清 ai_chat.jsonl，不动计划
  计划不做自动轮转（AiPlanStore.prune 未接线）；不想要了走「丢弃」

⑧ 丢弃
  计划卡 / 待执行清单 → 两步确认 → ai_plan_drop {plan_id}
    → GardenerService.discard_plan（只有 pending 且未执行过才放行）
    → AiPlanStore.drop → 卡片原地换成「已丢弃这份计划」
  园丁侧同一套服务：discard_plan {plan_id}（工具），前端靠 applyStatus 后的
  K.pending.sync() 把已经失效的卡换成一行说明
```

**事件**：园丁本身不发 `ai:*` 事件；执行 / 撤销的效果经既有 service 发
`node:updated`、`tree:reloaded`、`attachments:changed`。前端在计划执行后主动重拉树与当前正文。

---

## 十、档案与边界

| 边界 | 口径 |
|---|---|
| 写操作白名单 | 以 `app/core/ai_tools.py::_OPS_SCHEMA` 的 `kind` 枚举为准（移动 / 标签 / 改名 / 正文 / 链接 / 引用 / 新建 / 删除），全部先过 `propose_plan` |
| 明确拒绝 | 删除、清空回收站、加密、备份还原、批量改正文（已改为 `AgentProfile.refuse` 档案字段，GARDENER 显式声明，回包逐项不变） |
| 只读档案 | `plan_policy='none'` 的档案拿不到 `propose_plan`；执行层拒绝已实现：`_call_tool` 入口先过 `tool_allowed` 白名单，不在档案工具表里的调用直接回 `当前助手只读，不能提交变更计划`，不落计划 |
| 正文编辑 | 追加 / 整段改写 / 定点改写都走计划，执行前逐条预检（加密节点拒绝）；卡片里的 `[[名称]]` / `[名称](att_id)` 只做跳转与打开 |
| 计划与档案 | 计划接口不带 `agent_id`（计划与撤销不随档案变化）；加陪伴型只加一份 `AgentProfile`，不许另造执行路径 |

`can_write` 由「写工具是否为空」推出，不靠提示词约束——模型根本看不见被裁掉的工具。

---

## 十一、常见改动

| 想做的 | 动哪 |
|---|---|
| 加一个只读工具 | `app/core/ai_tools.py::READ_SPECS` + `app/services/gardener_tools.py::READ_TOOLS` 分派与实现 + `app/core/tool_guides.py::TOOL_USAGE` 的一句边界 + `app/core/agent.py::READ_TOOLS / TOOL_LABELS` + `web/js/components/gardener.js::CAP_ICON` 图标，缺一处就会「模型看不到 / 面板说错 / 图标变圆点」 |
| 加一类计划操作 | `app/core/gardener_plan_edit.py::KINDS / shape / undo_step`（新操作）+ `app/core/gardener_plan.py` 汇总 + `GardenerService.build_plan` 校验 + `GardenerRunner._apply` / `_revert`，四处同步 |
| 改系统提示词 | `app/core/agent.py::system_prompt`；输出协议（Markdown / `[[节点]]` / `[附件](att_id)`）也在这里 |
| 改贤者时间 / 深聊文案 | 常驻暗号在 `app/core/agent.py::SAGE_TIME_RULE`（影响所有轮次），在输入区模式菜单选「深聊模式」后逐字填入那段在 `web/js/components/gardener-dom.js::DEEP_PROMPT`；两处改完都要重算 `tests/test_ai_agents.py::_GARDENER_PROMPT_HASH`，并跑一次 `tools/map_check.py --fill` 回填行数 |
| 改轮数 / 超时 / 条数上限 | `app/config.py::CONFIG` 的 `ai_max_rounds` / `ai_timeout` / `ai_max_ops` / `ai_history_*` |
| 调会话记忆（上下文多长、何时压梗概） | `app/config.py::CONFIG` 的 `ai_history_messages` / `ai_history_chars` / `ai_compact_*`；压什么、怎么问在 `app/core/ai_compact.py::prompt_text` |
| 调自动起名（几轮起、起名提示词） | `app/config.py::CONFIG` 的 `ai_auto_title_messages` / `ai_auto_title_rows`；提示词与收口在 `app/core/ai_compact.py::title_prompt` / `clean_title` |
| 调对话面板（高度、分组、按钮） | `web/css/gardener-sessions.css` 的 `.gd-panel*`；交互与搜索在 `web/js/components/gardener-session-panel.js` |
| 换模型或接口地址 | 抽屉「设置」写 `ai_config.json`；代码默认值在 `ai_default_base_url` / `ai_default_model` |
| 改计划卡样式 | `web/css/gardener-plan.css` / `gardener-result.css`；配色只走 tokens |
| 改待执行计划清单 | 逻辑在 `web/js/components/gardener-pending.js`（清单 / 两步确认 / 丢弃 / 状态对齐），样式在 `web/css/gardener-pending.css`；丢弃走 `ai_plan_drop`，别在前端自己改 `ai_plans.json` |
| 改抽屉分区 | 按职责拆在 `web/js/components/gardener-*.js`，共享状态只放 `G.gardenerKit` |

---

## 十二、排查

| 现象 | 先看 |
|---|---|
| 发送后一直转圈 | `ai_job` 是否返回 running；连续 6 次失败会停；后端日志里线程是否起 |
| 报「还没配置模型」 | `ai_config.json` 是否有 `api_key`；`ai_status` 的 `configured` |
| 401 / 402 / 429 | `ChatClient._http_error` 已映射中文原因；核对 base_url 与余额 |
| 模型说「不能访问该范围」 | `scope` 是否只带了当前文件夹；自定义是否超过 200 个根 |
| 计划卡不出现 | 模型是否调了 `propose_plan`；`build_plan` 是否把所有条目都拒了（拒绝原因在卡片里） |
| 执行报 `AI_PLAN_STALE` | 计划不存在或已执行 / 已撤销；让用户重新发起 |
| 深聊里说到人名 / 旧事却不查库 | 查 `data/ai_tools.jsonl` 该轮 `tools` 是否为空数组——空转说明它把「查库」读成了「变回助手」；先确认 `SAGE_TIME_RULE` 里那句检索义务还在。实测口径：无义务句时 5 次里 0~1 次主动查，有义务句时 8/8 |
| 撤销整批中止 | 现场被手工改过：按 conflicts 里的 op 逐条核对，不要强行覆盖 |
| 有份计划怎么都删不掉 | 先看卡片底部有没有「丢弃」（`ai_plan_drop`）；“全部取消”只改勾选、不落盘。计划是 pending 且没执行过才允许丢，执行过的走撤销。历史遗留的 sessionless pending 若在界面上够不到，看开场卡的待执行清单（`gardener-pending.js`），两行以上会列全 |
| 卡上点执行只报「计划不存在」 | 计划已被丢弃或清理：`applyStatus` 后 `K.pending.sync()` 会把这类卡换成一行说明，若没换说明状态没刷新（查 `ai_status` 的 `plans`） |
| 重启后撤不回来 | `ai_plans.json` 里那条是否还在（清理只有手动丢弃，`prune` 未接线）；被清过就撤不回来 |
| 历史缺一段 | 按 12 小时切段；`ai_chat.jsonl` 里 `ts` / `session` 是否连续 |
| 标签栏里名字还是「遇到过 小岚」这种临时标题 | 说明自动起名还没跑：查 `ai_auto_title_messages`、以及日志里「会话自动起名」有没有报错（模型余额 / 超时都会静默跳过） |
| 改名之后再聊几轮，名字又变回去了 | 不该发生：手动名永远压过自动名。查会话文件里最后一条 `role=title` 的 `auto` 是不是 `false` |
| 会话越聊越长、开头像被忘了 | 看会话文件里有没有 `role=summary` 行：没有说明还没到 `ai_compact_trigger_chars`；有但 `upto` 不前进，查日志里「会话梗概压缩」是否报错 |

---

## 十三、无 GUI 验证

```bash
python -m unittest tests.test_api_wiring          # ai_* 扁平方法与 handler 对齐
python -m unittest discover -s tests -t .         # 全量回归
node --check web/js/components/gardener.js        # 以及改动过的 gardener-*.js
python tools/map_check.py --baseline                         # 体量 / 依赖 / 漂移 / 锚点 / 禁区
python tools/_plan_drop_probe.py                   # 真机：待执行清单 / 两步丢弃 / 卡片失效（stub，不写数据）
python tools/gardener_routing_cases.py            # 工具选择用例集自检（零 token，改名后必跑）
python tools/gardener_eval.py --check             # 同上，从评测入口校验
python tools/gardener_eval.py --arm routing --thin 5   # 真跑模型选择率（烧 token，需配置 Key）
```

工具改名 / 改声明后，`tests/test_gardener_routing_cases.py` 会在全量回归里挡住漏改的
用例；`--check` 可随时单独跑，不碰真实库、不需要密钥。真跑模型臂的用例与判定口径
在 `tools/gardener_routing_cases.py`，结果落在 git 跟踪目录之外。

纯逻辑可脱离界面验证：`sanitize_ops` / `decide_undo` / `plan_view` 都是无 IO 的纯函数，
可直接用真实计划字典喂给 `tests/` 里的临时用例。端到端需要真实模型密钥，
建议用 `main.py --browser` 打开抽屉，先问一句只读问题（如「这个库有多少篇笔记」），
再试一条移动计划，确认勾选 / 执行 / 撤销三态。

---

## 相关

- 加接口 / 加事件的通用清单：[04-常见任务how-to.md](../04-常见任务how-to.md)
- 分层与 R3（service 不互引）、R5（不反向调 UI）：[02-架构与分层.md](../02-架构与分层.md)
- 依赖安装与启动模式：[01-快速上手.md](../01-快速上手.md)
