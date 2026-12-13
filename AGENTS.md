# AGENTS.md · 维护者 / 自动化代理约定

> 本文件首先是维护者 / 自动化代理的纪律，不是项目导览。外部贡献者先读 `CONTRIBUTING.md`；
> 如果你是从公开仓库 fork 出来、让 AI 改版，也可以把本文件直接作为 AI 的纪律约束，项目导览看
> `README.md` 与 `docs/05-改版与AI协作.md`。
> 入口指针：`PROJECT_MAP.md` §〇 与 `docs/README.md`；冲突时以原文为准。

## 收尾提交（强制）

`git add` / `git commit` / `git push` 之前，必须先读 `docs/06-分支与发版流程.md` 的「标准流程」和「发版纪律」，并在当前会话里逐项确认：

- [ ] `git status -sb` 已看：当前分支不是 `main`（代码改动必须是 `feature/*` 或 `fix/*`；`main` 只接极小文档修正）。
- [ ] 暂存区只有本次预期文件；没有 `data/`、`logs/`、`backups/`、密钥、桌宠 webm。
- [ ] `python tools/map_check.py --baseline` 通过；改过代码的对应测试通过。
- [ ] commit message 说明「改了什么、为什么」，不是只写文件名。
- [ ] `git push` 只推当前功能分支；没有 `--force`，没有把 tag 打到 `feature/*` / `test`。
- [ ] push 后 `git status -sb` 不再显示 ahead；需要合并时走 PR。

没有读，或任何一项没确认，停在「待提交」，不要执行 `git add` / `commit` / `push`。

## 三条铁律

1. **文档里不写行号**：指向代码一律 `路径::符号名`（C1）。行号随编辑漂移，且不能手算平移。
2. **文档里不写动态计数**（文件数、行数、备份数）。这类数字由 `python tools/map_check.py` 实测回填（C2）。
3. **改完代码必须跑 `python tools/map_check.py`**，不达标不交付（C3）。

细则见 `PROJECT_MAP.md` §〇 维护契约（标题自带「违反即视为交付不合格」）。

## 动手前读哪份

| 你要干什么 | 读这个 |
|---|---|
| 第一次接手 | `PROJECT_MAP.md` §〇–§二 → `docs/01-快速上手.md` |
| 改代码 / 加功能 | `docs/04-常见任务how-to.md` → `docs/03-代码分块规范.md` |
| 理解架构 | `PROJECT_MAP.md` §二 → `docs/02-架构与分层.md` |
| 开分支 / 推送 / 发版 | `docs/06-分支与发版流程.md` |
| 排查问题 | `PROJECT_MAP.md` §十 禁区 → `docs/01-快速上手.md` 末尾自检 |

## 代码体量纪律

**体量是结果，职责是原因。** 撞红线时先问「这东西是不是干了不止一件事」，不是先问「怎么压到线以下」。

- **切法**：按「数据 / 计算 / IO」三方向切，或按「这条链路什么时候被调用」切。
  **不是随手切两半，更不是按行数切。**
  反例：把一个大类按行数硬拆成多个文件，文件拆了、耦合没拆——这叫「合规的堆砌」。
- **禁止为过线而塑形**：把 import 收成一行、一行塞多条语句、整行替换塞进逻辑。checker 的 `体量-压缩` 能抓单行多语句，但抓不全；塑形比超标更坏，它把复杂度藏起来。
- **阈值是 FAIL 兜底，不是目标**：单文件 WARN 恒 200；FAIL 按角色分档，业务逻辑 400 / 声明·规格表 500 / 测试 600。单函数 30/50，编排函数 25/30，参数 4/5，嵌套 2/3，圈复杂度 8/10。（完整表见 `docs/03-代码分块规范.md`）
- **不许因为撞线就放宽阈值**。唯一例外是某个物种**从没被定档过**（例如纯样式表），首次定档必须写明理由并落进 `tools/map_check.py` 的档位表。
- **撞线但确实拆不动**：允许保留，但必须在对应模块手册或 PR 描述里写明「为什么不拆」「拆了要付出什么代价」。
  留一处有理由的 FAIL，好过硬拆出几份靠 `<link>` 顺序隐式依赖的文件。

分档表与豁免清单以 `tools/map_check.py` 的 `FILE_LINE_TIERS` / `DECLARATION_FILES` 为准；拿不准按业务逻辑档（更严）算。

## 禁区

正文见 `PROJECT_MAP.md` §十。另有三条常年踩的：

- **不入库**：`data/ backups/ restore/ logs/ reports/ 工程文档/`、`pet-demo/`、`.screenshots/`、`tools/_shots/`、`assets/images/`。`git add -A` 会吞，add 前先 `git status` 核对。
  例外：**`web/assets/pet/` 只跟踪 `README.md`**；桌宠素材是第三方 CC BY-NC-SA 4.0，默认不入库（`.gitignore` 已挡），安装后也不要把 webm / `manifest.json` 提交回来。
- **默认不 commit**：在作者的工作副本里等作者明确要求；外部 fork 按 `CONTRIBUTING.md` 的 PR 流程提交到自己的仓库。
- **探针在临时副本上跑**，不动真实 `data/`；浏览器探针**串行**跑（并发撞 CDP 端口）。

## 验收

```bash
python tools/map_check.py --baseline   # 相对 .github/map_check_baseline.txt 不新增 FAIL
python tools/map_check.py --fill       # 改过文件行数后回填 §三
python tools/probes.py smoke       # 无头前端回归；Edge / 真窗口探针见 tools/probes/README.md
```

`--fill` 只覆盖 §三 已登记且带数字列的行；**新登记的行必须自带 `| 行数 | ✅ |` 两列**，否则永远缺。
