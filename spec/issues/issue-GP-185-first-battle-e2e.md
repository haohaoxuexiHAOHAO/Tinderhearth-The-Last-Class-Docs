---
type: workdoc
status: draft
owner: project
last_verified: 2026-11-28
---

# GP-185：打一场仗的端到端

## 目标

一次走完「进屋、一轮轮打、分胜负、回基地」整条路，确认几块拼起来是通的；作者实机照一张清单看一遍。

## 来源

- PRD：[`spec/prd-first-grid-battle.md`](../prd-first-grid-battle.md) 的 `US-013`。

## 依赖

- `ENG-56`（已关闭）：侧视即时那一套删了，这份需求别的几条都已落地。进那一场的是代码仓 `scenes/battle/battle.tscn`，从基地按调试键进、打完回基地（代码仓 `src/World/Base/BattleTrip.cs`，键登在 `rules/UI/DebugKeys.cs`）；一场仗的规则层入口是 `rules/Combat/Battle.cs`，测试里摆一间屋的帮手在 `tests/Combat/TestBattles.cs`。

## 验收标准

- [ ] 自动化测试走完主路径：读工程里那一份角色、技能与配置 → 摆好一间屋 → 第一轮烬先动、接管学生、走格子、普通攻击、防御 → 敌方阶段 AI 动 → 一轮轮打到敌人全死，判胜利。
- [ ] 覆盖失败路径：烬 HP 到 0 判失败；斜穿被拒；行动力不够的那一格走不过去；一回合第二件占回合的事被拒；角色定义缺普通攻击，载入被拒。
- [ ] 测试独立可重复：随机源注入，读工程里的数据只读不写。
- [ ] 作者实机确认清单写在这一条里：在基地按哪个键、点哪里、该看到什么；`UI-70`、`UI-43` 与 `ENG-55` 的实机格都串在里面。
- [ ] **作者实机确认**：照那张清单走一遍。
- [ ] 可核对：代码仓 `python tools/verify.py` 全绿；设计仓 `python tools/check_docs.py` 0 FAIL。

## 实现笔记

> 实现与评审之后填：设计决策、偏离、权衡、待确认。

## 验证结果

> 只写实际运行过的内容。

| 命令 | 结果 | 判定 |
| --- | --- | --- |
|  |  |  |
