# 参与贡献

欢迎 fork、改造、提 issue 和 PR。这个项目首先希望**招人一起把它变得更好**，
所以贡献门槛刻意压得低：不需要给我发邮件报备，开个 issue 说清楚你想做什么即可。
参与前请先读 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)。

## 你能做什么

- 报 bug：按 `.github/ISSUE_TEMPLATE/bug_report.md` 填环境、复现步骤和预期行为。
- 提想法：按 `.github/ISSUE_TEMPLATE/feature_request.md` 说清使用场景，不必先给完整设计。
- 改代码 / 改文档：自己 fork → 改 → 跑检查 → 提 PR，流程见下。
- 改造自用：允许，不需要通知；如果你愿意把改造发回来，非常欢迎。

**授权范围**：非商业使用、修改、fork、转发、提 PR 都自由；任何商业使用需要先取得作者书面许可。
桌宠素材是第三方 CC BY-NC-SA 4.0 资源，**不在商业许可范围内**，也**不随主仓库分发**；
仓库里只有 `web/assets/pet/README.md`，素材通过独立可选包安装。详见 `LICENSE`、
`web/assets/pet/README.md` 与 `THIRD_PARTY_NOTICES.md`。本项目仅支持 Windows。AI 能力走 BYOK
（贡献者自己填 Key），仓库里不应出现任何密钥。

## 动手前先读这些

| 目的 | 文档 |
|---|---|
| 跑起来 | `docs/01-快速上手.md` |
| 明白为什么这么分层 | `docs/02-架构与分层.md` |
| 改 X 要动哪几处 | `docs/04-常见任务how-to.md`（最常用） |
| fork 后自己改版 / 让 AI 接手 | `docs/05-改版与AI协作.md` |
| 开分支、推送、发版 | `docs/06-分支与发版流程.md` |

更详细的架构与模块索引在 `docs/ARCHITECTURE.md` / `docs/MODULES.md`；
维护者与自动化代理的维护契约在 `PROJECT_MAP.md` §〇 与 `AGENTS.md`。
只是手工改几行，不必先通读这两份；准备 fork 后交给 AI 改版，按
`docs/05-改版与AI协作.md` 的提示词把相关章节交给它。

## 开发流程

1. 从当前默认分支切一条分支，**一次只做一件事**。
2. 按 `docs/04-常见任务how-to.md` 找到该动的层，自底向上改：
   `core` → `data` → `services` → `api` → `web`。
3. 改代码同步改文档：新增 / 改名的符号、接口、事件、配置项要登记到
   `PROJECT_MAP.md` 对应小节；**不写行号**（写 `路径::符号名`），**不写动态计数**
   （由 checker 实测回填）。
4. 跑完下面的检查再提 PR。

## 三条铁律

1. **文档里不写行号**：指向代码一律 `路径::符号名`。行号会随编辑漂移。
2. **文档里不写动态计数**（文件数、行数、备份数）：这类数字由 `tools/map_check.py` 实测回填。
3. **改完代码必须跑 `tools/map_check.py --baseline`**：基线内必须通过；确有理由保留的新偏差，
   在 PR 描述里逐条写明原因。

## 结构上的硬约束

- 依赖严格单向：`web → api → services → data → core`，`platform` 独立。
- `services` 之间禁止相互 import；需要协作走 `events` 或由 `api` 编排。
- **业务层不持有窗口 / DOM 引用**。要通知前端就发 `events.emit`，由 bridge 广播。
- 纯计算下沉 `core`，能写成纯函数的就别塞进 service。
- 函数单一职责：取数 / 计算 / 存盘 / 通知不混装；编排函数只调谁、不管怎么算。
- 禁止 `utils.py` / `helpers.py` / `common.py` / `misc.py` 这类语义垃圾桶。
- 任何地方都不得绕过 `Repository` 直接读写 JSON。

体量红线（文件 / 函数 / 参数 / 嵌套 / 圈复杂度）见 `docs/03-代码分块规范.md`。
**撞线先问职责是不是多了，不要为了过线做代码塑形**；确实拆不动的，在 PR 里写明理由。

## 交付前自检

```bat
.venv\Scripts\python tools/map_check.py --baseline
.venv\Scripts\python -m unittest discover -s tests -t .
.venv\Scripts\python tools/smoke_test.py
```

改过前端的还要跑无头 JS 回归：

```bat
.venv\Scripts\python tools\probes.py smoke
```

先看 `python tools/probes.py list` 里的环境依赖；真实 Edge / 真窗口类探针不进入 smoke，
用法见 `tools/probes/README.md`。`tools/_rf_check.js` 需要真实库夹具，单独跑，步骤也在那份说明里。

`map_check --baseline` 会读取 `.github/map_check_baseline.txt`：当前有若干既存单文件体量超标，但退出码 0 就表示**你没有新增 FAIL**。
要看完整问题清单，去掉 `--baseline` 再跑；如果你顺手修掉了既存项，请在 PR 里单列。

## 提 PR

用 `.github/PULL_REQUEST_TEMPLATE.md`，写清：

- 改了什么、为什么这么改（不是只列文件名）
- 影响了哪些层、有没有新增 / 改动 API 或事件
- 上面四项检查的结果
- 如果你改了桌宠素材或提示词：注明许可与「大肥鱼」形象约束仍然成立；新素材不要提交到主仓库，
  按 `web/assets/pet/README.md` 的包格式单独交付

## 数据纪律

- `data/`、`backups/`、`restore/`、`logs/`、`reports/`、`工程文档/` 都不入库；
  `git add -A` 前先看 `git status`。
- 不要提交真实笔记内容、真实路径或任何 API Key。测试请写在临时目录。
- 默认不 commit 到上游仓库：这是 fork 工作流，PR 从你自己的仓库发。
