# 桌宠录制热键（留档，未挂载）

2026-12-10 拍桌宠演示视频时临时加的一组键盘映射：把平时靠概率 / 冷却才出的动作直接挂到键上。12-11 白天装回去用过一次，当晚用户说「暂时不用了」，已再次摘下。

**当前状态（2026-12-11 晚）**：`web/` 里没有引用（`index.html` 无 script 标签、地图未登记），本目录已随 2026-12-11 收尾提交入库。要再用，按下面的三步装回去即可。

## 装回去的三步

1. 把 `pet-hotkeys.js`、`pet-hotkeys-sheet.js` 复制到 `web/js/components/`；
2. `web/index.html` 里 `pet-work.js` 之后加两行（顺序：先 sheet，后 hotkeys）：

   ```html
   <script src="js/components/pet-hotkeys-sheet.js" defer></script>
   <script src="js/components/pet-hotkeys.js" defer></script>
   ```

3. `PROJECT_MAP.md` §三 补两行登记（行数用 `(Get-Content).Count` 实测；`index.html` 行数同步 +2）。

## 键位

`Tab` 是总开关（默认开，关掉后除 Tab 外一个键都不认）；`H` 弹键位表，再按 H 或点右下角关。

| 组 | 键 | 动作 |
|---|---|---|
| 基础 | Q / W / E / R | 追鼠标 / 报余额 / 害羞 / 东张西望 |
| 基础 | T / Y / U / I | 睡觉 / 叫醒 / 唤出跑位 / 敲边框（不关抽屉） |
| 基础 | O / P / A / S | 工作让位 / 收工 / 传送回家 / 随机点击反应 |
| 基础 | H | 键位表 |
| 数字 | 1 / 2 / 3 / 4 / 5 | 撸猫 / 吃冰淇淋融化 / 收红包 / 拆礼物 / 吹气球 |
| 数字 | 6 / 7 / 8 / 9 / 0 | 放风筝 / 荡秋千 / 骑木马 / 玩水枪 / 三球抛接 |
| 字母 | Z / X / C / V | 扑克魔术 / 变鸽子 / 可爱宅舞 / 轻快摇摆舞 |
| 字母 | B / N / M / F | 小提琴演奏 / 吹笛子 / 照镜子 / 抽陀螺 |
| 字母 | G / J / K / L / D | 踢毽子 / 堆雪人 / 鲸鱼吐泡泡 / 蓝鲸现世 / 蝴蝶蜜蜂环绕 |

## 实现要点

- 只做「键 → 现有入口」转发：`G.pet.chase / balance / event / nap / react / knock / work / teleport / motion / assets`，不复制播放逻辑。
- 基础类动作里的 E/R 走 `clip()`：照 `pet-event::play` 占 `shy` / `gaze` 状态、`playRange` 播完回待机，但绕开悬停 2 秒与 30/60 秒冷却。
- 数字/字母的 23 段走 `act()`：`assets.ensureBlob(key)` 转 blob 后 `playRange` 整段（素材取自 `pet-timing::ACTS_POOL`，约 10 秒一段），状态 `hotclip`，13 秒兜底回待机。
- 只在 `curState==='idle' && phase==='none'` 时接；忙时只提示「先等她停下来」，不抢画面。
- `typing()` 守卫输入框 / contenteditable；白板、快捷键录制时让路。
- 每次触发只写 `G.pet.log`，不弹提示条（录视频会入镜）；`Tab` 与 `H` 的开关提示保留。

## 注意

- **`Tab` 会被这个脚本独占**（输入框里除外）。日常用软件时建议关掉或摘掉，否则 Tab 不再切焦点。
- 23 段素材合计约 12.5 MB；全按一遍的 blob 缓存也是这个量级。
- 依赖 `G.pet` 内部接口（非公开 API）；如果以后 `pet-motion` / `pet-react` / `pet-knock` 改了方法名，这里要跟着改。
- 素材名硬编码在 `MAP` 里（如 `鲸鱼吐泡泡特效`、`蝴蝶蜜蜂环绕头顶开花`）；`ACTS_POOL` 若改名，按下只会 toast「没加载上」。

## 当时的验证

- 36 键逐一点名：基础 13 键状态机正确；23 段 `hotclip` 且 `dataset.key` 与素材名逐字相符；页面错误 none。
- `Tab` 关闭后按键不动、再开恢复；输入框里 Tab 不切换；开表时 Tab 关热键并收表；忙时连按不抢戏。
- 片段确实在播（`currentTime` 2 秒内推进、两帧像素差 5.76）；10 秒后自动回 `idle`。
- 截图留在 `tools/_shots/hotkeys/`（键位表、撸猫、宅舞、蓝鲸现世、报余额）与 `tools/_shots/hotkeys_sheet.png`。

探针脚本（`_tmp_hotkeys_full.py` 等）已随功能一起删除；要复测按上面「装回去的三步」装回后，用 `tools/_pet_size_probe.py` 或真机手按即可。
