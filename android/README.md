# Hortus 安卓客户端（Chaquopy + WebView）

手机端不是另一套代码：`android/` 只提供原生薄壳（WebView + 权限 + 系统安装器 + 扫码 + 更新桥），
业务逻辑、数据格式和前端都与桌面端共用仓库里的 `app/` 和 `web/`。

## 它做什么

- 一个 Activity + 一个 WebView 薄壳：启动时在后台线程起 CPython（Chaquopy），调用
  `app/mobile_entry.py::start(home, web)`，由同一份 Python 后端起本地 `WebServer`，再把
  `http://127.0.0.1:17321/index.html?host=mobile` 交给 WebView。
- 数据目录：优先共享目录 `/storage/emulated/0/Documents/Hortus`（文件管理器里的「文档 → Hortus」，
  可用文件夹同步 / App 内局域网配对同步）；不可写时回退 App 私有目录
  `/data/data/com.hortus.mobile/files/home`（`GARDEN_HOME`）。
- 手机端界面：`web/js/boot-theme.js` 按 `?host=mobile` 挂 `html[data-host="mobile"]` 并跳过登录锁；
  `web/js/mobile.js`、`web/css/mobile.css`、`web/css/mobile-panels.css` 负责单栏布局、左缘 / 右缘跟手抽屉、
  底部三格导航、返回键、系统栏配色同步；`app/services/sync_service.py` 负责与桌面端的局域网同步。
- App 内更新：`MainActivity.kt::NativeBridge` 注入 `window.HortusNative`（版本号 / 更新清单地址 /
  后台拉清单比 `versionCode` / 下载 APK / 调系统安装器）；`UpdateInstaller.kt` 负责下载、校验包名与版本码、
  处理 Android 8+「安装未知应用」授权并调系统安装页覆盖安装；`ApkProvider` 只读暴露 APK。
- 不打包 / 不启用：桌宠动画素材（`web/assets/pet/**`）、拓展工具包（`web/ext/**`）、
  附件压缩（ffmpeg）、系统回收站（Send2Trash）、Tk / WebView2 桌面外壳。

## 本地构建

### 前置环境

- JDK 17
- Android SDK：Platform `android-35`、Build-Tools `35.0.0`
- Python 3.11（Chaquopy 构建 Python 包需要；建议用仓库根目录的 `.venv`，可用 `HORTUS_BUILD_PYTHON`
  环境变量覆盖解释器路径）
- Gradle 8.9（Android Studio 或命令行均可；`gradle/wrapper/gradle-wrapper.properties` 已给出 8.9）

仓库根目录（与桌面端共用）先准备好 `.venv` 和 Python 3.11 即可；Chaquopy 的 pip 包
（`pillow` / `cryptography` / `pypinyin` / `tinytag`）由 Gradle 自动安装，不需要手动装进宿主环境。

### 命令行

```bash
cd android
# 真机包（只带 arm64-v8a 原生库，约 20 MB）
gradle --no-daemon --console=plain assembleDebug -PhortusAbi=arm64-v8a
# 产物：app/build/outputs/apk/debug/app-debug.apk

gradle --no-daemon --console=plain assembleRelease -PhortusAbi=arm64-v8a
# 产物：app/build/outputs/apk/release/app-release.apk
```

- `-PhortusAbi=arm64-v8a` 打真机包；`-PhortusAbi=x86_64` 打模拟器包（如 BlueStacks）；
  不带参数会把两个 ABI 打进同一个包（约 30 MB）。
- 模拟器安装（需要先开启 ADB）：

```bash
adb connect 127.0.0.1:5555
adb -s 127.0.0.1:5555 install -r app/build/outputs/apk/debug/app-debug.apk
adb -s 127.0.0.1:5555 shell am start -n com.hortus.mobile/.MainActivity
```

- `-PhortusVersionName` / `-PhortusVersionCode` 默认取 `app/build.gradle.kts` 里的仓库版本；
  `-PhortusUpdateUrl` 可写入默认更新清单地址（Release 工作流会自动指向仓库 Releases 的 `latest-android.json`）。
- 打开 Android Studio 时直接选 `android/` 目录导入即可。

### 构建注意事项

- 仓库路径含非 ASCII 时 `gradle.properties` 里已有 `android.overridePathCheck=true`。
- `app/build.gradle.kts` 固定 `buildToolsVersion = "35.0.0"`，避免默认去下未安装的版本。
- `stagePython` / `stageWeb` 会把仓库根的 `app/` 与 `web/` 同步到 `app/build/generated/` 再打包；
  直接 `srcDir` 仓库根会把 `.venv`、`data`、`tests`、`backups` 一起卷进去。
- 当前版本固定为 `0.3.8`（versionCode 20）；发版时同步修改
  `android/app/build.gradle.kts` 的默认 `appVersionName` / `appVersionCode`，Release 工作流会校验 tag 名与 `appVersionName` 一致。

## 签名与发布

发布 APK 用 GitHub Actions 自动构建、签名并上传到 Release（与 Windows 便携包同一个 tag）：

- 正式签名在仓库 Secrets 里配置（不提交 keystore）：
  - `HORTUS_KEYSTORE_BASE64`：release keystore 的 Base64
  - `HORTUS_KEYSTORE_PASSWORD`：keystore 密码
  - `HORTUS_KEY_ALIAS`：key alias
  - `HORTUS_KEY_PASSWORD`：key 密码
- 未配置密钥时 `assembleRelease` 会退回 debug 签名，仅用于验证源码构建能出包；**不要用 debug 签名做跨版本升级的正式发布**（签名变了，
  Android 会拒绝覆盖安装）。正式发布务必配置上述 Secrets，并保留同一份 keystore。
- Release 资产包括：
  - `Hortus-<版本>-win64.zip`（桌面）
  - `Hortus-<版本>-android-arm64.apk`（手机一键安装包）
  - `latest-android.json`（手机端「设置 → 关于 → 更新地址」使用的更新清单，固定地址
    `https://github.com/Fishboy000/hortus/releases/latest/download/latest-android.json`）

更新清单格式（App 内更新与 `MainActivity.kt::NativeBridge` 读取）：

```json
{
  "versionCode": 20,
  "versionName": "0.3.8",
  "url": "https://github.com/Fishboy000/hortus/releases/download/v0.3.8/Hortus-0.3.8-android-arm64.apk",
  "size": 21130698,
  "notes": "本版更新说明"
}
```

## 数据目录与同步

- **Android 6–10**：首次启动申请存储权限，允许后使用共享目录 `Documents/Hortus`。
- **Android 11+**：共享目录需要「所有文件访问」权限（`MANAGE_EXTERNAL_STORAGE`）；首次启动 App 会给出引导，
  未授权时可暂用私有目录。
- 首次切换共享目录：共享目录还没有 `data/garden.json` 且私有目录有旧库时，会复制一份到共享目录，原私有目录保留。
- **同步**：手机端设置 → 数据与备份可扫码配对桌面端，通过局域网 `sync_*` 接口双向合并节点与正文；也可用
  Syncthing / WebDAV 等文件夹同步工具同步 `Documents/Hortus/data/`。两端同时改同一篇时按时间戳后写覆盖，
  建议同一时间只在一端编辑。