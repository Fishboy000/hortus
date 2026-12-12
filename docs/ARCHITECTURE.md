# 架构说明（对外版）

> 给想参与或修改本项目的人看的精简架构图。
> 内部维护契约与逐文件索引在 `PROJECT_MAP.md`，实现细节在 `docs/`。

## 这是什么

一个本地优先的桌面笔记应用：数据存在本机 JSON 里，前端是无需构建链的原生脚本，
后端是 Python 标准库 + 少量依赖。可选接一个 AI 助手（自带 Key，BYOK），
以及一只会在桌面上走动的小助手「大肥鱼」。

**仅支持 Windows**。默认用 Tk 原生宿主，获得自绘边框和内置浏览器标签页；`--app` 可退回轻量的 Edge 应用窗口。

## 分层与依赖方向

```
web  ──►  api  ──►  services  ──►  data  ──►  core
                       │                        ▲
                       └────────►  core ────────┘
  platform（窗口、进程；独立，不参与业务依赖）
```

| # | 规则 | 为什么 |
|---|---|---|
| R1 | `core` 不 import 上层，无 IO / UI / 框架 | 纯逻辑才能脱离环境单测 |
| R2 | `data` 只依赖 `core`，不知道业务规则 | 「删除」是软删还是硬删由 service 决定 |
| R3 | `services` 之间禁止相互 import | 需协作走 `events`，或由 `api` 编排 |
| R4 | `api` 是唯一暴露面：校验 → 调 service → 序列化 | 业务规则漏进 api 层就再也收不回来 |
| R5 | `service` / `data` 永不反向调用 UI | 旧版每个 manager 都持有主窗引用，文件拆了耦合没拆 |
| R6 | `platform` 独立 | 只被 `main.py` 与 `api` 少量使用 |

`config` / `errors` / `events` / `logging_setup` / `bootstrap` 属基础设施，任何层可 import；
`api` 内部允许 `bridge → handlers → dto` 同层装配。

**R5 是最重要的一条**：需要通知前端就发 `events.emit`，由 bridge 广播，
绝不把窗口或 DOM 引用传进业务层。

## 目录总览

| 目录 | 职责 |
|---|---|
| `app/core/` | 纯计算与数据结构：树、标签、链接解析、收藏、附件规则、计划校验、人格与提示词 |
| `app/data/` | 原子读写 JSON、`.bak` 快照、Repository、附件索引与搬运 |
| `app/services/` | 用例编排与业务规则，一个领域一个文件 |
| `app/api/` | `bridge.py` 统一入口，`handlers/` 校验，`calls/` 是对外扁平方法名 |
| `app/platform/` | HTTP/WS 服务、窗口、单实例、系统交互 |
| `app/migrations/` | 首次启动的数据初始化 |
| `app/ext/` | 可选功能扩展 |
| `web/` | 原生 JS 前端，IIFE 挂 `window.Garden`；`js/components/` 按功能分文件 |
| `tools/` | checker、冒烟测试、回归探针 |
| `tests/` | 单元测试与集成测试 |

## 一次请求怎么走

**JS → Python**（调用）：

```js
const r = await Garden.bridge.call('nodes_get', { id: 123 });
// 默认 WebSocket /ws；未连上自动回退 POST /api/nodes_get
// 统一信封：{ok:true, data} | {ok:false, error:{code, message}}
```

三条传输按优先级：pywebview `js_api` → 同源 `/ws`（主路径，请求-响应 + 推送）→ `POST /api/<扁平方法名>`（回退）。
最终都进 `app/api/bridge.py::Api.invoke`。

**Python → JS**（推送）：

```python
events.emit('node:updated', {'id': 123})
# → bridge.attach_hub → hub.broadcast → /ws（web/js/bus.js）
```

命名约定：接口逻辑名 `域.动作`（`nodes.create`），扁平方法名 `nodes_create`；事件名 `域:动作`（`node:updated`）。

## 为什么必须有本地服务

前端脚本本身能加载，但 `fetch('/api')`、附件和封面都要求同源 HTTP。
`app/platform/http_server.py::WebServer` 只绑 `127.0.0.1`，端口由系统分配（`port=0`）。
**不要直接双击 `web/index.html`**，那样接口和附件都拿不到。

所有 HTTP / WS 入口先过 `app/platform/http_guard.py`：Host 必须是回环名（挡 DNS rebinding），
浏览器写请求的 Origin 必须是本机页面且 `Sec-Fetch-Site` 不是 `cross-site`（挡跨站写与 WS CSWSH），
`/api` 只收 `application/json`。

## 并发与超时

- `GardenStore.lock`（RLock）保护内存库与落盘，`Api.invoke` 用同一把锁串行执行；
  模型调用、备份 / 还原都已拆成后台任务，不要新增同步长任务。
- 同一 WebSocket 连接的发送锁让推送与响应不会把帧写花。
- WS 请求 15 秒超时；HTTP 兜底用 `AbortController` 同样 15 秒中止。

## 数据模型与存储

- 核心数据是 `garden.json`（节点元数据 / 树 / 设置）和正文。新建库默认把正文放在
  `node_contents.json`；若库中已有 `contents/index.json`（旧库或手动迁移后），
  Repository 改走 `contents/`（一篇一个 `<id>.md|.enc` + 可重建索引）。
  两种模式都由 `app/data/repository.py::GardenStore` 隔离，
  **任何地方都不得绕过 Repository 直接读写正文文件**。
- 写入走 `app/data/json_store.py::atomic_write`（正文分片走 `atomic_text_write`），
  整库结构写入先留 `.bak` 快照；逐篇历史由 `node_history/` 负责。
- 数据与 Repository 接口隔离，未来换 SQLite 只需替换 `data/` 实现，不动 `services`。
- 可选整库加密：PBKDF2-HMAC-SHA256 派生 KEK 包裹数据密钥，Fernet 加密正文。
- `data/` 不入库。首次启动在目录缺失时初始化空库；旧版数据导入走环境变量
  `GARDEN_LEGACY_DATA_DIR` / `GARDEN_ATTACHMENTS_DIR`，不设就完全无感。

## 启动模式

| 命令 | 效果 |
|---|---|
| `python main.py` | 本地服务 + Tk 原生宿主（默认）：自绘边框 + 内置浏览器标签页 |
| `python main.py --window` / `--native` | 同默认（显式写法，保留给脚本 / 老命令） |
| `python main.py --app` | Edge 应用窗口：无地址栏 / 标签栏，没有内置浏览器 |
| `python main.py --browser` | 普通浏览器标签，可开 DevTools |
| `python main.py --pywebview` | 实验窗口，没有内置浏览器 |
| `python main.py --no-open` | 只起服务、打印地址 |
| `python main.py --headless` | 只加载数据做只读自检，跳过单实例判定 |

单实例判定是「pid 还活着 + 服务还能应答」；原生宿主会把原窗口叫回前台，不会开出第二个进程。

## 扩展一个新功能

按依赖方向自底向上：`core`（纯逻辑）→ `data`（如需新读写）→ `services`（用例）→
`api`（handler + calls 分片）→ `web/js/api.js` + `web/js/components/` → `tests/`。
每一步该动哪些文件，见 `docs/04-常见任务how-to.md`。

## 深入阅读

- `docs/01-快速上手.md`：环境、启动、自检清单
- `docs/02-架构与分层.md`：更细的架构与分层说明
- `docs/03-代码分块规范.md`：体量阈值与职责判据
- `docs/04-常见任务how-to.md`：**改 X 该动哪几处**（最常用）
- `docs/04-模块手册/`：按模块拆的详细手册
- `docs/MODULES.md`：模块速查（对外版）
