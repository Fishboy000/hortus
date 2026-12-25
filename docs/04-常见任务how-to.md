# 04 · 常见任务 how-to

> **这是最常用的入口。** 回答"我要做 X，该动哪几个文件"。
> 每节末的「自检」是交付前的最后一道关。

---

## ① 加一个新功能（端到端清单）

以「给节点加星标」为例，按依赖方向**自底向上**改：

| 顺序 | 改哪里 | 做什么 |
|---|---|---|
| 1 | `app/core/models.py` | 给数据类加字段（如 `starred: bool = False`） |
| 2 | `app/core/tree.py` | 若涉及计算的**纯逻辑**放这里（可单测） |
| 3 | `app/data/repository.py` | 若读写方式变了才动；一般不用改 |
| 4 | `app/services/node_service.py` | 加用例方法，**薄编排**（取→算→存→通知） |
| 5 | `app/api/handlers/nodes.py` | 加 handler：校验入参 → 调 service → 返回 |
| 6 | `app/api/calls/<域>.py` | 在已有分片追加只转发方法；仅方法不在现有分片时，才新增分片并混入 `Api`（`app/api/bridge.py`） |
| 7 | `web/js/api.js` | 加调用封装（走统一 `call`，不要自己 fetch） |
| 8 | `web/js/components/` | UI 交互 |
| 9 | `web/js/store.js` | 若需前端状态 |
| 10 | `tests/` | core 纯函数 + service 编排各一测 |

**自检**：
- [ ] service 方法是否 ≤30 行、是编排而非揉在一起
- [ ] 有没有绕过 Repository 直接读写 JSON
- [ ] 有没有在业务层持有窗口/DOM 引用（R5）
- [ ] `python tools/map_check.py` 通过
- [ ] `PROJECT_MAP.md` §三/§四/§六 已同步

---

## ② 加一个后端接口

1. `app/api/handlers/<域>.py`：加方法，**只做三件事**——校验入参 → 调 service → 序列化出参
1.5. `app/api/calls/<域>.py`：加一个只转发的方法——`Api` 靠多重继承暴露；漏加会让前端调用落到 `NO_SUCH_API`，并跑 `tests.test_api_wiring` 校验方法表与 handler 对齐。
2. 业务规则一律放 `app/services/`，**不放 handler**
3. 返回统一信封（`app/api/dto.py::envelope`），不要自造返回格式
4. `PROJECT_MAP.md` §六 登记一行

**全仓只有一个例外**：要收**原始字节**（浏览器拖入的文件只给 `File`，拿不到磁盘路径）时不塞 JSON——
`POST /upload/<域>` 由 `app/platform/http_upload.py::receive_upload` 流式落临时文件再调扁平方法。
加这类通道前先读 [附件系统](04-模块手册/附件系统.md) §七（系统文件拖入），别为省一个端点把 base64 塞进 `/api`。

**自检**：handler 里出现 `if` 业务判断 → 说明规则漏进 api 层了，挪回 service。

---

## ③ 加一个事件（后端 → 前端推送）

1. 后端发：`app/events.py::emit('域:动作', payload)` —— **禁止直接拼 JS 字符串**
2. bridge 默认经 `attach_hub` 广播到 `/ws`；仅 pywebview 路径转 `evaluate_js` → `window.__bus.emit`（`app/api/bridge.py::attach_window`）
3. 前端收：`web/js/bus.js::bus.on('域:动作', handler)`
4. `PROJECT_MAP.md` §七 登记一行（写清发送者 / 接收者）

**自检**：Python 代码里搜 `evaluate_js(`——若出现在 service/data 层，违反 R5；浏览器模式推送应走 `hub.broadcast`。

---

## ④ 加一个数据字段

1. `app/core/models.py` 加字段，**给默认值**（旧数据没有该字段）
2. `app/data/json_store.py` 的读取侧要能容忍字段缺失（向后兼容）
3. 旧数据迁移放 `app/migrations/`（一次性脚本，不进常驻代码）
4. `PROJECT_MAP.md` §五 同步字段字典

**自检**：拿一份真实旧 `garden.json` 跑一遍，确认不炸。

---

## ⑤ 加一个配置项

1. `app/config.py` 加项 + 默认值
2. 代码里引用 `config`，**不得硬编码**（checker 会扫绝对路径）
3. `PROJECT_MAP.md` §八 登记（项 / 默认值 / 说明）

**自检**：`grep` 代码里是否还有魔法值残留。

---

## ⑥ 加一个前端组件

1. `web/js/components/XxxPanel.js`——**一个文件一个组件**
2. 需要数据走 `web/js/api.js::call`，不自己做请求
3. 跨组件通信走 `web/js/bus.js::bus`，不互相持有引用（等价于前端版 R5）
4. 配色只用 `web/css/tokens.css` 的 CSS 变量，**不写死颜色值**

**自检**：组件里出现硬编码色值 → 挪进 tokens.css。

---

## ⑦ 文件超 200 行（逼近或越过红线）了怎么办

红线按角色分：业务 400 / 声明 500 / 测试 600；WARN 恒 200。先看职责是否已经混装，再决定拆不拆。

**不要随手切两半**——按「数据 / 计算 / IO」三方向切：

| 症状 | 切法 |
|---|---|
| 里面又有查询又有计算 | 计算抽到 `core/`，查询留在 `data/` |
| 编排函数里塞了步骤细节 | 步骤抽成独立函数（判据 2） |
| 一个文件管了俩领域 | 按领域拆成两个 service |
| 纯数据字面量占了大量行 | 抽成独立数据模块或配置 |

切完跑 `python tools/map_check.py --fill` 回填行数。

---

## ⑧ 报错了怎么定位

| 报错位置 | 说明 |
|---|---|
| checker 报「锚点失效」 | 你改了代码没同步文档，去 `PROJECT_MAP.md` 找那个符号 |
| checker 报「依赖违规」 | 查 §二 六条规则，多半是 service 互引或反向 import |
| checker 报「未登记」 | 你新建了文件但没写进 `PROJECT_MAP.md` §三 |
| 运行时 `AppError` | 按错误码查 `app/errors.py` |
| 数据没落盘 | 是否走了 `app/data/json_store.py::atomic_write` |

---

## ⑨ 什么时候可以破例

**基本没有。** 若确实需要突破某条约束：

1. 在 `PROJECT_MAP.md` §十 或本文写下破例项与理由
2. 在 checker 里显式加白名单（**不允许**悄悄绕过）
3. 施工日志记录决策

> 悄悄绕过一次，红线就废了——这正是原来 4380 行 `main_window.py` 的起点。

---

## ⑩ 改自绘窗口的拖动 / 缩放

默认的 Tk 原生宿主（无参数 / `--window` / `--native` 同义）下生效；`--pywebview` 是独立实验路径。**动这三处，别的地方不用碰**：

| 要改什么 | 改哪里 |
|---|---|
| 热区位置 / 厚度 / 光标 | `web/css/titlebar.css` 的 `#rz .rz-h[data-d=…]` |
| 方向表 / 夹取 / 拖动态 | `web/js/components/titlebar.js` 的 `DIRS`、`CURSOR_OF`、`moveResize` |
| 坐标口径 / 边界夹取 | `app/platform/win_control.py` 的 `rect` / `set_rect` / `_clamp_pos` |
| 窗口初始尺寸 | `app/config.py::CONFIG` 的 `window.width/height`（**逻辑像素**） |

三条必须守住的口径：

1. **尺寸一律逻辑像素**。`native_host.build` 按 DPI 把 `window.width/height`、`min_size` 的逻辑值换算成物理像素传给 Tk；
   调用方不要再乘，自己再乘一次会导致窗口比屏幕还大，边缘热区直接落到屏幕外。
2. **缩放必须一次原子设定位置+尺寸**（`set_rect`）。分两步 move→resize 会互相覆盖。
3. **窗口四边必须可见**。热区只在窗口边缘 8px 内，窗口超出屏幕就永远点不到，表现为「缩放失灵」。

改完这样验（会短暂弹窗，几秒自关）：

```bash
node tools/_rz_dom.js                                    # DOM 级：热区数量/事件链路/winMove/winSetRect
.venv\Scripts\python.exe -m unittest tests.test_win_control  # 后端：flags、夹取规则
.venv\Scripts\python.exe tools/_rz_e2e.py                 # 真窗口：拖右边框应 +宽，拖顶边应 +高且 y 上移
```

---

## ⑪ 加一个「选文件夹」入口（复用移动选择器）

目标文件夹选择器只有一份：`web/js/components/ctxmenu-move.js::openTarget`。右键「移动到…」、多选移动、附件移动、快捷记录面板、模板目标五路都用它。**新增入口只加选项，不复制列表逻辑。**

1. 调 `G.ctxmenuMove.openTarget(opts)`，不要自己搭弹层或平铺文件夹树
2. 传基础选项：`title` / `hint` / `okText`；目标只允许文件夹时加 `foldersOnly: true`
3. 当前生效位置用 `current` 置灰（`currentText` 定禁选文案）；要允许「根 / 默认」才传 `allowRoot: true`，并用 `rootLabel` / `rootIcon` 定制首行
4. 已有选择传 `selectedId`，弹层进来就高亮、确定按钮可直接按
5. `onPick(id, close)` 里先 `close()`，再写自己的状态并保存。口径：`id === undefined` 是「还没选」，`id === null` 是「根 / 默认」
6. 弹层叠在设置页或快捷记录面板上时，下层键盘必须让位：`web/js/components/quicknote-keys.js::onKey` 用 `G.ctxmenuDialog.isOpen()` 整段返回；新宿主面板也要加同样的判断
7. 后端只认文件夹 id：提交 / 保存时显式目标失效要按既定优先级回落，并在返回里说明

**自检**：
- [ ] 列表里没有笔记（`foldersOnly`），笔记的子文件夹已上提
- [ ] 当前目标置灰且点不了；搜索仍保留祖先链
- [ ] 第一下 Esc 只关选择器，第二下才关下面的设置 / 面板
- [ ] 回调拿到的是节点 id 或 `null`，不是路径字符串
- [ ] 目标被删后重进，页面有「已失效 / 已回落」提示
- [ ] `node --check` 通过，目标选择相关回归实测过

选择器全部选项与判定口径见 `docs/04-模块手册/快捷记录.md` §五。

## ⑫ 加一个主题配色包（主题管理）

明暗和主题配色是两个维度：明暗走 `data-theme`，主题配色（整套色板）走 `data-accent`。
一个主题包 = 界面表面色 + 强调色 + 正文层语义色整套一起换；组件里不写死颜色，主题包只改 CSS 变量。
现有三套：`fjord` 峡湾（默认，底值在 `tokens.css`）/ `paper` 墨与纸 / `broadsheet` 报刊（后两套在 `theme-packs.css`）。

1. `web/js/components/theme-panel.js::PACKS` 加 `[id, 名称, 一句气质]`
2. `web/js/app-shell.js::ACCENTS` 加同一个 id（非法值与历史 tone 值回落 `fjord`）
3. `web/css/theme-packs.css` 加浅色 / 深色两块完整变量（照抄现有块的变量清单，别漏正文层）
4. `web/css/theme-panel.css` 给 `.thp-pack[data-pack="<id>"]` 指定色卡预览（浅 / 深各一组 `--sw-*`）
5. 同步图谱语义色 `web/css/graph.css`；起始页 `web/css/start.css` 与登录层 `web/css/login.css` 也各有一套
6. `app/services/settings_service.py::ACCENTS` 加 id，否则后端拒绝落库
7. 选择器一律写成 `html[data-accent=...]`：主题面板按钮带 `data-pack`，色板选择器必须锚在 `html` 上
8. 首帧底色：`web/index.html` 的内联 `<style>` 加该包浅 / 深底色（与 `--bg` 同值）；预览页 `app/platform/http_preview.py::BOOT_PACK_BG` 同步

**自检**：
- [ ] 浅 / 深 × 新主题包各看一遍：弹层、顶栏、侧栏、纸面、按钮、正文、图谱
- [ ] 刷新保持（`dg-accent`），重启后回到库里值，起始页与预览页跟随
- [ ] 深色下选中色块不是浅底亮字
- [ ] `python -m unittest tests.test_settings tests.test_http_guard -v` 通过

细节与排查见 `docs/04-模块手册/主题管理.md`。



---

## ⑬ 跑前端回归（改完前端必做）

无参脚本可以一把跑完，任一条失败都必须非零退出：

```bash
failed=0
for f in tools/_*.js; do
  [ "$f" = "tools/_rf_check.js" ] && continue
  node "$f" || failed=1
done
exit "$failed"
```

`_rf_check` 需要附件夹具：先在真实库上只读生成，再跑，跑完删掉夹具；不传参数打印用法并退出 2，是用法规矩，别记成测试失败。

```bash
.venv/Scripts/python.exe tools/_rf_probe.py 292 tools/_rf_fixture.tmp.json
node tools/_rf_check.js tools/_rf_fixture.tmp.json
```

白板关系（搜索 / 引用提示 / 删除清理 / 改名补链）的回归入口：真实库只读回放 + 临时库写链路，
不写真实库，跑完不留夹具：

```bash
.venv/Scripts/python.exe tools/wb_refs_check.py
node tools/wb_relink_check.js
node tools/wb_geom_check.js
.venv/Scripts/python.exe tools/wb_resize_check.py
```

图谱里白板节点那一层另有一个入口（后端 8 例 + 真浏览器 21 项，起 `18967` / CDP `19786`，
profile `%TEMP%\dg_graph_board_prof`）：

```bash
.venv/Scripts/python.exe -m unittest tests.test_graph_boards -v
.venv/Scripts/python.exe tools/graph_board_check.py
```

`wb_geom_check.js` 是白板缩放的纯几何（`web/js/views/wb-model.js::resizeBox`）：
只吸正在拖的那条边、对边钉住、最小尺寸夹紧后不画线。`wb_resize_check.py` 是它的
真浏览器对照（真鼠标拖角/拖边，看尺寸是否被吸、`.wb-guide` 是否出现/消失）。
**探针选拖动点要避开边中点**——那里是挂点（`PORT_R = 18`），会命中连线分支，表现为「拖不动」。

`wb_relink_check.js` 只测一个纯函数：附件改名 / 移动后，**正开着的**白板内存里的
`file` 卡要跟着换成新路径（`web/js/views/wb-model.js::relinkCards`）。它变红通常意味着
「后端补了磁盘、前端又写回旧路径」这条链断了——先看 `AttachmentOps::_rewrite` 与
`web/js/app-bind.js::bindAttachmentEvents` 有没有各就各位。

同一条链要端到端验的话跑 `tools/wb_live_check.py`（无头 Edge + 真事件总线 + 真存盘回写，
起 `127.0.0.1:18965` / CDP `19784`，profile `%TEMP%\dg_wb_live_prof`）：它验的是「改名事件到达
→ 内存卡换新 → 缩略图重水合 → 补链本身不存盘 → 用户改动后存盘写回新路径」。
跑失败先清残留：`Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" |
Where-Object { $_.CommandLine -like '*dg_wb_live_prof*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }`，
端口被旧实例占着时会连到上一轮的页面，症状是断言看到「已经改过」的旧状态。

集成两项：`tools/smoke_test.py`（静态服务 / 只读 / 写入链路）与 `tools/map_check.py`（漂移 / 锚点 / 禁区）。
**写文档时锚点要用全路径**，例如 `web/js/components/inlineanim.js::play`；省略目录前缀只写文件名会被 `map_check` 判为锚点失效（连举例的短路径也会被扫到）。

`_rf_check` 的 [5] 段曾长期报「引用条目若要删原文件，入口写明“删除原件”」：2026-11-08 判定为**功能回归**（下游删除/重命名实现仍在，只是 `web/js/views/attachments.js::menu` 组装漏了入口），已补回“重命名原件… / 删除原件…”。完整合成夹具覆盖原件与引用两类条目；这条再变红才是真回归。原始取证见 `docs/05-施工日志/2026-11-08-清掉三个既有失败测试.md`，落地见 `docs/05-施工日志/2026-11-08-补回引用条目原件入口.md`。

压缩页浏览器 E2E 用 `node tools/_cmp_page.js`：脚本自动起接口桩与无头 Edge，跑完清理进程；接口桩与截图夹具只在本机使用，不纳入 CI。`tools/_pet_rules_audit.js` 是覆盖报告，不是失败即红的门禁。
