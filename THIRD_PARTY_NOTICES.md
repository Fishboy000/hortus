# 第三方声明 / Third-party notices

本文件列出本项目代码与随附资源中使用的第三方组件。本项目**原创代码**采用「非商业主授权 + 商业使用单独许可」（见根目录 `LICENSE`）；
**桌宠形象素材**另有许可，见下方「素材」一节；该素材不随主仓库分发，本项目许可不适用于该素材。

核对日期：2026-12-13。版本号取自当前开发环境，实际分发时以随包附带的许可证文件为准。

## 一、Python 运行依赖

| 组件 | 本次核对版本 | 许可证 | 用途 |
|---|---|---|---|
| Pillow | 13.0.0 | MIT-CMU（Pillow 随附 LICENSE） | 缩略图、登录壁纸缩放 |
| tinytag | 2.3.2 | MIT | 音乐文件元数据读取 |
| imageio-ffmpeg | 0.8.1 | BSD-2-Clause | 视频封面抽帧（自带静态 ffmpeg） |
| Send2Trash | 2.1.0 | BSD-3-Clause | 删除文件进系统回收站 |
| tkwebview | 0.3.0 | MIT | 原生宿主 `--window` / `--native` 的内置浏览器 |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | 整库加密（PBKDF2-HMAC-SHA256 + Fernet） |

## 二、Python 开发 / 实验依赖

| 组件 | 本次核对版本 | 许可证 | 用途 |
|---|---|---|---|
| pywebview | 6.2.1 | BSD-3-Clause | 实验窗口 `--pywebview` |
| pywin32 | 312 | PSF（Python Software Foundation License） | 创建桌面快捷方式 |

## 三、前端随附库

| 组件 | 版本 / 位置 | 许可证 | 上游 |
|---|---|---|---|
| D3.js | v7.9.0，`web/vendor/d3.v7.min.js` | ISC | https://d3js.org |
| translate.js（国际化自动翻译） | `web/vendor/translator.js` | MIT，作者：管雷鸣 | https://github.com/xnx3/translate |
| Workbox | 7.2.0，随魔曰自取包提供，**不随仓库分发** | Apache-2.0 | https://developer.chrome.com/docs/workbox/ |

其余前端代码（`web/js/`、`web/css/`、`web/ext/` 下除上述文件外）为本项目自研；`web/ext/abracadabra-guide/` 的自取说明页亦为本项目自研。

## 四、素材（重要：不适用本项目许可）

桌宠形象与动画素材来自 `dsh-pet-standalone-webm`，上游项目为
[PC2005-cloud/dsh-pet](https://github.com/PC2005-cloud/dsh-pet)。

- **代码**：上游为 MIT。
- **形象 / 动画 / 提示词素材**：**CC BY-NC-SA 4.0（署名 · 非商业 · 相同方式共享）**，
  声明原文：「大肥鱼是遵守 CC BY-NC-SA 4.0 协议的形象，不可以以任何形式商业化。若您非常喜爱该形象，希望其拥有实体，您可以自行定制。」
- **形象出处**：宠物形象为社区二创的 DeepSeek「大肥鱼」（鲸鱼娘），非 DeepSeek 官方形象；
  原型「溟月」出自 B 站 @上善无形，DeepSeek 版（女仆鲸鱼娘）设计出自 B 站 @ZipZipPipe。
- **二创约定**：基于该形象的衍生 / 改版 / 换皮作品，在 GitHub 仓库、产品官网等公开渠道
  必须附上原作者 GitHub 地址：<https://github.com/PC2005-cloud/dsh-pet>
- **本项目分发口径**：`web/assets/pet/` **不随公开源码仓库分发**，仓库只保留
  `web/assets/pet/README.md` 安装说明；发布时另提供独立可选素材包
  `hortus-pet-assets-vX.Y.Z.zip`，用 `tools/pet_assets.py` 安装。素材包内保留本节全部署名与
  限制条款；本项目已对部分素材做**切段改编**（如 `drag_hover.webm` 等），改编段同样以
  CC BY-NC-SA 4.0 共享。桌宠素材禁止商用，任何商业许可均不包含该素材，商用者须自行向
  权利人取得授权或替换素材。CC BY-NC-SA 允许非商业再分发，但**不是 OSI 开源许可**；
  它也不随 Hortus 代码许可一起转授。

许可全文：https://creativecommons.org/licenses/by-nc-sa/4.0/

## 五、可选接入的浏览器扩展（Neat Download Manager）

内置浏览器支持可选接入用户**本机已安装**的 Neat Download Manager（NDM）浏览器扩展，提供视频/附件下载气泡。

- **扩展本体不随仓库分发**：应用启动时从用户本机 Edge 的扩展目录读取副本，复制到 `data/extensions/ndm_extension` 打兼容补丁后加载（见 `app/platform/ndm_extension.py`）。该目录为运行时产物，不入库。用户未安装 NDM 时仅保留内置浏览器的原生下载能力，不提供 NDM 气泡。
- **对接代码为本项目原创**：`app/platform/ndm_extension.py`、`app/platform/page_skin.py` 等为本项目编写，适用本项目的许可协议，不包含 NDM 的任何源码。
- **随库图标**：`web/assets/ndm.png`（绿底 N 下载箭头）为 NDM 品牌标识，随仓库分发，仅用于在插件面板中标识该可选功能，不作为本产品商标。若 NDM 权利方有异议，可替换为自绘通用下载图标。

## 六、可选自取工具：魔曰加密 / Abracadabra（重要：不随仓库分发，不适用本项目许可）

「魔曰加密」是第三方独立工具，**整个静态包不随公开仓库分发**。用户需自行从上游 Release 下载后放入 `web/ext/abracadabra/` 才能启用；面板入口指向自研的自取说明页（`web/ext/abracadabra-guide/`），检测到本机已放置静态包时自动跳转。

- **上游与作者**：[SheepChef/Abracadabra](https://github.com/SheepChef/Abracadabra)（主页 https://abracadabra.js.org ），作者 SheepChef。本项目仅做整包搬入使用，未修改其代码。
- **许可**：**AIPL-1.2 学术创新保护许可证（Academic Innovation Protection License 1.2）**，版权所有 (C) 2025 SheepChef。该许可证为独立的源代码可获取授权框架，**不是 OSI 开源许可证**，与常见开源许可证（含 GPL）不兼容。许可全文：https://github.com/SheepChef/Abracadabra/blob/main/LICENSE.md
- **许可要点**：授予有条件的非商业使用权；未经书面授权禁止商业使用（第 4 条），并限制以获取学术声誉/资格为目的的竞争性学术使用（第 6 条）；分发须保留版权声明、标注 AIPL-1.2 名称与版本、提供完整对应源代码，衍生部分继续适用 AIPL-1.2（第 3 条）。第三方组件依其原始许可（第 7 条）。
- **随附字体**：包内含 `SamsungSans-Regular-*.ttf`（Samsung Sans）与 `mdui-round-*.woff2`（Material Icons Round，经 MDUI 打包），二者由上游提供，**不随本项目仓库分发**，其许可与再分发条件以字体权利方及上游说明为准；Samsung Sans 通常标注为仅限个人使用，商用需另行取得授权。
- **本项目口径**：魔曰不属于本项目的授权范围，任何商业许可均**不包含**魔曰及其随附字体，商用者须自行向权利人取得授权或移除该工具。本项目不复制、不分发其代码与字体，仅在文档中提供上游链接与自取步骤。

## 七、Windows 免安装便携包额外运行时

便携包（`Hortus-<版本>-win64.zip`）在源码之外还包含以下运行时。它们只随便携包分发，不改变原创代码的许可。

| 组件 | 版本 | 许可证 | 用途 |
|---|---|---|---|
| Python | 3.11.9 | PSF-2.0 | 内置解释器 |
| PyInstaller | 6.22.3 | GPL-2.0-or-later，含 bootloader 特殊例外 | 打包工具；其 bootloader 例外允许打包后的应用按自己的许可分发 |
| Tcl/Tk | 8.6 | BSD-style | Python `tkinter` / 原生窗口 |
| FFmpeg（gyan.dev essentials build） | 9.0.2 | **GPL-3.0-or-later**（构建参数含 `--enable-gpl --enable-version3`） | 视频抽帧、媒体压缩；作为独立可执行文件被调用 |

### FFmpeg 说明

- 便携包内的 FFmpeg 是独立可执行文件，应用通过子进程调用，不与 Hortus 代码静态链接。
- 该二进制来自 [gyan.dev FFmpeg builds](https://www.gyan.dev/ffmpeg/builds/)，构建配置含 GPL 组件（x264 / x265 等），因此按 **GPL-3.0-or-later** 分发。
- 对应源码可从 <https://ffmpeg.org/download.html> 与 <https://www.gyan.dev/ffmpeg/builds/> 获取；如需要本包内二进制的对应源码，可通过仓库 Issue 联系作者索取。许可证全文见 <https://www.gnu.org/licenses/gpl-3.0.html>。
- 如果不希望使用 GPL 组件，可删除便携包 `_internal\imageio_ffmpeg\binaries\ffmpeg-*.exe`；笔记、图谱、附件等核心功能不受影响，视频封面会回退浏览器抽帧，媒体压缩会提示没有可用的 ffmpeg。
