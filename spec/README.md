---
type: index
status: active
owner: project
last_verified: 2026-12-05
---

# 需求工作区

进行中需求的过程文件都在这里。规则见 [WORKFLOW](../WORKFLOW.md)，每一步怎么做见 `.kiro/skills/` 里的对应技能。哪份需求在改代码、哪份在排队，看[待办台账](./issues/README.md)。

## 目录形状

| 路径 | 内容 | 产出技能 |
| --- | --- | --- |
| `prd-<slug>.md` | 一份需求一个文件：概述、用户故事与验收勾选框、非目标、技术考虑、待确认问题，开工时加「分几段做」。进度就是这些勾选框 | `/prd`、`/to-issues` |
| [`issues/`](./issues/README.md) | 待办台账；一行写不下的条目才在这里另建文件 | `/to-issues` |

`<slug>` 是简短英文标识，全小写、连字符分隔，例如 `gameplay-positioning`、`combat-feel-tuning`。

## 一次只做一个需求

同一时间只有一份需求改代码。别的需求可以写好了排队，先后写在台账那几行里。理由：两份同时改代码，回归失败说不清是哪一份引起的。

## 收尾

作者照端到端故事里的实机清单走完，就删掉 `prd-*.md` 与它的条目文件（有的话），准出见 [WORKFLOW §4](../WORKFLOW.md)。删之前先把结论写进 desc（请作者）、系统文档、ADR 或制作规格：删掉的需求只在 git 历史里，留在里面的结论等于丢失。
