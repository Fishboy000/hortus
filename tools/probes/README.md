# 开发探针（probes）

`tools/_*.js` 与 `tools/_*.py` 是开发期回归探针，**不是应用运行时依赖**。
它们直接读写仓库文件、在最小 DOM 桩里执行真前端模块，或在真实 Edge / 窗口里跑交互，
用来在你改完代码后确认没有把已有行为碰坏。

## 快速开始

从仓库根执行：

```bash
python tools/probes.py list          # 列出全部探针和特殊依赖
python tools/probes.py smoke         # 跑无头、无外部依赖的 JS 探针
python tools/probes.py run _a11y_labels.js
python tools/probes.py run _bm_panel_probe.py -- --url http://127.0.0.1:8765
```

`smoke` 不需要启动应用、不需要数据库，也不会写真实笔记；它只读 `web/` 下的源码，
用最小 DOM 桩或纯字符串检查断言行为。改前端后先跑这一条。

模块手册和 `PROJECT_MAP.md` 里会出现一些 `tools/_xxx.py` / `_xxx.js` 路径，其中一部分是
作者本地取证脚本，**没有随公开仓库分发**；找不到时不要当依赖缺失。公开可跑的就是本页
列出的 `tools/_*` 与 `tools/probes.py`。

## 三类探针

| 类型 | 例子 | 前提 | 怎么跑 |
|---|---|---|---|
| 无头 JS 回归 | `_a11y_labels.js`、`_ad_drop.js`、`_layout_tokens.js` | Node 18+ | `python tools/probes.py smoke` |
| 需要夹具 / 真浏览器 | `_rf_check.js`、`_bm_panel_probe.py`、`_browser_history.js` | 真实库夹具、本机 Edge、浏览器 profile | 见下方单项说明 |
| 需要真窗口 / 系统资源 | `_rz_e2e.py`、`_win_grab.py`、`_stress_static.py` | Windows 桌面、pywebview、WebView2 | 直接 `python tools/probes.py run <文件>` |

### `_rf_check.js`：附件引用夹具

先在真实库上只读生成夹具，再跑检查；夹具是临时的，跑完删掉：

```bash
.venv/Scripts/python.exe tools/_rf_probe.py 292 tools/_rf_fixture.tmp.json
node tools/_rf_check.js tools/_rf_fixture.tmp.json
```

`292` 换成你库里一个真实节点 id。不传参数时脚本打印用法并以 2 退出，这是用法提示，
不是测试失败。

### 真浏览器 / 真窗口类

- `_bm_panel_probe.py`：用本机 Edge 的 headless 模式跑收藏夹浮层；Edge 不在默认路径时
  用 `EDGE` 环境变量指定 `msedge.exe`。
- `_rz_e2e.py`：会短暂弹出 pywebview 窗口，验证标题栏缩放；需要 `requirements-dev.txt`。
- `_win_grab.py`：抓当前窗口截图，默认写到 `logs/`；需要真实窗口。
- `_stress_static.py`：并发压测本地静态服务；会自己起服务，跑完退出。

这些脚本不纳入 `smoke`，因为它们在无桌面 / 无 Edge 的环境里会直接失败，
失败原因和代码改动无关。

## 加新探针的约定

1. 文件名以 `_` 开头，放在 `tools/` 下；一次性脚本默认被 `.gitignore` 忽略，
   只有确认要长期保留的才加进 `.gitignore` 的 allowlist。
2. 用 `__file__` 推导仓库根，不写 `C:\...` 绝对路径；命令从仓库根跑。
3. 退出码必须能表达结果：全过 `0`，有失败非 `0`；只打印用法可以 `2`。
4. 纯逻辑优先放最小 DOM 桩，不要为了一个断言起真窗口；确需真浏览器时在文件头写清
   依赖、端口、profile 和清理方式。
5. 加进 `tools/probes.py` 的 `NEEDS_ENV`（如果它不能无条件跑），并在本页补一行说明。

## 隐私

探针只读 `web/` 源码或临时夹具；不要让它读取 `data/` 里的真实笔记，也不要把真实
节点标题、路径、附件名写进断言或截图。需要真实库的探针（如 `_rf_probe.py`）必须
明确标注「只读」，并在临时文件里落夹具、跑完删除。
