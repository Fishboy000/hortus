# Hortus（数字花园）

> A local-first digital garden for notes, links and graphs.
>
> 中文名「数字花园」，英文名 **Hortus**；内部存储与代码标识仍沿用 `garden`，老数据无需迁移。

本地优先的个人知识库与写作应用（Windows 桌面版 + Android 手机版）：树形笔记、正文 Markdown、标签、双向链接、附件、知识图谱、内置浏览器、备份还原、整库加密，以及一个会说话的桌宠「大肥鱼」（素材需单独安装）和一个可调用工具的 AI 助手「园丁」。

本项目按 **vibecoding** 方式开发：人负责目标、边界和验收，AI 在既有分层、文档和门禁内做小步实现。想 fork 后自己改版，或把仓库交给 AI 接手，先读 [`docs/05-改版与AI协作.md`](docs/05-改版与AI协作.md)。

- **后端**：Python 3.11+，分层 `core → data → services → api`，无 Web 框架
- **前端**：原生 JavaScript（IIFE 挂 `window.Garden`），**无构建链**，改完刷新即见
- **存储**：本地文件（`data/`：`garden.json` 树 + `node_contents.json` 正文；若库中已有 `contents/index.json`（旧库或手动迁移），正文改走 `contents/` 按 id 分片），运行时产生，**不随仓库分发**
- **已验证环境**：Windows 11；免安装便携包（内置 Python 3.11）与源码运行均已验证。默认原生窗口需要 WebView2 Runtime（Win11 自带），`--app` 模式需要 Edge。Android 客户端支持 Android 8.0+（arm64-v8a），与桌面端共用同一份 `app/` 与 `web/` 代码

## 平台支持

| 平台 | 状态 | 说明 |
|---|---|---|
| Windows 11 | **支持** | 当前验证环境；免安装便携包和源码运行都可使用。默认原生窗口需要 WebView2 Runtime（Win11 自带），`--app` 模式需要 Edge |
| Windows 10 22H2 | 未验证 | 便携包没有在无 WebView2 的 Win10 机器上做发布验证，不承诺可用；如自测通过欢迎反馈 |
| macOS / Linux | 不支持 | 窗口、快捷方式、回收站等平台层按 Windows 实现 |
| Android 8.0+ | **支持** | 原生 WebView + 内嵌 CPython 壳，一键 APK 安装；与桌面端共用笔记库格式，支持局域网配对同步与 App 内更新 |

- 普通用户：Windows 下载 **免安装便携包**，解压后双击启动；Android 下载 **一键安装 APK**。两者都不需要自己安装 Python。
- 开发者：源码运行需要 Python **3.11+**（实测 3.11.9；3.13 未做发布验证）。
- 分发方式：提供源码、Windows 免安装便携包与 Android APK；暂不提供 Windows 安装器 / MSI。
- 默认首次启动会在程序目录内初始化空库；不会上传笔记内容。

## 界面预览

![Hortus 笔记编辑界面](docs/assets/screenshots/03-editor.png)

*笔记编辑：树形目录、Markdown 正文、反链与大纲。*

| 知识图谱 | 欢迎页 |
|---|---|
| ![知识图谱](docs/assets/screenshots/02-graph.png) | ![欢迎页](docs/assets/screenshots/01-welcome.png) |

---

## 快速开始

### 普通用户：免安装便携包（推荐）

1. 打开 [Releases](https://github.com/Fishboy000/hortus/releases)，下载最新的 `Hortus-x.y.z-win64.zip`。
2. 解压到一个**可写目录**，例如 `D:\Apps\Hortus` 或桌面上的普通文件夹；不要放在 `C:\Program Files`，也不要直接在压缩包里双击。
3. 双击 `启动 Hortus.bat` 或 `Hortus.exe`。首次启动会在程序旁边生成 `data/`、`logs/`，不需要安装 Python。
4. 需要桌面图标时，双击 `创建桌面快捷方式.bat`。

便携包内置 Python 3.11 与运行依赖；升级时保留原来的 `data/` 即可。默认原生窗口需要 WebView2 Runtime（Windows 11 自带）；没有 WebView2 时会回退到 Edge 应用窗口。未签名的 exe 可能触发 SmartScreen，详情见包内 `使用说明.txt`。

### 普通用户：Android 一键安装包（推荐）

1. 打开 [Releases](https://github.com/Fishboy000/hortus/releases)，下载最新的 `Hortus-x.y.z-android-arm64.apk`（也可直接安装）。
2. 在手机上允许「安装未知应用」后点击 APK 安装；首次启动按引导授予存储 / 所有文件访问权限，数据默认放在 `Documents/Hortus`。
3. 手机端设置 → 数据与备份可扫码配对桌面端，局域网自动同步笔记与正文。
4. App 内更新：设置 → 关于 → 「更新地址」已默认指向 Releases 的 `latest-android.json`，点「检查更新」即可下载并覆盖安装新版本。

Android 客户端与桌面端共用同一份业务代码和本地库格式；开发者构建、签名与 Release 说明见 [`android/README.md`](android/README.md)。

> 全新库首次启动会先显示约 1–2 秒中性启动页「正在打开你的花园…」，随后直接进入欢迎页；默认不启用登录门禁。需要本机密码保护时，在「设置 → 登录」中开启。已有库的密码和开关保持不变。

### 开发者：源码运行

```bash
# 1. 建环境（需要含 tkinter 的 Python 3.11+）
python -m venv .venv
.venv\Scripts\python -m pip install -U pip
.venv\Scripts\pip install -r requirements.txt

# 可选：实验窗口 --pywebview、快捷方式工具、开发依赖
.venv\Scripts\pip install -r requirements-dev.txt

# 2. 启动（默认原生窗口：自绘标题栏 + 内置浏览器标签页）
.venv\Scripts\python main.py

# 其它模式
.venv\Scripts\python main.py --app       # 轻量外壳：Edge 应用窗口（没有内置浏览器）
.venv\Scripts\python main.py --browser   # 普通浏览器标签，方便 DevTools 调试
.venv\Scripts\python main.py --window    # 显式写默认路径（--native 同义）
.venv\Scripts\python main.py --no-open   # 只起本地服务，打印地址
.venv\Scripts\python main.py --headless  # 加载数据并自检，不开界面（空目录会先初始化空库）
```

前端必须通过本地 HTTP 服务加载；`fetch('/api')`、附件和封面都要求同源。**不要直接双击 `web/index.html`**。

## 桌面快捷方式（Windows）

- **便携包**：双击包内的 `创建桌面快捷方式.bat`，会在桌面生成 `Hortus.lnk`；它指向当前解压目录的 `Hortus.exe`，移动文件夹后重新运行一次即可。
- **源码运行**：双击项目根目录的 `创建快捷方式.bat`。它会检查 `.venv` 和 `pywin32`，然后生成桌面快捷方式 `Hortus.lnk`，并清掉旧的 `数字花园.lnk`。

源码方式也可以在根目录手动执行：

```bat
.venv\Scripts\pip install pywin32
.venv\Scripts\python tools\make_shortcut.py
```

删除快捷方式：`.venv\Scripts\python tools\make_shortcut.py --remove`。

首次启动会在 `data/` 初始化一份空库。便携包里的 `data/` 固定落在 `Hortus.exe` 同级目录，升级程序时保留它即可；源码模式默认使用仓库根目录的 `data/`。若要把数据放到别处，可设置 `GARDEN_DATA_DIR` 指向一个可写目录。

若要从旧版 `digital_garden/data` 拷一份副本（只读、不动原数据）：

```bash
set GARDEN_LEGACY_DATA_DIR=C:\path\to\old\data
.venv\Scripts\python main.py
```

`GARDEN_ATTACHMENTS_DIR` 可单独指定附件根目录，两者都可在 `app/config.py` 里改默认值。

## AI 功能配置

园丁（AI 助手）与桌宠对话使用 OpenAI 兼容接口，需自备服务地址、模型名与 API Key：

- 应用内：**设置 → 园丁 / AI 模型** 填写 `base_url` / `model` / `api_key`
- 落地文件：`data/ai_config.json`，含密钥，**不进备份、不进 git**
- 未配置时，笔记、附件、图谱、备份等功能全部照常可用

## 数据与隐私

- 默认本地优先：笔记、附件、索引和备份都在本机 `data/` / `backups/`；可选局域网配对同步与 WebDAV / 坚果云加密中转（端到端加密，密钥与同步口令只在本机），不内置遥测或统计上报。
- AI 是可选 BYOK：只有你配置了 `base_url` / `model` / `api_key` 并主动对话时，相关内容才会发往你填的服务；密钥在 `data/ai_config.json`，不进备份、不进 git。
- 整库加密是可选功能：开启后正文用数据密钥加密，主密码只用于包裹数据密钥；忘记主密码无法恢复。
- 仓库不含真实笔记：`data/`、`backups/`、`restore/`、`logs/` 都是运行时目录，已在 `.gitignore` 中排除。

## 内置浏览器插件

- **自动翻译**：内置翻译能力，语种与开关可在插件面板设置。
- **Neat Download Manager 扩展**：若你本机 Edge 已安装 NDM，应用会在启动时自动检测并将扩展接入内置浏览器，提供媒体/附件气泡；可在插件面板里开关。未安装时仅保留内置浏览器自身的原生下载能力，不提供 NDM 气泡。
- **仓库不含 NDM 扩展本体**：它只从你本机已安装的副本读取、在 `data/extensions/` 里打兼容补丁后加载，运行时产生、不入库；不会随项目分发任何 NDM 代码。详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 拓展工具：魔曰加密（需自取）

「魔曰加密」是第三方工具（[SheepChef/Abracadabra](https://github.com/SheepChef/Abracadabra)），采用 **AIPL-1.2 私有许可证**，许可条款与本项目不同，**不随公开仓库分发**。拓展工具面板里保留了入口，点开会看到自取说明：

1. 从[上游 Releases](https://github.com/SheepChef/Abracadabra/releases/latest) 下载静态站点包；
2. 解压后把 `index.html`、`assets/`、`sw.js` 等放进 `web/ext/abracadabra/`；
3. 刷新入口页，检测到文件后自动进入魔曰。

未安装魔曰不影响本项目任何功能。魔曰及其随附字体的许可与本项目商用授权无关，详见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 桌宠素材（可选，需自取）

桌宠「大肥鱼」的 131 个动画 / 音效 / 步态文件约 62 MB，是第三方 **CC BY-NC-SA 4.0** 素材，
**不随主仓库分发**。公开仓库只保留 `web/assets/pet/README.md`，没有素材时前端会跳过桌宠，
笔记、附件、图谱和园丁都照常工作。

发布页会单独提供 `hortus-pet-assets-v0.2.0.zip`，下载后安装：

```bash
.venv\Scripts\python tools\pet_assets.py install --zip C:\path\to\hortus-pet-assets-v0.2.0.zip
.venv\Scripts\python tools\pet_assets.py verify
```

也可以 `--from <目录>` 指向已解压的素材；要换成自己的桌宠，按
[`web/assets/pet/README.md`](web/assets/pet/README.md) 里的文件名和 manifest 约定替换。桌宠素材
禁止商用，Hortus 的商业许可不包含它。

便携包用户不需要 Python：下载素材包并解压，把 `pet` 文件夹复制到 `_internal\web\assets\`，让 `_internal\web\assets\pet\idle.webm` 存在，重启应用即可。

## 自检与测试

```bash
.venv\Scripts\python -m unittest discover -s tests -t .
.venv\Scripts\python tools/map_check.py --baseline
.venv\Scripts\python tools/map_check.py --fill   # 改过文件行数后回填地图 §三
.venv\Scripts\python tools/smoke_test.py         # 静态资源 + 只读链路 + 写入闭环
.venv\Scripts\python tools/probes.py smoke       # 无头前端回归探针
```

`map_check.py` 同时校验体量、依赖方向、文档锚点、接口登记与禁区；本项目要求它作为交付闸门。公开快照带有 `.github/map_check_baseline.txt` 中登记的既存偏差（目前主要是若干单文件体量超标）。日常自检加 `--baseline`，基线内会 PASS；不加该参数会以 FAIL 退出，用于查看完整问题清单。详见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。

## 代码地图

| 路径 | 内容 |
|---|---|
| `main.py` / `app/bootstrap.py` | 启动与装配 |
| `app/core/` | 纯领域逻辑：树、标签、链接、计划校验、人格与提示词 |
| `app/data/` | JSON 仓储、原子写、附件与备份数据层 |
| `app/services/` | 用例编排；服务之间不许互相 import |
| `app/api/` | 唯一对外暴露面：handler + 扁平方法 + WebSocket 推送 |
| `app/platform/` | 窗口、HTTP/WS、内置浏览器、下载等平台能力 |
| `web/` | 原生 JS 前端、CSS、第三方库；桌宠素材需单独安装 |
| `docs/` | 维护手册、模块手册、改版与 AI 协作、分支与发版流程（开发日志不随仓库分发） |
| `packaging/` | Windows 免安装便携包构建脚本、PyInstaller spec、启动与快捷方式脚本 |
| `android/` | Android 原生壳（Chaquopy + WebView）、构建配置与签名 / 发版说明 |
| `PROJECT_MAP.md` | 维护者逐文件索引（模块、接口、事件、配置、禁区） |
| `tools/` | 自检、探针与一次性工具 |

新贡献者建议按 `docs/README.md` → `docs/01-快速上手.md` → `docs/ARCHITECTURE.md` → `docs/MODULES.md` → `docs/04-常见任务how-to.md` 的顺序读；维护者 / 自动化代理再读 `AGENTS.md` 与 `PROJECT_MAP.md`。要 fork 后自己改版，或把仓库交给 AI 接手，从 [`docs/05-改版与AI协作.md`](docs/05-改版与AI协作.md) 开始；分支、提交、推送与发版看 [`docs/06-分支与发版流程.md`](docs/06-分支与发版流程.md)。

## 版本与更新

当前为 `0.3.8`。本批在 0.3.6 / 0.3.7 基础上加入 **三套完整主题包（峡湾 / 墨与纸 / 报刊）**、主题明暗拨动开关、白板 AI 提案增改删卡片与连线、连线重连 / 自动避障 / 大曲线绕行、桌宠新互动与听歌舞蹈、欢迎页返回与搜索清除、欢迎页 / 预览正文的只读右键菜单（手机端支持长按呼出）以及桌宠移动与列表悬停滑块性能优化；同步侧补齐 **WebDAV 加密云端同步**（局域网优先、云端延迟、关闭补传）与首屏预加载优化，并修复内置浏览器翻译、附件引用、单实例唤回窗口等问题。手机端 0.3.8 重点回归了主题包窄屏、长按菜单、导出落共享目录、白板触控工具与返回欢迎页。变更记录见 [`CHANGELOG.md`](CHANGELOG.md)，本版说明见 [`docs/发布说明-v0.3.8.md`](docs/发布说明-v0.3.8.md)，维护者发布流程见 [`RELEASE.md`](RELEASE.md)。

## 许可与致谢

- **原创代码**：采用「源码可见（source-available）+ 非商业主授权 + 商业使用单独许可」——非商业用途可自由使用、修改、fork、分享和提 PR；任何商业用途须事先取得作者书面许可。这是**源码可见许可，不是 OSI 定义的开源许可**。详见 [`LICENSE`](LICENSE)。
- **桌宠形象与动画素材**：来自 [PC2005-cloud/dsh-pet](https://github.com/PC2005-cloud/dsh-pet)（经 MerZlin/dsh-pet-indesktop 整理搬运），CC BY-NC-SA 4.0，**禁止商用**。原型「溟月」出自画师 @上善无形，DeepSeek 版女仆鲸鱼娘设计出自 @ZipZipPipe；素材已做切段改编，**不随主仓库分发**，只通过独立可选素材包提供。商业许可**不包含**该素材，商用者须自行向权利人取得授权或替换素材。详见 [`web/assets/pet/README.md`](web/assets/pet/README.md) 与 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
- **其余第三方依赖**（Pillow、cryptography、D3.js、translate.js 等）的许可证见同一份声明文件。
- **白板交互设计**参考了 Obsidian Canvas；数据采用开放的 JSON Canvas 1.0 格式，未使用其源码或品牌资产。

欢迎提 issue 讨论建议，或 fork 出去做自己的 Hortus。参与前请读 [`CONTRIBUTING.md`](CONTRIBUTING.md) 和 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)。安全问题请按 [`SECURITY.md`](SECURITY.md) 私下报告，不要公开贴利用细节。商用授权请通过 GitHub issue 联系作者。
