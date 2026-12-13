## 改了什么

<!-- 用一两句话说明动机和做法，不要只列文件名 -->

## 提交纪律

- [ ] 已按 `docs/06-分支与发版流程.md` 检查分支、暂存范围和推送目标
- [ ] 没有把 `data/`、`logs/`、密钥或桌宠素材带进提交

## 影响范围

- [ ] 只改文档
- [ ] 只改前端
- [ ] 涉及 `core` / `data` / `services` / `api`
- [ ] 新增或改动了 API / 事件 / 配置项（需同步 `PROJECT_MAP.md` §六 / §七 / §八）

<!-- 有没有绕过 Repository 直接读写 JSON？业务层有没有持有窗口 / DOM 引用？ -->

## 检查

```text
tools/map_check.py：        PASS / 基线 FAIL ___ 项，本 PR 新增 ___ 项
unittest discover：         ___ passed / failed
tools/smoke_test.py：       PASS / FAIL
tools/_*.js 回归（改前端）：PASS / FAIL / 未改前端
```

## 说明

<!-- 若保留了 checker 偏差，逐条写明原因；若顺手修掉既存偏差，也在这里单列。
     若改了桌宠素材或人格提示词，确认 CC BY-NC-SA 与「大肥鱼」形象约束仍成立。 -->

## 相关 issue

<!-- 例如：Closes #123 -->
