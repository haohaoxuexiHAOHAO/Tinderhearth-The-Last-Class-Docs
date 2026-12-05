---
type: template
status: active
owner: project
last_verified: 2026-12-05
---

> **模板说明**：台账一行写不下的条目才建文件，复制到 `spec/issues/issue-<ID>-<slug>.md`，在[台账](../spec/issues/README.md)那一行链过来。一份需求的进度写在需求文档里，不为它的每一段建条目文件（[ADR-0040](../decisions/ADR-0040-流程照实际用法收轻.md)）。
>
> `<ID>` 是领域前缀加序号，例如 `issue-ENG-2-godot-project.md`，怎么取见台账的「编号前缀」。

```yaml
type: workdoc
status: draft
owner: project
last_verified: YYYY-MM-DD
```

# ENG-N：短标题

## 目标

一句话说清要达到什么结果，不写实现办法。

## 来源

在哪个需求或哪份文档里发现的，链过去。

## 依赖

依赖哪个编号、为什么；没有就写「无」。被依赖项现在什么状态看台账，这里不写。

## 验收标准

- [ ] 可观察或可测试的条目
- [ ] **界面类必须加**：作者实机确认

做完一条勾一条。

## 笔记

做的时候定下的、偏离原方案的，各写一句理由。删这个文件之前，要留下的迁进 desc、系统文档或代码注释。
